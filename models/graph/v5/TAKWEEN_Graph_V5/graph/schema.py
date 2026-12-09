"""Input schema, provenance checks and shared geometry helpers.

Input prediction (equipment_experiment/7.candidate.json style):
  size: [width, height]
  symbols: [{class, box: [x1,y1,x2,y2], score, vgg16?: {label, confidence, margin?, probabilities?}, needs_review?}]
  lines:   [{p1: [x,y], p2: [x,y], type: "solid" | "non-solid"}]
  points:  [{xy: [x,y], class: "connector" | "crossing", score}]
  text:    [{box, text?, category?, parsed?, confidence?}]
  pipeline: {ground_truth_used: false, ...}   (refused if true)
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

SOLID = "solid"
NON_SOLID = "non-solid"
ARROW = "arrow"
BACKGROUND = "background"
CONNECTOR = "connector"
CROSSING = "crossing"
EQUIPMENT_CLASSES = ("tank", "pump", "valve", "general", "inlet/outlet", "instrumentation")
SYMBOL_CLASSES = set(EQUIPMENT_CLASSES) | {ARROW, BACKGROUND}
POINT_CLASSES = {CONNECTOR, CROSSING}
SIGNAL_EQUIPMENT = {"instrumentation"}  # terminates non-solid signals only


class SchemaError(ValueError):
    """The prediction breaks the documented schema or the provenance rules."""


def validate_prediction(doc):
    errors = []
    size = doc.get("size")
    if not size or len(size) != 2:
        return ["missing size [width, height]"]
    w, h = size
    tol = 2.0

    def finite(values):
        return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)

    for i, s in enumerate(doc.get("symbols", [])):
        box = s.get("box")
        if not box or len(box) != 4 or not finite(box):
            errors.append(f"symbols[{i}].box must be finite xyxy")
            continue
        if not (-tol <= box[0] < box[2] <= w + tol and -tol <= box[1] < box[3] <= h + tol):
            errors.append(f"symbols[{i}].box outside image or degenerate")
        if s.get("class") not in SYMBOL_CLASSES:
            errors.append(f"symbols[{i}].class unknown: {s.get('class')!r}")
    for i, p in enumerate(doc.get("points", [])):
        xy = p.get("xy")
        if not xy or len(xy) != 2 or not finite(xy):
            errors.append(f"points[{i}].xy invalid")
            continue
        if not (-tol <= xy[0] <= w + tol and -tol <= xy[1] <= h + tol):
            errors.append(f"points[{i}].xy outside image")
        if p.get("class") not in POINT_CLASSES:
            errors.append(f"points[{i}].class unknown: {p.get('class')!r}")
    for i, line in enumerate(doc.get("lines", [])):
        if line.get("type") not in (SOLID, NON_SOLID):
            errors.append(f"lines[{i}].type unknown: {line.get('type')!r}")
        for key in ("p1", "p2"):
            v = line.get(key)
            if not v or len(v) != 2 or not finite(v):
                errors.append(f"lines[{i}].{key} invalid")
    return errors


def check_provenance(doc):
    pipeline = doc.get("pipeline") or {}
    if pipeline.get("ground_truth_used") is True:
        raise SchemaError("prediction declares ground_truth_used=true; refusing to build graph")
    return pipeline


def load_prediction(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = validate_prediction(doc)
    if errors:
        raise SchemaError("; ".join(errors[:20]))
    check_provenance(doc)
    return doc


def load_mask(path, size):
    if path is None:
        return None
    mask = np.load(path)
    w, h = size
    if mask.shape != (h, w):
        raise SchemaError(f"mask shape {mask.shape} does not match image {(h, w)}")
    if not np.isin(mask, [0, 1, 2]).all():
        raise SchemaError("mask values must be 0 (background), 1 (solid), 2 (non-solid)")
    return mask


def load_image(path, size):
    if path is None:
        return None
    from PIL import Image

    im = Image.open(path).convert("RGB")
    if [im.width, im.height] != list(size):
        raise SchemaError(f"image size {(im.width, im.height)} does not match prediction size {size}")
    return np.asarray(im)


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)

    def area(r):
        return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])

    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def unit(v):
    v = np.asarray(v, float)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-9 else np.zeros(2)


def polyline_length(points):
    p = np.asarray(points, float)
    if len(p) < 2:
        return 0.0
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def dense_points(points, step=1.0):
    """Sample a polyline roughly every `step` pixels."""
    p = np.asarray(points, float)
    out = []
    for a, b in zip(p[:-1], p[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / step)))
        t = np.linspace(0.0, 1.0, n, endpoint=False)[:, None]
        out.append(a + t * (b - a))
    out.append(p[-1:])
    return np.vstack(out)


def nearest_on_polyline(p, points):
    """Return (distance, segment_index, t, nearest_point) of point p to a polyline."""
    p = np.asarray(p, float)
    P = np.asarray(points, float)
    if len(P) == 1:
        return float(np.linalg.norm(p - P[0])), 0, 0.0, P[0]
    best = None
    for k in range(len(P) - 1):
        a, b = P[k], P[k + 1]
        ab = b - a
        L = float(ab @ ab)
        t = 0.0 if L < 1e-12 else float(np.clip((p - a) @ ab / L, 0.0, 1.0))
        q = a + t * ab
        d = float(np.linalg.norm(p - q))
        if best is None or d < best[0]:
            best = (d, k, t, q)
    return best


def near_box(p, boxes, tol):
    x, y = float(p[0]), float(p[1])
    return any(b[0] - tol <= x <= b[2] + tol and b[1] - tol <= y <= b[3] + tol for b in boxes)
