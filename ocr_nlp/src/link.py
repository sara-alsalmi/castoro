"""Link parsed text to the P&ID graph (Complete-sheet GraphML).

- Instrument tags -> nearest symbol node (valve, instrumentation, general, tank,
  inlet/outlet, pump) by distance from the text centre to the node box (0 inside),
  within `tag_max_dist` px.
- Line numbers -> nearest edge (pipe) by point-to-segment distance from the text
  centre, within `line_max_dist` px; edges not parallel to the text get a penalty.
- Anything unmatched stays unlinked (link = None).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import networkx as nx
import numpy as np

SYMBOL_LABELS = ("instrumentation", "valve", "general", "tank", "inlet/outlet", "pump")


@dataclass
class SheetGraph:
    nodes: dict[str, dict]                          # id -> {label, box(x1,y1,x2,y2)}
    edges: list[tuple[str, str, str, np.ndarray, np.ndarray]]  # (u, v, edge_label, p, q)


def load_sheet_graph(path: Path) -> SheetGraph:
    g = nx.read_graphml(path)
    nodes = {n: {"label": d.get("label"), "box": tuple(float(d[k]) for k in ("xmin", "ymin", "xmax", "ymax"))}
             for n, d in g.nodes(data=True)}

    def c(n: str) -> np.ndarray:
        x1, y1, x2, y2 = nodes[n]["box"]
        return np.array([(x1 + x2) / 2, (y1 + y2) / 2])
    edges = [(u, v, d.get("edge_label", "solid"), c(u), c(v)) for u, v, d in g.edges(data=True)]
    return SheetGraph(nodes, edges)


def point_box_dist(p: np.ndarray, box: tuple[float, float, float, float]) -> float:
    dx = max(box[0] - p[0], 0.0, p[0] - box[2])
    dy = max(box[1] - p[1], 0.0, p[1] - box[3])
    return float(np.hypot(dx, dy))


def point_segment_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    ab = b - a
    t = 0.0 if not ab.any() else float(np.clip(np.dot(p - a, ab) / np.dot(ab, ab), 0, 1))
    return float(np.linalg.norm(p - (a + t * ab)))


def text_is_vertical(box: tuple[float, float, float, float], rotation: int) -> bool:
    return rotation == 90 or (box[3] - box[1]) > 1.5 * (box[2] - box[0])


def link_tag(center: np.ndarray, graph: SheetGraph, max_dist: float) -> dict | None:
    prio = {lab: i for i, lab in enumerate(SYMBOL_LABELS)}
    best = None
    for nid, n in graph.nodes.items():
        if n["label"] not in prio:
            continue
        d = point_box_dist(center, n["box"])
        key = (d, prio[n["label"]])
        if d <= max_dist and (best is None or key < best[0]):
            best = (key, nid, n)
    if best is None:
        return None
    (d, _), nid, n = best
    return {"type": "symbol", "node_id": nid, "label": n["label"], "box": list(n["box"]), "distance": round(d, 1)}


def link_line_number(center: np.ndarray, vertical: bool, graph: SheetGraph, max_dist: float,
                     nonparallel_penalty: float) -> dict | None:
    best = None
    for u, v, lab, a, b in graph.edges:
        d = point_segment_dist(center, a, b)
        seg_vertical = abs(b[1] - a[1]) > abs(b[0] - a[0])
        cost = d + (0.0 if seg_vertical == vertical else nonparallel_penalty)
        if d <= max_dist and (best is None or cost < best[0]):
            best = (cost, d, u, v, lab, a, b)
    if best is None:
        return None
    _, d, u, v, lab, a, b = best
    return {"type": "edge", "u": u, "v": v, "edge_label": lab, "p1": a.round(1).tolist(), "p2": b.round(1).tolist(),
            "distance": round(d, 1)}


def link_items(items: list[dict], graph: SheetGraph, tag_max_dist: float = 40.0,
               line_max_dist: float = 60.0, nonparallel_penalty: float = 25.0) -> list[dict]:
    """Add a 'link' field to each parsed text item (dict with box, rotation, category)."""
    for it in items:
        x1, y1, x2, y2 = it["box"]
        center = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
        if it["category"] == "instrument_tag":
            it["link"] = link_tag(center, graph, tag_max_dist)
        elif it["category"] == "line_number":
            it["link"] = link_line_number(center, text_is_vertical(it["box"], it["rotation"]), graph,
                                          line_max_dist, nonparallel_penalty)
        else:
            it["link"] = None
    return items
