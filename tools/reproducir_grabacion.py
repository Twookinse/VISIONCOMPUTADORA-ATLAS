"""Reproduce una grabacion del detector (tools/grabar_detector.py) por el motor de conteo, SIN el modelo.

Sirve para medir en segundos un cambio del motor de eventos (src/events/event_engine.py) sobre un
tramo real: da los mismos eventos que scripts/run_counting.py con el mismo modelo y tramo (comprobado
con COCINA 1 VIDEO 1, 290-420 s), porque reproduce las mismas cajas por el mismo KitchenAnalyzer.

Registra TODAS las clases (como scripts/run_counting.py --contar-todas): es una herramienta de
medicion. El sistema registra solo las de "clases_contadas" en config/cameras.json (jarras).

Escribe un reporte *_conteo.json con el formato de run_counting.py, para compararlo con el conteo
manual:
    python tools/reproducir_grabacion.py output/grabaciones/COCINA_1_VIDEO_1_290-425s_jarras_nex_v4.json.gz \\
        --hasta 420 --salida output/reproduccion
    python scripts/count_validator.py --report "output/reproduccion/COCINA 1 VIDEO 1_290-420s_jarras_nex_v4_conteo.json"

Con --traza muestra ademas, por objeto, cuando el motor confirma su ubicacion (zona o FUERA) y cuando
un ID nuevo hereda el estado de otro.
"""
import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.analysis.kitchen import KitchenAnalyzer  # noqa: E402
from src.events import event_engine as ee  # noqa: E402
from src.events.zones import load_zones  # noqa: E402


class _Box:
    def __init__(self, cls_id, track_id, xyxy, conf):
        self.cls = [cls_id]
        self.id = [track_id]
        self.xyxy = [np.array(xyxy, dtype=float)]
        self.conf = [conf]


class _Boxes(list):
    id = True  # hay objetos seguidos


class _Results:
    def __init__(self, boxes, shape):
        self.boxes = _Boxes(boxes)
        self.orig_shape = shape


def _nombre_ubicacion(valor):
    return "?" if valor is ee._UNKNOWN else ("FUERA" if valor is ee.OUTSIDE else valor)


def reproducir(data, hasta=None, traza=False, **opciones_motor):
    """Pasa los cuadros grabados por KitchenAnalyzer. Devuelve (analyzer, segundos reproducidos)."""
    names = sorted({c[1] for f in data["frames"] for c in f[2]})
    class_ids = {n: i for i, n in enumerate(names)}
    analyzer = KitchenAnalyzer(load_zones(ROOT / data["zonas"]), jar_classes=None, min_frames=4, **opciones_motor)
    engine, previo, ultimo = analyzer.engine, {}, None
    shape = (data["alto"], data["ancho"])
    for frame_idx, t, cajas in data["frames"]:
        if hasta is not None and t > hasta:
            break
        ultimo = t
        boxes = [_Box(class_ids[c[1]], c[0], c[2:6], c[6]) for c in cajas if c[0] >= 0]
        if not boxes:
            continue  # como en el sistema: sin objetos seguidos no se llama al motor
        nuevos = analyzer.update(_Results(boxes, shape), dict(enumerate(names)), frame_idx, data["fps_video"])
        if traza:
            for tid, s in engine._tracks.items():
                actual = _nombre_ubicacion(s.confirmed)
                if previo.get(id(s), "?") != actual and actual != "?":
                    print(f"{t:8.2f}  id{tid} {s.class_name}: {previo.get(id(s), '?')} -> {actual}")
                previo[id(s)] = actual
            for e in nuevos:
                print(f"{e.time_s:8.2f}  *** {e.event_type.upper()} {e.class_name} id{e.track_id} ({e.zone})")
    analyzer.flush()  # eventos que todavia esperaban el filtro de pares
    if traza:
        for a, b in analyzer.cancelled:
            print(f"   anulados (par): {a.time_s} {a.event_type} id{a.track_id} / {b.time_s} {b.event_type} id{b.track_id}")
    return analyzer, ultimo


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("grabacion", help=".json.gz de tools/grabar_detector.py")
    p.add_argument("--hasta", type=float, default=None, help="Segundo del video donde terminar")
    p.add_argument("--salida", default="output/reproduccion")
    p.add_argument("--traza", action="store_true", help="Mostrar las ubicaciones confirmadas de cada objeto")
    a = p.parse_args()

    ruta = Path(a.grabacion)
    data = json.loads(gzip.decompress(ruta.read_bytes()))
    analyzer, ultimo = reproducir(data, a.hasta, a.traza)
    inicio = float(data.get("desde_s") or 0.0)
    fin = ultimo if ultimo is not None else inicio
    reporte = {
        "fuente": f"videos/{data['origen']}",
        "modelo": f"models/custom/{data['modelo']}",
        "camera_id": data["camara"],
        "grabacion": ruta.name,
        "inicio_tramo_s": inicio,
        "duracion_video_s": round(fin - inicio, 2),
        **analyzer.summary(),
    }
    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    nombre = f"{Path(data['origen']).stem}_{inicio:g}-{fin:g}s_{Path(data['modelo']).stem}_conteo.json"
    (out / nombre).write_text(json.dumps(reporte, indent=2, ensure_ascii=False), encoding="utf-8")
    for e in analyzer.events:
        print(f"{e.time_s:8.2f}  {e.class_name:16s} {'levantado' if e.event_type == 'salida' else 'devuelto':9s} "
              f"id{e.track_id} ({e.zone})")
    print(f"{len(analyzer.events)} eventos -> {out / nombre}")


if __name__ == "__main__":
    main()
