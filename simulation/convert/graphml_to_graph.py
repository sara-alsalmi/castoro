"""PID2Graph GraphML -> graph.json (the one format everything downstream reads).

Pipeline (each step is one small function below):
  1. load GraphML, drop "background"
  2. drop orphan line chains (e.g. annotation leaders traced as lines)
  3. snap dangling line ends onto a nearby pipe (instrument taps missing a tee)
  4. split 4-way crossings into two straight pass-throughs
  5. collapse chains of points (connector/crossing/arrow) into pipe runs;
     points with 3+ lines become junction nodes, line ends become boundary nodes
  6. flow direction: read arrows from the image, then propagate along the network
  7. ports and port roles (pump suction/discharge)
  8. optional section cut, tags, assumptions -> write JSON

Usage:
  python graphml_to_graph.py <sheet.graphml> -o out.json [--section x0,y0,x1,y1]
         [--tags simulation/data/sheet7_tags.json] [--assumptions simulation/data/assumptions.yaml]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import numpy as np
import yaml
from PIL import Image

log = logging.getLogger("graphml_to_graph")

POINT_LABELS = {"connector", "crossing", "arrow", "border_node"}
TYPE_MAP = {
    "pump": "pump", "valve": "valve", "instrumentation": "instrument", "tank": "tank",
    "general": "equipment", "inlet/outlet": "inlet_outlet",
}
SNAP_PX = 10.0  # max distance for snapping a dangling line end onto a pipe


def prop(value, source: str, **extra) -> dict:
    """Every property in graph.json is {value, source, ...}."""
    return {"value": value, "source": source, **extra}


# ---------------------------------------------------------------- 1. load
def load_graphml(path: Path) -> nx.Graph:
    g = nx.Graph(nx.read_graphml(path))
    g.remove_nodes_from([n for n, d in g.nodes(data=True) if d["label"] == "background"])
    for _, d in g.nodes(data=True):
        d["cx"] = (d["xmin"] + d["xmax"]) / 2
        d["cy"] = (d["ymin"] + d["ymax"]) / 2
    return g


def is_point(g: nx.Graph, n: str) -> bool:
    return g.nodes[n]["label"] in POINT_LABELS


def center(g: nx.Graph, n: str) -> np.ndarray:
    return np.array([g.nodes[n]["cx"], g.nodes[n]["cy"]])


def walk_chain(g: nx.Graph, start: str, first: str) -> list[str]:
    """Follow degree-2 points from `start` via `first` until a non-chain node."""
    path, prev, cur = [start], start, first
    while True:
        path.append(cur)
        if not is_point(g, cur) or g.degree(cur) != 2 or cur == start:
            return path
        nxt = [m for m in g[cur] if m != prev][0]
        prev, cur = cur, nxt


# ------------------------------------------------- 2. orphan line chains
def drop_orphan_chains(g: nx.Graph) -> list[str]:
    """Remove chains of points that touch no symbol and no junction at either end."""
    dropped = []
    for comp in list(nx.connected_components(g)):
        if all(is_point(g, n) and g.degree(n) <= 2 for n in comp) and len(comp) > 1:
            dropped += sorted(comp)
            g.remove_nodes_from(comp)
    return dropped


# ------------------------------------------- 2b. label fixes and vessel nozzles
VESSEL_LABELS = {"tank"}
NOZZLE_MAX_PX = 50.0     # longest side of a nozzle symbol (~0.75 m at the viewer's 0.015 m/px)
NOZZLE_MIN_PX = 34.0     # its short side must be under ~0.5 m on paper
NOZZLE_GAP_PX = 15.0     # how close to the vessel outline it must sit


def merge_into(g: nx.Graph, n: str, host: str) -> None:
    """Contract symbol `n` into `host`: its lines now end on the host's outline."""
    for m in list(g[n]):
        if m != host and not g.has_edge(host, m):
            g.add_edge(host, m, edge_label=g.edges[n, m].get("edge_label", "solid"))
    g.remove_node(n)


