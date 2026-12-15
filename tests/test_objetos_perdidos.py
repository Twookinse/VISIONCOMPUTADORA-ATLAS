"""
Pruebas de la busqueda de objetos que el detector pierde (src/dataset/objetos_perdidos.py)
y del script que arma la carpeta para Roboflow (scripts/extraer_perdidos.py).

Incluye pruebas con la salida REAL del detector (tests/fixtures/detector_real): en
escenas quietas las cajas tiemblan, pero ninguna perdida debe parecer "se estaba moviendo".

Uso:
    python -m pytest tests/test_objetos_perdidos.py -v
"""

import gzip
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import extraer_perdidos as ep_script  # noqa: E402
from src.dataset.objetos_perdidos import (  # noqa: E402
    BuscadorPerdidos,
    Caja,
    Episodio,
    clase_para_busqueda,
    linea_yolo,
    quitar_duplicadas,
    seleccionar,
    zona_zoom,
)

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "detector_real"
MAPPING = PROJECT_ROOT / "config" / "class_mapping.json"


def jarra(tid, x=100.0, y=100.0, w=40.0, h=60.0, clase="Jarra", conf=0.8):
    return Caja(tid, clase, x, y, x + w, y + h, conf)


def correr(buscador, cuadros, fps=30, imagen=None):
    """cuadros: lista (por cuadro) de listas de Caja. Devuelve los cuadros en que se pidio foto."""
    pedidos = []
    for i, cajas in enumerate(cuadros, start=1):
        img = imagen(i) if imagen else None
        for ep in buscador.actualizar(i, i / fps, cajas, img):
            ep.capturas.append(f"f{i}")
            pedidos.append(i)
    return pedidos


# ---------------------------------------------------------------------
# Deteccion de episodios
# ---------------------------------------------------------------------
def test_objeto_perdido_pide_fotos_mientras_sigue_perdido():
    # Visto 1.5 s (cuadros 1-45), perdido 46-90, vuelve al mismo lugar en el 91
    cuadros = [[jarra(1)] if i <= 45 or i > 90 else [] for i in range(1, 151)]
    b = BuscadorPerdidos()
    pedidos = correr(b, cuadros)
    eps = b.cerrar(150 / 30)
    assert len(eps) == 1
    ep = eps[0]
    assert ep.perdido_s == 1.5 and ep.clase == "Jarra"
    assert pedidos == [51, 63, 81]           # a los 0.2, 0.6 y 1.2 s (vuelve antes de los 2 s)
    assert ep.capturas == ["f51", "f63", "f81"]
    assert ep.reaparecio == "mismo lugar"
    assert ep.duracion == pytest.approx(1.53, abs=0.01)
    assert not ep.se_movia
    assert ep.dejo_su_lugar is None          # sin imagen no se sabe


def test_detecciones_fantasma_y_parpadeos_cortos_no_cuentan():
    fantasma = [[jarra(1)] if i <= 10 else [] for i in range(1, 90)]   # visto 0.33 s
    b = BuscadorPerdidos()
    assert correr(b, fantasma) == [] and b.cerrar(3) == []
    parpadeo = [[jarra(1)] if not 61 <= i <= 64 else [] for i in range(1, 120)]  # perdido 0.13 s
    b = BuscadorPerdidos()
    assert correr(b, parpadeo) == [] and b.cerrar(4) == []


def test_objeto_que_se_movia_y_reaparece_con_otro_id_en_otro_lugar():
    cuadros = []
    for i in range(1, 121):
        if i <= 30:
            cuadros.append([jarra(1)])
        elif i <= 45:
            cuadros.append([jarra(1, y=100 - 4 * (i - 30))])     # sube 60 px en 0.5 s
        elif i <= 70:
            cuadros.append([])
        else:
            cuadros.append([jarra(7, x=200, y=60)])              # el tracker le dio otro ID
    b = BuscadorPerdidos()
    correr(b, cuadros)
    eps = b.cerrar(4)
    assert len(eps) == 1
    ep = eps[0]
    assert ep.se_movia and ep.movimiento >= 0.35
    assert ep.reaparecio == "otro lugar"
    assert ep.prioridad >= 4
    assert "se estaba moviendo" in ep.motivos() and "reapareció en otro lugar" in ep.motivos()


