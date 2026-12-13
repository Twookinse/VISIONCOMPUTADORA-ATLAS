"""
Arma una carpeta de fotos para etiquetar en Roboflow SOLO con jarras: en la mano, la jarra de la licuadora y
las confusiones del modelo. Segunda ronda de etiquetado, enfocada (en la primera, de ~200 fotos de
"manipulacion", habia que pasar decenas de fotos para encontrar una jarra levantada).

Usa las grabaciones del detector (tools/grabar_detector.py, .json.gz con todas las clases) y el video:
- "mano": una jarra quieta en su lugar (>= 1 s) que el detector deja de ver con una persona al lado, y
  cuyo lugar despues queda A LA VISTA (ninguna persona delante) y CAMBIADO (1 - correlacion del parche >= 0,1,
  como "dejo su lugar" en src/dataset/objetos_perdidos.py): se la llevaron. Fotos a los 0,6 / 1,2 / 2,4 s.
  En revisar/ se marca "estaba aqui"; la jarra (en la mano) hay que dibujarla. (Seguirla con flujo optico
  para proponer la caja se probo y no sirve: con una persona pasando por delante, sigue a la persona.)
- "licuadora": momentos con una persona en la zona de la licuadora (donde el modelo ve "Licuadora"), para
  marcar la jarra de la licuadora en su base o en la mano (el modelo casi nunca la detecta).
- "confusion": "jarras" que el modelo ve menos de 1 s (vasos, recipientes de vidrio): hay que corregir o
  borrar esa caja.
Todas las fotos traen ademas las cajas que el modelo vio en ese cuadro (pre-etiquetas).

Uso (los tramos de medida NO se usan para entrenar: COCINA 1 VIDEO 1 desde 285 s):
    python scripts/extraer_jarras_en_mano.py output/grabaciones/COCINA_1_VIDEO_1_0-490s_jarras_nex_v5.json.gz \\
        output/grabaciones/COCINA_2_VIDEO_1_0-474s_jarras_nex_v5.json.gz ... --excluir "COCINA 1 VIDEO 1.mp4:285-490"
"""
import argparse
import gzip
import json
import math
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from extraer_perdidos import cargar_fusion, guardar_jpg  # noqa: E402
from src.dataset.objetos_perdidos import Caja, diferencia, parche  # noqa: E402

JARRAS = ("Jarra", "Jarra Licuadora")
MUESTRAS_S = (0.5, 1.0, 1.6, 2.4, 3.2)  # fotos despues de que la agarran
CAMBIO_LUGAR = 0.1                     # 1 - correlacion del parche del lugar (antes / despues)
TAPADO = 0.5                           # fraccion de la caja de la jarra dentro de la caja de una persona
REPOSO_S = 1.0

