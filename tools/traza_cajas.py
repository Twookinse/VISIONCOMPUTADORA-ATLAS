"""Traza cuadro a cuadro las cajas de una clase (para entender eventos falsos o perdidos).

Uso:
    python tools/traza_cajas.py <raiz_repo> <video.mp4> <modelo.pt> <camara> <Clase> <desde_s> <hasta_s>
    Ej: python tools/traza_cajas.py . output/banco/levantar_01.mp4 models/custom/jarras_nex_v2.pt cocina_2 Taper 1.5 6
Muestra por cuadro: id del tracker, borde superior/inferior, altura, x, confianza y zona.
"""
import sys
from pathlib import Path

import cv2

ROOT, VIDEO, MODEL, CAM, CLS = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
T0, T1 = float(sys.argv[6]), float(sys.argv[7])
sys.path.insert(0, str(ROOT))
from src.analysis.kitchen import normalize_class_name  # noqa: E402
from src.detection.tracker import Tracker  # noqa: E402
from src.events.zones import load_zones  # noqa: E402

zones = load_zones(ROOT / f"config/zones/{CAM}.json")
tr = Tracker(model_path=MODEL, confidence=0.25, tracker_type=str(ROOT / "config/trackers/bytetrack_cocina.yaml"))
cap = cv2.VideoCapture(VIDEO)
i = 0
while True:
    ok, f = cap.read()
    if not ok:
        break
    i += 1
    t = i / 30
    r = tr.track(f)
    if not (T0 <= t <= T1) or r.boxes.id is None:
        continue
    h, w = f.shape[:2]
    rows = []
    for b in r.boxes:
        if normalize_class_name(tr.class_names[int(b.cls[0])]) != CLS:
            continue
        x1, y1, x2, y2 = [round(v) for v in b.xyxy[0].tolist()]
        zona = next((z.name[:14] for z in zones if z.contains((x1 + x2) / 2, y2, w, h)), "FUERA")
        rows.append(f"id{int(b.id[0])} y1={y1} y2={y2} h={y2 - y1} x={(x1 + x2) // 2} c={float(b.conf[0]):.2f} {zona}")
    print(f"{t:5.2f}s " + " | ".join(rows))
