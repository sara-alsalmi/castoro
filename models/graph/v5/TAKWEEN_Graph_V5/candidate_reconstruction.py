"""Reconstruction -> Graph Builder candidate: converts takween_reconstruction.reconstruct() output
into the candidate schema (lines and points) that generate_candidate.py and the Graph Builder read.

Only geometry produced by the reconstruction is written. Crossing decisions use the fused
probability when a source is available; otherwise the junction stays a junction and is recorded
as unverified, as in takween_reconstruction.resolve_junctions.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import takween_reconstruction as R  # noqa: E402


def _polyline_to_segments(path_yx, epsilon=0.7):
    """Douglas-Peucker simplification (builder config simplify_epsilon) then straight segments."""
    import cv2
    pts = np.asarray(path_yx, float)
    if len(pts) > 2:
        xy = np.asarray([[x, y] for y, x in pts], np.float32).reshape(-1, 1, 2)
        simp = cv2.approxPolyDP(xy, epsilon, False).reshape(-1, 2)
        pts = np.asarray([[y, x] for x, y in simp], float)
    segs = []
    for (y1, x1), (y2, x2) in zip(pts[:-1], pts[1:]):
        if (x1, y1) != (x2, y2):
            segs.append({"p1": [float(x1), float(y1)], "p2": [float(x2), float(y2)], "type": "solid"})
    return segs


def to_candidate_fields(result, image_shape):
    """Return (lines, points, report) in the Graph Builder candidate schema."""
    gr = result["graph"]
    lines = []
    for e in gr["edges"]:
        if e.get("loop") or len(e["path"]) < 2:
            continue
        lines.extend(_polyline_to_segments(e["path"]))
    points = []
    node_xy = {n["id"]: (n["x"], n["y"]) for n in gr["nodes"]}
    for jid, info in result["junction_groups"].items():
        x, y = node_xy.get(jid, (None, None))
        if x is None:
            continue
        conf = info.get("confidence")
        if info.get("kind") == "crossing":
            points.append({"xy": [float(x), float(y)], "class": "crossing",
                           "score": float(conf) if conf is not None else 0.0})
        else:
            # A junction is kept as a connector candidate; without a probability it is flagged for review.
            points.append({"xy": [float(x), float(y)], "class": "connector",
                           "score": float(conf) if conf is not None else 0.0,
                           "needs_review": bool(info.get("unverified", False))})
    report = {"lines": len(lines), "points": len(points),
              "unverified_junctions": sum(1 for g in result["junction_groups"].values() if g.get("unverified"))}
    return lines, points, report


def reconstruct_for_candidate(image, boxes, unet_mask=None, crossing_prob=None, cfg=None):
    """Run the reconstruction and return (lines, points, report, full_result)."""
    result = R.reconstruct(image, boxes, unet_mask=unet_mask, crossing_prob=crossing_prob, cfg=cfg)
    lines, points, rep = to_candidate_fields(result, image.shape[:2])
    rep["reconstruction_report"] = result["report"]
    return lines, points, rep, result


def fused_value(u, v, w):
    """w is the U-Net weight. w=None means VGG16 only (no fallback to U-Net)."""
    from fusion_compare import fuse
    if w is None:
        return (float(v), "vgg_only") if v is not None else (None, "no_source")
    return fuse(u, v, w)


def fuse_junctions(points, unet_points, point_vgg, crossing_map, w, threshold, tol_px=12.0):
    """Decide crossing vs connector at each reconstructed junction from U-Net and VGG16 evidence.

    points: candidate points {"xy", "class", "score"} from reconstruct_for_candidate.
    unet_points: (x, y, c, sc) U-Net peaks in original pixels; point_vgg: (N, 10) VGG16 probabilities
    aligned with unet_points (NaN where absent); crossing_map: U-Net crossing probability (H, W).
    Nothing is dropped: a crossing the fusion rejects becomes a connector flagged needs_review.
    Every point keeps its fusion record (U-Net value, VGG16 value, fused value, source, decision)."""
    import math
    out = []
    for p in points:
        x, y = float(p["xy"][0]), float(p["xy"][1])
        best, bd = None, tol_px
        for j, (ux, uy, _c, _sc) in enumerate(unet_points):
            d = math.hypot(ux - x, uy - y)
            if d <= bd:
                best, bd = j, d
        iy, ix = int(round(y)), int(round(x))
        u = float(crossing_map[iy, ix]) if (0 <= iy < crossing_map.shape[0] and 0 <= ix < crossing_map.shape[1]) else None
        v = None
        if best is not None and point_vgg is not None:
            val = float(point_vgg[best][3])
            v = None if math.isnan(val) else val
        fused, source = fused_value(u, v, w)
        q = dict(p, fusion={"unet_crossing": u, "vgg16_crossing": v, "fused": fused, "source": source,
                            "weight": w, "threshold": threshold})
        if p.get("class") == "crossing" and (fused is None or fused < threshold):
            q["class"] = "connector"
            q["needs_review"] = True
            q["fusion"]["decision"] = "crossing rejected by fusion; kept as connector for review"
        elif p.get("class") == "crossing":
            q["fusion"]["decision"] = "crossing accepted by fusion"
        else:
            q["fusion"]["decision"] = "connector kept"
        out.append(q)
    return out

