"""
Extrae de videos reales los cuadros donde el detector PIERDE un objeto que venia
siguiendo (jarras y tapers levantados: en la mano, movidos, borrosos) y los
pre-etiqueta con el modelo, para corregirlos en Roboflow y reentrenar.

Es el mayor limite del conteo hoy: si el modelo deja de ver la jarra en el aire,
el levantamiento no se cuenta. Entrenar con estas fotos ataca justo ese problema.

Salida (una carpeta nueva por ejecucion, dentro de --output):
  para_roboflow/   SUBIR ESTA CARPETA a Roboflow: fotos + etiquetas que propuso el
                   modelo (formato YOLO, con data.yaml).
  revisar/         las mismas fotos con marcas (NO subir): en naranja donde se vio por
                   ultima vez el objeto perdido (hay que etiquetarlo), en verde lo que el
                   modelo ya etiqueto.
  informe.csv      un renglon por objeto perdido, de mayor a menor prioridad (Excel).
  LEEME.txt        pasos para subir y corregir.

Uso:
  python scripts/extraer_perdidos.py --source "videos/COCINA 1 VIDEO 1.mp4"
  python scripts/extraer_perdidos.py --source videos --max-imagenes 80
  python scripts/extraer_perdidos.py --source "videos/COCINA 2 VIDEO 2.mp4" --start-seconds 120 --max-seconds 300 --clases Jarra Taper

Requiere el modelo real (ultralytics). Tarda aproximadamente lo que dura el video en una PC sin GPU.
"""

import argparse
import csv
import json
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.kitchen import normalize_class_name  # noqa: E402
from src.dataset.objetos_perdidos import (  # noqa: E402
    BuscadorPerdidos,
    Caja,
    clase_para_busqueda,
    linea_yolo,
    ordenar,
    quitar_duplicadas,
    seleccionar,
    zona_zoom,
)

VIDEO_EXTS = (".mp4", ".avi", ".mov", ".mkv")
MAPPING = PROJECT_ROOT / "config" / "class_mapping.json"
TRACKER_CFG = PROJECT_ROOT / "config" / "trackers" / "bytetrack_cocina.yaml"
DEFAULT_FPS = 30.0
JUNTAR_FOTOS_S = 0.15  # dos pedidos de foto a menos de esto usan la misma foto

COLOR_PERDIDO = (0, 140, 255)  # naranja (BGR)
COLOR_ETIQUETA = (80, 200, 60)  # verde


@dataclass
class Foto:
    nombre: str
    video: str
    frame: int
    t: float
    ancho: int
    alto: int
    etiquetas: list = field(default_factory=list)  # Caja con el nombre de clase del dataset


# ---------------------------------------------------------------------
# Entradas
# ---------------------------------------------------------------------
def _ruta(p):
    p = Path(p)
    return p if p.is_absolute() else PROJECT_ROOT / p


def buscar_videos(source):
    p = _ruta(source)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(f for f in p.iterdir() if f.suffix.lower() in VIDEO_EXTS)
    return []


