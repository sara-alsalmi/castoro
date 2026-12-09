"""Draw a graph.json over its drawing: pipes by confidence, symbols by type, open ends in red.

  python -m recognition.overlay <image> <graph.json> <out.png> [--ref <reference graph.json>]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

COLORS = {"pump": (0, 0, 220), "valve": (0, 160, 0), "tank": (200, 0, 200), "equipment": (200, 120, 0),
          "instrument": (0, 140, 255), "inlet_outlet": (120, 120, 0), "junction": (90, 90, 90), "boundary": (0, 0, 255)}


def draw(image: Path, graph: dict, ref: dict | None = None) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(image), np.uint8), cv2.IMREAD_COLOR)
    out = cv2.addWeighted(img, 0.35, np.full_like(img, 255), 0.65, 0)
    if ref:
        for e in ref["edges"]:
            pl = np.array(e["props"]["polyline_px"]["value"], np.int32)
            cv2.polylines(out, [pl], False, (200, 200, 200), 6)
    for e in graph["edges"]:
        pl = np.array(e["props"]["polyline_px"]["value"], np.int32)
        c = e["props"]["polyline_px"].get("confidence", 1.0)
        col = (40, 40, 40) if c >= 0.7 else (0, 160, 255)
        cv2.polylines(out, [pl], False, col, 2)
    for n in graph["nodes"]:
        x0, y0, x1, y1 = (int(v) for v in n["bbox_px"])
        col = COLORS.get(n["type"], (0, 0, 0))
        if n["type"] == "boundary":
            cv2.circle(out, ((x0 + x1) // 2, (y0 + y1) // 2), 7, col, 2)
        elif n["type"] == "junction":
            cv2.circle(out, ((x0 + x1) // 2, (y0 + y1) // 2), 3, col, -1)
        else:
            cv2.rectangle(out, (x0, y0), (x1, y1), col, 2)
            tag = n["tag"]["value"]
            if tag:
                cv2.putText(out, str(tag), (x0, y0 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("image", type=Path)
    ap.add_argument("graph", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--ref", type=Path)
    a = ap.parse_args()
    ref = json.loads(a.ref.read_text()) if a.ref else None
    cv2.imwrite(str(a.out), draw(a.image, json.loads(a.graph.read_text()), ref))


if __name__ == "__main__":
    main()
