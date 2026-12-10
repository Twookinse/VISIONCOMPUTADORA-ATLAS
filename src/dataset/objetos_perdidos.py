"""
Busca los momentos en que el detector PIERDE un objeto que venia siguiendo, para
juntar fotos con las que reentrenar el modelo.

Es el mayor limite del conteo hoy: una jarra o un taper levantado (en la mano,
movido, borroso) deja de detectarse a los ~0,3 s y el levantamiento no se cuenta.
La solucion es entrenar con fotos de esos momentos; este modulo las encuentra a
partir de lo que entrega el tracker cuadro a cuadro.

Es la logica pura (sin YOLO): se prueba con la salida real grabada del detector.
La usa scripts/extraer_perdidos.py, que guarda las fotos, las pre-etiqueta con el
modelo y arma la carpeta para subir a Roboflow.

Episodio = un objeto que se venia siguiendo (min_visto_s o mas) deja de verse.
Mientras sigue perdido se pide una foto a los 0,2 / 0,6 / 1,2 / 2 s (poses
distintas del objeto en la mano). Si reaparece con otro ID del tracker (cerca y de
la misma clase) se considera el mismo objeto.

Cada episodio tiene una prioridad segun la evidencia de que el objeto fue
LEVANTADO o movido (y por lo tanto esta en la foto, en la mano o en el aire, solo
que el modelo no lo ve):

- su lugar cambio en la imagen (ya no esta ahi)          +2
- se estaba moviendo justo antes de perderse            +2
- reaparecio en otro lugar (lo trasladaron)              +2
- habia una persona cerca (probablemente en la mano)     +1
- estuvo perdido 0,5 s o mas (el conteo ya lo pierde)    +1

"Su lugar cambio" compara la imagen donde estaba el objeto antes y despues de
perderlo (1 - correlacion: no le afectan los cambios de luz). Si no cambio, el
objeto sigue ahi y el detector solo "parpadeo": se guarda UNA foto (sirve, pero no
es el problema de los levantamientos) y la prioridad queda en 0-1. Medido con el
modelo real en el banco de pruebas (tools/banco_pruebas.py): parpadeos <= 0.003;
objetos levantados o tapados por una mano >= 0.108.

Si en ese momento el cuerpo de una persona cubre el lugar (>= 70% de la caja dentro
de la caja de una Persona), el cambio no cuenta: el objeto puede seguir ahi, tapado.
En el primer video real, 2 de 3 fotos de ejemplo eran asi (el objeto no se veia).
Esas fotos van al final (no suman "dejo su lugar" ni "persona cerca") y se toma una
sola, salvo que en una muestra posterior el lugar quede a la vista y vacio.

Cada episodio guarda tambien como se veia la zona del objeto la ultima vez que se lo
detecto (vista_antes), para mostrar en la foto de revision un zoom "antes / ahora".
"""

import math
import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import List, Optional

import cv2
import numpy as np

from src.analysis.kitchen import DUPLICATE_OVERLAP, _overlap_of_smaller, normalize_class_name

PERSONA = "Persona"

# Movimiento del centro de la caja (en alturas del objeto) en los 0,6 s previos a perderse
# a partir del cual se considera que "se estaba moviendo". Las cajas de objetos quietos
# tiemblan hasta ~0.3 (al empezar a seguirlos; ver tests/test_objetos_perdidos.py con la
# salida real del detector).
UMBRAL_MOVIMIENTO = 0.35

# Un objeto que reaparece a esta distancia (en tamanos del objeto) o mas, lo trasladaron
DISTANCIA_OTRO_LUGAR = 1.0

# El lugar del objeto "cambio" si la imagen ahi difiere en forma (1 - correlacion) al
# menos esto. Banco de pruebas: parpadeos <= 0.003, objetos que se fueron >= 0.108.
UMBRAL_CAMBIO = 0.1
# Parches casi lisos (desvio menor a esto, en niveles de gris): su forma es puro ruido
TEXTURA_MINIMA = 3.0

# Fraccion de la caja del objeto dentro de la caja de una persona a partir de la cual
# su lugar esta tapado por el cuerpo (no se puede saber si el objeto sigue ahi)
TAPADO_POR_PERSONA = 0.7

# Zoom de revision: la caja del objeto agrandada esto (en tamanos) hacia cada lado (se ve la
# mano que lo agarra sin perder aumento: una jarra de 100 px en 1080p queda ~1,5x)
ZOOM_MARGEN = 1.0


