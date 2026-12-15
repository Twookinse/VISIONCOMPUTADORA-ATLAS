"""Lee los metadatos de un .pt de Ultralytics SIN ejecutar codigo (unpickler restringido).

Muestra fecha, version de Ultralytics, parametros de entrenamiento, metricas,
clases y la mejor epoca. Seguro para revisar modelos recibidos de terceros.

Uso:
    python tools/inspeccionar_modelo.py models/custom/jarras_nex_v2.pt
"""
import collections
import io
import json
import pickle
import sys
import zipfile


class Dummy:
    def __init__(self, *a, **k):
        self.args = a

    def __setstate__(self, state):
        self.state = state

    def __call__(self, *a, **k):
        return Dummy()


class SafeUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if module == "collections" and name == "OrderedDict":
            return collections.OrderedDict
        if module == "builtins" and name in ("set", "frozenset", "slice"):
            return {"set": set, "frozenset": frozenset, "slice": slice}[name]
        return Dummy

    def persistent_load(self, pid):
        return None


def find_names(o, depth=0):
    if depth > 6:
        return None
    if isinstance(o, dict):
        if o and all(isinstance(k, int) for k in o) and all(isinstance(v, str) for v in o.values()):
            return o
        for v in o.values():
            r = find_names(v, depth + 1)
            if r:
                return r
    if isinstance(o, Dummy):
        st = getattr(o, "state", None)
        if isinstance(st, dict):
            if isinstance(st.get("names"), dict):
                return st["names"]
            return find_names(st, depth + 1)
    return None


z = zipfile.ZipFile(sys.argv[1])
pk = [n for n in z.namelist() if n.endswith("data.pkl")][0]
ck = SafeUnpickler(io.BytesIO(z.read(pk))).load()
ta = ck.get("train_args") or {}
keep = ["model", "data", "epochs", "imgsz", "batch", "patience", "optimizer", "lr0", "seed", "fraction"]
print("fecha:", ck.get("date"), "| ultralytics:", ck.get("version"))
print("train_args:", json.dumps({k: ta.get(k) for k in keep if k in ta}, default=str))
tm = ck.get("train_metrics") or {}
print("train_metrics:", json.dumps({k: round(v, 4) for k, v in tm.items() if isinstance(v, float)}))
names = find_names(ck.get("model")) or find_names(ck.get("ema"))
print("clases:", len(names or {}), list((names or {}).values()))
tr = ck.get("train_results")
if isinstance(tr, dict) and tr.get("epoch"):
    m50 = tr["metrics/mAP50(B)"]
    best = max(range(len(m50)), key=lambda i: tr["metrics/mAP50-95(B)"][i])
    print(f"epocas: {len(m50)} | mejor epoca (por mAP50-95): {tr['epoch'][best]} "
          f"| mAP50 ahi: {m50[best]:.3f} | mAP50 ultima: {m50[-1]:.3f}")
