"""
Arma una carpeta de fotos para etiquetar en Roboflow con los momentos en que alguien MANIPULA objetos
(jarras en la mano, vertiendo, la jarra de la licuadora fuera de su base...).

Por que: el diagnostico del conteo real (CLAUDE.md, "Diagnostico evento por evento") mostro que el
detector no ve las jarras en la mano ni la jarra de la licuadora, en ningun momento. Esas fotos no
las puede encontrar scripts/extraer_perdidos.py (solo encuentra objetos que el detector ya seguia).

Como elige: mide cuanto cambia la imagen DENTRO de las zonas de la camara (mesas, lavado...) entre
cuadros separados 0,5 s (sin el reloj del DVR ni la pantalla "sin senal"). Mucho cambio = hay
alguien trabajando ahi. Elige los momentos con mas movimiento y al menos una persona a la vista,
separados al menos --separacion segundos, hasta --por-video fotos por video. Cada foto
trae las cajas que el modelo ya ve (pre-etiquetas), con los nombres del dataset: en Roboflow solo
hay que agregar lo que falta y borrar lo que esta mal.

Uso (tramo de medida excluido: COCINA 1 VIDEO 1 entre 285 y 425 s NO se usa para entrenar):
    python scripts/extraer_manipulacion.py "videos/COCINA 1 VIDEO 1.mp4" "videos/COCINA 2 VIDEO 1.mp4" \\
        --excluir "COCINA 1 VIDEO 1.mp4:285-425" --por-video 50
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from extraer_perdidos import cargar_fusion, guardar_jpg, pre_etiquetar  # noqa: E402
from src.dataset.objetos_perdidos import linea_yolo  # noqa: E402
from src.events.zones import load_zones  # noqa: E402

ANCHO_MEDIDA = 480          # Ancho al que se reduce el cuadro para medir movimiento
CADA_S = 1 / 6              # Se mide 6 veces por segundo
RETARDO_S = 0.5             # Se compara con el cuadro de hace 0,5 s
UMBRAL_PIXEL = 25           # Diferencia de gris para considerar que un pixel cambio
MARGEN_ZONA = 40            # Pixeles (a 480 de ancho) que se agranda cada zona: las manos estan encima
FRANJA_RELOJ = 0.10         # Parte superior del cuadro que se ignora: el reloj del DVR cambia cada segundo
SIN_SENAL_STD = 15.0        # Desvio de gris por debajo del cual el cuadro es la pantalla "sin senal" del DVR

LEEME = """Fotos de MANIPULACION para etiquetar ({fecha})
=====================================================
{n_fotos} fotos de momentos en que alguien trabaja en las mesas o el lavadero.
Videos: {videos}
Excluido (tramo de medida, no entrenar con el): {excluido}

QUE HACER EN ROBOFLOW
1. Proyecto nex-cocina-oficial > Upload Data > arrastrar la carpeta para_roboflow COMPLETA.
   Trae data.yaml y las cajas que el modelo jarras_nex ya ve.
2. Revisar CADA foto:
   - AGREGAR las cajas que faltan. Lo mas importante:
       * "Jarra" en la mano de una persona (sosteniendola, vertiendo, llevandola).
       * "Jarra Licuadora": la jarra de vidrio de la licuadora, en la mano Y puesta en su base
         (mueble del fondo de COCINA 1, a la derecha del microondas; a veces en el lavadero).
       * Cualquier otro objeto de la lista que este en la mano (Taper, Botella, Vaso, Olla...).
   - BORRAR las cajas equivocadas. En particular, las BOLSAS (de verduras, de pan) NO son "Taper":
     borrar esa caja y dejar la bolsa sin caja.
   - Cajas de objetos tapados en parte: dibujar solo la parte que se ve.
3. NO usar Auto Label (gasta creditos y no ve estos objetos). Enviar las fotos al Dataset.
4. Generar una version nueva con el MISMO preprocesamiento que v4: "Fit (black edges)" 640x640,
   y entrenarla en Colab como jarras_nex_v5 (notebook de training/).