def clase_para_busqueda(nombre_crudo):
    """Nombre unificado de una clase del modelo: 'Persona' para personas, None para objetos fijos."""
    nombre = normalize_class_name(nombre_crudo)
    if nombre:
        return nombre
    crudo = str(nombre_crudo or "").strip().lower()
    if crudo.startswith("persona") or crudo == "person":
        return PERSONA
    return None


def parche(imagen, caja, lado=24):
    """Recorte de la caja en gris, suavizado y reducido (para comparar el mismo lugar en dos cuadros)."""
    if imagen is None:
        return None
    alto, ancho = imagen.shape[:2]
    x1, y1 = max(0, int(caja.x1)), max(0, int(caja.y1))
    x2, y2 = min(ancho, int(math.ceil(caja.x2))), min(alto, int(math.ceil(caja.y2)))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    recorte = imagen[y1:y2, x1:x2]
    if recorte.ndim == 3:
        recorte = cv2.cvtColor(recorte, cv2.COLOR_BGR2GRAY)
    recorte = cv2.GaussianBlur(recorte, (3, 3), 0)
    return cv2.resize(recorte, (lado, lado), interpolation=cv2.INTER_AREA).astype(np.float32)


def diferencia(a, b):
    """Cambio de forma entre dos parches: 1 - correlacion (0 = igual, 1 = sin relacion, 2 = invertido).

    No cambia con la luz (brillo y contraste). Si los dos parches son lisos no hay forma
    que comparar y se devuelve 0.
    """
    if a.std() < TEXTURA_MINIMA and b.std() < TEXTURA_MINIMA:
        return 0.0
    az, bz = a - a.mean(), b - b.mean()
    denom = math.sqrt(float((az ** 2).sum()) * float((bz ** 2).sum()))
    return round(1.0 - float((az * bz).sum()) / denom, 3) if denom > 1e-6 else 0.0


def zona_zoom(caja, ancho, alto, margen=ZOOM_MARGEN):
    """(x1, y1, x2, y2) enteros de la zona alrededor de la caja, dentro de la imagen."""
    m = margen * caja.tamano
    x1, y1 = max(0, int(caja.x1 - m)), max(0, int(caja.y1 - m))
    x2, y2 = min(ancho, int(math.ceil(caja.x2 + m))), min(alto, int(math.ceil(caja.y2 + m)))
    return x1, y1, x2, y2


@dataclass
class Caja:
    """Una deteccion: ID del tracker (None si no se sigue), clase, caja en pixeles y confianza."""
    track_id: Optional[int]
    clase: str
    x1: float
    y1: float
    x2: float
    y2: float
    conf: float = 1.0

    @property
    def centro(self):
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2

    @property
    def alto(self):
        return max(1.0, self.y2 - self.y1)

    @property
    def tamano(self):
        return max(1.0, self.x2 - self.x1, self.y2 - self.y1)

    def ampliada(self, factor):
        """Caja agrandada factor * tamano hacia cada lado."""
        m = factor * self.tamano
        return Caja(self.track_id, self.clase, self.x1 - m, self.y1 - m, self.x2 + m, self.y2 + m, self.conf)

    def toca(self, otra):
        return self.x1 < otra.x2 and otra.x1 < self.x2 and self.y1 < otra.y2 and otra.y1 < self.y2

    def fraccion_dentro(self, otra):
        """Parte de esta caja que queda dentro de otra (0 a 1)."""
        iw = max(0.0, min(self.x2, otra.x2) - max(self.x1, otra.x1))
        ih = max(0.0, min(self.y2, otra.y2) - max(self.y1, otra.y1))
        area = max(1e-6, (self.x2 - self.x1) * (self.y2 - self.y1))
        return iw * ih / area


