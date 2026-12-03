"""Pixel metrics for lines/symbols, accumulated over a dataset."""
from __future__ import annotations

from collections import defaultdict

import cv2
import numpy as np

LINE_CLASSES = {1: "solid", 2: "non-solid"}


def _near(mask: np.ndarray, tol: float) -> np.ndarray:
    """Pixels within `tol` px of any True pixel in mask."""
    if not mask.any():
        return np.zeros_like(mask, bool)
    dist = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 3)
    return dist <= tol


class LineSymbolMeter:
    """Accumulates per-class line IoU, tolerant (±tol px) line P/R/F1, and symbol IoU."""

    def __init__(self, tol: float = 3.0):
        self.tol = tol
        self.s: dict[str, float] = defaultdict(float)

    def update(self, pred_lines: np.ndarray, gt_lines: np.ndarray,
               pred_sym: np.ndarray, gt_sym: np.ndarray) -> None:
        for c, name in LINE_CLASSES.items():
            p, g = pred_lines == c, gt_lines == c
            self.s[f"{name}_inter"] += (p & g).sum()
            self.s[f"{name}_union"] += (p | g).sum()
            self.s[f"{name}_tp_p"] += (p & _near(g, self.tol)).sum()
            self.s[f"{name}_np"] += p.sum()
            self.s[f"{name}_tp_r"] += (g & _near(p, self.tol)).sum()
            self.s[f"{name}_ng"] += g.sum()
        ps, gs = pred_sym.astype(bool), gt_sym.astype(bool)
        self.s["sym_inter"] += (ps & gs).sum()
        self.s["sym_union"] += (ps | gs).sum()

    def compute(self) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        ious = []
        for name in LINE_CLASSES.values():
            u = self.s[f"{name}_union"]
            iou = self.s[f"{name}_inter"] / u if u else None
            out[f"iou_{name}"] = iou
            if self.s[f"{name}_ng"] > 0 and iou is not None:  # class present in GT
                ious.append(iou)
            prec = self.s[f"{name}_tp_p"] / self.s[f"{name}_np"] if self.s[f"{name}_np"] else None
            rec = self.s[f"{name}_tp_r"] / self.s[f"{name}_ng"] if self.s[f"{name}_ng"] else None
            out[f"tolF1_{name}"] = (2 * prec * rec / (prec + rec)
                                    if prec is not None and rec is not None and prec + rec > 0 else
                                    (0.0 if rec is not None else None))
            out[f"tolP_{name}"], out[f"tolR_{name}"] = prec, rec
        out["mean_line_iou"] = float(np.mean(ious)) if ious else None
        f1s = [out[f"tolF1_{n}"] for n in LINE_CLASSES.values() if self.s[f"{n}_ng"] > 0]
        out["mean_line_tolF1"] = float(np.mean(f1s)) if f1s else None
        out["iou_symbols"] = self.s["sym_inter"] / self.s["sym_union"] if self.s["sym_union"] else None
        return {k: (float(v) if v is not None else None) for k, v in out.items()}