def apply_reference_fixes(g: nx.Graph, fixes: dict) -> list[dict]:
    """Corrections to wrong GraphML labels, read from the drawing (logged as 'reference-fix')."""
    log = []
    for nid, f in fixes.get("relabel", {}).items():
        if nid in g:
            g.nodes[nid]["_type"], g.nodes[nid]["_subtype"] = f["type"], f.get("subtype", "unknown")
            g.nodes[nid]["_fix"] = f["note"]
            if f.get("vessel"):
                g.nodes[nid]["_vessel"] = True
            log.append({"kind": "relabel", "items": [nid], "source": "reference-fix",
                        "note": f"{g.nodes[nid]['label']} -> {f['type']}/{f.get('subtype', 'unknown')}: {f['note']}"})
    for nid, note in fixes.get("not_equipment", {}).items():
        if nid in g:
            g.remove_node(nid)
            log.append({"kind": "not_equipment", "items": [nid], "source": "reference-fix", "note": note})
    for nid, f in fixes.get("nozzles", {}).items():
        if nid in g and f["vessel"] in g:
            merge_into(g, nid, f["vessel"])
            log.append({"kind": "nozzle_of_vessel", "items": [nid], "source": "reference-fix",
                        "note": f"part of {f['vessel']}: {f['note']}"})
    return log


def merge_vessel_nozzles(g: nx.Graph) -> list[dict]:
    """Rule for any sheet: a small 'general' symbol touching a vessel outline is a nozzle of it."""
    vessels = [n for n in g if g.nodes[n]["label"] in VESSEL_LABELS or g.nodes[n].get("_vessel")]
    log = []
    for n in [n for n in g if g.nodes[n]["label"] == "general" and "_type" not in g.nodes[n]]:
        d = g.nodes[n]
        w, h = d["xmax"] - d["xmin"], d["ymax"] - d["ymin"]
        if max(w, h) > NOZZLE_MAX_PX or min(w, h) > NOZZLE_MIN_PX:
            continue
        best = None
        for v in vessels:
            e = g.nodes[v]
            gap = max(e["xmin"] - d["xmax"], d["xmin"] - e["xmax"], e["ymin"] - d["ymax"], d["ymin"] - e["ymax"], 0.0)
            if gap <= NOZZLE_GAP_PX and (best is None or gap < best[0]):
                best = (gap, v)
        if best:
            merge_into(g, n, best[1])
            log.append({"kind": "nozzle_of_vessel", "items": [n], "source": "rule",
                        "note": f"part of {best[1]}: small 'general' symbol ({w:.0f}x{h:.0f} px) on its outline"})
    return log


# ------------------------------------------------ 3. snap dangling ends
def point_segment_distance(p, a, b) -> tuple[float, float]:
    ab = b - a
    t = float(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9))
    return float(np.linalg.norm(a + np.clip(t, 0, 1) * ab - p)), t


def snap_dangling_ends(g: nx.Graph) -> list[str]:
    """A line end lying on another pipe is really a tee the annotator missed."""
    snapped = []
    for n in [n for n in g if is_point(g, n) and g.degree(n) == 1]:
        own_chain = set(walk_chain(g, n, next(iter(g[n]))))
        p, best = center(g, n), None
        for u, v in g.edges():
            if u in own_chain or v in own_chain or not (is_point(g, u) and is_point(g, v)):
                continue
            d, t = point_segment_distance(p, center(g, u), center(g, v))
            if d < SNAP_PX and 0.02 < t < 0.98 and (best is None or d < best[0]):
                best = (d, u, v)
        if best:
            _, u, v = best
            label = g.edges[u, v].get("edge_label", "solid")
            g.remove_edge(u, v)
            g.add_edge(u, n, edge_label=label)
            g.add_edge(n, v, edge_label=label)
            snapped.append(n)
    return snapped