def cargar_fusion(path=MAPPING):
    """{nombre del modelo: nombre de clase del dataset} (Jarra1 -> Jarra con el modelo v1)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data.get("fusion", {}), list(data.get("clases", []))
    except (OSError, ValueError):
        return {}, []


def guardar_jpg(path, imagen, calidad):
    """Como cv2.imwrite, pero tambien funciona con tildes o enes en la ruta (en Windows imwrite falla)."""
    ok, buf = cv2.imencode(".jpg", imagen, [cv2.IMWRITE_JPEG_QUALITY, calidad])
    if not ok:
        raise RuntimeError(f"No se pudo guardar la foto '{path}'")
    Path(path).write_bytes(buf.tobytes())


def leer_jpg(path):
    return cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def _sane_fps(value):
    return value if value and 1.0 <= value <= 240.0 else DEFAULT_FPS


def cajas_del_tracker(results, class_names):
    """Cajas seguidas (con ID) del resultado de Tracker.track, con la clase unificada."""
    boxes = getattr(results, "boxes", None)
    if boxes is None or boxes.id is None:
        return []
    cajas = []
    for b in boxes:
        clase = clase_para_busqueda(class_names[int(b.cls[0])])
        if not clase:
            continue
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
        cajas.append(Caja(int(b.id[0]), clase, x1, y1, x2, y2, float(b.conf[0])))
    return cajas


def pre_etiquetar(modelo, frame, fusion, conf):
    """Lo que el modelo detecta en la foto (todas las clases), sin cajas duplicadas."""
    r = modelo.predict(frame, conf=conf, verbose=False)[0]
    cajas = []
    for b in r.boxes:
        crudo = modelo.names[int(b.cls[0])]
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
        cajas.append(Caja(None, fusion.get(crudo, crudo), x1, y1, x2, y2, float(b.conf[0])))
    return quitar_duplicadas(cajas)


# ---------------------------------------------------------------------
# Recorrido de un video
# ---------------------------------------------------------------------
def recorrer_video(video, tmp_dir, tracker, modelo_etiquetas, fusion, clases=None, conf_etiquetas=0.25,
                   start_seconds=0.0, max_seconds=0.0, skip_frames=0, capture_factory=cv2.VideoCapture,
                   mostrar_avance=True):
    """Busca los objetos perdidos de un video y guarda sus fotos en tmp_dir.

    Returns:
        (episodios, {nombre: Foto}, cancelado)
    """
    cap = capture_factory(str(video))
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"No se pudo abrir el video '{video}'")
    buscador = BuscadorPerdidos(clases=clases)
    fotos, ultima = {}, None
    prefijo = Path(video).stem.replace(" ", "_")
    cancelado = False
    t = 0.0
    try:
        fps = _sane_fps(cap.get(cv2.CAP_PROP_FPS))
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        start_frame = int(start_seconds * fps) if start_seconds > 0 else 0
        if start_frame:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        max_frames = int(max_seconds * fps) if max_seconds > 0 else None
        a_leer = min(filter(None, (max(total - start_frame, 0) or None, max_frames)), default=None)
        skip = skip_frames if skip_frames >= 1 else (3 if fps >= 45 else 1)
        leidos, aviso = 0, time.time()
        while True:
            if max_frames and leidos >= max_frames:
                break
            ok, frame = cap.read()
            if not ok:
                break
            leidos += 1
            frame_idx = start_frame + leidos
            if frame_idx % skip:
                continue
            t = frame_idx / fps
            cajas = cajas_del_tracker(tracker.track(frame), tracker.class_names)
            piden = buscador.actualizar(frame_idx, t, cajas, frame)
            if piden:
                if ultima is not None and t - ultima.t < JUNTAR_FOTOS_S:
                    foto = ultima
                else:
                    foto = Foto(f"{prefijo}_frame_{frame_idx:05d}.jpg", Path(video).name, frame_idx, round(t, 2),
                                frame.shape[1], frame.shape[0])
                    guardar_jpg(tmp_dir / foto.nombre, frame, 95)
                    foto.etiquetas = pre_etiquetar(modelo_etiquetas, frame, fusion, conf_etiquetas)
                    fotos[foto.nombre] = foto
                    ultima = foto
                for ep in piden:
                    ep.capturas.append(foto.nombre)
            if mostrar_avance and time.time() - aviso >= 20:
                aviso = time.time()
                avance = f"{leidos * 100 // a_leer}% " if a_leer else ""
                print(f"   {avance}(segundo {t:.0f}) - objetos perdidos hasta ahora: {len(buscador.episodios)}",
                      flush=True)
    except KeyboardInterrupt:
        cancelado = True  # Ctrl+C: se guarda lo encontrado hasta ahora
    finally:
        cap.release()
    return buscador.cerrar(t), fotos, cancelado


# ---------------------------------------------------------------------
# Salida
# ---------------------------------------------------------------------
def _escribir_lineas(out, lineas, grosor):
    """Texto blanco sobre fondo negro arriba a la izquierda; achica la letra si no entra a lo ancho."""
    fuente = cv2.FONT_HERSHEY_SIMPLEX
    escala = 0.5 * grosor
    ancho_max = max(cv2.getTextSize(t, fuente, escala, grosor)[0][0] for t in lineas)
    if ancho_max > out.shape[1] - 12:
        escala *= (out.shape[1] - 12) / ancho_max
    y = 0
    for texto in lineas:
        (w, h), _ = cv2.getTextSize(texto, fuente, escala, grosor)
        cv2.rectangle(out, (0, y), (w + 12, y + h + 10), (0, 0, 0), -1)
        cv2.putText(out, texto, (6, y + h + 4), fuente, escala, (255, 255, 255), grosor, cv2.LINE_AA)
        y += h + 10


def _titulo(img, texto, escala, grosor):
    (w, h), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, escala, grosor)
    cv2.rectangle(img, (0, 0), (min(img.shape[1], w + 10), h + 10), (0, 0, 0), -1)
    cv2.putText(img, texto, (5, h + 5), cv2.FONT_HERSHEY_SIMPLEX, escala, (255, 255, 255), grosor, cv2.LINE_AA)


def tira_zoom(imagen, foto, episodios, max_paneles=3):
    """Zoom de la zona de cada objeto perdido: como se veia la ultima vez (antes) y en esta foto (ahora).

    Los objetos son chicos en la imagen completa (un taper mide ~20 px): sin zoom no se entiende
    que esta pasando. Devuelve una franja del ancho de la foto, o None si no hay nada que mostrar.
    """
    alto_tira = max(160, round(foto.alto * 0.4))
    grosor = max(1, round(alto_tira / 300))
    escala = 0.5 * grosor
    paneles = []
    for ep in episodios[:max_paneles]:
        if ep.vista_antes is None or not ep.vista_antes.size:
            continue
        x1, y1, x2, y2 = zona_zoom(ep.caja, foto.ancho, foto.alto)
        ahora = imagen[y1:y2, x1:x2]
        if ahora.shape[:2] != ep.vista_antes.shape[:2] or not ahora.size:
            continue
        caja = ((int(ep.caja.x1) - x1, int(ep.caja.y1) - y1), (int(ep.caja.x2) - x1, int(ep.caja.y2) - y1))
        f = alto_tira / ahora.shape[0]
        ancho = max(1, round(ahora.shape[1] * f))
        vistas = []
        for img, texto in ((ep.vista_antes, f"antes: {ep.clase}"), (ahora, f"ahora (+{foto.t - ep.perdido_s:.1f} s)")):
            v = img.copy()
            cv2.rectangle(v, caja[0], caja[1], COLOR_PERDIDO, 1)
            v = cv2.resize(v, (ancho, alto_tira), interpolation=cv2.INTER_CUBIC)
            _titulo(v, texto, escala, grosor)
            vistas.append(v)
        separador = np.full((alto_tira, 4, 3), 255, np.uint8)
        paneles.append(np.hstack([vistas[0], separador, vistas[1]]))
    if not paneles:
        return None
    espacio = np.zeros((alto_tira, 16, 3), np.uint8)
    tira = paneles[0]
    for panel in paneles[1:]:
        tira = np.hstack([tira, espacio, panel])
    if tira.shape[1] > foto.ancho:
        f = foto.ancho / tira.shape[1]
        tira = cv2.resize(tira, (foto.ancho, max(1, round(tira.shape[0] * f))), interpolation=cv2.INTER_AREA)
    lienzo = np.zeros((tira.shape[0] + 8, foto.ancho, 3), np.uint8)
    lienzo[8:, :tira.shape[1]] = tira
    return lienzo


def dibujar_revision(imagen, foto, episodios):
    """Foto con marcas para guiar la correccion en Roboflow (texto sin tildes: OpenCV no las dibuja).

    Debajo de la foto agrega el zoom "antes / ahora" de cada objeto perdido.
    """
    tira = tira_zoom(imagen, foto, episodios)  # con la foto limpia, antes de dibujar encima
    out = imagen.copy()
    grosor = max(1, round(min(foto.ancho, foto.alto) / 500))
    for c in foto.etiquetas:
        p1, p2 = (int(c.x1), int(c.y1)), (int(c.x2), int(c.y2))
        cv2.rectangle(out, p1, p2, COLOR_ETIQUETA, grosor)
        cv2.putText(out, f"{c.clase} {c.conf:.2f}", (p1[0], max(12, p1[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.4 * grosor, COLOR_ETIQUETA, grosor, cv2.LINE_AA)
    lineas = []
    for ep in episodios:
        c = ep.caja
        p1, p2 = (int(c.x1), int(c.y1)), (int(c.x2), int(c.y2))
        cv2.rectangle(out, p1, p2, COLOR_PERDIDO, grosor + 1)
        cv2.putText(out, f"{ep.clase}: ultima vez", (p1[0], min(foto.alto - 6, p2[1] + 14 * grosor)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45 * grosor, COLOR_PERDIDO, grosor, cv2.LINE_AA)
        if ep.dejo_su_lugar is False:
            lineas.append(f"{ep.clase}: sigue en su lugar y el modelo no la/lo vio. Etiquetar ahi.")
        elif ep.tapado_por_persona:
            lineas.append(f"{ep.clase}: una persona tapa su lugar. Si no se ve, no hay que etiquetarlo.")
        else:
            lineas.append(f"Buscar {ep.clase}: dejo de verse hace {foto.t - ep.perdido_s:.1f} s "
                          "(en la mano, en el aire o movido).")
    lineas.append("Naranja = donde se vio por ultima vez (zoom abajo: antes / ahora).")
    lineas.append("Verde = etiquetas del modelo: corregir, borrar las malas, agregar lo que falte.")
    _escribir_lineas(out, lineas, grosor)
    return out if tira is None else np.vstack([out, tira])


LEEME = """Fotos donde el modelo PERDIÓ un objeto que venía siguiendo
(generado por scripts/extraer_perdidos.py el {fecha})