@dataclass
class Episodio:
    """Un objeto seguido que el detector dejo de ver."""
    numero: int
    track_id: int
    clase: str
    perdido_s: float            # ultimo momento en que se lo vio
    perdido_frame: int
    caja: Caja                  # ultima caja vista
    movimiento: float           # movimiento en los 0,6 s previos, en alturas del objeto
    conf_final: float           # confianza de la ultima deteccion (baja = el modelo ya dudaba)
    persona_cerca: bool = False
    cambio_lugar: Optional[float] = None  # cuanto cambio su lugar (visto sin nadie delante); None = no se midio
    tapado: bool = False                # en alguna muestra el cuerpo de una persona cubria su lugar
    fin_s: Optional[float] = None       # cuando reaparecio o se dejo de buscar
    reaparecio: Optional[str] = None    # "mismo lugar", "otro lugar" o None (no volvio a verse)
    capturas: List[str] = field(default_factory=list)  # nombres de las fotos guardadas
    objeto: int = 0                     # numero estable del objeto (no cambia si el tracker cambia el ID)
    vista_antes: Optional[np.ndarray] = field(default=None, repr=False)  # zona_zoom la ultima vez que se vio
    _siguiente: int = 0                 # proxima muestra a pedir

    @property
    def duracion(self):
        return None if self.fin_s is None else round(self.fin_s - self.perdido_s, 2)

    @property
    def dejo_su_lugar(self):
        """True: ya no esta donde estaba. False: sigue ahi (el detector parpadeo). None: no se pudo medir
        (sin imagen, o una persona tapaba su lugar en todas las muestras)."""
        if self.cambio_lugar is None:
            return None
        return self.cambio_lugar >= UMBRAL_CAMBIO

    @property
    def tapado_por_persona(self):
        """True si una persona tapaba su lugar y nunca se lo vio vacio: puede que siguiera ahi."""
        return self.tapado and self.cambio_lugar is None

    @property
    def se_movia(self):
        # Si su lugar no cambio, el "movimiento" fue el temblor de la caja, no del objeto
        return self.movimiento >= UMBRAL_MOVIMIENTO and self.dejo_su_lugar is not False

    @property
    def prioridad(self):
        largo = self.duracion is None or self.duracion >= 0.5
        if self.dejo_su_lugar is False:
            return 1 if largo else 0  # parpadeo: el objeto sigue a la vista en su lugar
        p = 0
        if self.dejo_su_lugar:
            p += 2
        if self.se_movia:
            p += 2
        if self.reaparecio == "otro lugar":
            p += 2
        if self.persona_cerca and not self.tapado_por_persona:
            p += 1  # si la persona lo tapa, estar cerca no es evidencia de que lo levanto
        if largo:
            p += 1
        return p

    def motivos(self):
        """Explicacion de la prioridad, para el informe."""
        m = []
        if self.dejo_su_lugar:
            m.append("dejó su lugar")
        elif self.dejo_su_lugar is False:
            m.append("sigue en su lugar (el detector parpadeó)")
        elif self.tapado_por_persona:
            m.append("tapado por una persona (no se ve si lo levantaron)")
        if self.se_movia:
            m.append("se estaba moviendo")
        if self.reaparecio == "otro lugar":
            m.append("reapareció en otro lugar")
        elif self.reaparecio == "mismo lugar":
            m.append("reapareció en el mismo lugar")
        else:
            m.append("no volvió a verse")
        if self.persona_cerca:
            m.append("persona cerca")
        return m


class _Seguido:
    __slots__ = ("numero", "track_id", "clase", "primero_t", "ultimo_t", "ultimo_frame", "vistos", "caja",
                 "historia", "episodio", "parche", "cuadro")

    def __init__(self, numero, caja, t, frame_idx, imagen=None):
        self.numero = numero
        self.track_id = caja.track_id
        self.clase = caja.clase
        self.primero_t = t
        self.vistos = 0
        self.historia = deque()  # (t, cx, cy, alto)
        self.episodio = None
        self.parche = None
        self.cuadro = None
        self.ver(caja, t, frame_idx, imagen)

    def ver(self, caja, t, frame_idx, imagen=None, ventana_s=1.0):
        self.caja, self.ultimo_t, self.ultimo_frame = caja, t, frame_idx
        self.parche = parche(imagen, caja)  # como se veia su lugar la ultima vez que se lo detecto
        self.cuadro = imagen  # referencia (sin copiar) al ultimo cuadro en que se lo vio, para el zoom
        self.vistos += 1
        cx, cy = caja.centro
        self.historia.append((t, cx, cy, caja.alto))
        while self.historia and t - self.historia[0][0] > ventana_s:
            self.historia.popleft()

    def movimiento(self, ventana_s):
        """Cuanto se movio el centro de la caja en los ultimos ventana_s, en alturas del objeto."""
        recientes = [h for h in self.historia if self.ultimo_t - h[0] <= ventana_s]
        if len(recientes) < 2:
            return 0.0
        _, cx, cy, _ = recientes[-1]
        alto = statistics.median(h[3] for h in recientes)
        return max(math.dist((cx, cy), (hx, hy)) for _, hx, hy, _ in recientes) / alto