# ------------------------------------------------ 4. split 4-way crossings
def split_crossings(g: nx.Graph) -> list[str]:
    """Crossings are not connections: pair the most opposite directions."""
    split = []
    for n in [n for n in g if is_point(g, n) and g.degree(n) == 4]:
        nbrs = list(g[n])
        dirs = [unit(center(g, m) - center(g, n)) for m in nbrs]
        pairings = [((0, 1), (2, 3)), ((0, 2), (1, 3)), ((0, 3), (1, 2))]
        best = min(pairings, key=lambda pr: sum(float(np.dot(dirs[i], dirs[j])) for i, j in pr))
        attrs = dict(g.nodes[n])
        for suffix, (i, j) in zip(("a", "b"), best):
            new = f"{n}_{suffix}"
            g.add_node(new, **attrs)
            for k in (i, j):
                g.add_edge(new, nbrs[k], edge_label=g.edges[n, nbrs[k]].get("edge_label", "solid"))
        g.remove_node(n)
        split.append(n)
    return split


def unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-9)


def axis_dir(v: np.ndarray) -> list[float]:
    """Snap a direction to the nearest axis (pipes on P&IDs are orthogonal)."""
    if abs(v[0]) >= abs(v[1]):
        return [float(np.sign(v[0]) or 1.0), 0.0]
    return [0.0, float(np.sign(v[1]))]


# ------------------------------------------------------- 5. pipe runs
@dataclass
class Run:
    a: str                     # end node (symbol, junction or line end)
    b: str
    points: list[str]          # interior point ids, ordered a -> b
    labels: set[str]
    polyline: list[list[float]] = field(default_factory=list)
    flow: int = 0              # +1 a->b, -1 b->a, 0 unknown
    flow_method: str = ""
    role: str = "process"      # process | instrument_tap
    port_a: str = ""
    port_b: str = ""


def is_anchor(g: nx.Graph, n: str) -> bool:
    return not is_point(g, n) or g.degree(n) != 2


def polyline_length(pl: list[list[float]]) -> float:
    return float(sum(math.hypot(pl[i][0] - pl[i - 1][0], pl[i][1] - pl[i - 1][1]) for i in range(1, len(pl))))


def build_runs(g: nx.Graph) -> list[Run]:
    runs, seen = [], set()
    anchors = [n for n in g if is_anchor(g, n)]
    for a in anchors:
        for first in g[a]:
            if frozenset((a, first)) in seen:
                continue
            path = walk_chain(g, a, first)
            for u, v in zip(path, path[1:]):
                seen.add(frozenset((u, v)))
            labels = {g.edges[u, v].get("edge_label", "solid") for u, v in zip(path, path[1:])}
            runs.append(Run(a=path[0], b=path[-1], points=path[1:-1], labels=labels))
    return runs


def border_point(g: nx.Graph, n: str, toward: np.ndarray) -> np.ndarray:
    """Where the straight line from the bbox centre towards `toward` leaves the bbox."""
    d = g.nodes[n]
    c = center(g, n)
    v = toward - c
    hw, hh = (d["xmax"] - d["xmin"]) / 2, (d["ymax"] - d["ymin"]) / 2
    s = min(hw / abs(v[0]) if abs(v[0]) > 1e-9 else 1e9, hh / abs(v[1]) if abs(v[1]) > 1e-9 else 1e9)
    return c + v * min(s, 1.0)


def end_point(g: nx.Graph, run: Run, end: str) -> np.ndarray:
    """Pipe end position: attach point for symbols, centre for points."""
    if is_point(g, end):
        return center(g, end)
    if run.points:
        return center(g, run.points[0] if end == run.a else run.points[-1])
    other = run.b if end == run.a else run.a
    return border_point(g, end, center(g, other))