QUÉ HAY
- para_roboflow/  La carpeta para SUBIR a Roboflow: {n_fotos} fotos + las etiquetas que propuso el modelo.
- revisar/        Las mismas fotos con marcas. NO subir: es la guía mientras se corrige.
                  Naranja = dónde se vio el objeto por última vez: búscalo cerca (en la mano, en el aire,
                  trasladado). Verde = lo que el modelo ya etiquetó. Abajo, un zoom de esa zona:
                  "antes" (la última vez que el modelo lo vio) y "ahora" (en esta foto).
- informe.csv     Un renglón por objeto perdido, de mayor a menor prioridad.

PASOS EN ROBOFLOW
1. Proyecto nex-cocina-oficial > Upload Data > arrastrar la carpeta para_roboflow COMPLETA
   (trae data.yaml: así Roboflow reconoce las etiquetas del modelo).
2. En cada foto (con la misma foto de revisar/ al lado):
   - Dibujar la caja del objeto perdido si se ve, aunque esté borroso o medio tapado por la mano.
   - Corregir o borrar las cajas verdes que estén mal.
   - Agregar todo lo que falte de las clases del proyecto: un objeto sin etiquetar le enseña al
     modelo que "eso no es nada".
   - Si el objeto no se ve (lo tapa una persona), no se puede etiquetar: etiquetar lo demás o
     borrar la foto. Esas fotos quedan al final de la lista (informe.csv: "Tapado por persona").