class BuscadorPerdidos:
    """Encuentra, cuadro a cuadro, los objetos seguidos que el detector deja de ver.

    Args:
        clases: Clases unificadas a vigilar (None = todas las movibles, como el conteo).
        min_visto_s: Tiempo que debe haberse seguido un objeto para que su perdida cuente
            (descarta detecciones fantasma de unos pocos cuadros).
        muestras_s: Segundos despues de perderse en que se pide una foto.
        ventana_movimiento_s: Tramo previo a la perdida en que se mide si se movia.
        radio_reaparicion: Distancia (en tamanos del objeto) a la que un ID nuevo de la misma
            clase se considera el mismo objeto que reaparece.
        olvido_s: Tiempo tras el cual un objeto perdido se da por ido.
    """

    def __init__(self, clases=None, min_visto_s=0.5, muestras_s=(0.2, 0.6, 1.2, 2.0),
                 ventana_movimiento_s=0.6, radio_reaparicion=4.0, olvido_s=8.0):
        self.clases = set(clases) if clases else None
        self.min_visto_s = min_visto_s
        self.muestras_s = tuple(sorted(muestras_s))
        self.ventana_movimiento_s = ventana_movimiento_s
        self.radio_reaparicion = radio_reaparicion
        self.olvido_s = olvido_s
        self.episodios = []
        self._seguidos = {}
        self._objetos = 0

    def _vigilada(self, clase):
        if clase == PERSONA:
            return False
        return self.clases is None or clase in self.clases

    def _terminar(self, ep, caja, t):
        ep.fin_s = t
        if caja is None:
            ep.reaparecio = None
            return
        dist = math.dist(caja.centro, ep.caja.centro) / ep.caja.tamano
        ep.reaparecio = "otro lugar" if dist >= DISTANCIA_OTRO_LUGAR else "mismo lugar"

    def _adoptar(self, caja, presentes):
        """Un ID nuevo cerca de un objeto perdido de la misma clase es ese objeto (el tracker cambio el ID)."""
        mejor, mejor_dist = None, None
        for s in self._seguidos.values():
            if s.track_id in presentes or s.clase != caja.clase:
                continue
            dist = math.dist(caja.centro, s.caja.centro) / s.caja.tamano
            if dist <= self.radio_reaparicion and (mejor_dist is None or dist < mejor_dist):
                mejor, mejor_dist = s, dist
        if mejor is not None:
            del self._seguidos[mejor.track_id]
            mejor.track_id = caja.track_id
        return mejor

    def actualizar(self, frame_idx, t, cajas, imagen=None):
        """Procesa las cajas del tracker de un cuadro.

        Args:
            frame_idx: Numero de cuadro.
            t: Segundo del video.
            cajas: Lista de Caja con la clase unificada (ver clase_para_busqueda).
            imagen: El cuadro (BGR). Opcional: permite saber si el objeto dejo su lugar.

        Returns:
            Episodios que piden una foto de ESTE cuadro (el llamador la guarda y agrega su
            nombre a episodio.capturas).
        """
        personas = [c for c in cajas if c.clase == PERSONA]
        objetos = [c for c in cajas if c.track_id is not None and self._vigilada(c.clase)]
        presentes = {c.track_id for c in objetos}

        for c in objetos:
            s = self._seguidos.get(c.track_id)
            if s is None:
                s = self._adoptar(c, presentes)
                if s is None:
                    self._objetos += 1
                    s = _Seguido(self._objetos, c, t, frame_idx, imagen)
                    self._seguidos[c.track_id] = s
                    continue
                self._seguidos[c.track_id] = s
            if s.episodio is not None:
                self._terminar(s.episodio, c, t)
                s.episodio = None
            s.ver(c, t, frame_idx, imagen)

        piden_foto = []
        for tid, s in list(self._seguidos.items()):
            if tid in presentes:
                continue
            perdido = round(t - s.ultimo_t, 6)  # sin errores de redondeo (51/30 - 45/30 = 0.1999...)
            if perdido > self.olvido_s:
                if s.episodio is not None:
                    self._terminar(s.episodio, None, t)
                del self._seguidos[tid]
                continue
            ep = s.episodio
            if ep is None:
                if s.ultimo_t - s.primero_t < self.min_visto_s:
                    s.cuadro = None  # deteccion fantasma: nunca dara episodio, no retener su cuadro
                    continue
                if perdido < self.muestras_s[0]:
                    continue
                ep = Episodio(numero=len(self.episodios) + 1, track_id=s.track_id, clase=s.clase,
                              perdido_s=round(s.ultimo_t, 2), perdido_frame=s.ultimo_frame, caja=s.caja,
                              movimiento=round(s.movimiento(self.ventana_movimiento_s), 2),
                              conf_final=round(s.caja.conf, 2), objeto=s.numero)
                if s.cuadro is not None:
                    x1, y1, x2, y2 = zona_zoom(s.caja, s.cuadro.shape[1], s.cuadro.shape[0])
                    ep.vista_antes = s.cuadro[y1:y2, x1:x2].copy()
                s.cuadro = None
                self.episodios.append(ep)
                s.episodio = ep
            if ep._siguiente >= len(self.muestras_s):
                continue  # ya paso la ultima muestra; solo se espera a ver si reaparece
            zona = ep.caja.ampliada(0.5)
            if any(p.toca(zona) for p in personas):
                ep.persona_cerca = True
            if perdido >= self.muestras_s[ep._siguiente]:
                primera = ep._siguiente == 0
                # Con pocos cuadros por segundo se puede saltar mas de una muestra a la vez
                ep._siguiente = sum(1 for m in self.muestras_s if m <= perdido)
                estado = self._medir_lugar(ep, s, imagen, personas)
                # Mas fotos solo si su lugar quedo a la vista y vacio (o si no se puede medir). Si sigue
                # ahi (parpadeo) o lo tapa una persona, basta la primera; si mas tarde el lugar queda
                # vacio (lo levantaron despues), se vuelven a pedir.
                if primera or estado in ("cambio", None):
                    piden_foto.append(ep)
        return piden_foto

    @staticmethod
    def _medir_lugar(ep, s, imagen, personas):
        """Mira el lugar del objeto ahora: 'tapado' (una persona delante), 'cambio' (ya no esta),
        'igual' (sigue ahi) o None (no se puede medir: sin imagen)."""
        if any(ep.caja.fraccion_dentro(p) >= TAPADO_POR_PERSONA for p in personas):
            ep.tapado = True
            return "tapado"
        ahora = parche(imagen, ep.caja)
        if s.parche is None or ahora is None:
            return None
        cambio = diferencia(s.parche, ahora)
        ep.cambio_lugar = cambio if ep.cambio_lugar is None else max(cambio, ep.cambio_lugar)
        return "cambio" if cambio >= UMBRAL_CAMBIO else "igual"

    def cerrar(self, t):
        """Fin del video: los objetos que siguen perdidos quedan como 'no volvio a verse'."""
        for s in self._seguidos.values():
            if s.episodio is not None and s.episodio.fin_s is None:
                self._terminar(s.episodio, None, t)
        self._seguidos.clear()
        return self.episodios