def set_polylines(g: nx.Graph, runs: list[Run]) -> None:
    for r in runs:
        pts = [end_point(g, r, r.a)] + [center(g, p) for p in r.points] + [end_point(g, r, r.b)]
        dedup = [pts[0]]
        for p in pts[1:]:
            if np.linalg.norm(p - dedup[-1]) > 0.5:
                dedup.append(p)
        if len(dedup) == 1:
            dedup.append(dedup[0])
        r.polyline = [[round(float(x), 1), round(float(y), 1)] for x, y in dedup]


# ------------------------------------------------------- 6. flow direction
def arrow_direction(img: np.ndarray, d: dict, axis_horizontal: bool) -> int:
    """+1 if the arrow tip points to +x (or +y), -1 otherwise, 0 if unclear.

    An arrow head is a triangle: wide at the base, thin at the tip. We compare
    the ink width in the inner quarters of the box (not the edges, where other
    lines often touch the box).
    """
    x0, y0 = int(d["xmin"]), int(d["ymin"])
    x1, y1 = int(math.ceil(d["xmax"])), int(math.ceil(d["ymax"]))
    ink = img[y0:y1, x0:x1] < 128
    profile = ink.sum(axis=0 if axis_horizontal else 1).astype(float)
    n = len(profile)
    if n < 6 or profile.sum() < 5:
        return 0
    low = profile[int(0.15 * n):int(0.45 * n) + 1].mean()
    high = profile[int(0.55 * n):int(0.85 * n) + 1].mean()
    if abs(low - high) < 0.5:
        return 0
    return 1 if low > high else -1  # base on the low side -> tip points to +


def flow_from_arrows(g: nx.Graph, runs: list[Run], img: np.ndarray | None) -> int:
    if img is None:
        return 0
    n_set = 0
    for r in runs:
        chain = [r.a] + r.points + [r.b]
        votes = 0
        for i, p in enumerate(chain[1:-1], start=1):
            if g.nodes[p]["label"] != "arrow":
                continue
            seg = center(g, chain[i + 1]) - center(g, chain[i - 1])
            horiz = abs(seg[0]) >= abs(seg[1])
            tip = arrow_direction(img, g.nodes[p], horiz)
            along = seg[0] if horiz else seg[1]
            votes += tip * int(np.sign(along))
        if votes:
            r.flow, r.flow_method = int(np.sign(votes)), "arrow_pixels"
            n_set += 1
    return n_set


def mark_instrument_taps(g: nx.Graph, runs: list[Run]) -> None:
    for r in runs:
        ends = [g.nodes[r.a]["label"], g.nodes[r.b]["label"]]
        if "instrumentation" in ends:
            r.role = "instrument_tap"


def propagate_flow(g: nx.Graph, runs: list[Run]) -> int:
    """Spread known directions through 2-way nodes and tees (mass balance)."""
    by_node: dict[str, list[Run]] = {}
    for r in runs:
        if r.role == "process" and r.a != r.b:
            by_node.setdefault(r.a, []).append(r)
            by_node.setdefault(r.b, []).append(r)

    def into(r: Run, n: str) -> int:  # +1 flows into n, -1 out of n, 0 unknown
        return r.flow if n == r.b else -r.flow

    def set_into(r: Run, n: str, val: int) -> None:
        r.flow = val if n == r.b else -val
        r.flow_method = "flow_propagation"

    added, changed = 0, True
    while changed:
        changed = False
        for n, rs in by_node.items():
            label = g.nodes[n]["label"]
            passthrough = label in ("valve", "pump", "instrumentation") or is_point(g, n)
            if not passthrough or len(rs) not in (2, 3):
                continue
            known = [into(r, n) for r in rs if r.flow]
            unknown = [r for r in rs if not r.flow]
            if len(unknown) != 1 or not known:
                continue
            # 2 runs: in -> out. 3 runs (tee): only decide when known flows agree.
            if len(rs) == 2 or len(set(known)) == 1:
                set_into(unknown[0], n, -known[0])
                added += 1
                changed = True
    return added


