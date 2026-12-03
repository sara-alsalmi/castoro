"""Draw a graph.json on top of its sheet image (debug / report figure).

Usage: python plot_graph.py <graph.json> -o out.png [--pad 40] [--scale 2]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
COLORS = {"pump": (0, 150, 70), "valve": (220, 40, 40), "instrument": (240, 140, 0),
          "junction": (120, 120, 120), "boundary": (40, 110, 255), "equipment": (130, 60, 200),
          "tank": (130, 60, 200), "inlet_outlet": (40, 110, 255)}


def arrow_head(d: ImageDraw.ImageDraw, p, q, color, size=9) -> None:
    """Small filled arrow head at the middle of segment p->q."""
    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
    ux, uy = dx / n, dy / n
    tip = (mx + ux * size, my + uy * size)
    left = (mx - uy * size * 0.6, my + ux * size * 0.6)
    right = (mx + uy * size * 0.6, my - ux * size * 0.6)
    d.polygon([tip, left, right], fill=color)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("graph", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--pad", type=int, default=40)
    ap.add_argument("--scale", type=float, default=2.0)
    args = ap.parse_args()
    g = json.loads(args.graph.read_text())

    img = Image.open(ROOT / g["sheet"]["image"]).convert("RGB")
    img = Image.blend(img, Image.new("RGB", img.size, "white"), 0.55)  # fade the drawing
    s = args.scale
    sec = g["sheet"]["section_px"] or [0, 0, img.width, img.height]
    box = [max(sec[0] - args.pad, 0), max(sec[1] - args.pad, 0),
           min(sec[2] + args.pad, img.width), min(sec[3] + args.pad, img.height)]
    img = img.crop(box).resize((int((box[2] - box[0]) * s), int((box[3] - box[1]) * s)))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=13)
    tf = lambda p: ((p[0] - box[0]) * s, (p[1] - box[1]) * s)

    for e in g["edges"]:
        poly = [tf(p) for p in e["props"]["polyline_px"]["value"]]
        tap = e["props"]["role"]["value"] == "instrument_tap"
        color = (240, 140, 0) if tap else (20, 140, 200) if e["props"]["flow"]["value"] == "forward" else (150, 150, 150)
        d.line(poly, fill=color, width=2 if tap else 4, joint="curve")
        if not tap and e["props"]["flow"]["value"] == "forward":
            seg = max(zip(poly, poly[1:]), key=lambda pq: abs(pq[1][0] - pq[0][0]) + abs(pq[1][1] - pq[0][1]))
            arrow_head(d, *seg, color)
    for n in g["nodes"]:
        c = COLORS.get(n["type"], (0, 0, 0))
        x0, y0 = tf(n["bbox_px"][:2])
        x1, y1 = tf(n["bbox_px"][2:])
        if n["type"] in ("junction", "boundary"):
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=c)
        else:
            d.rectangle([x0, y0, x1, y1], outline=c, width=3)
        for p in n["ports"]:
            px, py = tf(p["pos_px"])
            d.rectangle([px - 3, py - 3, px + 3, py + 3], fill=(0, 0, 0))
        label = n["tag"]["value"] or (n["id"] if n["type"] not in ("junction",) else "")
        sub = n["subtype"]["value"] if n["subtype"]["value"] not in ("unknown", "tee") else ""
        if label or sub:
            d.text((x0, y0 - 30), f"{label}\n{sub}".strip(), fill=c, font=font)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    img.save(args.out)


if __name__ == "__main__":
    main()
