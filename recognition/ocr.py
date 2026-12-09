"""Read the text on a sheet: PaddleOCR 3.7, settings from the team's OCR v7 notebook (ocr/ver7-ocr.ipynb).

  - PP-OCRv5_server_det + en_PP-OCRv5_mobile_rec (v7: the English recognizer beat the server one on sheet 0)
  - sheet upscaled x2, tiles of 1500 px with 35 % overlap, read at 0/90/270 degrees, confidence >= 0.5
  - duplicates from overlapping tiles merged (the longer reading wins when one contains the other)
  - two-line bubbles joined ('TCV' over '1408' -> 'TCV 1408'), two stuck bubbles split
  - every instrument bubble without a readable tag is cropped x3 and read again; a tag already read is kept
Change from v7: the bubbles come from the YOLO detections of this run, not from the PID2Graph ground truth.

read_text() caches the raw reading as <stem>.ocr_raw.json so later stages can be re-run without OCR.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

import cv2
import numpy as np

from . import nlp

log = logging.getLogger("recognition.ocr")

CFG = dict(det_model="PP-OCRv5_server_det", rec_model="en_PP-OCRv5_mobile_rec",
           upscale=2.0, tile=1500, overlap=0.35, min_conf=0.5, rotations=(0, 90, 270),
           bubble_upscale=3.0, bubble_pad=3, mkldnn=False)
# Uploaded drawings up to FAST_MAX_SIDE px: text is already large enough, so no upscale and one reading angle
# (vertical text is not read). About 9x fewer OCR passes than v7; v7 stays for the large OPEN100 sheets.
FAST_MAX_SIDE = 3000
FAST = dict(upscale=1.0, rotations=(0,))   # oneDNN stays off: Paddle 3.3 on Windows fails with it

_READER = None


class Reader:
    def __init__(self) -> None:
        import paddleocr                    # noqa: F401  (import before paddle: Windows DLL order)
        from paddleocr import PaddleOCR
        self.ocr = PaddleOCR(text_detection_model_name=CFG["det_model"], text_recognition_model_name=CFG["rec_model"],
                             use_textline_orientation=True, use_doc_orientation_classify=False,
                             use_doc_unwarping=False, text_det_limit_side_len=1536, text_det_limit_type="max",
                             text_rec_score_thresh=0.0, enable_mkldnn=CFG["mkldnn"], cpu_threads=os.cpu_count() or 4,
                             device=os.environ.get("CASTORO_OCR_DEVICE", "cpu"))

    def read_many(self, imgs: list[np.ndarray]) -> list[list[tuple[np.ndarray, str, float]]]:
        out = []
        for res in self.ocr.predict(imgs):
            r = res.json["res"] if hasattr(res, "json") else res
            out.append([(np.asarray(p, np.float32).reshape(-1, 2), str(t).strip(), float(s))
                        for p, t, s in zip(r["rec_polys"], r["rec_texts"], r["rec_scores"]) if str(t).strip()])
        return out


def reader() -> Reader:
    global _READER
    if _READER is None:
        _READER = Reader()
    return _READER


# ----------------------------------------------------------------- sheet pass
def tiles(h: int, w: int, size: int, overlap: float) -> list[tuple[int, int, int, int]]:
    step = max(1, int(size * (1 - overlap)))
    xs = list(range(0, max(1, w - size), step)) + [max(0, w - size)]
    ys = list(range(0, max(1, h - size), step)) + [max(0, h - size)]
    return sorted({(x, y, min(w, x + size), min(h, y + size)) for x in xs for y in ys})


def rot_back(poly: np.ndarray, rot: int, th: int, tw: int) -> np.ndarray:
    u, v = poly[:, 0], poly[:, 1]
    if rot == 90:                           # ROTATE_90_CLOCKWISE (x, y) -> (H-1-y, x)
        return np.stack([v, th - 1 - u], 1)
    if rot == 270:                          # ROTATE_90_COUNTERCLOCKWISE (x, y) -> (y, W-1-x)
        return np.stack([tw - 1 - v, u], 1)
    return poly


def _bbox(poly: np.ndarray) -> list[float]:
    return [float(poly[:, 0].min()), float(poly[:, 1].min()), float(poly[:, 0].max()), float(poly[:, 1].max())]


def _iou_contain(a, b) -> tuple[float, float]:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    aa, bb = (a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])
    return inter / max(1e-6, aa + bb - inter), inter / max(1e-6, min(aa, bb))


def _key(t: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(t).upper())


def merge_duplicates(items: list[dict], iou_thr: float = 0.5, contain_thr: float = 0.8) -> list[dict]:
    keep: list[dict] = []
    for it in sorted(items, key=lambda t: -t["confidence"]):
        dup = None
        for k, kept in enumerate(keep):
            iou, cont = _iou_contain(it["box"], kept["box"])
            if iou > iou_thr or cont > contain_thr:
                dup = k
                break
        if dup is None:
            keep.append(it)
        elif len(_key(it["text"])) > len(_key(keep[dup]["text"])) and _key(keep[dup]["text"]) in _key(it["text"]):
            keep[dup] = it                  # 'SIZE-HPSD-1400' -> 'SIZE-HPSD-140082-SPEC-HC-X'
    return keep


def read_sheet(img: np.ndarray) -> list[dict]:
    up = CFG["upscale"]
    big = cv2.resize(img, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC) if up != 1 else img
    h, w = big.shape[:2]
    items = []
    for x0, y0, x1, y1 in tiles(h, w, CFG["tile"], CFG["overlap"]):
        crop = big[y0:y1, x0:x1]
        srcs = [crop if r == 0 else cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE if r == 90 else cv2.ROTATE_90_COUNTERCLOCKWISE)
                for r in CFG["rotations"]]
        for rot, found in zip(CFG["rotations"], reader().read_many(srcs)):
            for poly, txt, conf in found:
                if conf < CFG["min_conf"]:
                    continue
                p = (rot_back(poly, rot, crop.shape[0], crop.shape[1]) + np.array([x0, y0], np.float32)) / up
                items.append({"text": txt, "confidence": round(conf, 4), "box": [round(v, 1) for v in _bbox(p)],
                              "poly": np.round(p, 1).tolist(), "rotation": rot})
    return merge_duplicates(items)


# ----------------------------------------------------------------- bubbles
_LETTERS_ONLY = re.compile(r"^[A-Z]{2,5}$")
_NUMBER_ONLY = re.compile(r"^(\d{2,6}|X{2,5})[A-Z]{0,2}$")
_STUCK = re.compile(r"^(\d{4,6}[A-Z])(\d{4,6}[A-Z])$")


_ONE_TAG = re.compile(r"^[A-Z]{1,5}-?\d{2,6}[A-Z]{0,2}$")   # P-201A, XV-211A, FT221


def _split_two_tags(it: dict) -> list[dict]:
    """'XV-211A P-201A' (two labels side by side read as one line) -> two items, the box cut at the space."""
    parts = it["text"].split()
    for k in range(1, len(parts)):
        a, b = " ".join(parts[:k]), " ".join(parts[k:])
        if _ONE_TAG.match(nlp.normalize(a)) and _ONE_TAG.match(nlp.normalize(b)):
            x1, y1, x2, y2 = it["box"]
            xm = x1 + (x2 - x1) * (len(a) + 0.5) / len(it["text"])
            return [{**it, "text": t, "box": [p, y1, q, y2], "poly": [[p, y1], [q, y1], [q, y2], [p, y2]],
                     "split_from": it["text"]} for t, (p, q) in ((a, (x1, xm)), (b, (xm, x2)))]
    return [it]


def split_stuck(items: list[dict]) -> list[dict]:
    """'14091A14091B' (two bubbles read as one) -> '14091A' + '14091B', each with half the box."""
    out = []
    for it in items:
        m = _STUCK.match(nlp.normalize(it["text"]))
        if not m:
            out.extend(_split_two_tags(it))
            continue
        x1, y1, x2, y2 = it["box"]
        xm = (x1 + x2) / 2
        for txt, (a, b) in ((m[1], (x1, xm)), (m[2], (xm, x2))):
            out.append({**it, "text": txt, "box": [a, y1, b, y2], "poly": [[a, y1], [b, y1], [b, y2], [a, y2]],
                        "split_from": it["text"]})
    return out


def merge_stacked_tags(items: list[dict]) -> list[dict]:
    """'TCV' over '1408' inside one bubble -> 'TCV 1408'."""
    used, out = set(), []
    nums = [j for j, it in enumerate(items) if _NUMBER_ONLY.match(nlp.normalize(it["text"]))]
    for i, it in enumerate(items):
        t = nlp.normalize(it["text"])
        if i in used or not _LETTERS_ONLY.match(t) or nlp.parse_isa_letters(t) is None:
            continue
        x1, y1, x2, y2 = it["box"]
        h, cx = y2 - y1, (x1 + x2) / 2
        best = None
        for j in nums:
            if j in used:
                continue
            b = items[j]["box"]
            dy, dx = (b[1] + b[3]) / 2 - (y1 + y2) / 2, abs((b[0] + b[2]) / 2 - cx)
            if 0 < dy <= 2.5 * h and dx <= 0.6 * max(x2 - x1, b[2] - b[0]) and (best is None or dy < best[0]):
                best = (dy, j)
        if best:
            j = best[1]
            b = items[j]["box"]
            box = [min(x1, b[0]), min(y1, b[1]), max(x2, b[2]), max(y2, b[3])]
            out.append({**it, "text": f"{t} {nlp.normalize(items[j]['text'])}", "box": box,
                        "poly": [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
                        "confidence": min(it["confidence"], items[j]["confidence"]),
                        "merged_from": [it["text"], items[j]["text"]]})
            used.update({i, j})
    return out + [it for k, it in enumerate(items) if k not in used]


def _join_lines(found) -> tuple[str, float]:
    found = sorted(found, key=lambda f: (f[0][:, 1].mean(), f[0][:, 0].mean()))
    lines: list[dict] = []
    for poly, txt, conf in found:
        cy, hgt = poly[:, 1].mean(), np.ptp(poly[:, 1])
        if lines and abs(cy - lines[-1]["cy"]) < 0.5 * hgt:
            lines[-1]["parts"].append((poly[:, 0].mean(), txt))
            lines[-1]["conf"] = min(lines[-1]["conf"], conf)
        else:
            lines.append({"cy": cy, "parts": [(poly[:, 0].mean(), txt)], "conf": conf})
    text = " ".join("".join(t for _, t in sorted(ln["parts"])) for ln in lines)
    return text, min((ln["conf"] for ln in lines), default=0.0)


def _center_in(it: dict, b, pad: float = 4) -> bool:
    cx, cy = (it["box"][0] + it["box"][2]) / 2, (it["box"][1] + it["box"][3]) / 2
    return b[0] - pad <= cx <= b[2] + pad and b[1] - pad <= cy <= b[3] + pad


def reread_bubbles(gray: np.ndarray, items: list[dict], bubbles: list[list[float]]) -> tuple[list[dict], int]:
    """Read again each bubble with no instrument tag inside; a tag the sheet pass read is never overwritten."""
    todo = [b for b in bubbles if not any(_center_in(it, b) and nlp.classify(it["text"])[0] == "instrument_tag"
                                          for it in items)]
    if not todo:
        return items, 0
    H, W = gray.shape
    crops = []
    for b in todo:
        p = CFG["bubble_pad"]
        x0, y0 = int(max(0, b[0] - p)), int(max(0, b[1] - p))
        x1, y1 = int(min(W, b[2] + p + 1)), int(min(H, b[3] + p + 1))
        c = cv2.resize(gray[y0:y1, x0:x1], None, fx=CFG["bubble_upscale"], fy=CFG["bubble_upscale"],
                       interpolation=cv2.INTER_CUBIC)
        c = cv2.copyMakeBorder(c, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
        crops.append(cv2.cvtColor(c, cv2.COLOR_GRAY2BGR))
    results = []
    for i in range(0, len(crops), 32):
        results += reader().read_many(crops[i:i + 32])
    n = 0
    for b, found in zip(todo, results):
        text, conf = _join_lines([f for f in found if f[2] >= CFG["min_conf"]])
        if nlp.classify(text)[0] != "instrument_tag":
            continue
        inside = [it for it in items if _center_in(it, b)]
        old = " | ".join(it["text"] for it in inside)
        if nlp.normalize(old) == nlp.normalize(text):
            continue
        items = [it for it in items if not _center_in(it, b)]
        items.append({"text": nlp.normalize(text), "confidence": round(conf, 4), "box": [round(v, 1) for v in b],
                      "poly": [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]], "rotation": 0,
                      "method": "bubble_reread", "replaced": old or None})
        n += 1
    return items, n


# ----------------------------------------------------------------- entry
def read_text(image: Path, gray: np.ndarray, symbols: list[dict], out_dir: Path, stem: str,
              use_cache: bool = False) -> list[dict]:
    """Every text on the sheet with what it means (category, parsed fields, layout); original pixel coordinates."""
    cache = out_dir / f"{stem}.ocr_raw.json"
    t0 = time.time()
    if use_cache and cache.exists():
        raw = json.loads(cache.read_text(encoding="utf-8"))
        raw["items"] = split_stuck(raw["items"])          # caches written before a split rule was added
    else:
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        if max(gray.shape) <= FAST_MAX_SIDE:
            CFG.update(FAST)
            log.info("ocr %s: fast profile (%s)", stem, FAST)
        sheet = read_sheet(img)
        bubbles = [s["box"] for s in symbols if s["class"] == "instrumentation"]
        items, n = reread_bubbles(gray, merge_stacked_tags(split_stuck(sheet)), bubbles)
        raw = {"items": items, "bubbles_reread": n, "seconds": round(time.time() - t0, 1), "config": CFG}
        cache.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    items = raw["items"]
    for i, it in enumerate(sorted(items, key=lambda t: (t["box"][1], t["box"][0]))):
        it["id"] = f"t{i}"
        it["category"], it["parsed"] = nlp.classify(it["text"])
        it["layout"] = nlp.layout_candidate(it["box"], it["text"], gray.shape)
        if it["category"] == "other" and it["layout"] == "border_grid":
            it["category"], it["parsed"] = "drawing_metadata", {"kind": "grid_label"}
    log.info("ocr %s: %d texts (%d bubbles re-read) in %.0f s", stem, len(items), raw.get("bubbles_reread", 0),
             time.time() - t0)
    return sorted(items, key=lambda t: int(t["id"][1:]))