# ------------------------------------------------------- 7. ports
def build_ports(g: nx.Graph, runs: list[Run]) -> dict[str, list[dict]]:
    """One port per run end. Port ids: p0, p1, ... ordered by angle (stable)."""
    raw: dict[str, list[tuple[float, np.ndarray, Run, str]]] = {}
    for r in runs:
        for end, side, pos in ((r.a, "a", r.polyline[0]), (r.b, "b", r.polyline[-1])):
            c = center(g, end)
            pos = np.array(pos)
            if is_point(g, end):  # direction = along the pipe away from the point
                # the first vertex >= 15 px away: a few-pixel tracing jog at the point must not set the leg's direction
                seq = r.polyline[1:] if side == "a" else r.polyline[-2::-1]
                nxt = next((np.array(q) for q in seq if np.linalg.norm(np.array(q) - c) >= 15), np.array(seq[-1]))
                out = nxt - c
            else:
                out = pos - c
            ang = math.atan2(out[1], out[0]) % (2 * math.pi)
            raw.setdefault(end, []).append((ang, pos, r, side))
    ports: dict[str, list[dict]] = {}
    for n, items in raw.items():
        items.sort(key=lambda t: t[0])
        ports[n] = []
        for i, (ang, pos, r, side) in enumerate(items):
            pid = f"p{i}"
            setattr(r, f"port_{side}", pid)
            ports[n].append({
                "id": pid,
                "pos_px": [round(float(pos[0]), 1), round(float(pos[1]), 1)],
                "dir": axis_dir(np.array([math.cos(ang), math.sin(ang)])),
                "role": prop("unknown", "reference"),
                "_run": r, "_side": side,
            })
    return ports


def assign_port_roles(g: nx.Graph, ports: dict[str, list[dict]]) -> None:
    for n, plist in ports.items():
        label = g.nodes[n]["label"]
        for p in plist:
            r, side = p["_run"], p["_side"]
            if r.role == "instrument_tap":
                p["role"] = prop("tap", "reference")
            elif r.flow:
                flows_in = (r.flow == 1) == (side == "b")
                p["role"] = prop("in" if flows_in else "out", "drawing", method=r.flow_method)
            elif label in ("crossing", "connector", "arrow"):
                p["role"] = prop("branch", "reference")
        if label == "pump":
            pump_roles(g, n, plist)


def pump_roles(g: nx.Graph, n: str, plist: list[dict]) -> None:
    """suction/discharge: from flow if known, else the port aligned with the
    pump eye (closest to the symbol centre line) is the suction."""
    process = [p for p in plist if p["role"]["value"] != "tap"]
    if len(process) != 2:
        return
    roles = [p["role"]["value"] for p in process]
    if "in" in roles or "out" in roles:
        suction = process[0] if roles[0] == "in" or roles[1] == "out" else process[1]
        src, method = "drawing", process[0]["role"].get("method", "flow")
    else:
        c = center(g, n)
        suction = min(process, key=lambda p: min(abs(p["pos_px"][0] - c[0]), abs(p["pos_px"][1] - c[1])))
        src, method = "assumption", "symbol_geometry"
    for p in process:
        p["role"] = prop("suction" if p is suction else "discharge", src, method=method)


# ------------------------------------------------------- 8. section cut
def inside(pt, box) -> bool:
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def clip_polyline(poly: list[list[float]], box) -> tuple[list[list[float]], list[float]]:
    """Keep the part of `poly` (starting inside) up to where it leaves `box`."""
    out = [poly[0]]
    for p, q in zip(poly, poly[1:]):
        if inside(q, box):
            out.append(q)
            continue
        p_, q_ = np.array(p), np.array(q)
        loose = [box[0] - .01, box[1] - .01, box[2] + .01, box[3] + .01]
        ts = []
        for k, lim in ((0, box[0]), (0, box[2]), (1, box[1]), (1, box[3])):
            dv = q_[k] - p_[k]
            if abs(dv) > 1e-9:
                t = (lim - p_[k]) / dv
                if 0 <= t <= 1 and inside(p_ + t * (q_ - p_), loose):
                    ts.append(t)
        cut = p_ + min(ts) * (q_ - p_)
        out.append([round(float(cut[0]), 1), round(float(cut[1]), 1)])
        return out, out[-1]
    return out, out[-1]


