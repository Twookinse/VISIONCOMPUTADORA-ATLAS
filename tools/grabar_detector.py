"""Graba la salida REAL de YOLO + ByteTrack (cajas por frame) para reproducirla en tests sin el modelo.

Asi se crearon tests/fixtures/detector_real/*.json.gz (ver tests/test_detector_real.py).

Uso:
    python tools/grabar_detector.py <raiz_repo> <modelo.pt> <carpeta_salida> "<video.mp4>:<camara>:<esperado>" ...
    Ej: python tools/grabar_detector.py . models/custom/jarras_nex_v2.pt output/grabaciones "output/banco/quieta_03.mp4:cocina_2:ninguno"
Luego comprimir con gzip y copiar a tests/fixtures/detector_real/.
"""
import json
import sys
from pathlib import Path

import cv2

ROOT, MODEL, OUT = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
sys.path.insert(0, str(ROOT))
from src.analysis.kitchen import normalize_class_name  # noqa: E402
from src.detection.tracker import Tracker  # noqa: E402

OUT.mkdir(parents=True, exist_ok=True)
for spec in sys.argv[4:]:
    video, cam, expected = spec.split(":")
    tr = Tracker(model_path=MODEL, confidence=0.25, tracker_type=str(ROOT / "config/trackers/bytetrack_cocina.yaml"))
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    frames, size = [], None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        size = f.shape[1], f.shape[0]
        r = tr.track(f)
        dets = []
        if r.boxes is not None and r.boxes.id is not None:
            for b in r.boxes:
                name = normalize_class_name(tr.class_names[int(b.cls[0])])
                if not name:
                    continue
                x1, y1, x2, y2 = [round(v, 1) for v in b.xyxy[0].tolist()]
                dets.append([int(b.id[0]), name, x1, y1, x2, y2, round(float(b.conf[0]), 2)])
        frames.append(dets)
    data = {"origen": Path(video).name, "camara": cam, "zonas": f"config/zones/{cam}.json",
            "fps": fps, "ancho": size[0], "alto": size[1], "esperado": expected,
            "formato": "por frame: [track_id, clase, x1, y1, x2, y2, confianza]", "frames": frames}
    name = Path(video).stem
    (OUT / f"{name}.json").write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    print(name, len(frames), "frames", sum(len(f) for f in frames), "cajas")
