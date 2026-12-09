"""Run recognition on one image: models -> rules -> tracing -> (text) -> graph.json.

  recognition/.venv/Scripts/python.exe -m recognition.run <image> --out outputs/recognition/<run> [--sheet-id ID]
  ... --from-cache   reuse <stem>.vision.* in --out (skips the models; for working on the later stages)

Writes <stem>.graph.json (graph.schema.json) and <stem>.text.json (every text read and what it means).
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from . import rules, to_graph, vision
from .trace import trace

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = ROOT / "recognition" / "weights"
YOLO_W = WEIGHTS / "yolo_final_all9.pt"
UNET_W = WEIGHTS / "structure_unet_v3_all12.pt"
log = logging.getLogger("recognition.run")


def recognize(image: Path, out_dir: Path, sheet_id: str | None = None, from_cache: bool = False,
              with_text: bool = True, image_rel: str | None = None) -> dict:
    stem = image.stem
    t0 = time.time()
    v = vision.load(out_dir, stem) if from_cache else vision.run_vision(image, YOLO_W, UNET_W)
    if not from_cache:
        vision.save(v, out_dir, stem)
    area = rules.drawing_area(v.line_label, v.scale, v.size)
    symbols, points, rep = rules.apply(v.symbols, v.points, area)
    tr = trace(v.line_label, v.line_prob, symbols, v.scale, area)
    gray = vision.read_gray(image)
    texts = None
    if with_text:
        from . import ocr
        texts = ocr.read_text(image, gray, symbols, out_dir, stem, use_cache=from_cache)
    extra = {"models": {"symbols": YOLO_W.name, "lines": UNET_W.name},
             "timings_s": {**v.timings, "total": round(time.time() - t0, 1)},
             "rules": rep, "trace": tr.stats, "drawing_area_px": rep["area_px"]}
    graph, stats = to_graph.build(tr.graph, gray, v.line_prob, v.scale, sheet_id or stem, image_rel, extra)
    if texts is not None:
        from . import text_link
        text_link.apply_to_graph(graph, texts)
        (out_dir / f"{stem}.text.json").write_text(json.dumps(texts, ensure_ascii=False, indent=1), encoding="utf-8")
    graph["recognition"]["converter"] = stats
    (out_dir / f"{stem}.graph.json").write_text(json.dumps(graph, indent=1), encoding="utf-8")
    log.info("%s: %d nodes, %d edges in %.0f s", stem, len(graph["nodes"]), len(graph["edges"]), time.time() - t0)
    return graph


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("ppocr", "paddlex", "paddle", "httpx", "urllib3", "ultralytics"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sheet-id")
    ap.add_argument("--from-cache", action="store_true")
    ap.add_argument("--no-text", action="store_true")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for img in a.images:
        recognize(img, a.out, a.sheet_id, a.from_cache, not a.no_text)


if __name__ == "__main__":
    main()
