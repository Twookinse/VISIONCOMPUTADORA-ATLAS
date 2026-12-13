"""
Banco de pruebas del CONTEO con el modelo real y cuadros reales de Nex.

Arma videos a partir de cuadros del dataset de Roboflow (rama datos/roboflow-nex)
con ruido de camara y recompresion JPEG, y mide el conteo completo
(YOLO + ByteTrack + motor de eventos):

- quieta_XX   (20): nada se mueve -> cualquier evento es un registro FALSO.
- levantar_XX  (8): se levanta 1.5 alturas un objeto apoyado y se devuelve
                    -> se espera exactamente 1 "levantado" + 1 "devuelto".
- mano_XX      (4): una "mano" tapa la mitad inferior de un objeto quieto
                    -> 0 eventos.

Resultados de referencia (modelo jarras_nex_v2.pt, version 096d6fd):
    quietas 0 falsos en 20 | levantamientos 4/8 (1 evento de mas) | mano 0 falsos en 4
    jarras_nex_v3.pt (dataset v2 + 58 fotos de objetos perdidos): levantamientos 4/8 (0 de mas)

Los cuadros del dataset estan estirados a 512x512 (preprocesamiento "Stretch" de Roboflow). Para
comparar un modelo entrenado con "Fit" (sin deformar) usar --16x9: devuelve los cuadros a 1280x720,
la forma de las camaras. Referencia --16x9 (v2): quietas 0 falsos/20, levantamientos 2/8, mano 0 falsos/4.

Uso:
    python tools/banco_pruebas.py generar --dataset datasets/nex_roboflow --salida output/banco
    python tools/banco_pruebas.py generar --dataset datasets/nex_roboflow --salida output/banco_169 --16x9
    python tools/banco_pruebas.py evaluar --salida output/banco --modelo models/custom/jarras_nex_v2.pt
    python tools/banco_pruebas.py evaluar ... --min-seconds 0.15 --solo-fuertes --tipo levantar
    python tools/banco_pruebas.py evaluar ... --fps-analisis 4   (como el monitoreo en vivo: 4 cuadros/s)

Requiere las librerias reales (ultralytics, torch); tarda unos minutos en CPU.
"""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.events.zones import load_zones  # noqa: E402

FPS = 30
CAMS = {"COCINA_1": "cocina_1", "COCINA_2": "cocina_2", "ALMACEN": "almacen"}
TARGET = {"jarra": "Jarra", "taper": "Taper"}


def cam_of(name):
    return next(c for p, c in CAMS.items() if name.startswith(p))


def camera_noise(frame, rng):
    """Ruido de sensor + variacion de luz + recompresion JPEG (como una camara/DVR real)."""
    f = frame.astype(np.float32) * rng.uniform(0.97, 1.03) + rng.normal(0, 2.5, frame.shape)
    ok, buf = cv2.imencode(".jpg", np.clip(f, 0, 255).astype(np.uint8),
                           [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(55, 86))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def write(path, frames, seed, tamano=None):
    rng = np.random.default_rng(seed)
    if tamano:  # (ancho, alto): devolver los cuadros estirados del dataset a la forma de la camara
        frames = [cv2.resize(f, tamano, interpolation=cv2.INTER_CUBIC) for f in frames]
    h, w = frames[0].shape[:2]
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (w, h))
    for f in frames:
        wr.write(camera_noise(f, rng))
    wr.release()


