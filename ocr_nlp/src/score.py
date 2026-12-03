"""Outputs and evaluation for OCR + NLP: overlays, review CSV, scoring, summary, zip."""
from __future__ import annotations

import csv
import json
import zipfile
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

COLORS = {"instrument_tag": (255, 0, 0), "line_number": (0, 140, 255), "other": (150, 150, 150)}  # BGR
REVIEW_FIELDS = ["sheet", "id", "text", "category", "prediction", "ocr_correct", "parse_correct"]


def overlay(img_bgr: np.ndarray, items: list[dict]) -> np.ndarray:
    """Text boxes coloured by category; link lines to the linked symbol box / pipe segment."""
    out = cv2.addWeighted(img_bgr, 0.6, np.full_like(img_bgr, 255), 0.4, 0)
    for it in items:
        c = COLORS[it["category"]]
        poly = np.array(it["poly"], np.int32)
        cv2.polylines(out, [poly], True, c, 2)
        lk = it.get("link")
        if not lk:
            continue
        x1, y1, x2, y2 = it["box"]
        tc = (int((x1 + x2) / 2), int((y1 + y2) / 2))
        if lk["type"] == "symbol":
            b = [int(v) for v in lk["box"]]
            cv2.rectangle(out, (b[0], b[1]), (b[2], b[3]), (0, 160, 0), 2)
            cv2.line(out, tc, ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2), (0, 160, 0), 2)
        else:
            p, q = np.array(lk["p1"]), np.array(lk["p2"])
            cv2.line(out, tuple(p.astype(int)), tuple(q.astype(int)), (255, 0, 255), 3)
            ab = q - p
            t = 0.0 if not ab.any() else float(np.clip(np.dot(np.array(tc) - p, ab) / np.dot(ab, ab), 0, 1))
            cv2.line(out, tc, tuple((p + t * ab).astype(int)), (255, 0, 255), 1)
    for i, (k, c) in enumerate(list(COLORS.items()) + [("link->symbol", (0, 160, 0)), ("link->pipe", (255, 0, 255))]):
        cv2.putText(out, k, (10, 25 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, c, 2)
    return out


def prediction_str(it: dict) -> str:
    if it["category"] == "other":
        return "other"
    p = it["parsed"]
    if it["category"] == "instrument_tag":
        return f"tag {p['letters']}|{p['number']}|{p['suffix']} = {p['variable']} / {p['function']}"
    return f"line size_in={p['size_in']} service={p['service']} number={p['number']} spec={p['spec']}"


def write_review(by_sheet: dict[str, list[dict]], sheets: list[str], path: Path) -> int:
    """review.csv for manual checking: fill ocr_correct / parse_correct with 1 or 0."""
    rows = [{"sheet": s, "id": it["id"], "text": it["text"], "category": it["category"],
             "prediction": prediction_str(it), "ocr_correct": "", "parse_correct": ""}
            for s in sheets for it in by_sheet[s]]
    if path.exists():  # never overwrite manual work
        return -1
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, REVIEW_FIELDS)
        w.writeheader(); w.writerows(rows)
    return len(rows)


def score_review(path: Path) -> dict | None:
    """OCR precision = share of reviewed texts read correctly; parsing accuracy = share of
    correctly read texts whose category + parse is correct. None if nothing filled in."""
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    ocr = [r for r in rows if r["ocr_correct"].strip() in ("0", "1")]
    if not ocr:
        return None
    good = [r for r in ocr if r["ocr_correct"].strip() == "1"]
    parse = [r for r in good if r["parse_correct"].strip() in ("0", "1")]
    by_cat = Counter(r["category"] for r in parse)
    ok_cat = Counter(r["category"] for r in parse if r["parse_correct"].strip() == "1")
    return {"reviewed": len(ocr), "ocr_precision": len(good) / len(ocr),
            "parse_reviewed": len(parse),
            "parsing_accuracy": (sum(ok_cat.values()) / len(parse)) if parse else None,
            "parsing_accuracy_per_category": {k: ok_cat[k] / v for k, v in by_cat.items()}}


def summary(by_sheet: dict[str, list[dict]]) -> dict:
    per_sheet, cats = {}, Counter()
    n = parsed = linked = 0
    for s, items in by_sheet.items():
        c = Counter(it["category"] for it in items)
        p = sum(1 for it in items if it["category"] != "other")
        lk = sum(1 for it in items if it.get("link"))
        per_sheet[s] = {"texts": len(items), **dict(c), "parsed": p, "linked": lk}
        cats.update(c); n += len(items); parsed += p; linked += lk
    return {"texts_total": n, "category_counts": dict(cats),
            "pct_parsed": 100 * parsed / n if n else None,          # tag or line number
            "pct_linked_of_parsed": 100 * linked / parsed if parsed else None,
            "per_sheet": per_sheet}


def zip_dir(run_dir: Path, name: str = "takween_ocr_results.zip") -> Path:
    dst = run_dir / name
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(run_dir.rglob("*")):
            if p.is_file() and p != dst:
                z.write(p, p.relative_to(run_dir))
    return dst


def write_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