LEEME = """Fotos de JARRAS para etiquetar ({fecha}) - segunda ronda, solo jarras

{n_fotos} fotos: {n_mano} de jarras en la mano, {n_lic} de la zona de la licuadora, {n_conf} de confusiones.
Videos: {videos}. Tramos excluidos (se usan para medir): {excluido}.

1. En Roboflow (proyecto nex-cocina-oficial): Upload -> sube la carpeta para_roboflow COMPLETA.
2. Abre cada foto en el editor. Mira tambien la foto de igual nombre en la carpeta revisar/ (lo amarillo
   explica que buscar en esa foto).
   - Fotos "mano": en revisar/ el recuadro amarillo marca donde ESTABA una jarra que alguien movio. Busca esa
     jarra (en la mano o trasladandola) y dibujala como "Jarra" (o "Jarra Licuadora" si es la de vidrio con
     asa). La eleccion es automatica: en mas o menos la mitad de las fotos la jarra no se ve en la mano (era
     una mano trabajando encima); igual sirven.
   - EN TODAS LAS FOTOS: que CADA jarra visible tenga su caja (en la mano, en la mesa, en el lavadero), sin
     cajas de mas. Es lo que mas ayuda: el modelo aprende de las jarras que le faltan.
   - Fotos "licuadora": si la jarra de la licuadora se ve (en su base o en la mano), dibujala como
     "Jarra Licuadora". Si no se ve, deja la foto como esta.
   - Fotos "confusion": la caja "Jarra" amarilla es algo que el modelo creyo jarra un instante. Si NO es una
     jarra (vaso, recipiente, botella), cambiale la clase a la correcta o borrala.
   - Lo demas (tapers, ollas, personas): corrige solo lo que este claramente mal.
3. Cuando termines: Generate -> nueva version con los MISMOS pasos que la version 4 ("Fit (black edges)"
   640x640, mismos aumentos, sin Rebalance). Avisa el numero de version para entrenar v6.
"""


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def centro(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def toca(box, otra, margen):
    m = margen * (box[3] - box[1])
    return otra[0] < box[2] + m and box[0] - m < otra[2] and otra[1] < box[3] + m and box[1] - m < otra[3]


def parse_excluir(textos):
    out = defaultdict(list)
    for t in textos:
        video, tramo = t.rsplit(":", 1)
        a, b = tramo.split("-")
        out[video].append((float(a), float(b)))
    return out


class Grabacion:
    def __init__(self, ruta, fusion):
        data = json.loads(gzip.decompress(Path(ruta).read_bytes()))
        self.video = PROJECT_ROOT / "videos" / data["origen"]
        self.nombre = data["origen"]
        self.fps = data["fps_video"]
        # [(frame, t, [(tid, clase, caja, conf)])], clases con el nombre del dataset
        self.cuadros = [(f, t, [(c[0], fusion.get(c[1], c[1]), tuple(c[2:6]), c[6]) for c in cajas])
                        for f, t, cajas in data["frames"]]

    def cuadro_mas_cercano(self, t):
        return min(self.cuadros, key=lambda c: abs(c[1] - t))


class Lector:
    def __init__(self, video):
        self.cap = cv2.VideoCapture(str(video))
        self.pos = None

    def leer(self, frame_idx):
        """El cuadro N de la grabacion es la posicion N-1 del video."""
        pos = frame_idx - 1
        if self.pos is None or pos < self.pos or pos - self.pos > 600:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
            self.pos = pos
        while self.pos < pos:
            self.cap.grab()
            self.pos += 1
        ok, img = self.cap.read()
        self.pos += 1
        return img if ok else None


def episodios_mano(g, excluidos):
    """(t_perdida, frame_perdida, frame_ultimo_visto, caja, clase) de jarras quietas que se pierden junto a una persona."""
    historia = defaultdict(list)   # tid -> [(t, caja, clase)]
    out = []
    previos = {}
    for f, t, cajas in g.cuadros:
        vistos = {c[0]: c for c in cajas if c[0] >= 0 and c[1] in JARRAS}
        personas = [c[2] for c in cajas if c[1] == "Persona"]
        for tid, (tf, caja, clase, fprev) in previos.items():
            if tid in vistos or any(a <= t <= b for a, b in excluidos):
                continue
            h = historia[tid]
            # Su lugar: donde estuvo quieta al menos REPOSO_S antes de perderse (puede haber empezado a
            # moverse justo antes: la jarra blanca de COCINA 1 subio 0,6 s antes de perderse)
            quietos = [x for x in h if tf - x[0] >= 0.6]
            if not quietos or quietos[-1][0] - quietos[0][0] < REPOSO_S:
                continue
            lugar = tuple(float(np.median([x[1][i] for x in quietos])) for i in range(4))
            alto = lugar[3] - lugar[1]
            if any(math.dist(centro(x[1]), centro(lugar)) > 0.2 * alto for x in quietos):
                continue  # no estaba quieta
            if not any(toca(caja, p, 0.5) for p in personas):
                continue
            if any(abs(t - e[0]) < 3 and iou(lugar, e[3]) > 0.3 for e in out):
                continue
            f_quieta = int(round(quietos[-1][0] * g.fps))  # cuadro en que todavia estaba quieta (foto "antes")
            out.append((t, f, f_quieta, lugar, clase))
        previos = {}
        for tid, c in vistos.items():
            historia[tid].append((t, c[2], c[1]))
            historia[tid] = [x for x in historia[tid] if t - x[0] <= 3.0]
            previos[tid] = (t, c[2], c[1], f)
    return out


def region_licuadora(g):
    cajas = [c[2] for _, _, cs in g.cuadros for c in cs if c[1] == "Licuadora"]
    if len(cajas) < 20:
        return None
    x1, y1, x2, y2 = (float(np.median([c[i] for c in cajas])) for i in range(4))
    w, h = x2 - x1, y2 - y1
    return (x1 - 0.3 * w, max(0.0, y1 - 1.5 * h), x2 + 0.3 * w, y2)


def momentos_licuadora(g, excluidos, n):
    region = region_licuadora(g)
    if region is None:
        return [], None
    tiempos = [t for _, t, cs in g.cuadros if not any(a <= t <= b for a, b in excluidos)
               and any(c[1] == "Persona" and toca(region, c[2], 0) for c in cs)]
    elegidos = []
    for t in tiempos:
        if all(abs(t - e) >= 4 for e in elegidos):
            elegidos.append(t)
    if len(elegidos) > n:
        idx = np.linspace(0, len(elegidos) - 1, n).round().astype(int)
        elegidos = [elegidos[i] for i in idx]
    return elegidos, region


def confusiones(g, excluidos, n):
    vida = defaultdict(list)
    for f, t, cajas in g.cuadros:
        for c in cajas:
            if c[0] >= 0 and c[1] == "Jarra":
                vida[c[0]].append((t, c[2]))
    largas = [v[len(v) // 2][1] for v in vida.values() if v[-1][0] - v[0][0] >= 5]
    out = []
    for tid, v in vida.items():
        dur = v[-1][0] - v[0][0]
        if not (0.15 <= dur < 1.0) or len(v) < 3:
            continue
        t, caja = v[len(v) // 2]
        if any(a <= t <= b for a, b in excluidos) or any(iou(caja, l) > 0.3 for l in largas):
            continue
        if all(abs(t - e[0]) >= 5 for e in out):
            out.append((t, caja))
    if len(out) > n:
        idx = np.linspace(0, len(out) - 1, n).round().astype(int)
        out = [out[i] for i in idx]
    return out


def linea(indice, caja, ancho, alto):
    x1, x2 = sorted((min(max(caja[0], 0.0), ancho), min(max(caja[2], 0.0), ancho)))
    y1, y2 = sorted((min(max(caja[1], 0.0), alto), min(max(caja[3], 0.0), alto)))
    return f"{indice} {(x1 + x2) / 2 / ancho:.6f} {(y1 + y2) / 2 / alto:.6f} {(x2 - x1) / ancho:.6f} {(y2 - y1) / alto:.6f}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("grabaciones", nargs="+")
    p.add_argument("--excluir", nargs="*", default=[])
    p.add_argument("--max-mano", type=int, default=100)
    p.add_argument("--max-licuadora", type=int, default=30)
    p.add_argument("--max-confusion", type=int, default=20)
    p.add_argument("--salida", default="output/para_etiquetar/jarras")
    a = p.parse_args()

    fusion, clases = cargar_fusion()
    nombres = list(clases)
    excluir = parse_excluir(a.excluir)
    salida = PROJECT_ROOT / a.salida / datetime.now().strftime("%Y%m%d-%H%M%S")
    img_dir, lbl_dir = salida / "para_roboflow" / "train" / "images", salida / "para_roboflow" / "train" / "labels"
    rev_dir = salida / "revisar"
    for d in (img_dir, lbl_dir, rev_dir):
        d.mkdir(parents=True, exist_ok=True)

    grabs = [Grabacion(r, fusion) for r in a.grabaciones]
    n = len(grabs)
    candidatos = {"mano": [], "licuadora": [], "confusion": []}  # (grabacion, t, frame o None, caja propuesta, clase)
    for g in grabs:
        exc = excluir.get(g.nombre, [])
        lector = Lector(g.video)
        eps = episodios_mano(g, exc)
        fotos_mano = []
        for t_perd, f_perd, f_prev, caja, clase in eps:
            antes = lector.leer(f_prev)
            if antes is None:
                continue
            c = Caja(None, clase, *caja)
            p_antes = parche(antes, c)
            for dt in MUESTRAS_S:
                fr, tr, cajas = g.cuadro_mas_cercano(t_perd + dt)
                if any(x[1] in JARRAS and iou(x[2], caja) > 0.3 for x in cajas):
                    break  # la jarra volvio a verse en su lugar: no se la llevaron
                personas = [x[2] for x in cajas if x[1] == "Persona"]
                area = (caja[2] - caja[0]) * (caja[3] - caja[1])
                if any(max(0, min(caja[2], p[2]) - max(caja[0], p[0])) * max(0, min(caja[3], p[3]) - max(caja[1], p[1]))
                       >= TAPADO * area for p in personas):
                    continue  # una persona tapa su lugar: no se sabe si sigue ahi
                img = lector.leer(fr)
                p_ahora = parche(img, c) if img is not None else None
                if p_antes is None or p_ahora is None or diferencia(p_antes, p_ahora) < CAMBIO_LUGAR:
                    continue
                fotos_mano.append((g, tr, fr, caja, clase))
        candidatos["mano"].append(fotos_mano)
        lic, _ = momentos_licuadora(g, exc, max(1, a.max_licuadora // n + 2))
        candidatos["licuadora"].append([(g, t, None, None, None) for t in lic])
        candidatos["confusion"].append([(g, t, None, c, "Jarra") for t, c in confusiones(g, exc, max(1, a.max_confusion // n + 2))])
        print(f"{g.nombre}: {len(eps)} jarras agarradas -> {len(fotos_mano)} fotos en la mano, "
              f"{len(candidatos['licuadora'][-1])} licuadora, {len(candidatos['confusion'][-1])} confusiones", flush=True)

    def repartir(listas, maximo):
        out, i = [], 0
        listas = [list(l) for l in listas]
        while len(out) < maximo and any(listas):
            if listas[i % len(listas)]:
                out.append(listas[i % len(listas)].pop(0))
            i += 1
        return out

    elegidas = {"mano": repartir(candidatos["mano"], a.max_mano),
                "licuadora": repartir(candidatos["licuadora"], a.max_licuadora),
                "confusion": repartir(candidatos["confusion"], a.max_confusion)}
    informe = []
    lectores = {}
    for tipo, lista in elegidas.items():
        for g, t, f, propuesta, clase in lista:
            fr, tr, cajas = g.cuadro_mas_cercano(t)
            f = f or fr
            lector = lectores.setdefault(g.nombre, Lector(g.video))
            img = lector.leer(f)
            if img is None:
                continue
            alto, ancho = img.shape[:2]
            etiquetas = [(c[1], c[2]) for c in cajas if c[1] in nombres or c[1] == "Persona"]
            if tipo == "confusion":
                etiquetas = [e for e in etiquetas if not (e[0] == "Jarra" and iou(e[1], propuesta) > 0.5)]
            if tipo == "confusion" and not any(e[0] == clase and iou(e[1], propuesta) > 0.3 for e in etiquetas):
                etiquetas.append((clase, tuple(propuesta)))  # la caja dudosa, para corregirla o borrarla
            base = f"{Path(g.nombre).stem.replace(' ', '_')}_{tipo}_{t:07.2f}s"
            filas = [linea(nombres.index(c), b, ancho, alto) for c, b in etiquetas if c in nombres]
            guardar_jpg(img_dir / f"{base}.jpg", img, 95)
            (lbl_dir / f"{base}.txt").write_text("\n".join(filas) + ("\n" if filas else ""), encoding="utf-8")
            vista = img.copy()
            if tipo == "mano":
                b = [int(v) for v in propuesta]
                cv2.rectangle(vista, (b[0], b[1]), (b[2], b[3]), (0, 255, 255), 3)
                cv2.putText(vista, f"{clase} estaba aqui: buscala (en la mano)", (b[0], max(20, b[1] - 8)), 0, 0.7,
                            (0, 255, 255), 2)
            for c, b in etiquetas:
                color = (0, 255, 255) if tipo == "confusion" and tuple(b) == tuple(propuesta) else (200, 200, 200)
                cv2.rectangle(vista, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), color, 3 if color[1] == 255 else 1)
                cv2.putText(vista, c, (int(b[0]), max(15, int(b[1]) - 6)), 0, 0.6, color, 2)
            cv2.putText(vista, f"{tipo.upper()}  {g.nombre}  {t:.1f}s", (10, alto - 15), 0, 1.0, (0, 255, 255), 2)
            guardar_jpg(rev_dir / f"{base}.jpg", vista, 85)
            informe.append(f"{tipo};{g.nombre};{t:.2f};{base}.jpg")
    (salida / "para_roboflow" / "data.yaml").write_text(
        "train: train/images\nval: train/images\n\nnc: {}\nnames: {}\n".format(
            len(nombres), json.dumps(nombres, ensure_ascii=False)), encoding="utf-8")
    (salida / "informe.csv").write_text("tipo;video;segundo;foto\n" + "\n".join(informe) + "\n", encoding="utf-8")
    cuenta = {k: sum(1 for x in informe if x.startswith(k + ";")) for k in elegidas}
    (salida / "LEEME.txt").write_text(LEEME.format(
        fecha=datetime.now().strftime("%Y-%m-%d %H:%M"), n_fotos=len(informe), n_mano=cuenta["mano"],
        n_lic=cuenta["licuadora"], n_conf=cuenta["confusion"], videos=", ".join(g.nombre for g in grabs),
        excluido=", ".join(a.excluir) or "nada"), encoding="utf-8")
    print(f"\n{len(informe)} fotos ({cuenta}) -> {salida}")


if __name__ == "__main__":
    main()
