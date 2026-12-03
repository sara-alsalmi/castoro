"""OCR + rule-based NLP + linking on the Complete OPEN100 sheets.

Outputs (<out_root>/<run_name>/): ocr_raw/ (cached OCR per sheet), sheets/<id>.json,
overlays/<id>.png, review.csv (3 sheets, manual check), summary.json,
scores.json (once review.csv is filled), takween_ocr_results.zip.
Re-running with an existing ocr_raw/ skips OCR (re-parse, re-link, re-score only).

Usage:
    python ocr_nlp/src/run_ocr_nlp.py [--run-name v1] [--sheets 0 1] [--device gpu:0]
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import time
from pathlib import Path

import cv2
import numpy as np
from tqdm import tqdm

from link import link_items, load_sheet_graph
from ocr import Reader, ocr_sheet
from parse import classify, merge_stacked_tags
from score import overlay, score_review, summary, write_json, write_review, zip_dir

log = logging.getLogger("ocr_nlp")

DEFAULTS = {
    "data": "data/PID2Graph/Complete/PID2Graph OPEN100",
    "out_root": "outputs/ocr_nlp", "run_name": "v1", "sheets": None,
    "device": None, "cpu_threads": 8,
    "upscale": 2.0, "tile": 1500, "overlap": 0.2, "min_conf": 0.5, "max_tiles": 0,
    "tag_max_dist": 40.0, "line_max_dist": 60.0, "review_sheets": 3, "seed": 42,
}


def read_bgr(path: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise IOError(path)
    return img


def run(cfg: dict) -> Path:
    """Run OCR (cached) -> parse -> link -> outputs. Returns the run directory."""
    c = {**DEFAULTS, **cfg}
    data, run_dir = Path(c["data"]), Path(c["out_root"]) / c["run_name"]
    run_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(run_dir / "run.log")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(fh)
    for noisy in ("ppocr", "paddlex", "paddle", "httpx", "httpx2", "huggingface_hub", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    write_json({k: (str(v) if isinstance(v, Path) else v) for k, v in c.items()}, run_dir / "config.json")

    sheets = sorted((p.stem for p in data.glob("*.png")), key=int)
    if c["sheets"]:
        sheets = [s for s in sheets if s in {str(x) for x in c["sheets"]}]
    reader = None
    by_sheet: dict[str, list[dict]] = {}
    timings = {}
    for s in tqdm(sheets, desc="sheets"):
        img = read_bgr(data / f"{s}.png")
        raw_path = run_dir / "ocr_raw" / f"{s}.json"
        if raw_path.exists():
            raw = json.loads(raw_path.read_text(encoding="utf-8"))
        else:
            reader = reader or Reader(device=c["device"], cpu_threads=c["cpu_threads"])
            t0 = time.time()
            texts = ocr_sheet(reader, img, c["tile"], c["overlap"], c["upscale"], min_conf=c["min_conf"],
                              max_tiles=c["max_tiles"])
            timings[s] = round(time.time() - t0, 1)
            raw = [t.to_dict() for t in texts]
            write_json(raw, raw_path)
            log.info("sheet %s: %d texts in %.0f s", s, len(raw), timings[s])
        items = []
        for i, r in enumerate(merge_stacked_tags(raw)):
            cat, parsed = classify(r["text"])
            items.append({"id": i, **r, "category": cat, "parsed": parsed})
        link_items(items, load_sheet_graph(data / f"{s}.graphml"), c["tag_max_dist"], c["line_max_dist"])
        by_sheet[s] = items
        write_json(items, run_dir / "sheets" / f"{s}.json")
        (run_dir / "overlays").mkdir(exist_ok=True)
        cv2.imwrite(str(run_dir / "overlays" / f"{s}.png"), overlay(img, items))

    review = sorted(random.Random(c["seed"]).sample(sheets, min(c["review_sheets"], len(sheets))), key=int)
    n = write_review(by_sheet, review, run_dir / "review.csv")
    log.info("review.csv: %s", f"{n} rows for sheets {review}" if n >= 0 else "exists, kept (manual edits)")
    summ = summary(by_sheet) | {"ocr_seconds_per_sheet": timings, "review_sheets": review}
    write_json(summ, run_dir / "summary.json")
    scores = score_review(run_dir / "review.csv")
    if scores:
        write_json(scores, run_dir / "scores.json")
    log.info("summary: %s", json.dumps({k: v for k, v in summ.items() if k != "per_sheet"}))
    log.info("scores: %s", json.dumps(scores) if scores else "review.csv not filled yet")
    log.info("zip: %s", zip_dir(run_dir))
    logging.getLogger().removeHandler(fh)
    return run_dir


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for k, v in DEFAULTS.items():
        if k == "sheets":
            ap.add_argument("--sheets", nargs="*")
        else:
            ap.add_argument(f"--{k.replace('_', '-')}", type=type(v) if v is not None else str, default=v)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run(vars(ap.parse_args()))


if __name__ == "__main__":
    main()
