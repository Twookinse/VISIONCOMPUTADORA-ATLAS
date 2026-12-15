"""Evalua un modelo (38 clases de v1 o 21 de v2) con las clases FUSIONADAS, clase por clase.

Permite comparar modelos con distinta cantidad de clases en igualdad de condiciones.
Tambien cuenta cajas "Jarra" duplicadas sobre el mismo objeto.

Uso:
    python tools/evaluar_modelo.py <modelo.pt> <dataset_fusionado> config/class_mapping.json <valid|test> <salida.json>
    (el dataset fusionado se crea con scripts/merge_dataset_classes.py)

Referencia (validacion / prueba, mAP50): v1 0.772 / 0.718, v2 0.784 / 0.731; Jarra v1 0.929 / 0.797, v2 0.939 / 0.871.
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO
from ultralytics.utils.metrics import ap_per_class, box_iou

model_path, merged_dir, mapping_path, split, out_json = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
mapping = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
new_names = mapping["clases"]
new_idx = {n: i for i, n in enumerate(new_names)}

model = YOLO(model_path)
old_to_new = {i: new_idx[mapping["fusion"].get(n, n)] for i, n in model.names.items()}
iouv = np.linspace(0.5, 0.95, 10)


def gt_boxes(lbl, w, h):
    out = []
    for row in lbl.read_text().splitlines():
        p = row.split()
        if not p:
            continue
        v = list(map(float, p[1:]))
        xs, ys = v[0::2], v[1::2]
        out.append([int(p[0]), min(xs) * w, min(ys) * h, max(xs) * w, max(ys) * h])
    return np.array(out).reshape(-1, 5)


def match(pred_boxes, pred_cls, gt):
    tp = np.zeros((len(pred_boxes), len(iouv)), dtype=bool)
    if not len(gt) or not len(pred_boxes):
        return tp
    iou = box_iou(torch.tensor(gt[:, 1:]), torch.tensor(pred_boxes)).numpy()  # (gt, pred)
    correct_class = gt[:, :1] == pred_cls[None, :]
    for k, t in enumerate(iouv):
        x = np.argwhere((iou >= t) & correct_class)
        if len(x):
            m = np.concatenate((x, iou[x[:, 0], x[:, 1]][:, None]), 1)
            m = m[m[:, 2].argsort()[::-1]]
            m = m[np.unique(m[:, 1], return_index=True)[1]]
            m = m[np.unique(m[:, 0], return_index=True)[1]]
            tp[m[:, 1].astype(int), k] = True
    return tp


stats = {"raw": [], "agnostic": []}
dup_jar = 0
jar_preds = 0
targets = []
for img in sorted((merged_dir / split / "images").iterdir()):
    lbl = merged_dir / split / "labels" / f"{img.stem}.txt"
    for mode, agnostic in (("raw", False), ("agnostic", True)):
        r = model.predict(str(img), conf=0.001, iou=0.7, imgsz=640, device="cpu", verbose=False,
                          agnostic_nms=agnostic)[0]
        h, w = r.orig_shape
        gt = gt_boxes(lbl, w, h)
        if mode == "raw":
            targets.append(gt[:, 0])
        boxes = r.boxes.xyxy.numpy()
        conf = r.boxes.conf.numpy()
        cls = np.array([old_to_new[int(c)] for c in r.boxes.cls.numpy()])
        stats[mode].append((match(boxes, cls, gt), conf, cls))
        if mode == "raw":
            # Duplicados: 2 cajas "Jarra" (conf >= 0.25) sobre el mismo objeto (IoU > 0.6)
            sel = (cls == new_idx["Jarra"]) & (conf >= 0.25)
            jb = boxes[sel]
            jar_preds += len(jb)
            if len(jb) > 1:
                iou = box_iou(torch.tensor(jb), torch.tensor(jb)).numpy()
                np.fill_diagonal(iou, 0)
                dup_jar += int((np.triu(iou) > 0.6).sum())

target_cls = np.concatenate(targets)
print(f"Detecciones 'Jarra' (conf>=0.25) en {split}: {jar_preds}; pares duplicados sobre el mismo objeto: {dup_jar}")
report = {"duplicados_jarra": dup_jar, "detecciones_jarra": jar_preds}
for mode, label in (("raw", "NMS por clase (como hoy)"), ("agnostic", "NMS sin importar la clase")):
    tp = np.concatenate([s[0] for s in stats[mode]])
    conf = np.concatenate([s[1] for s in stats[mode]])
    pcls = np.concatenate([s[2] for s in stats[mode]])
    res = ap_per_class(tp, conf, pcls, target_cls, names={i: n for i, n in enumerate(new_names)})
    ap, ucls = res[5], res[6]
    print(f"\n[{label}] mAP50 = {ap[:, 0].mean():.3f}  mAP50-95 = {ap.mean():.3f}")
    for i, c in enumerate(ucls):
        if new_names[int(c)] in ("Jarra", "Taper", "Persona", "Olla", "Tapa de Olla", "Licuadora"):
            print(f"   {new_names[int(c)]:<14} mAP50 = {ap[i, 0]:.3f}  mAP50-95 = {ap[i].mean():.3f}")
    report[mode] = {"mAP50": float(ap[:, 0].mean()), "mAP50-95": float(ap.mean()),
                    "clases": {new_names[int(c)]: [float(ap[i, 0]), float(ap[i].mean())] for i, c in enumerate(ucls)},
                    "instancias": {new_names[int(c)]: int((target_cls == c).sum()) for c in ucls}}

Path(out_json).write_text(json.dumps(report, indent=1, ensure_ascii=False))
