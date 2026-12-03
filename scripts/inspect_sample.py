"""Inspect the local PID2Graph sample: label counts, image sizes, overlays, tile offsets.

Usage:
    python scripts/inspect_sample.py [--data data/PID2Graph] [--out outputs/inspection]
"""
from __future__ import annotations

import argparse
import json
import logging
import random
from collections import Counter
from pathlib import Path

import cv2
import networkx as nx
import numpy as np
from tqdm import tqdm

log = logging.getLogger("inspect_sample")

COLORS = {  # BGR
    "valve": (0, 0, 255), "instrumentation": (255, 0, 0), "general": (0, 160, 0),
    "tank": (0, 140, 255), "arrow": (200, 0, 200), "inlet/outlet": (160, 160, 0),
    "connector": (0, 200, 255), "crossing": (120, 120, 120), "background": (200, 200, 200),
}
EDGE_COLORS = {"solid": (0, 180, 0), "non-solid": (255, 0, 255)}


def read_image(path: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise IOError(f"cannot read {path}")
    return img


def read_graph(path: Path) -> nx.Graph:
    g = nx.read_graphml(path)
    for _, d in g.nodes(data=True):
        for k in ("xmin", "ymin", "xmax", "ymax"):
            d[k] = float(d[k])
    return g


def box_center(d: dict) -> tuple[int, int]:
    return int(round((d["xmin"] + d["xmax"]) / 2)), int(round((d["ymin"] + d["ymax"]) / 2))


def draw_overlay(img: np.ndarray, g: nx.Graph) -> np.ndarray:
    out = cv2.addWeighted(img, 0.6, np.full_like(img, 255), 0.4, 0)
    t = max(2, img.shape[1] // 750)
    for u, v, d in g.edges(data=True):
        cv2.line(out, box_center(g.nodes[u]), box_center(g.nodes[v]),
                 EDGE_COLORS.get(d.get("edge_label"), (0, 0, 0)), t)
    for _, d in g.nodes(data=True):
        c = COLORS.get(d.get("label"), (0, 0, 0))
        cv2.rectangle(out, (int(d["xmin"]), int(d["ymin"])), (int(d["xmax"]), int(d["ymax"])), c, t)
    y = 30
    for name, c in {**COLORS, **{f"edge:{k}": v for k, v in EDGE_COLORS.items()}}.items():
        cv2.putText(out, name, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, c, 2)
        y += 26
    return out


def tile_paths(data: Path, subset: str) -> list[Path]:
    return sorted((data / "Patched" / subset).glob("*/*.graphml"))


def check_shift_order(data: Path, n: int = 5) -> dict:
    """Compare OPEN100 tiles against crops of the full sheet for (x,y) vs (y,x) offset order."""
    results = {"xy": [], "yx": []}
    tiles = tile_paths(data, "PID2Graph OPEN100")[:n]
    for gp in tiles:
        diag, idx = gp.parent.name, int(gp.stem)
        full = data / "Complete" / "PID2Graph OPEN100" / f"{diag}.png"
        sh_path = gp.parent / f"{diag}_xy_shifts.npy"
        if not (full.exists() and sh_path.exists()):
            continue
        shifts = {int(i): s for i, s in np.load(sh_path, allow_pickle=True)}
        a, b = shifts[idx]
        tile = cv2.cvtColor(read_image(gp.with_suffix(".png")), cv2.COLOR_BGR2GRAY).astype(np.float32)
        sheet = cv2.cvtColor(read_image(full), cv2.COLOR_BGR2GRAY).astype(np.float32)
        h, w = tile.shape
        for order, (x, y) in (("xy", (a, b)), ("yx", (b, a))):
            crop = sheet[y:y + h, x:x + w]
            if crop.shape != tile.shape:  # tile may be padded at sheet border
                ch, cw = crop.shape
                crop, t = crop, tile[:ch, :cw]
            else:
                t = tile
            results[order].append(float(np.abs(crop - t).mean()) if crop.size else float("nan"))
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=Path("data/PID2Graph"))
    ap.add_argument("--out", type=Path, default=Path("outputs/inspection"))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    synth = tile_paths(args.data, "PID2Graph Synthetic")
    open_t = tile_paths(args.data, "PID2Graph OPEN100")
    complete = sorted((args.data / "Complete" / "PID2Graph OPEN100").glob("*.graphml"))
    log.info("sample: synth tiles=%d, OPEN100 tiles=%d, OPEN100 complete sheets=%d",
             len(synth), len(open_t), len(complete))

    # 1) Per-file label counts for 5 GraphML files (3 synth tiles, 1 OPEN100 tile, 1 full sheet)
    five = rng.sample(synth, 3) + rng.sample(open_t, 1) + complete[:1]
    per_file = {}
    for gp in five:
        g = read_graph(gp)
        nodes = Counter(d.get("label") for _, d in g.nodes(data=True))
        edges = Counter(d.get("edge_label") for _, _, d in g.edges(data=True))
        rel = gp.relative_to(args.data).as_posix()
        per_file[rel] = {"nodes": dict(nodes.most_common()), "edges": dict(edges.most_common())}
        log.info("%s\n  nodes=%s\n  edges=%s", rel, dict(nodes.most_common()), dict(edges.most_common()))

    # 2) Aggregate counts + image sizes per subset
    summary = {}
    for name, paths in (("synthetic_tiles", synth), ("open100_tiles", open_t), ("open100_complete", complete)):
        nodes, edges, sizes, attrs = Counter(), Counter(), Counter(), Counter()
        n_nodes = n_edges = 0
        for gp in tqdm(paths, desc=name, leave=False):
            g = read_graph(gp)
            nodes.update(d.get("label") for _, d in g.nodes(data=True))
            edges.update(d.get("edge_label") for _, _, d in g.edges(data=True))
            attrs.update(k for _, _, d in g.edges(data=True) for k in d)
            n_nodes += g.number_of_nodes(); n_edges += g.number_of_edges()
            img = cv2.imread(str(gp.with_suffix(".png")), cv2.IMREAD_UNCHANGED)
            sizes[f"{img.shape[1]}x{img.shape[0]}x{img.shape[2] if img.ndim == 3 else 1}"] += 1
        summary[name] = {"files": len(paths), "nodes_total": n_nodes, "edges_total": n_edges,
                         "node_labels": dict(nodes.most_common()), "edge_labels": dict(edges.most_common()),
                         "edge_attr_keys": dict(attrs), "image_sizes_WxHxC": dict(sizes.most_common())}
        log.info("[%s] %s", name, json.dumps(summary[name]))

    # 3) Tile offset order check
    shift_check = check_shift_order(args.data)
    log.info("xy_shifts order check (mean abs pixel diff, lower=match): %s", shift_check)

    # 4) Overlays: 2 synth tiles (prefer ones with non-solid edges) + 1 OPEN100 tile
    def has_nonsolid(gp: Path) -> bool:
        return any(d.get("edge_label") == "non-solid" for _, _, d in read_graph(gp).edges(data=True))
    ns = [p for p in synth if has_nonsolid(p)]
    picks = (rng.sample(ns, 1) if ns else []) + rng.sample(synth, 1) + rng.sample(open_t, 1)
    for i, gp in enumerate(picks):
        ov = draw_overlay(read_image(gp.with_suffix(".png")), read_graph(gp))
        tag = gp.parent.parent.name.replace(" ", "_")
        dst = args.out / f"overlay_{i}_{tag}_{gp.parent.name}_{gp.stem}.png"
        cv2.imwrite(str(dst), ov)
        log.info("saved %s", dst)

    (args.out / "inspection.json").write_text(json.dumps(
        {"per_file": per_file, "summary": summary, "xy_shift_check": shift_check}, indent=2))
    log.info("wrote %s", args.out / "inspection.json")


if __name__ == "__main__":
    main()
