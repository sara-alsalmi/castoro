"""U-Net, VGG16 and U-Net + VGG16 fusion for junction/crossing decisions, and the comparison rule.

Each variant gives a probability P(crossing) at a junction location:
  unet_only   : U-Net point-head crossing probability (max in a window around the point)
  vgg_only    : VGG16 crop probability of class 'crossing'
  fusion      : w * unet + (1 - w) * vgg, with w chosen on out-of-fold development drawings

The variant is chosen only on development data (grouped by drawing). The chosen variant and the
fusion weight are frozen before any external drawing is read. Equipment connectivity is not used here.
"""
from __future__ import annotations

import numpy as np

WEIGHT_GRID = [0.0, 0.25, 0.5, 0.75, 1.0]


def unet_point_prob(point_map, x, y, window=5):
    """Max of the U-Net crossing-point heatmap in a window around (x, y). None if outside the map."""
    h, w = point_map.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        return None
    r = window // 2
    patch = point_map[max(0, y - r):min(h, y + r + 1), max(0, x - r):min(w, x + r + 1)]
    return float(patch.max()) if patch.size else None


def fuse(p_unet, p_vgg, w):
    """Weighted fusion. If one source is unknown, the other is used and the result is marked partial."""
    if p_unet is None and p_vgg is None:
        return None, "no_source"
    if p_unet is None:
        return float(p_vgg), "vgg_only_partial"
    if p_vgg is None:
        return float(p_unet), "unet_only_partial"
    return float(w * p_unet + (1.0 - w) * p_vgg), "fused"


def point_f1(pred, ref, tol_px=12.0):
    """One-to-one greedy matching of predicted and reference points of the same class.

    pred: list of (x, y, cls); ref: list of (x, y, cls). Returns tp, fp, fn, precision, recall, f1.
    """
    used = set()
    tp = 0
    for x, y, c in pred:
        best, best_d = None, tol_px
        for j, (rx, ry, rc) in enumerate(ref):
            if j in used or rc != c:
                continue
            d = float(np.hypot(x - rx, y - ry))
            if d <= best_d:
                best, best_d = j, d
        if best is not None:
            used.add(best)
            tp += 1
    fp, fn = len(pred) - tp, len(ref) - tp
    p = tp / max(1, tp + fp)
    r = tp / max(1, tp + fn)
    f = 2 * p * r / max(1e-12, p + r)
    return dict(tp=tp, fp=fp, fn=fn, precision=p, recall=r, f1=f)


def choose_variant(oof_scores_by_variant, labels_by_drawing, threshold_grid=None):
    """Select the variant and threshold with the best pooled F1 on OUT-OF-FOLD development data.

    oof_scores_by_variant: {variant: {drawing: [(x, y, cls, prob), ...]}}, where the probabilities
    of each drawing come from models that did not train on that drawing.
    labels_by_drawing: {drawing: [(x, y, cls), ...]} from development ground truth (selection only).
    Returns (variant, threshold, table). The table lists every variant so the comparison is visible.
    """
    threshold_grid = threshold_grid or [0.3, 0.4, 0.5, 0.6, 0.7]
    table = []
    for variant, per in oof_scores_by_variant.items():
        for t in threshold_grid:
            tp = fp = fn = 0
            for drawing, scored in per.items():
                pred = [(x, y, c) for x, y, c, p in scored if p is not None and p >= t and c == "crossing"]
                m = point_f1(pred, [r for r in labels_by_drawing[drawing] if r[2] == "crossing"])
                tp += m["tp"]; fp += m["fp"]; fn += m["fn"]
            prec = tp / max(1, tp + fp); rec = tp / max(1, tp + fn)
            f1 = 2 * prec * rec / max(1e-12, prec + rec)
            table.append(dict(variant=variant, threshold=t, tp=tp, fp=fp, fn=fn,
                              precision=prec, recall=rec, f1=f1))
    best = max(table, key=lambda r: r["f1"])
    return best["variant"], best["threshold"], table


def assert_external_independent(selection_drawings, external_drawings, training_drawings_by_model):
    """Refuse to evaluate externally unless no external drawing was used by any model or by selection.

    training_drawings_by_model: {model_name: iterable of drawing ids that model was trained on}.
    Raises ValueError listing every overlap. The VGG16 substitute must pass this check before any
    external number is reported.
    """
    ext = set(external_drawings)
    problems = {}
    overlap_sel = ext & set(selection_drawings)
    if overlap_sel:
        problems["selection"] = sorted(overlap_sel)
    for model, drawings in training_drawings_by_model.items():
        ov = ext & set(drawings)
        if ov:
            problems[model] = sorted(ov)
    if problems:
        raise ValueError(f"external drawings are not independent: {problems}")
    return True