"""


def camara_de(video):
    """cocina_1 / cocina_2 / almacen segun el nombre del video."""
    nombre = Path(video).name.upper()
    for prefijo, cam in (("COCINA 1", "cocina_1"), ("COCINA 2", "cocina_2"), ("ALMACEN", "almacen")):
        if nombre.startswith(prefijo):
            return cam
    return None


def parse_excluir(textos):
    """["COCINA 1 VIDEO 1.mp4:285-425"] -> {"COCINA 1 VIDEO 1.mp4": [(285.0, 425.0)]}."""
    out = {}
    for t in textos or []:
        nombre, _, rango = t.rpartition(":")
        desde, hasta = (float(v) for v in rango.split("-"))
        out.setdefault(nombre, []).append((desde, hasta))
    return out


def mascara_zonas(zonas, ancho, alto):
    """Mascara (a tamano de medida) de todas las zonas, agrandadas MARGEN_ZONA pixeles."""
    mask = np.zeros((alto, ancho), np.uint8)
    for z in zonas:
        cv2.fillPoly(mask, [z.to_pixels(ancho, alto).astype(np.int32)], 255)
    k = 2 * MARGEN_ZONA + 1
    mask = cv2.dilate(mask, np.ones((k, k), np.uint8))
    mask[: int(alto * FRANJA_RELOJ)] = 0  # sin esto, el reloj (que esta sobre el congelador) parece movimiento
    return mask > 0


def puntajes_movimiento(video, zonas, excluidos):
    """Lista de (segundo, fraccion de la zona que cambio) a 6 mediciones por segundo."""
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    paso = max(1, round(fps * CADA_S))
    retardo = max(1, round(RETARDO_S / CADA_S))
    previos, puntajes, idx, mask = [], [], -1, None
    while True:
        idx += 1
        if idx % paso:
            if not cap.grab():
                break
            continue
        ok, frame = cap.read()
        if not ok:
            break
        t = idx / fps
        alto = round(frame.shape[0] * ANCHO_MEDIDA / frame.shape[1])
        gris = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (ANCHO_MEDIDA, alto)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        if mask is None:
            mask = mascara_zonas(zonas, ANCHO_MEDIDA, alto)
        previos.append(gris)
        if len(previos) > retardo:
            antes = previos.pop(0)
            # Pantalla "sin senal" del DVR (casi lisa): el paso de imagen a sin senal NO es movimiento
            con_senal = gris.std() > SIN_SENAL_STD and antes.std() > SIN_SENAL_STD
            if con_senal and not any(d <= t <= h for d, h in excluidos):
                cambio = (cv2.absdiff(gris, antes) > UMBRAL_PIXEL) & mask
                puntajes.append((t, float(cambio.sum()) / float(mask.sum())))
    cap.release()
    return puntajes


def candidatos(puntajes):
    """Segundos ordenados de mas a menos movimiento (solo los que tienen algo de movimiento)."""
    return [t for t, p in sorted(puntajes, key=lambda tp: -tp[1]) if p > 0]


def leer_cuadro(video, t):
    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * (cap.get(cv2.CAP_PROP_FPS) or 30.0)))
    ok, frame = cap.read()
    cap.release()
    return frame if ok else None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("videos", nargs="+")
    p.add_argument("--modelo", default=None, help="Para las pre-etiquetas (default: modelo_default)")
    p.add_argument("--por-video", type=int, default=50)
    p.add_argument("--separacion", type=float, default=4.0, help="Segundos minimos entre dos fotos")
    p.add_argument("--excluir", nargs="*", default=[], help='"VIDEO.mp4:desde-hasta" (tramos de medida)')
    p.add_argument("--conf", type=float, default=0.25, help="Confianza minima de las pre-etiquetas")
    p.add_argument("--salida", default="output/para_etiquetar/manipulacion")
    a = p.parse_args()

    from ultralytics import YOLO
    from src.config.cameras import get_default_model

    ruta = lambda x: Path(x) if Path(x).is_absolute() else PROJECT_ROOT / x  # noqa: E731
    modelo_path = ruta(a.modelo or get_default_model())
    modelo = YOLO(str(modelo_path))
    fusion, clases = cargar_fusion()
    nombres = list(clases)
    excluir = parse_excluir(a.excluir)
    salida = ruta(a.salida) / datetime.now().strftime("%Y%m%d-%H%M%S")
    img_dir, lbl_dir = salida / "para_roboflow" / "train" / "images", salida / "para_roboflow" / "train" / "labels"
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)

    total, informe = 0, []
    for v in a.videos:
        video = ruta(v)
        cam = camara_de(video)
        if not video.is_file() or cam is None:
            print(f"Se salta '{v}' (no existe o no se reconoce la camara por el nombre)")
            continue
        zonas = load_zones(PROJECT_ROOT / f"config/zones/{cam}.json")
        print(f"{video.name}: midiendo movimiento en las zonas de {cam}...", flush=True)
        base = video.stem.replace(" ", "_")
        tiempos = []
        for t in candidatos(puntajes_movimiento(video, zonas, excluir.get(video.name, []))):
            if len(tiempos) >= a.por_video:
                break
            if any(abs(t - e) < a.separacion for e in tiempos):
                continue
            frame = leer_cuadro(video, t)
            if frame is None or cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).std() <= SIN_SENAL_STD:
                continue
            cajas = pre_etiquetar(modelo, frame, fusion, a.conf)
            if not any(c.clase == "Persona" for c in cajas):
                continue  # Sin nadie a la vista no hay manipulacion (cambio de luz, ruido)
            tiempos.append(t)
            nombre = f"{base}_manip_{t:07.1f}s.jpg"
            for c in cajas:
                if c.clase not in nombres:
                    nombres.append(c.clase)
            alto, ancho = frame.shape[:2]
            filas = [linea_yolo(nombres.index(c.clase), c, ancho, alto) for c in cajas]
            guardar_jpg(img_dir / nombre, frame, 95)
            (lbl_dir / f"{Path(nombre).stem}.txt").write_text("\n".join(filas) + ("\n" if filas else ""),
                                                              encoding="utf-8")
            informe.append(f"{video.name};{t:.1f};{nombre};{len(cajas)}")
        total += len(tiempos)
        print(f"   {len(tiempos)} fotos", flush=True)

    (salida / "para_roboflow" / "data.yaml").write_text(
        "train: train/images\nval: train/images\n\nnc: {}\nnames: {}\n".format(
            len(nombres), json.dumps(nombres, ensure_ascii=False)), encoding="utf-8")
    (salida / "informe.csv").write_text("video;segundo;foto;cajas_del_modelo\n" + "\n".join(informe) + "\n",
                                        encoding="utf-8")
    (salida / "LEEME.txt").write_text(LEEME.format(
        fecha=datetime.now().strftime("%Y-%m-%d %H:%M"), n_fotos=total,
        videos=", ".join(Path(v).name for v in a.videos),
        excluido=", ".join(a.excluir) or "nada"), encoding="utf-8")
    print(f"\n{total} fotos -> {salida}\nSubir la carpeta 'para_roboflow' a Roboflow (ver LEEME.txt).")


if __name__ == "__main__":
    main()