def test_parpadeos_del_mismo_objeto_con_ids_distintos_son_el_mismo_objeto():
    # Un objeto quieto que el tracker pierde y recupera con un ID nuevo cada vez
    cuadros = []
    for i in range(1, 301):
        vuelta, fase = divmod(i - 1, 60)
        cuadros.append([jarra(10 + vuelta)] if fase < 45 else [])
    b = BuscadorPerdidos()
    correr(b, cuadros, imagen=lambda i: escena(True))
    eps = b.cerrar(10)
    assert len(eps) == 5 and len({e.track_id for e in eps}) == 5
    assert {e.objeto for e in eps} == {1} and all(e.dejo_su_lugar is False for e in eps)
    assert len(seleccionar(eps, 60)) == 1


def test_objeto_de_la_misma_clase_lejos_no_es_el_perdido():
    cuadros = [[jarra(1)] if i <= 45 else [jarra(9, x=600)] for i in range(1, 121)]
    b = BuscadorPerdidos()
    correr(b, cuadros)
    eps = b.cerrar(4)
    assert len(eps) == 1 and eps[0].track_id == 1
    assert eps[0].reaparecio is None and "no volvió a verse" in eps[0].motivos()


def test_persona_cerca_y_clases_vigiladas():
    persona = Caja(50, "Persona", 120, 20, 260, 400, 0.9)
    cuadros = [[jarra(1), jarra(2, x=400, clase="Taper"), persona] if i <= 45 else [persona]
               for i in range(1, 100)]
    b = BuscadorPerdidos(clases={"Jarra"})
    correr(b, cuadros)
    eps = b.cerrar(4)
    assert [e.clase for e in eps] == ["Jarra"]       # el Taper no se vigila; la persona nunca
    assert eps[0].persona_cerca


def test_pocos_cuadros_por_segundo():
    # Camara en vivo a 4 cuadros/s: la perdida se ve a saltos de 0.25 s
    cuadros = [[jarra(1)] if i <= 8 else [] for i in range(1, 30)]
    b = BuscadorPerdidos()
    pedidos = correr(b, cuadros, fps=4)
    assert pedidos == [9, 11, 13, 16]          # 0.25 (>=0.2), 0.75 (>=0.6), 1.25 (>=1.2), 2.0 s


# ---------------------------------------------------------------------
# Imagen: el objeto dejo su lugar o el detector solo parpadeo
# ---------------------------------------------------------------------
FONDO = np.random.default_rng(0).integers(70, 130, (300, 400, 3)).astype(np.uint8)
OBJETO = np.random.default_rng(1).integers(140, 220, (60, 40, 3)).astype(np.uint8)


def escena(con_objeto, brillo=0):
    img = FONDO.copy()
    if con_objeto:
        img[100:160, 100:140] = OBJETO
    return np.clip(img.astype(np.int16) + brillo, 0, 255).astype(np.uint8)


def caso_imagen(objeto_visible_hasta, brillo_despues=0, total=120):
    cuadros = [[jarra(1)] if i <= 45 else [] for i in range(1, total + 1)]
    b = BuscadorPerdidos()
    pedidos = correr(b, cuadros, imagen=lambda i: escena(i <= objeto_visible_hasta,
                                                         brillo_despues if i > 45 else 0))
    return pedidos, b.cerrar(total / 30)[0]


def test_objeto_levantado_deja_su_lugar_y_se_piden_todas_las_fotos():
    pedidos, ep = caso_imagen(objeto_visible_hasta=45)
    assert ep.dejo_su_lugar is True
    assert pedidos == [51, 63, 81, 105]
    assert ep.prioridad >= 3 and "dejó su lugar" in ep.motivos()


