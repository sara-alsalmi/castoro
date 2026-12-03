"""Ground-truth masks for the structure U-Net from PID2Graph tile GraphML.

lines   : uint8 {0 bg, 1 solid, 2 non-solid}; each edge a straight segment between node
          centres, thickness 3 px, clipped at incident symbol boxes (ends on the box
          boundary), border_node endpoints snapped to the tile border.
points  : uint8 Gaussian heatmap (sigma 3 px, x255) at connector/crossing centres.
symbols : uint8 {0, 1} filled boxes of symbol labels (incl. pump).

CLI:
    python vision/structure_unet/src/masks.py --config vision/structure_unet/configs/default.yaml
"""
from __future__ import annotations

import argparse
import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import yaml
from tqdm import tqdm

from graphml import Edge, Node, parse_graphml, read_image, stroke_thickness, write_png

log = logging.getLogger("masks")
LINE_CLASS = {"solid": 1, "non-solid": 2}


@dataclass
class MaskConfig:
    line_thickness: int = 3
    point_sigma: float = 3.0
    point_labels: tuple[str, ...] = ("connector", "crossing")
    symbol_labels: tuple[str, ...] = ("valve", "instrumentation", "general", "tank",
                                      "arrow", "inlet/outlet", "pump")
    clip_at_symbols: bool = True
    extend_border_nodes: bool = True
    border_snap_px: float = 30.0

    @classmethod
    def from_dict(cls, d: dict, subset: str | None = None) -> "MaskConfig":
        """Build from the yaml `masks` section; line_thickness may be a per-subset dict."""
        f = {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in cls.__dataclass_fields__}
        lt = f.get("line_thickness")
        if isinstance(lt, dict):
            f["line_thickness"] = int(lt.get(subset, lt.get("default", 3)))
        return cls(**f)


def _exit_t(p: np.ndarray, q: np.ndarray, box: tuple[float, float, float, float]) -> float | None:
    """Parameter t in [0,1] where segment p->q (p inside box) leaves the box; None if q also inside."""
    x1, y1, x2, y2 = box
    d = q - p
    t = 1.0
    for pi, di, lo, hi in ((p[0], d[0], x1, x2), (p[1], d[1], y1, y2)):
        if di > 0:
            t = min(t, (hi - pi) / di)
        elif di < 0:
            t = min(t, (lo - pi) / di)
    inside_q = x1 <= q[0] <= x2 and y1 <= q[1] <= y2
    return None if inside_q else max(0.0, t)


def _inside(pt: np.ndarray, box: tuple[float, float, float, float]) -> bool:
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def edge_segment(nodes: dict[str, Node], e: Edge, shape: tuple[int, int],
                 cfg: MaskConfig) -> tuple[np.ndarray, np.ndarray] | None:
    """Return (p1, p2) for drawing, after symbol clipping and border snapping; None if empty."""
    h, w = shape
    a, b = nodes[e.u], nodes[e.v]
    p, q = np.array(a.center, float), np.array(b.center, float)
    if cfg.clip_at_symbols:
        # clip each symbol end at its own box: endpoint moves to where the segment exits it
        if a.label in cfg.symbol_labels and _inside(p, a.box):
            t = _exit_t(p, q, a.box)
            if t is None:
                return None
            p = p + t * (q - p)
        if b.label in cfg.symbol_labels and _inside(q, b.box):
            t = _exit_t(q, p, b.box)
            if t is None:
                return None
            q = q + t * (p - q)
    if cfg.extend_border_nodes:
        for node, pt in ((a, p), (b, q)):
            if node.label != "border_node":
                continue
            dists = {"l": pt[0], "r": w - 1 - pt[0], "t": pt[1], "b": h - 1 - pt[1]}
            side, dist = min(dists.items(), key=lambda kv: kv[1])
            if dist <= cfg.border_snap_px:
                if side == "l": pt[0] = 0
                elif side == "r": pt[0] = w - 1
                elif side == "t": pt[1] = 0
                else: pt[1] = h - 1
    return p, q


