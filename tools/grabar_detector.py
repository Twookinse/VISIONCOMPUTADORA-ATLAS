"""Graba la salida REAL de YOLO + ByteTrack (cajas por cuadro) para reproducirla sin el modelo.

Sirve para dos cosas:
- Tests: asi se crearon tests/fixtures/detector_real/*.json.gz (ver tests/test_detector_real.py).
- Diagnostico: grabar un tramo de un video real en la PC del local y analizar, evento por evento,
  por que el conteo no conto un levantamiento (el archivo pesa poco y se puede compartir; el video no).

Procesa los cuadros igual que el conteo (src/pipeline/video_analysis.py): 1 de cada 3 en videos de
45+ fps, todos en los de 30. Graba TODAS las clases con el nombre que da el modelo (tambien Persona,
Licuadora, Microondas...), para ver por ejemplo si una jarra de licuadora se detecta como "Licuadora".

Uso:
    python tools/grabar_detector.py --video "videos/COCINA 1 VIDEO 1.mp4" --camara cocina_1 \\
        --modelo models/custom/jarras_nex_v2.pt --desde 290 --hasta 425
    -> output/grabaciones/COCINA_1_VIDEO_1_290-425s_jarras_nex_v2.json.gz

Con --fps-analisis N analiza N cuadros por segundo de video, como el monitoreo EN VIVO (que analiza
max_fps_por_camara = 4 por camara; con yolo11s y 3 camaras la PC del local no llega a 2). El tracker
ve entonces lo mismo que en vivo. El archivo lleva "_Nfps" en el nombre.

Formato: "frames" es una lista (un elemento por cuadro procesado) de
[frame, segundo, [[track_id, clase, x1, y1, x2, y2, confianza], ...]]; track_id es -1 si el tracker
no le asigno ID (detecciones sin seguir).
"""
import argparse
import gzip
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--video", required=True)
    p.add_argument("--camara", required=True, help="cocina_1, cocina_2 o almacen (para las zonas)")
    p.add_argument("--modelo", required=True)
    p.add_argument("--desde", type=float, default=0.0, help="Segundo del video donde empezar")
    p.add_argument("--hasta", type=float, default=0.0, help="Segundo donde terminar (0 = hasta el final)")
    p.add_argument("--salida", default="output/grabaciones")
    p.add_argument("--esperado", default="", help="Nota opcional (ej. conteo manual del tramo)")
    p.add_argument("--fps-analisis", type=float, default=0.0,
                   help="Cuadros analizados por segundo de video (como en vivo, ej. 4). 0 = igual que el conteo de videos")
    a = p.parse_args()

    from src.detection.tracker import Tracker

    ruta = lambda x: Path(x) if Path(x).is_absolute() else ROOT / x  # noqa: E731
    tr = Tracker(model_path=ruta(a.modelo), confidence=0.25,
                 tracker_type=str(ROOT / "config/trackers/bytetrack_cocina.yaml"))
    cap = cv2.VideoCapture(str(ruta(a.video)))
    if not cap.isOpened():
        sys.exit(f"No se pudo abrir el video '{a.video}'")
    fps = cap.get(cv2.CAP_PROP_FPS)
    fps = fps if fps and 1 <= fps <= 240 else 30.0
    skip = 3 if fps >= 45 else 1
    if a.fps_analisis > 0:
        skip = max(1, round(fps / a.fps_analisis))
    inicio = int(a.desde * fps)
    if inicio:
        cap.set(cv2.CAP_PROP_POS_FRAMES, inicio)
    fin = int(a.hasta * fps) if a.hasta > 0 else None
    frames, size, idx = [], None, inicio
    while fin is None or idx < fin:
        ok, f = cap.read()
        if not ok:
            break
        idx += 1
        if idx % skip:
            continue
        size = f.shape[1], f.shape[0]
        r = tr.track(f)
        cajas = []
        if r.boxes is not None:
            ids = r.boxes.id
            for k, b in enumerate(r.boxes):
                x1, y1, x2, y2 = [round(v, 1) for v in b.xyxy[0].tolist()]
                tid = int(ids[k]) if ids is not None else -1
                cajas.append([tid, tr.class_names[int(b.cls[0])], x1, y1, x2, y2, round(float(b.conf[0]), 2)])
        frames.append([idx, round(idx / fps, 2), cajas])
        if len(frames) % 200 == 0:
            print(f"   segundo {idx / fps:.0f}", flush=True)
    cap.release()
    if not frames:
        sys.exit("No se leyo ningun cuadro (revisa --desde / --hasta)")
    data = {"origen": Path(a.video).name, "camara": a.camara, "zonas": f"config/zones/{a.camara}.json",
            "modelo": Path(a.modelo).name, "fps_video": fps, "cada": skip, "ancho": size[0], "alto": size[1],
            "desde_s": a.desde, "hasta_s": a.hasta, "esperado": a.esperado,
            "formato": "por cuadro: [frame, segundo, [[track_id, clase, x1, y1, x2, y2, confianza], ...]]",
            "frames": frames}
    out = ruta(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    tramo = f"_{a.desde:g}-{a.hasta:g}s" if (a.desde or a.hasta) else ""
    if a.fps_analisis > 0:
        tramo += f"_{a.fps_analisis:g}fps"
    nombre = f"{Path(a.video).stem.replace(' ', '_')}{tramo}_{Path(a.modelo).stem}.json.gz"
    (out / nombre).write_bytes(gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()))
    print(f"{len(frames)} cuadros, {sum(len(f[2]) for f in frames)} cajas -> {out / nombre}")


if __name__ == "__main__":
    main()
