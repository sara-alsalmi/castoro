"""Post-processing of U-Net probability maps into the per-tile JSON export.

{"lines":[{"p1":[x,y],"p2":[x,y],"type":"solid"}],
 "points":[{"xy":[x,y],"score":s}],
 "symbols":[{"box":[x1,y1,x2,y2],"score":s}]}
"""
from __future__ import annotations

import cv2
import numpy as np
from skimage.morphology import skeletonize

LINE_TYPES = {1: "solid", 2: "non-solid"}


def lines_to_segments(line_map: np.ndarray, min_len: int = 15, max_gap: int = 5,
                      hough_threshold: int = 10) -> list[dict]:
    """Skeletonize each line class and fit straight segments (probabilistic Hough)."""
    out: list[dict] = []
    for c, name in LINE_TYPES.items():
        mask = line_map == c
        if mask.sum() < min_len:
            continue
        skel = skeletonize(mask).astype(np.uint8) * 255
        segs = cv2.HoughLinesP(skel, 1, np.pi / 180, hough_threshold, minLineLength=min_len, maxLineGap=max_gap)
        for x1, y1, x2, y2 in ([] if segs is None else segs[:, 0]):
            out.append({"p1": [int(x1), int(y1)], "p2": [int(x2), int(y2)], "type": name})
    return out


def detect_peaks(heat: np.ndarray, threshold: float = 0.5, nms_radius: int = 3) -> list[dict]:
    """Local maxima (square NMS window) above threshold."""
    k = np.ones((2 * nms_radius + 1, 2 * nms_radius + 1), np.uint8)
    peaks = (heat >= cv2.dilate(heat, k)) & (heat >= threshold)
    ys, xs = np.nonzero(peaks)
    order = np.argsort(-heat[ys, xs])
    return [{"xy": [int(xs[i]), int(ys[i])], "score": round(float(heat[ys[i], xs[i]]), 4)} for i in order]


def symbol_boxes(prob: np.ndarray, threshold: float = 0.5, min_area: int = 30) -> list[dict]:
    """Connected components of the thresholded symbol map -> boxes with mean probability."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats((prob >= threshold).astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area:
            continue
        out.append({"box": [int(x), int(y), int(x + w - 1), int(y + h - 1)],
                    "score": round(float(prob[lab == i].mean()), 4)})
    return out


def to_json(probs: dict[str, np.ndarray], point_threshold: float = 0.5,
            symbol_threshold: float = 0.5) -> dict:
    """probs: lines (3,H,W) softmax, points (H,W), symbols (H,W) sigmoid."""
    return {
        "lines": lines_to_segments(probs["lines"].argmax(0)),
        "points": detect_peaks(probs["points"], point_threshold),
        "symbols": symbol_boxes(probs["symbols"], symbol_threshold),
    }