@dataclass
class TileGeometry:
    """GT primitives in TILE coordinates (after symbol clipping and border snapping)."""
    segments: list[tuple[np.ndarray, np.ndarray, int]]  # (p1, p2, class 1|2), solid first
    points: np.ndarray                                  # (N, 2) x, y
    boxes: np.ndarray                                   # (M, 4) x1, y1, x2, y2
    box_labels: list[str]


def tile_geometry(nodes: dict[str, Node], edges: list[Edge], shape: tuple[int, int],
                  cfg: MaskConfig) -> TileGeometry:
    segs = []
    for e in sorted(edges, key=lambda e: LINE_CLASS.get(e.label, 1)):  # non-solid drawn last
        seg = edge_segment(nodes, e, shape, cfg)
        if seg is not None:
            segs.append((seg[0], seg[1], LINE_CLASS.get(e.label, 1)))
    pts = np.array([n.center for n in nodes.values() if n.label in cfg.point_labels], np.float64).reshape(-1, 2)
    sym = [n for n in nodes.values() if n.label in cfg.symbol_labels]
    boxes = np.array([n.box for n in sym], np.float64).reshape(-1, 4)
    return TileGeometry(segs, pts, boxes, [n.label for n in sym])


def render_masks(geom: TileGeometry, out_shape: tuple[int, int], cfg: MaskConfig,
                 scale: float = 1.0, offset: tuple[float, float] = (0.0, 0.0)) -> dict[str, np.ndarray]:
    """Render masks at out_shape for the transform  out = scale * (tile - offset).

    Line thickness scales with `scale` (>= 1 px). Point centres are rounded to the
    nearest output pixel so every heatmap peak is exactly 1.0 (sigma in output px).
    """
    h, w = out_shape
    ox, oy = offset

    def tf(pt: np.ndarray) -> tuple[int, int]:
        return int(round(scale * (pt[0] - ox))), int(round(scale * (pt[1] - oy)))

    lines = np.zeros((h, w), np.uint8)
    thick = max(1, int(round(cfg.line_thickness * scale)))
    for p, q, c in geom.segments:
        cv2.line(lines, tf(p), tf(q), c, thick, cv2.LINE_8)

    points = np.zeros((h, w), np.float32)
    r = int(np.ceil(3 * cfg.point_sigma))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    g = np.exp(-(xx ** 2 + yy ** 2) / (2 * cfg.point_sigma ** 2)).astype(np.float32)
    for pt in geom.points:
        ix, iy = tf(pt)
        x0c, y0c, x1c, y1c = max(0, ix - r), max(0, iy - r), min(w, ix + r + 1), min(h, iy + r + 1)
        if x0c >= x1c or y0c >= y1c:
            continue
        sub = g[y0c - (iy - r):y1c - (iy - r), x0c - (ix - r):x1c - (ix - r)]
        np.maximum(points[y0c:y1c, x0c:x1c], sub, out=points[y0c:y1c, x0c:x1c])

    symbols = np.zeros((h, w), np.uint8)
    for b in geom.boxes:
        x1, y1 = tf(b[:2]); x2, y2 = tf(b[2:])
        symbols[max(0, y1):min(h, y2 + 1), max(0, x1):min(w, x2 + 1)] = 1
    return {"lines": lines, "points": points, "symbols": symbols}


def make_masks(nodes: dict[str, Node], edges: list[Edge], shape: tuple[int, int],
               cfg: MaskConfig) -> dict[str, np.ndarray]:
    """Full-tile masks (QA / evaluation): lines uint8, points uint8 (x255), symbols uint8."""
    m = render_masks(tile_geometry(nodes, edges, shape, cfg), shape, cfg)
    m["points"] = np.round(m["points"] * 255).astype(np.uint8)
    return m


