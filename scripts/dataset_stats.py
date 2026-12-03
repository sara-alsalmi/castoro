"""Dataset statistics for PID2Graph Patched subsets, streamed from the full zip.

Per subset: diagrams/tiles, tile sizes (from PNG headers), node/edge label counts,
unseen labels, approx. line-pixel fractions and median stroke thickness on a tile
sample. Class weights for the line head are derived from TRAINING subsets only
(Synthetic + Dataset PID); OPEN100 is reported but never used for weights.

Usage:
    python scripts/dataset_stats.py [--zip .../PID2Graph.zip] [--out outputs/inspection]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import random
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import cv2
import numpy as np
from tqdm import tqdm

DEFAULT_ZIP = Path.home() / "Downloads" / "PID2Graph.zip"
SUBSETS = {
    "PID2Graph Synthetic": "PID2Graph/Patched/PID2Graph Synthetic/",
    "Dataset PID": "PID2Graph/Patched/Dataset PID/",
    "PID2Graph OPEN100": "PID2Graph/Patched/PID2Graph OPEN100/",
}
TRAIN_SUBSETS = ("PID2Graph Synthetic", "Dataset PID")
KNOWN_NODE = {"valve", "instrumentation", "general", "tank", "arrow", "inlet/outlet",
              "connector", "crossing", "background", "pump", "border_node"}
KNOWN_EDGE = {"solid", "non-solid"}
LINE_PX = 3  # GT line thickness used for masks (px)
SYMBOL_LABELS = {"valve", "instrumentation", "general", "tank", "arrow", "inlet/outlet", "pump"}
NS = "{http://graphml.graphdrawing.org/xmlns}"

log = logging.getLogger("dataset_stats")


def png_size(z: zipfile.ZipFile, name: str) -> tuple[int, int]:
    with z.open(name) as f:
        head = f.read(24)
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def parse_graphml(data: bytes) -> tuple[dict[str, dict], list[tuple[str, str, str]]]:
    """Return nodes {id: {label, xmin, ymin, xmax, ymax}} and edges [(u, v, edge_label)]."""
    root = ET.fromstring(data)
    keys = {k.get("id"): k.get("attr.name") for k in root.iter(f"{NS}key")}
    nodes: dict[str, dict] = {}
    for n in root.iter(f"{NS}node"):
        d = {keys[x.get("key")]: x.text for x in n.iter(f"{NS}data")}
        for k in ("xmin", "ymin", "xmax", "ymax"):
            d[k] = float(d[k])
        nodes[n.get("id")] = d
    edges = []
    for e in root.iter(f"{NS}edge"):
        d = {keys[x.get("key")]: x.text for x in e.iter(f"{NS}data")}
        edges.append((e.get("source"), e.get("target"), d.get("edge_label")))
    return nodes, edges


def center(d: dict) -> tuple[float, float]:
    return (d["xmin"] + d["xmax"]) / 2, (d["ymin"] + d["ymax"]) / 2


def stroke_thickness(gray: np.ndarray, nodes: dict, edges: list, max_samples: int = 20) -> list[int]:
    """Dark-run length perpendicular to axis-aligned edges at their midpoints."""
    out = []
    dark = gray < 128
    h, w = dark.shape
    for u, v, _ in edges[:max_samples * 3]:
        (x1, y1), (x2, y2) = center(nodes[u]), center(nodes[v])
        horiz, vert = abs(y1 - y2) < 2 and abs(x1 - x2) > 40, abs(x1 - x2) < 2 and abs(y1 - y2) > 40
        if not (horiz or vert):
            continue
        mx, my = int(round((x1 + x2) / 2)), int(round((y1 + y2) / 2))
        if not (10 <= mx < w - 10 and 10 <= my < h - 10):
            continue
        prof = dark[my - 10:my + 11, mx] if horiz else dark[my, mx - 10:mx + 11]
        if not prof[10]:
            # snap to nearest dark pixel within +-3 (GT centers are not pixel exact)
            idx = [i for i in range(7, 14) if prof[i]]
            if not idx:
                continue
            c = min(idx, key=lambda i: abs(i - 10))
        else:
            c = 10
        a = c
        while a > 0 and prof[a - 1]:
            a -= 1
        b = c
        while b < len(prof) - 1 and prof[b + 1]:
            b += 1
        out.append(b - a + 1)
        if len(out) >= max_samples:
            break
    return out


def subset_stats(z: zipfile.ZipFile, names: list[str], prefix: str, n_thick: int,
                 rng: random.Random) -> dict:
    stems = sorted(n[:-8] for n in names if n.startswith(prefix) and n.endswith(".graphml"))
    files = set(names)
    stems = [s for s in stems if s + ".png" in files]
    diagrams = {PurePosixPath(s[len(prefix):]).parts[0] for s in stems}
    node_c, edge_c, sizes, pair_c = Counter(), Counter(), Counter(), Counter()
    line_len = defaultdict(float)  # px length per edge label (center-to-center, unclipped)
    area = sym_area = 0.0
    for s in tqdm(stems, desc=prefix.split("/")[-2], unit="tile", mininterval=2):
        nodes, edges = parse_graphml(z.read(s + ".graphml"))
        w, h = png_size(z, s + ".png")
        sizes[f"{w}x{h}"] += 1
        area += w * h
        node_c.update(d.get("label") for d in nodes.values())
        for d in nodes.values():  # symbol box area clipped to the tile (overlaps counted twice)
            if d.get("label") in SYMBOL_LABELS:
                bw = max(0.0, min(d["xmax"], w) - max(d["xmin"], 0.0))
                bh = max(0.0, min(d["ymax"], h) - max(d["ymin"], 0.0))
                sym_area += bw * bh
        edge_c.update(e[2] for e in edges)
        for u, v, lab in edges:
            (x1, y1), (x2, y2) = center(nodes[u]), center(nodes[v])
            line_len[lab] += math.hypot(x2 - x1, y2 - y1)
            pair_c["-".join(sorted((nodes[u]["label"], nodes[v]["label"])))] += 1
    thick = []
    for s in rng.sample(stems, min(n_thick, len(stems))):
        gray = cv2.imdecode(np.frombuffer(z.read(s + ".png"), np.uint8), cv2.IMREAD_GRAYSCALE)
        nodes, edges = parse_graphml(z.read(s + ".graphml"))
        thick += stroke_thickness(gray, nodes, edges)
    frac = {k: v * LINE_PX / area for k, v in line_len.items()}
    return {
        "diagrams": len(diagrams), "tiles": len(stems), "tile_sizes": dict(sizes.most_common()),
        "node_labels": dict(node_c.most_common()), "edge_labels": dict(edge_c.most_common()),
        "unseen_node_labels": sorted(set(node_c) - KNOWN_NODE),
        "unseen_edge_labels": sorted(set(edge_c) - KNOWN_EDGE, key=str),
        "edge_endpoint_pairs_top": dict(pair_c.most_common(12)),
        "approx_line_pixel_fraction_3px": frac,
        "stroke_thickness_px": {"n": len(thick), "median": float(np.median(thick)) if thick else None,
                                "p10": float(np.percentile(thick, 10)) if thick else None,
                                "p90": float(np.percentile(thick, 90)) if thick else None},
        "approx_symbol_pixel_fraction": sym_area / area,
        "_line_len": dict(line_len), "_area": area, "_sym_area": sym_area,
    }


def class_weights(stats: dict) -> dict:
    """Inverse-sqrt-frequency weights for [background, solid, non-solid], mean-normalized to 1."""
    area = sum(stats[s]["_area"] for s in TRAIN_SUBSETS)
    px = {lab: sum(stats[s]["_line_len"].get(lab, 0.0) for s in TRAIN_SUBSETS) * LINE_PX
          for lab in ("solid", "non-solid")}
    freq = [1 - (px["solid"] + px["non-solid"]) / area, px["solid"] / area, px["non-solid"] / area]
    raw = [1 / math.sqrt(f) for f in freq]
    m = sum(raw) / len(raw)
    sym = sum(stats[s]["_sym_area"] for s in TRAIN_SUBSETS) / area
    return {"symbol_pixel_prior": round(sym, 5),
            "symbol_bias_logodds": round(math.log(sym / (1 - sym)), 3),
            "classes": ["background", "solid", "non-solid"],
            "pixel_freq": [round(f, 5) for f in freq],
            "weights_inv_sqrt": [round(r / m, 3) for r in raw],
            "source": "train subsets only: " + ", ".join(TRAIN_SUBSETS),
            "note": "approx: unclipped center-to-center edge length x 3 px"}


def summary_table(stats: dict) -> str:
    labels = ["general", "valve", "instrumentation", "tank", "arrow", "inlet/outlet", "pump",
              "connector", "crossing", "border_node", "background"]
    cols = list(stats)
    rows = [["", *cols]]
    rows += [["diagrams", *[str(stats[c]["diagrams"]) for c in cols]],
             ["tiles", *[str(stats[c]["tiles"]) for c in cols]],
             ["tile size", *[", ".join(stats[c]["tile_sizes"]) for c in cols]],
             ["stroke px (median)", *[str(stats[c]["stroke_thickness_px"]["median"]) for c in cols]]]
    rows += [[f"node:{l}", *[str(stats[c]["node_labels"].get(l, 0)) for c in cols]] for l in labels]
    rows += [[f"edge:{l}", *[str(stats[c]["edge_labels"].get(l, 0)) for c in cols]] for l in ("solid", "non-solid")]
    rows += [["unseen labels", *[",".join(stats[c]["unseen_node_labels"] + stats[c]["unseen_edge_labels"]) or "-"
                                 for c in cols]]]
    md = ["| " + " | ".join(r) + " |" for r in rows]
    md.insert(1, "|" + "---|" * len(rows[0]))
    return "\n".join(md)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", type=Path, default=DEFAULT_ZIP)
    ap.add_argument("--out", type=Path, default=Path("outputs/inspection"))
    ap.add_argument("--thickness-tiles", type=int, default=60)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(args.zip) as z:
        names = z.namelist()
        stats = {name: subset_stats(z, names, prefix, args.thickness_tiles, random.Random(args.seed))
                 for name, prefix in SUBSETS.items()}
    weights = class_weights(stats)
    table = summary_table(stats)
    for s in stats.values():
        s.pop("_line_len"); s.pop("_area"); s.pop("_sym_area")
    (args.out / "dataset_stats.json").write_text(json.dumps(
        {"subsets": stats, "line_class_weights": weights}, indent=2))
    (args.out / "dataset_stats.md").write_text(table + "\n\nLine class weights (train only): "
                                                + json.dumps(weights) + "\n")
    log.info("\n%s\nweights: %s", table, json.dumps(weights))


if __name__ == "__main__":
    main()