# ------------------------------------------------------- assemble
def node_record(g: nx.Graph, n: str, ports: list[dict], assumptions: dict) -> dict:
    d = g.nodes[n]
    label = d["label"]
    if is_point(g, n):
        ntype = "junction" if g.degree(n) >= 3 else "boundary"
        subtype = prop("tee" if g.degree(n) == 3 else "cross" if g.degree(n) > 3 else "open_end", "reference")
    elif "_type" in d:
        ntype = d["_type"]
        subtype = prop(d["_subtype"], "reference-fix")
    else:
        ntype = TYPE_MAP.get(label, "equipment")
        subtype = prop("off_page" if label == "inlet/outlet" else "unknown",
                       "reference" if label == "inlet/outlet" else "assumption")
    state = prop(None, "assumption")
    if ntype == "valve":
        state = prop(assumptions["valve_state"]["value"], "assumption")
    elif ntype == "pump":
        state = prop(assumptions["pump_state"]["value"], "assumption")
    props = {"gt_label": prop(label, "reference")}
    if "_fix" in d:
        props["reference_fix"] = prop(d["_fix"], "reference-fix")
    if ntype in ("valve", "pump"):
        props["rating_class"] = prop(assumptions["flange_class"]["value"], "assumption")
    return {
        "id": n, "type": ntype, "subtype": subtype, "tag": prop(None, "reference"),
        "bbox_px": [round(d["xmin"], 1), round(d["ymin"], 1), round(d["xmax"], 1), round(d["ymax"], 1)],
        "ports": [{k: v for k, v in p.items() if not k.startswith("_")} for p in ports],
        "state": state, "props": props,
    }


def edge_record(r: Run, eid: str, assumptions: dict) -> dict:
    a, pa, b, pb, poly = r.a, r.port_a, r.b, r.port_b, r.polyline
    if r.flow == -1:  # store edges in flow direction when known
        a, pa, b, pb, poly = b, pb, a, pa, poly[::-1]
    kind = "signal" if "non-solid" in r.labels else "pipe"
    nps_key = "instrument_tap_nps" if r.role == "instrument_tap" else "pipe_nps"
    props = {
        "polyline_px": prop(poly, "reference"),
        "flow": prop("forward" if r.flow else "unknown", "drawing" if r.flow else "reference",
                     **({"method": r.flow_method} if r.flow else {})),
        "role": prop(r.role, "reference" if r.role == "process" else "assumption"),
    }
    if kind == "pipe":
        props["nps"] = prop(assumptions[nps_key]["value"], "assumption", unit="in")
        props["schedule"] = prop(assumptions["pipe_schedule"]["value"], "assumption")
    return {"id": eid, "from": a, "from_port": pa, "to": b, "to_port": pb, "kind": kind,
            "line_no": prop(None, "reference"), "props": props}


def run_ids(runs: list[Run]) -> list[str]:
    """Stable ids from the end node ids (+ first interior point if parallel)."""
    ids, used = [], set()
    for r in runs:
        base = "pipe_" + "__".join(sorted((r.a, r.b)))
        eid = base if base not in used else f"{base}__{(r.points or ['x'])[0]}"
        used.add(eid)
        ids.append(eid)
    return ids