def ordenar(episodios):
    """Episodios de mayor a menor prioridad (a igual prioridad, el que estuvo mas tiempo perdido)."""
    return sorted(episodios, key=lambda e: (-e.prioridad, -(e.duracion if e.duracion is not None else 1e9),
                                            e.perdido_s))


def seleccionar(episodios, max_imagenes):
    """Elige hasta max_imagenes fotos, empezando por los episodios de mayor prioridad.

    De los "parpadeos" (el objeto siguio en su lugar) se toma uno por objeto: un objeto
    quieto que el detector pierde una y otra vez daria muchas fotos casi iguales (aunque
    el tracker le cambie el ID cada vez).

    Returns:
        Lista de nombres de foto en orden de prioridad (sin repetir).
    """
    elegidas, vistas, parpadeos = [], set(), set()
    for ep in ordenar(episodios):
        if ep.dejo_su_lugar is False:
            if ep.objeto in parpadeos:
                continue
            parpadeos.add(ep.objeto)
        for nombre in ep.capturas:
            if len(elegidas) >= max_imagenes:
                return elegidas
            if nombre not in vistas:
                vistas.add(nombre)
                elegidas.append(nombre)
    return elegidas


# ---------------------------------------------------------------------
# Pre-etiquetas
# ---------------------------------------------------------------------
def quitar_duplicadas(cajas):
    """Si dos cajas de la misma clase estan una casi dentro de otra, deja la de mayor confianza
    (el mismo criterio que usa el conteo, ver src/analysis/kitchen.py)."""
    elegidas = []
    for c in sorted(cajas, key=lambda c: -c.conf):
        caja = (c.x1, c.y1, c.x2, c.y2)
        if any(e.clase == c.clase and _overlap_of_smaller(caja, (e.x1, e.y1, e.x2, e.y2)) >= DUPLICATE_OVERLAP
               for e in elegidas):
            continue
        elegidas.append(c)
    return elegidas


def linea_yolo(indice, caja, ancho, alto):
    """Renglon de etiqueta en formato YOLO (clase cx cy w h, normalizados 0-1)."""
    x1, x2 = sorted((min(max(caja.x1, 0.0), ancho), min(max(caja.x2, 0.0), ancho)))
    y1, y2 = sorted((min(max(caja.y1, 0.0), alto), min(max(caja.y2, 0.0), alto)))
    return (f"{indice} {(x1 + x2) / 2 / ancho:.6f} {(y1 + y2) / 2 / alto:.6f} "
            f"{(x2 - x1) / ancho:.6f} {(y2 - y1) / alto:.6f}")
