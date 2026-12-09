"""Recorta un tramo de un video y lo achica, para poder compartirlo (los videos no se suben al repositorio).

Uso:
    python tools/recortar_video.py --video "videos/COCINA 1 VIDEO 1.mp4" --desde 290 --hasta 425
    -> output/recortes/COCINA_1_VIDEO_1_290-425s.mp4  (960 px de ancho, 10 cuadros por segundo)

El tiempo del video se conserva escrito arriba a la izquierda (segundo del video ORIGINAL), asi cada
cuadro se puede comparar con el conteo y con tools/grabar_detector.py.
"""
import argparse
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--video", required=True)
    p.add_argument("--desde", type=float, required=True)
    p.add_argument("--hasta", type=float, required=True)
    p.add_argument("--ancho", type=int, default=960)
    p.add_argument("--fps", type=float, default=10.0)
    p.add_argument("--salida", default="output/recortes")
    a = p.parse_args()

    ruta = lambda x: Path(x) if Path(x).is_absolute() else ROOT / x  # noqa: E731
    cap = cv2.VideoCapture(str(ruta(a.video)))
    if not cap.isOpened():
        sys.exit(f"No se pudo abrir el video '{a.video}'")
    fps = cap.get(cv2.CAP_PROP_FPS)
    fps = fps if fps and 1 <= fps <= 240 else 30.0
    paso = max(1, round(fps / a.fps))
    idx = int(a.desde * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
    out_dir = ruta(a.salida)
    out_dir.mkdir(parents=True, exist_ok=True)
    nombre = out_dir / f"{Path(a.video).stem.replace(' ', '_')}_{a.desde:g}-{a.hasta:g}s.mp4"
    writer, n = None, 0
    while idx < a.hasta * fps:
        ok, f = cap.read()
        if not ok:
            break
        idx += 1
        if idx % paso:
            continue
        h, w = f.shape[:2]
        f = cv2.resize(f, (a.ancho, round(h * a.ancho / w)), interpolation=cv2.INTER_AREA)
        texto = f"{idx / fps:6.1f} s  ({int(idx / fps // 60)}:{idx / fps % 60:04.1f})"
        cv2.rectangle(f, (0, 0), (260, 30), (0, 0, 0), -1)
        cv2.putText(f, texto, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
        if writer is None:
            writer = cv2.VideoWriter(str(nombre), cv2.VideoWriter_fourcc(*"mp4v"), fps / paso,
                                     (f.shape[1], f.shape[0]))
        writer.write(f)
        n += 1
    cap.release()
    if writer is None:
        sys.exit("No se leyo ningun cuadro (revisa --desde / --hasta)")
    writer.release()
    print(f"{n} cuadros -> {nombre} ({nombre.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