def qa_overlay(img: np.ndarray, m: dict[str, np.ndarray]) -> np.ndarray:
    """Image with symbols (blue tint), solid (green), non-solid (magenta), points (red)."""
    out = cv2.addWeighted(img, 0.55, np.full_like(img, 255), 0.45, 0)
    sym = m["symbols"].astype(bool)
    out[sym] = (0.6 * out[sym] + 0.4 * np.array([255, 160, 0])).astype(np.uint8)
    out[m["lines"] == 1] = (0, 170, 0)
    out[m["lines"] == 2] = (255, 0, 255)
    pts = m["points"].astype(np.float32)[..., None] / 255.0
    out = (out * (1 - pts) + np.array([0, 0, 255]) * pts).astype(np.uint8)
    for i, (name, c) in enumerate((("symbols", (255, 160, 0)), ("solid", (0, 170, 0)),
                                   ("non-solid", (255, 0, 255)), ("points", (0, 0, 255)))):
        cv2.putText(out, name, (10, 30 + 28 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, c, 2)
    return out


def line_pixels_in_symbols(m: dict[str, np.ndarray], erode: int = 2) -> tuple[int, int]:
    """(# line pixels strictly inside symbol boxes, # line pixels). Boxes eroded to ignore the boundary."""
    inner = cv2.erode(m["symbols"], np.ones((2 * erode + 1, 2 * erode + 1), np.uint8))
    line = m["lines"] > 0
    return int((line & (inner > 0)).sum()), int(line.sum())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("vision/structure_unet/configs/default.yaml"))
    ap.add_argument("--qa-out", type=Path, default=Path("outputs/structure_unet/masks_qa"))
    ap.add_argument("--qa-per-subset", type=int, default=2)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg_all = yaml.safe_load(args.config.read_text())
    root = Path(cfg_all["data"]["root"])
    out_dir = Path(cfg_all["masks"]["qa_dir"])
    rng = random.Random(cfg_all["seed"])
    subsets = [*cfg_all["data"]["train_subsets"], cfg_all["data"]["test_subset"]]

    report: dict[str, dict] = {}
    for subset in subsets:
        cfg = MaskConfig.from_dict(cfg_all["masks"], subset)
        tiles = sorted((root / "Patched" / subset).glob("*/*.graphml"))
        inside = total = 0
        inside_noclip = total_noclip = 0
        thick: list[int] = []
        noclip = MaskConfig(**{**cfg.__dict__, "clip_at_symbols": False})
        for gp in tqdm(tiles, desc=subset, unit="tile", leave=False):
            nodes, edges = parse_graphml(gp)
            gray = read_image(gp.with_suffix(".png"), cv2.IMREAD_GRAYSCALE)
            m = make_masks(nodes, edges, gray.shape, cfg)
            rel = gp.relative_to(root / "Patched").with_suffix("")
            for k, v in m.items():
                write_png(out_dir / f"{rel}_{k}.png", v)
            a, b = line_pixels_in_symbols(m); inside += a; total += b
            a, b = line_pixels_in_symbols(make_masks(nodes, edges, gray.shape, noclip))
            inside_noclip += a; total_noclip += b
            thick += stroke_thickness(gray, nodes, edges)
        report[subset] = {
            "tiles": len(tiles), "line_thickness_px": cfg.line_thickness,
            "stroke_thickness_median_px": float(np.median(thick)) if thick else None,
            "stroke_samples": len(thick),
            "line_px_inside_symbols_pct": round(100 * inside / max(total, 1), 2),
            "line_px_inside_symbols_pct_without_clipping": round(100 * inside_noclip / max(total_noclip, 1), 2),
        }
        log.info("%s: %s", subset, report[subset])
        # QA on informative tiles: random among tiles with an above-median edge count
        n_edges = {gp: len(parse_graphml(gp)[1]) for gp in tiles}
        med = float(np.median(list(n_edges.values()))) if n_edges else 0.0
        dense = [gp for gp in tiles if n_edges[gp] > med] or tiles
        for gp in rng.sample(dense, min(args.qa_per_subset, len(dense))):
            img = read_image(gp.with_suffix(".png"))
            nodes, edges = parse_graphml(gp)
            ov = qa_overlay(img, make_masks(nodes, edges, img.shape[:2], cfg))
            tag = subset.replace(" ", "_")
            write_png(args.qa_out / f"qa_{tag}_{gp.parent.name}_{gp.stem}.png", ov)
    args.qa_out.mkdir(parents=True, exist_ok=True)
    (args.qa_out / "masks_report.json").write_text(json.dumps(report, indent=2))
    log.info("masks -> %s | QA -> %s", out_dir, args.qa_out)


if __name__ == "__main__":
    main()
