"""Pretrained PaddleOCR (PP-OCRv5) on full P&ID sheets — no training or fine-tuning.

- Detects the installed PaddleOCR major version and uses the matching API
  (3.x: PaddleOCR(use_textline_orientation=True).predict; 2.x: .ocr(img, cls=True)).
- Sheets are tiled (default 1500 px, 20 % overlap) and optionally upscaled; each tile is
  read upright and rotated 90° (vertical line numbers); boxes are mapped back to sheet
  coordinates and duplicates merged (IoU > 0.5, keep the higher confidence).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import cv2
import numpy as np

log = logging.getLogger("ocr")


@dataclass
class TextItem:
    text: str
    conf: float
    poly: np.ndarray            # (4, 2) float, sheet coordinates
    rotation: int               # 0 = read upright, 90 = read on the 90°-rotated image
    box: tuple[float, float, float, float] = field(init=False)

    def __post_init__(self) -> None:
        x, y = self.poly[:, 0], self.poly[:, 1]
        self.box = (float(x.min()), float(y.min()), float(x.max()), float(y.max()))

    def to_dict(self) -> dict:
        return {"text": self.text, "confidence": round(self.conf, 4), "box": [round(v, 1) for v in self.box],
                "poly": np.round(self.poly, 1).tolist(), "rotation": self.rotation}


def paddle_major() -> int:
    import paddleocr
    return int(paddleocr.__version__.split(".")[0])


class Reader:
    """Thin wrapper over PaddleOCR 2.x / 3.x returning (poly, text, conf) for an image."""

    def __init__(self, lang: str = "en", det_limit_side_len: int = 1536, rec_score_thresh: float = 0.0,
                 device: str | None = None, cpu_threads: int = 8):
        from paddleocr import PaddleOCR
        self.major = paddle_major()
        if self.major >= 3:
            self.ocr = PaddleOCR(lang=lang, ocr_version="PP-OCRv5", use_textline_orientation=True,
                                 use_doc_orientation_classify=False, use_doc_unwarping=False,
                                 text_det_limit_side_len=det_limit_side_len, text_det_limit_type="max",
                                 text_rec_score_thresh=rec_score_thresh,
                                 enable_mkldnn=False,  # paddle 3.3 oneDNN fails on PP-OCRv5 (CPU)
                                 cpu_threads=cpu_threads, device=device)
        else:  # pragma: no cover - legacy API
            self.ocr = PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)
        log.info("PaddleOCR major version %d, device=%s", self.major, device or "default")

    def read(self, img_bgr: np.ndarray) -> list[tuple[np.ndarray, str, float]]:
        out = []
        if self.major >= 3:
            for res in self.ocr.predict(img_bgr):
                r = res.json["res"] if hasattr(res, "json") else res
                for poly, txt, sc in zip(r["rec_polys"], r["rec_texts"], r["rec_scores"]):
                    if str(txt).strip():
                        out.append((np.asarray(poly, np.float32).reshape(-1, 2), str(txt), float(sc)))
        else:  # pragma: no cover
            for line in (self.ocr.ocr(img_bgr, cls=True) or [[]])[0] or []:
                poly, (txt, sc) = line
                out.append((np.asarray(poly, np.float32), str(txt), float(sc)))
        return out


def tiles(h: int, w: int, size: int, overlap: float) -> list[tuple[int, int, int, int]]:
    """(x0, y0, x1, y1) windows covering the image."""
    step = max(1, int(size * (1 - overlap)))
    xs = list(range(0, max(1, w - size), step)) + [max(0, w - size)]
    ys = list(range(0, max(1, h - size), step)) + [max(0, h - size)]
    return sorted({(x, y, min(w, x + size), min(h, y + size)) for x in xs for y in ys})


def _rot_back(poly: np.ndarray, tile_h: int) -> np.ndarray:
    """Map points from a tile rotated 90° clockwise back to the original tile.
    cv2.ROTATE_90_CLOCKWISE: (x, y) -> (H-1-y, x)  =>  inverse: (u, v) -> (v, H-1-u).
    Clockwise makes bottom-to-top text (typical vertical line numbers) upright."""
    u, v = poly[:, 0], poly[:, 1]
    return np.stack([v, tile_h - 1 - u], 1)


def _rot_back_ccw(poly: np.ndarray, tile_w: int) -> np.ndarray:
    """Inverse of cv2.ROTATE_90_COUNTERCLOCKWISE: (x, y) -> (y, W-1-x)  =>  (u, v) -> (W-1-v, u)."""
    u, v = poly[:, 0], poly[:, 1]
    return np.stack([tile_w - 1 - v, u], 1)


def box_iou(a: tuple, b: tuple) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def containment(a: tuple, b: tuple) -> float:
    """Intersection over the smaller box area."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / small if small > 0 else 0.0


def merge_duplicates(items: list[TextItem], iou_thr: float = 0.5, contain_thr: float = 0.8) -> list[TextItem]:
    """Greedy NMS over text boxes (highest confidence first): drop an item if IoU > iou_thr with a
    kept one, or if it is mostly contained in it (partial reads at tile borders, flipped re-reads)."""
    keep: list[TextItem] = []
    for it in sorted(items, key=lambda t: -t.conf):
        if all(box_iou(it.box, k.box) <= iou_thr and containment(it.box, k.box) <= contain_thr for k in keep):
            keep.append(it)
    return keep


def ocr_sheet(reader: Reader, img_bgr: np.ndarray, tile: int = 1500, overlap: float = 0.2,
              upscale: float = 1.0, rotations: tuple[int, ...] = (0, 90, 270), iou_thr: float = 0.5,
              min_conf: float = 0.5, max_tiles: int = 0) -> list[TextItem]:
    """OCR a full sheet: optional upscale, tiling, 0°/90° passes, mapping back, duplicate merge."""
    img = cv2.resize(img_bgr, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC) if upscale != 1 else img_bgr
    h, w = img.shape[:2]
    items: list[TextItem] = []
    windows = tiles(h, w, tile, overlap)
    if max_tiles:  # smoke test: centre-most windows only
        windows = sorted(windows, key=lambda t: abs((t[0] + t[2]) / 2 - w / 2) + abs((t[1] + t[3]) / 2 - h / 2))[:max_tiles]
    for x0, y0, x1, y1 in windows:
        crop = img[y0:y1, x0:x1]
        for rot in rotations:
            if rot == 0:
                src = crop
            else:  # 90: bottom-to-top text upright; 270: top-to-bottom text upright
                src = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE if rot == 90 else cv2.ROTATE_90_COUNTERCLOCKWISE)
            for poly, txt, conf in reader.read(src):
                if conf < min_conf:
                    continue
                p = poly if rot == 0 else (_rot_back(poly, crop.shape[0]) if rot == 90
                                           else _rot_back_ccw(poly, crop.shape[1]))
                p = (p + np.array([x0, y0], np.float32)) / upscale
                items.append(TextItem(txt.strip(), conf, p, rot))
    merged = merge_duplicates(items, iou_thr)
    log.info("sheet %dx%d: %d raw detections -> %d after merge", w, h, len(items), len(merged))
    return merged