def test_objeto_que_sigue_en_su_lugar_es_parpadeo_con_una_sola_foto():
    pedidos, ep = caso_imagen(objeto_visible_hasta=999)
    assert ep.dejo_su_lugar is False
    assert pedidos == [51]
    assert "sigue en su lugar (el detector parpadeó)" in ep.motivos()


def test_cambio_de_luz_no_es_dejar_su_lugar():
    pedidos, ep = caso_imagen(objeto_visible_hasta=999, brillo_despues=30)
    assert ep.dejo_su_lugar is False and pedidos == [51]


def test_parpadeo_no_suma_movimiento_ni_prioridad():
    ep = episodio(1, ["a"], movimiento=0.9, cambio=0.002)
    assert not ep.se_movia and ep.prioridad == 1


def test_parpadeo_y_despues_lo_levantan():
    # Al principio sigue ahi (foto 1), a los 0.6 s tambien (sin foto), a los 1.2 s ya no esta
    pedidos, ep = caso_imagen(objeto_visible_hasta=70)
    assert ep.dejo_su_lugar is True
    assert pedidos == [51, 81, 105]


# ---------------------------------------------------------------------
# Una persona tapa el lugar del objeto
# ---------------------------------------------------------------------
DELANTE = Caja(60, "Persona", 60, 40, 200, 300, 0.9)   # el cuerpo cubre toda la jarra (100-140, 100-160)


def test_persona_delante_del_objeto_va_al_final_con_una_foto():
    # Real: una persona se para frente a la mesa y tapa la jarra; al irse, la jarra sigue ahi
    cuadros = [[jarra(1)] if i <= 45 or i > 110 else [DELANTE] for i in range(1, 150)]
    b = BuscadorPerdidos()
    pedidos = correr(b, cuadros, imagen=lambda i: escena(True))
    ep = b.cerrar(5)[0]
    assert ep.tapado_por_persona and ep.dejo_su_lugar is None
    assert pedidos == [51]
    assert ep.prioridad == 1   # como un parpadeo largo: ni "dejo su lugar" ni "persona cerca"
    assert "tapado por una persona (no se ve si lo levantaron)" in ep.motivos()


def test_persona_que_tapa_y_se_lleva_el_objeto():
    # La persona tapa la jarra al agarrarla (0.2 y 0.6 s) y a los 1.2 s ya se fue: el lugar queda vacio
    cuadros = [[jarra(1)] if i <= 45 else ([DELANTE] if i <= 70 else []) for i in range(1, 150)]
    b = BuscadorPerdidos()
    pedidos = correr(b, cuadros, imagen=lambda i: escena(i <= 45))
    ep = b.cerrar(5)[0]
    assert ep.tapado and not ep.tapado_por_persona and ep.dejo_su_lugar is True
    assert pedidos == [51, 81, 105]
    assert ep.prioridad >= 3


def test_vista_antes_para_el_zoom():
    cuadros = [[jarra(1)] if i <= 45 else [] for i in range(1, 80)]
    b = BuscadorPerdidos()
    correr(b, cuadros, imagen=lambda i: escena(i <= 45))
    ep = b.cerrar(3)[0]
    # Zona = caja (100-140, 100-160) + 1 tamano (60 px) hacia cada lado
    assert zona_zoom(ep.caja, 400, 300) == (40, 40, 200, 220)
    assert zona_zoom(ep.caja, 150, 150) == (40, 40, 150, 150)   # recortada a la imagen
    assert ep.vista_antes.shape == (180, 160, 3)
    assert (ep.vista_antes[60:120, 60:100] == OBJETO).all()   # se ve la jarra donde estaba