def generate(dataset, out, tamano=None):
    import yaml

    out.mkdir(parents=True, exist_ok=True)
    names = yaml.safe_load((dataset / "data.yaml").read_text())["names"]
    imgs = sorted(p for s in ("valid", "test") for p in (dataset / s / "images").iterdir())
    by_video = {}
    for p in imgs:
        by_video.setdefault(p.name.split("_frame_")[0], []).append(p)
    meta = {}
    k = 0
    for _, lst in sorted(by_video.items()):  # 4 cuadros de cada uno de los 5 videos
        for p in lst[:: max(1, len(lst) // 4)][:4]:
            name = f"quieta_{k:02d}"
            write(out / f"{name}.mp4", [cv2.imread(str(p))] * (8 * FPS), k, tamano)
            meta[name] = {"cam": cam_of(p.name), "tipo": "quieta", "cuadro": p.name}
            k += 1
    objs = []  # jarras y tapers apoyados en una zona
    for p in imgs:
        cam = cam_of(p.name)
        zones = load_zones(ROOT / f"config/zones/{cam}.json")
        frame = cv2.imread(str(p))
        h, w = frame.shape[:2]
        for row in (p.parent.parent / "labels" / f"{p.stem}.txt").read_text().splitlines():
            q = row.split()
            if not q:
                continue
            cls = names[int(q[0])].lower()
            kind = next((v for k2, v in TARGET.items() if cls.startswith(k2) and "licuadora" not in cls), None)
            if not kind:
                continue
            v = list(map(float, q[1:]))
            xs, ys = v[0::2], v[1::2]
            x1, y1, x2, y2 = int(min(xs) * w), int(min(ys) * h), int(max(xs) * w), int(max(ys) * h)
            bh, bw = y2 - y1, x2 - x1
            if bw < 10 or bh < 18 or y1 < 2 * bh or x1 < bw + 6:
                continue
            if any(z.contains((x1 + x2) / 2, y2, w, h) for z in zones):
                objs.append((p, cam, kind, (x1, y1, x2, y2)))
    rng = np.random.default_rng(42)
    picks = [objs[i] for i in rng.choice(len(objs), size=min(12, len(objs)), replace=False)]
    for i, (p, cam, kind, (x1, y1, x2, y2)) in enumerate(picks):
        frame = cv2.imread(str(p))
        bh, bw = y2 - y1, x2 - x1
        obj = frame[y1:y2, x1:x2].copy()
        bg = frame.copy()
        bg[y1:y2, x1:x2] = frame[y1:y2, x1 - bw - 4:x1 - 4]  # tapar el lugar con la textura vecina
        if i < 8:  # levantar 1.5 alturas (1 s subiendo con desenfoque), 1.5 s arriba, bajar y quedar
            lift = int(1.5 * bh)
            offs = [0] * 60 + [int(lift * t / 20) for t in range(20)] + [lift] * 45 + \
                   [int(lift * (1 - t / 20)) for t in range(20)] + [0] * 90
            frames, prev = [], 0
            for off in offs:
                f = bg.copy() if off else frame.copy()
                if off:
                    patch = obj
                    if abs(off - prev) > 1:
                        k2 = min(9, abs(off - prev) * 2 + 1)
                        patch = cv2.filter2D(obj, -1, np.ones((k2, 1), np.float32) / k2)
                    f[y1 - off:y2 - off, x1:x2] = patch
                prev = off
                frames.append(f)
            name = f"levantar_{i:02d}"
            meta[name] = {"cam": cam, "tipo": "levantar", "clase": kind, "cuadro": p.name}
        else:  # una mano tapa la mitad inferior 1.5 s
            hand = frame.copy()
            hand[y1 + bh // 2:y2 + 6, x1 - 6:x2 + 6] = (60, 70, 120)
            frames = [frame] * 60 + [hand] * 45 + [frame] * 90
            name = f"mano_{i:02d}"
            meta[name] = {"cam": cam, "tipo": "mano", "clase": kind, "cuadro": p.name}
        write(out / f"{name}.mp4", frames, 100 + i, tamano)
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(f"{len(meta)} escenas en {out}")


def evaluate(out, model, min_seconds=None, solo_fuertes=False, tipo=None, fps_analisis=None):
    import src.events.event_engine as ee
    from src.detection.tracker import Tracker
    from src.pipeline.video_analysis import AnalysisRequest, analyze_video

    if min_seconds is not None:
        original = ee.ZoneEventEngine.__init__

        def patched(self, zones, *a, **k):
            k["min_seconds"] = min_seconds
            original(self, zones, *a, **k)

        ee.ZoneEventEngine.__init__ = patched

    def factory(**kw):
        t = Tracker(**kw)
        if solo_fuertes and hasattr(t, "detect_conf"):
            t.detect_conf = t.confidence  # sin la segunda etapa de ByteTrack
        return t

    meta = json.loads((out / "meta.json").read_text())
    res = {"quieta": [0, 0], "levantar": [0, 0, 0], "mano": [0, 0]}
    detail = []
    for name, m in sorted(meta.items()):
        if tipo and m["tipo"] != tipo:
            continue
        req = AnalysisRequest(camera_id=m["cam"], source=str((out / f"{name}.mp4").resolve()),
                              zones_file=f"config/zones/{m['cam']}.json", model=str(Path(model).resolve()),
                              tracker="config/trackers/bytetrack_cocina.yaml",
                              skip_frames=max(1, round(FPS / fps_analisis)) if fps_analisis else 0,
                              count_classes=None)  # todas las clases: el banco tambien levanta tapers
        ev = analyze_video(req, snapshots_dir=out / "fotos", tracker_factory=factory)["eventos"]
        kinds = [(e["class_name"], e["event_type"]) for e in ev]
        if m["tipo"] in ("quieta", "mano"):
            res[m["tipo"]][0] += len(ev)
            res[m["tipo"]][1] += 1
        else:
            ok = [t for c, t in kinds if c == m["clase"]] == ["salida", "entrada"]
            res["levantar"][0] += ok
            res["levantar"][1] += 1
            res["levantar"][2] += len(ev) - (2 if ok else 0)
        if ev:
            detail.append(f"{name}: {[(c, 'lev' if t == 'salida' else 'dev', e['time_s']) for (c, t), e in zip(kinds, ev)][:6]}")
    if res["quieta"][1]:
        print(f"Escenas quietas: {res['quieta'][0]} eventos falsos en {res['quieta'][1]} escenas")
    if res["levantar"][1]:
        print(f"Levantamientos detectados correctamente: {res['levantar'][0]}/{res['levantar'][1]} "
              f"(eventos de mas: {res['levantar'][2]})")
    if res["mano"][1]:
        print(f"Mano tapando la base: {res['mano'][0]} eventos falsos en {res['mano'][1]} escenas")
    for d in detail:
        print("   ", d)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="accion", required=True)
    g = sub.add_parser("generar")
    g.add_argument("--dataset", required=True, help="Carpeta del dataset de Roboflow (con data.yaml)")
    g.add_argument("--salida", required=True)
    g.add_argument("--16x9", dest="formato_169", action="store_true",
                   help="Videos de 1280x720 (como las camaras) en vez de 512x512 estirados")
    e = sub.add_parser("evaluar")
    e.add_argument("--salida", required=True)
    e.add_argument("--modelo", required=True)
    e.add_argument("--min-seconds", type=float, default=None, help="Probar otro tiempo de confirmacion")
    e.add_argument("--solo-fuertes", action="store_true", help="ByteTrack sin la etapa de detecciones debiles")
    e.add_argument("--tipo", choices=["quieta", "levantar", "mano"], default=None)
    e.add_argument("--fps-analisis", type=float, default=None,
                   help="Cuadros analizados por segundo (como en vivo, ej. 4); por defecto todos (30)")
    args = parser.parse_args()
    if args.accion == "generar":
        generate(Path(args.dataset), Path(args.salida), (1280, 720) if args.formato_169 else None)
    else:
        evaluate(Path(args.salida), args.modelo, args.min_seconds, args.solo_fuertes, args.tipo, args.fps_analisis)


if __name__ == "__main__":
    main()