3. Usar los nombres generales (Jarra, Taper, Persona...). La fusión de clases
   (scripts/merge_dataset_classes.py) acepta los nombres viejos (Jarra1, Persona2...) y los generales.
4. Generate: crear una versión nueva del MISMO proyecto (no un proyecto nuevo), con las mismas
   opciones que la versión 1, y reentrenar con el notebook de Colab (training/entrenar_modelo_nex.ipynb).
"""


def escribir_informe(path, episodios, elegidas):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel muestra bien las tildes
        w = csv.writer(f, delimiter=";")  # ";" para Excel en espanol
        w.writerow(["Prioridad", "Video", "Segundo", "Objeto", "Motivos", "Tiempo perdido (s)",
                    "Cambio en su lugar", "Tapado por persona", "Movimiento previo (alturas)",
                    "Confianza al perderse", "Fotos", "Incluido"])

        def num(v):
            return "" if v is None else f"{v:.2f}".replace(".", ",")  # coma decimal para Excel

        for video, ep in episodios:
            incl = [c for c in ep.capturas if c in elegidas]
            w.writerow([ep.prioridad, video, num(ep.perdido_s), ep.clase, ", ".join(ep.motivos()),
                        num(ep.duracion), num(ep.cambio_lugar), "Sí" if ep.tapado else "No",
                        num(ep.movimiento), num(ep.conf_final),
                        " ".join(ep.capturas), "Sí" if incl else "No"])


def armar_salida(salida, tmp_dir, resultados, max_imagenes, clases_dataset):
    """Elige las mejores fotos de cada video y arma para_roboflow/, revisar/, informe.csv y LEEME.txt.

    Args:
        resultados: lista de (video, episodios, {nombre: Foto}).
        clases_dataset: nombres de clase del dataset (orden de data.yaml).

    Returns:
        Lista de nombres de las fotos elegidas.
    """
    img_dir = salida / "para_roboflow" / "train" / "images"
    lbl_dir = salida / "para_roboflow" / "train" / "labels"
    rev_dir = salida / "revisar"
    for d in (img_dir, lbl_dir, rev_dir):
        d.mkdir(parents=True, exist_ok=True)

    nombres = list(clases_dataset)
    elegidas, todos = [], []
    for video, episodios, fotos in resultados:
        todos.extend((video, ep) for ep in ordenar(episodios))
        mejores = seleccionar(episodios, max_imagenes)
        elegidas.extend(mejores)
        for nombre in mejores:
            foto = fotos[nombre]
            for c in foto.etiquetas:
                if c.clase not in nombres:
                    nombres.append(c.clase)
            imagen = leer_jpg(tmp_dir / nombre)
            shutil.move(str(tmp_dir / nombre), str(img_dir / nombre))
            filas = [linea_yolo(nombres.index(c.clase), c, foto.ancho, foto.alto) for c in foto.etiquetas]
            (lbl_dir / f"{Path(nombre).stem}.txt").write_text("\n".join(filas) + ("\n" if filas else ""),
                                                              encoding="utf-8")
            suyos = [ep for ep in episodios if nombre in ep.capturas]
            guardar_jpg(rev_dir / nombre, dibujar_revision(imagen, foto, suyos), 85)

    yaml_txt = "train: train/images\nval: train/images\n\nnc: {}\nnames: {}\n".format(
        len(nombres), json.dumps(nombres, ensure_ascii=False))
    (salida / "para_roboflow" / "data.yaml").write_text(yaml_txt, encoding="utf-8")
    escribir_informe(salida / "informe.csv", sorted(todos, key=lambda ve: -ve[1].prioridad), set(elegidas))
    (salida / "LEEME.txt").write_text(LEEME.format(fecha=datetime.now().strftime("%Y-%m-%d %H:%M"),
                                                   n_fotos=len(elegidas)), encoding="utf-8")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return elegidas


def extraer(videos, salida, modelo, clases=None, max_imagenes=60, conf_etiquetas=0.25, start_seconds=0.0,
            max_seconds=0.0, skip_frames=0, tracker_factory=None, modelo_factory=None,
            capture_factory=cv2.VideoCapture, mostrar_avance=True):
    """Recorre los videos y arma la carpeta de salida. Devuelve un resumen (dict)."""
    if tracker_factory is None or modelo_factory is None:
        from ultralytics import YOLO

        from src.detection.tracker import Tracker
        tracker_factory = tracker_factory or Tracker
        modelo_factory = modelo_factory or YOLO
    fusion, clases_dataset = cargar_fusion()
    salida = Path(salida)
    tmp_dir = salida / "_temporal"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    # Instancia aparte para pre-etiquetar: model.track() guarda el estado del tracker en el modelo
    modelo_etiquetas = modelo_factory(str(modelo))
    resultados, cancelado = [], False
    for video in videos:
        if mostrar_avance:
            print(f"\n{Path(video).name}", flush=True)
        tracker = tracker_factory(model_path=modelo, confidence=0.25, tracker_type=str(TRACKER_CFG))
        episodios, fotos, cancelado = recorrer_video(
            video, tmp_dir, tracker, modelo_etiquetas, fusion, clases=clases, conf_etiquetas=conf_etiquetas,
            start_seconds=start_seconds, max_seconds=max_seconds, skip_frames=skip_frames,
            capture_factory=capture_factory, mostrar_avance=mostrar_avance)
        resultados.append((Path(video).name, episodios, fotos))
        if mostrar_avance:
            movidos = sum(1 for e in episodios if e.dejo_su_lugar)
            tapados = sum(1 for e in episodios if e.tapado_por_persona)
            print(f"   {len(episodios)} objetos perdidos: {movidos} dejaron su lugar (levantados o movidos), "
                  f"{tapados} tapados por una persona, {len(episodios) - movidos - tapados} siguieron en su "
                  "lugar (parpadeos)", flush=True)
        if cancelado:
            print("   Detenido con Ctrl+C: se guarda lo encontrado hasta ahora.")
            break
    elegidas = armar_salida(salida, tmp_dir, resultados, max_imagenes, clases_dataset)
    return {
        "salida": str(salida),
        "videos": len(resultados),
        "objetos_perdidos": sum(len(r[1]) for r in resultados),
        "fotos": len(elegidas),
        "cancelado": cancelado,
    }


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="videos", help="Video o carpeta con videos (default: videos/)")
    parser.add_argument("--model", default=None,
                        help="Modelo YOLO (default: 'modelo_default' de config/cameras.json)")
    parser.add_argument("--output", default="output/para_etiquetar",
                        help="Carpeta donde se crea la salida (una subcarpeta nueva por ejecucion)")
    parser.add_argument("--max-imagenes", type=int, default=60,
                        help="Maximo de fotos por video, las de mayor prioridad (default: 60)")
    parser.add_argument("--clases", nargs="+", default=None,
                        help="Solo estos objetos (ej. Jarra Taper). Default: todos los movibles")
    parser.add_argument("--conf-etiquetas", type=float, default=0.25,
                        help="Confianza minima de las etiquetas propuestas por el modelo (default: 0.25)")
    parser.add_argument("--start-seconds", type=float, default=0.0, help="Segundo del video desde donde empezar")
    parser.add_argument("--max-seconds", type=float, default=0.0, help="Recorrer solo N segundos (0 = todo)")
    parser.add_argument("--skip-frames", type=int, default=0,
                        help="Procesar 1 de cada N cuadros (0 = automatico: 3 en 60fps, 1 en 30fps)")
    return parser.parse_args()


def main():
    args = parse_args()
    from src.config.cameras import get_default_model

    videos = buscar_videos(args.source)
    if not videos:
        sys.exit(f"Error: no se encontraron videos en '{args.source}'")
    modelo = _ruta(args.model or get_default_model())
    if not modelo.is_file():
        sys.exit(f"Error: no se encontro el modelo '{modelo}'")
    clases = None
    if args.clases:
        clases = {normalize_class_name(c) for c in args.clases} - {None}
        if not clases:
            sys.exit("Error: --clases no tiene ningun objeto movible (ej. Jarra Taper)")
    salida = _ruta(args.output) / datetime.now().strftime("%Y%m%d-%H%M%S")
    print(f"Buscando objetos perdidos en {len(videos)} video(s) con {modelo.name}...")
    res = extraer(videos, salida, modelo, clases=clases, max_imagenes=args.max_imagenes,
                  conf_etiquetas=args.conf_etiquetas, start_seconds=args.start_seconds,
                  max_seconds=args.max_seconds, skip_frames=args.skip_frames)
    print("\n" + "=" * 60)
    print(f"Objetos perdidos: {res['objetos_perdidos']} | fotos para etiquetar: {res['fotos']}")
    print(f"Carpeta: {res['salida']}")
    print("Sube la carpeta 'para_roboflow' a Roboflow y corrige con las fotos de 'revisar' (ver LEEME.txt).")
    print("=" * 60)


if __name__ == "__main__":
    main()