# ---------------------------------------------------------------------
# Salida real del detector
# ---------------------------------------------------------------------
@pytest.mark.parametrize("escena_real", ["quieta_cocina_2", "quieta_cocina_2b", "mano_tapa_base"])
def test_en_escenas_quietas_reales_ninguna_perdida_parece_movimiento(escena_real):
    data = json.loads(gzip.decompress((FIXTURES / f"{escena_real}.json.gz").read_bytes()))
    b = BuscadorPerdidos()
    for i, frame in enumerate(data["frames"], start=1):
        b.actualizar(i, i / data["fps"], [Caja(d[0], d[1], *d[2:6], d[6]) for d in frame])
    for ep in b.cerrar(len(data["frames"]) / data["fps"]):
        # Las cajas de objetos quietos tiemblan hasta ~0.2 alturas: no deben parecer movimiento
        assert not ep.se_movia, (ep.clase, ep.movimiento)
        assert ep.reaparecio != "otro lugar"


# ---------------------------------------------------------------------
# Seleccion y etiquetas
# ---------------------------------------------------------------------
def episodio(numero, capturas, objeto=None, movimiento=0.0, cambio=None, fin=1.0):
    ep = Episodio(numero=numero, track_id=numero, clase="Jarra", perdido_s=0.0, perdido_frame=0,
                  caja=jarra(1), movimiento=movimiento, conf_final=0.5, cambio_lugar=cambio, fin_s=fin,
                  objeto=objeto or numero)
    ep.capturas = list(capturas)
    return ep


def test_seleccionar_por_prioridad_sin_repetir_y_con_maximo():
    levantado = episodio(1, ["b", "c"], movimiento=0.8, cambio=0.5)
    parpadeo = episodio(2, ["a"], cambio=0.0)
    otro_parpadeo_mismo_objeto = episodio(3, ["d"], objeto=2, cambio=0.0)  # el tracker le cambio el ID
    compartida = episodio(4, ["c", "e"], movimiento=0.8)
    eps = [parpadeo, otro_parpadeo_mismo_objeto, compartida, levantado]
    assert seleccionar(eps, 10) == ["b", "c", "e", "a"]   # un solo parpadeo por objeto
    assert seleccionar(eps, 2) == ["b", "c"]


def test_clase_para_busqueda():
    assert clase_para_busqueda("Jarra3") == "Jarra"
    assert clase_para_busqueda("Persona4") == "Persona"
    assert clase_para_busqueda("person") == "Persona"
    assert clase_para_busqueda("Microondas") is None


def test_quitar_duplicadas_y_linea_yolo():
    alta = jarra(None, conf=0.9)
    corta = Caja(None, "Jarra", 102, 120, 138, 160, 0.4)       # dentro de la alta
    taper = Caja(None, "Taper", 102, 120, 138, 160, 0.4)       # otra clase: se queda
    assert quitar_duplicadas([corta, alta, taper]) == [alta, taper]
    # Recorta lo que sale de la imagen y normaliza
    assert linea_yolo(3, Caja(None, "Jarra", -10, 50, 50, 150), 200, 100) == \
        "3 0.125000 0.750000 0.250000 0.500000"


# ---------------------------------------------------------------------
# Script completo (con un detector falso)
# ---------------------------------------------------------------------
class _Box:
    def __init__(self, cls_id, xyxy, conf, track_id=None):
        self.cls = [cls_id]
        self.id = [track_id] if track_id is not None else None
        self.xyxy = [np.array(xyxy, dtype=float)]
        self.conf = [conf]


class _Boxes(list):
    def __init__(self, boxes, con_id):
        super().__init__(boxes)
        self.id = True if con_id and boxes else None


class _Result:
    def __init__(self, boxes, con_id=True):
        self.boxes = _Boxes(boxes, con_id)


N_CUADROS = 150
ESCENA_ESCRIPT = [escena(i <= 45 or i > 110) for i in range(1, N_CUADROS + 1)]  # la levantan de 46 a 110


class FakeCapture:
    def __init__(self, source):
        self.i = 0

    def isOpened(self):
        return True

    def get(self, prop):
        return {cv2.CAP_PROP_FPS: 30.0, cv2.CAP_PROP_FRAME_COUNT: N_CUADROS}.get(prop, 0)

    def set(self, prop, value):
        self.i = int(value)

    def read(self):
        if self.i >= N_CUADROS:
            return False, None
        self.i += 1
        return True, ESCENA_ESCRIPT[self.i - 1]

    def release(self):
        pass


