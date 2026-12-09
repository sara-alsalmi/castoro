"""Compare YOLO symbol detection at different tile / imgsz settings against OPEN100 ground truth.

Same preparation as takween_pipeline (sheet scaled to 7000x4500 model scale, overlapping tiles,
de-duplication by class-aware NMS). Scores symbols only (no points), box IoU >= 0.5, per class.
Drawings 3, 8, 10 are reported separately: the deployed YOLO never trained on them.
Usage: python yolo_scale_test.py <yolo.pt> <OPEN100 dir> <out json> tile:stride:imgsz [...]
"""
import json
import sys
from collections import defaultdict

import cv2
import networkx as nx
import numpy as np
import torch
from torchvision.ops import batched_nms
from ultralytics import YOLO

MODEL_SHEET = (7000, 4500)
DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"
HELD_OUT = {"3", "8", "10"}
SYMBOL_CLASSES = {"valve", "pump", "tank", "instrumentation", "general", "arrow", "inlet/outlet"}


def tiles(w, h, t, s):
    xs = list(range(0, max(1, w - t + 1), s)) or [0]
    ys = list(range(0, max(1, h - t + 1), s)) or [0]
    if xs[-1] + t < w:
        xs.append(max(0, w - t))
    if ys[-1] + t < h:
        ys.append(max(0, h - t))
    return [(x, y) for y in ys for x in xs]


def detect(model, path, t, s, imgsz, conf=0.25):
    orig = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    oh, ow = orig.shape
    sc = min(MODEL_SHEET[0] / ow, MODEL_SHEET[1] / oh)
    img = cv2.resize(orig, (round(ow * sc), round(oh * sc)), interpolation=cv2.INTER_CUBIC)
    boxes, scores, cls = [], [], []
    for x0, y0 in tiles(img.shape[1], img.shape[0], t, s):
        crop = cv2.cvtColor(img[y0:y0 + t, x0:x0 + t], cv2.COLOR_GRAY2BGR)
        r = model.predict(crop, imgsz=imgsz, conf=conf, verbose=False, device=DEVICE)[0].boxes
        for b, c, p in zip(r.xyxy.tolist(), r.cls.tolist(), r.conf.tolist()):
            boxes.append([b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0])
            scores.append(p)
            cls.append(int(c))
    if not boxes:
        return [], sc
    B, S, C = torch.tensor(boxes), torch.tensor(scores), torch.tensor(cls)
    keep = batched_nms(B, S, C, 0.5).tolist()
    names = model.names
    return [{"box": [v / sc for v in boxes[k]], "cls": names[cls[k]], "score": scores[k]} for k in keep], sc


def gt(path):
    g = nx.read_graphml(path)
    out = []
    for _, a in g.nodes(data=True):
        if a.get("label") in SYMBOL_CLASSES:
            out.append({"box": [float(a["xmin"]), float(a["ymin"]), float(a["xmax"]), float(a["ymax"])], "cls": a["label"]})
    return out


def iou(a, b):
    iw = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = iw * ih
    return i / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)


def score(pred, ref):
    """Class-aware greedy matching at IoU >= 0.5. Returns per-class [tp, fp, fn]."""
    res = defaultdict(lambda: [0, 0, 0])
    used = set()
    for p in sorted(pred, key=lambda d: -d["score"]):
        best, bi = 0.5, None
        for j, r in enumerate(ref):
            if j in used or r["cls"] != p["cls"]:
                continue
            v = iou(p["box"], r["box"])
            if v >= best:
                best, bi = v, j
        if bi is None:
            res[p["cls"]][1] += 1
        else:
            used.add(bi)
            res[p["cls"]][0] += 1
    for j, r in enumerate(ref):
        if j not in used:
            res[r["cls"]][2] += 1
    return res


def f1(tp, fp, fn):
    return 2 * tp / max(1, 2 * tp + fp + fn)


def main():
    weights, ref_dir, out = sys.argv[1:4]
    settings = [tuple(int(v) for v in a.split(":")) for a in sys.argv[4:]]
    model = YOLO(weights)
    report = {}
    for t, s, imgsz in settings:
        key = f"tile{t}_stride{s}_imgsz{imgsz}"
        tot = {"all": defaultdict(lambda: [0, 0, 0]), "held_out": defaultdict(lambda: [0, 0, 0])}
        for stem in [str(i) for i in range(12)]:
            pred, _ = detect(model, f"{ref_dir}/{stem}.png", t, s, imgsz)
            r = score(pred, gt(f"{ref_dir}/{stem}.graphml"))
            for c, v in r.items():
                for part in (["all", "held_out"] if stem in HELD_OUT else ["all"]):
                    for i in range(3):
                        tot[part][c][i] += v[i]
            print(key, stem, "done", flush=True)
        rep = {}
        for part, d in tot.items():
            T = [sum(v[i] for v in d.values()) for i in range(3)]
            rep[part] = {"micro_f1": round(f1(*T), 4), "tp_fp_fn": T,
                         "per_class_f1": {c: round(f1(*v), 3) for c, v in sorted(d.items())}}
        report[key] = rep
        print(key, json.dumps(rep), flush=True)
    json.dump(report, open(out, "w"), indent=2)


if __name__ == "__main__":
    main()