def apply_section(nodes: list[dict], edges: list[dict], box) -> tuple[list[dict], list[dict]]:
    """Keep nodes inside `box`; pipes leaving it end at a new 'section_cut' boundary."""
    def c(n):
        b = n["bbox_px"]
        return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
    keep = {n["id"]: n for n in nodes if inside(c(n), box)}
    out_edges, cut_nodes = [], []
    for e in edges:
        ina, inb = e["from"] in keep, e["to"] in keep
        if ina and inb:
            out_edges.append(e)
        elif ina or inb:
            poly = e["props"]["polyline_px"]["value"]
            poly = poly if ina else poly[::-1]
            clipped, hit = clip_polyline(poly, box)
            cid = f"cut_{e['id']}"
            prev = np.array(clipped[-2]) if len(clipped) > 1 else np.array(hit)
            cut_nodes.append({
                "id": cid, "type": "boundary", "subtype": prop("section_cut", "reference"),
                "tag": prop(None, "reference"), "bbox_px": [hit[0] - 3, hit[1] - 3, hit[0] + 3, hit[1] + 3],
                "ports": [{"id": "p0", "pos_px": hit, "dir": axis_dir(prev - np.array(hit)),
                           "role": prop("branch", "reference")}],
                "state": prop(None, "assumption"),
                "props": {"outside_node": prop(e["to"] if ina else e["from"], "reference")},
            })
            e = dict(e)
            e["props"] = dict(e["props"])
            if ina:
                e["to"], e["to_port"] = cid, "p0"
                e["props"]["polyline_px"] = prop(clipped, "reference")
            else:
                e["from"], e["from_port"] = cid, "p0"
                e["props"]["polyline_px"] = prop(clipped[::-1], "reference")
            out_edges.append(e)
    return list(keep.values()) + cut_nodes, out_edges


def apply_tags(nodes: list[dict], edges: list[dict], tags: dict) -> None:
    src = tags.get("source", "drawing")
    by_id = {n["id"]: n for n in nodes}
    for nid, info in tags.get("nodes", {}).items():
        n = by_id.get(nid)
        if n is None:
            continue
        if "tag" in info:
            n["tag"] = prop(info["tag"], src)
        if "subtype" in info:
            n["subtype"] = prop(info["subtype"], src)
        for k, v in info.get("props", {}).items():
            n["props"][k] = prop(v, src)
    # A pipe gets a line number when both its ends are listed for that line.
    # For section cuts, the cut node stands in for the real node outside.
    for ln in tags.get("line_numbers", []):
        names = set(ln["nodes"])
        for e in edges:
            ends = set()
            for nid in (e["from"], e["to"]):
                n = by_id.get(nid)
                ends.add(n["props"]["outside_node"]["value"] if n and "outside_node" in n["props"] else nid)
            if ends <= names:
                e["line_no"] = prop(ln["line_no"], src)


def assumptions_list(assumptions: dict) -> list[dict]:
    out = []
    for k, v in assumptions.items():
        item = {"key": k, "value": v["value"], "source": "assumption"}
        if "unit" in v:
            item["unit"] = v["unit"]
        if "note" in v:
            item["note"] = v["note"]
        out.append(item)
    return out


def convert(graphml: Path, assumptions: dict, tags: dict | None = None,
            section: list[float] | None = None, sheet_id: str | None = None,
            repo_root: Path | None = None) -> tuple[dict, dict]:
    """Return (graph_json, stats)."""
    g = load_graphml(graphml)
    png = graphml.with_suffix(".png")
    img = np.array(Image.open(png).convert("L")) if png.exists() else None
    rel_img = str(png.relative_to(repo_root)).replace("\\", "/") if repo_root and img is not None else (str(png) if img is not None else None)
    return convert_graph(g, img, assumptions, tags, section, sheet_id or graphml.stem, rel_img)


def prepare_graph(g: nx.Graph) -> nx.Graph:
    """A graph built in memory (e.g. traced from model outputs): same node attributes as load_graphml."""
    g.remove_nodes_from([n for n, d in g.nodes(data=True) if d["label"] == "background"])
    for _, d in g.nodes(data=True):
        d["cx"] = (d["xmin"] + d["xmax"]) / 2
        d["cy"] = (d["ymin"] + d["ymax"]) / 2
    return g