class FakeTracker:
    """Ve la jarra (ID 1) mientras esta apoyada; en el aire la pierde. La persona siempre esta, al lado."""

    def __init__(self, **kwargs):
        self.class_names = {0: "Jarra", 1: "Persona2"}
        self.n = 0

    def track(self, frame):
        self.n += 1
        boxes = [_Box(1, (150, 20, 300, 290), 0.9, track_id=2)]
        if self.n <= 45 or self.n > 110:
            boxes.append(_Box(0, (100, 100, 140, 160), 0.8, track_id=1))
        return _Result(boxes)


class FakeModelo:
    """Pre-etiquetas: nombres del modelo v1 (Jarra1, Persona5), una caja duplicada y una debil."""

    names = {0: "Jarra1", 1: "Persona5", 2: "Microondas"}

    def __init__(self, path):
        pass

    def predict(self, frame, conf, verbose=False):
        boxes = [_Box(1, (150, 20, 300, 290), 0.85), _Box(2, (300, 10, 390, 80), 0.6),
                 _Box(0, (300, 200, 340, 260), 0.7), _Box(0, (302, 220, 338, 260), 0.4)]
        return [_Result([b for b in boxes if b.conf[0] >= conf], con_id=False)]


def test_extraer_arma_la_carpeta_para_roboflow(tmp_path):
    salida = tmp_path / "salida"
    res = ep_script.extraer(["videos/COCINA 1 VIDEO 1.mp4"], salida, "modelo.pt", max_imagenes=3,
                            tracker_factory=FakeTracker, modelo_factory=FakeModelo,
                            capture_factory=FakeCapture, mostrar_avance=False)
    assert res["objetos_perdidos"] == 1 and res["fotos"] == 3

    imgs = sorted(p.name for p in (salida / "para_roboflow" / "train" / "images").iterdir())
    # Levantada en el cuadro 46: fotos a los 0.2, 0.6 y 1.2 s (la de 2 s no entra en el maximo)
    assert imgs == ["COCINA_1_VIDEO_1_frame_00051.jpg", "COCINA_1_VIDEO_1_frame_00063.jpg",
                    "COCINA_1_VIDEO_1_frame_00081.jpg"]
    assert sorted(p.name for p in (salida / "revisar").iterdir()) == imgs
    assert not (salida / "_temporal").exists()
    # La foto de revision trae debajo el zoom "antes / ahora" de la zona de la jarra
    revision = cv2.imread(str(salida / "revisar" / imgs[0]))
    assert revision.shape[1] == 400 and revision.shape[0] > 300

    data = yaml.safe_load((salida / "para_roboflow" / "data.yaml").read_text(encoding="utf-8"))
    clases = json.loads(MAPPING.read_text(encoding="utf-8"))["clases"]
    assert data["names"] == clases and data["nc"] == len(clases)
    filas = (salida / "para_roboflow" / "train" / "labels" / "COCINA_1_VIDEO_1_frame_00051.txt").read_text()
    nombres = sorted(data["names"][int(f.split()[0])] for f in filas.splitlines())
    # Jarra1 -> Jarra y Persona5 -> Persona (nombres del dataset fusionado); sin la jarra duplicada
    assert nombres == ["Jarra", "Microondas", "Persona"]

    informe = (salida / "informe.csv").read_text(encoding="utf-8")
    assert informe.startswith("﻿Prioridad;Video;Segundo;Objeto")
    fila = informe.splitlines()[1].split(";")
    assert fila[1] == "COCINA 1 VIDEO 1.mp4" and fila[3] == "Jarra" and fila[-1] == "Sí"
    assert "dejó su lugar" in fila[4] and "persona cerca" in fila[4] and fila[7] == "No"
    assert "para_roboflow" in (salida / "LEEME.txt").read_text(encoding="utf-8")