def convert_graph(g: nx.Graph, img: np.ndarray | None, assumptions: dict, tags: dict | None = None,
                  section: list[float] | None = None, sheet_id: str = "sheet",
                  rel_img: str | None = None) -> tuple[dict, dict]:
    """Steps 2-8 on a loaded graph (PID2Graph labels, bbox per node). Return (graph_json, stats)."""
    fix_log = apply_reference_fixes(g, (tags or {}).get("reference_fixes", {}))
    fix_log += merge_vessel_nozzles(g)
    dropped = drop_orphan_chains(g)
    snapped = snap_dangling_ends(g)
    split = split_crossings(g)
    runs = build_runs(g)
    set_polylines(g, runs)
    # a run that leaves and re-enters the same symbol at one point is a tracing artefact
    # (a connector touching the outline twice); it carries no flow path -> drop and log it
    loops = [r for r in runs if r.a == r.b]
    runs = [r for r in runs if r.a != r.b]
    loop_items = [f"{r.a} ({polyline_length(r.polyline):.0f} px)" for r in loops]
    mark_instrument_taps(g, runs)
    n_arrow = flow_from_arrows(g, runs, img)
    n_prop = propagate_flow(g, runs)
    ports = build_ports(g, runs)
    assign_port_roles(g, ports)

    used = {r.a for r in runs} | {r.b for r in runs}
    keep_nodes = [n for n in g if not is_point(g, n) or n in used and is_anchor(g, n)]
    nodes = [node_record(g, n, ports.get(n, []), assumptions) for n in keep_nodes]
    edges = [edge_record(r, eid, assumptions) for r, eid in zip(runs, run_ids(runs))]
    if section:
        nodes, edges = apply_section(nodes, edges, section)
    if tags:
        apply_tags(nodes, edges, tags)

    graph = {
        "schema_version": "1.0",
        "source": "reference",
        "sheet": {"id": sheet_id, "image": rel_img,
                  "width_px": int(img.shape[1]) if img is not None else None,
                  "height_px": int(img.shape[0]) if img is not None else None,
                  "section_px": section},
        "assumptions": assumptions_list(assumptions),
        "nodes": nodes,
        "edges": edges,
        "repairs": [
            {"kind": "dropped_orphan_line", "items": dropped,
             "note": "Point chains touching no symbol/junction (e.g. text leader lines traced as pipes)."},
            {"kind": "snapped_dangling_end", "items": snapped,
             "note": f"Line ends within {SNAP_PX} px of a pipe became tees."},
            {"kind": "dropped_self_loop", "items": loop_items,
             "note": "Runs starting and ending on the same symbol (tracing artefacts) - no flow path."},
            {"kind": "split_crossing", "items": split,
             "note": "4-way crossings split into two straight pass-throughs."},
            *fix_log,
        ],
    }
    stats = {"self_loops": len(loops), "dropped": len(dropped), "snapped": len(snapped), "split": len(split),
             "flow_arrow": n_arrow, "flow_prop": n_prop, "runs": len(runs)}
    return graph, stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("graphml", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--section", type=lambda s: [float(v) for v in s.split(",")])
    ap.add_argument("--tags", type=Path)
    ap.add_argument("--assumptions", type=Path,
                    default=Path(__file__).resolve().parents[1] / "data" / "assumptions.yaml")
    ap.add_argument("--sheet-id")
    args = ap.parse_args()

    assumptions = yaml.safe_load(args.assumptions.read_text())
    tags = json.loads(args.tags.read_text()) if args.tags else None
    repo_root = Path(__file__).resolve().parents[2]
    graph, stats = convert(args.graphml.resolve(), assumptions, tags, args.section, args.sheet_id, repo_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(graph, indent=1))
    log.info("wrote %s: %d nodes, %d edges, %s", args.out, len(graph["nodes"]), len(graph["edges"]), stats)


if __name__ == "__main__":
    main()
