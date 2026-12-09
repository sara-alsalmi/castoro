"""Geometric MultiGraph assembly and the simplified semantic equipment connectivity graph.

Geometric graph (detailed representation):
  nodes: equipment, port, junction, crossing, bend, dangling_endpoint
  edges: pipe (solid or non-solid network), equipment_port
Semantic graph (simplified representation):
  nodes: equipment and junction nodes only
  edges: a semantic pair is connected when a path of pipes and ports joins them within one network.
         Paths never continue through another semantic node. A crossing is passed only straight
         through (opposite arms); pipes meeting a crossing at other angles are not joined.
"""
from __future__ import annotations

import json

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from .line_reconstruction import endpoint_xy
from .schema import NON_SOLID, SIGNAL_EQUIPMENT, SOLID, polyline_length, unit

SEMANTIC_KINDS = {"equipment", "junction"}


def _group_endpoints(segs, items, tol=2.0):
    """Union-find over unassigned endpoints of the same network that coincide within tol."""
    if not items:
        return []
    pos = np.array([endpoint_xy(segs, i, e) for i, e in items])
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in cKDTree(pos).query_pairs(tol):
        if segs[items[a][0]]["type"] != segs[items[b][0]]["type"]:
            continue
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    groups = {}
    for k in range(len(items)):
        groups.setdefault(find(k), []).append(items[k])
    return list(groups.values())


def build_geometric(segs, equipment, ports, nodes, node_assign, port_assign):
    G = nx.MultiGraph()
    eq_ids = []
    for k, e in enumerate(equipment):
        nid = f"EQ-{k:03d}"
        eq_ids.append(nid)
        x1, y1, x2, y2 = e["box"]
        G.add_node(nid, kind="equipment", symbol_class=e["class"], x=(x1 + x2) / 2, y=(y1 + y2) / 2,
                   box=[float(v) for v in e["box"]], score=float(e["score"]),
                   vgg16_label=e.get("vgg16_label") or "", needs_review=bool(e["needs_review"] or e["reasons"]),
                   reasons=list(e["reasons"]), tags=list(e.get("tags", [])))

    pt_ids = []
    for k, p in enumerate(ports):
        nid = f"PT-{k:03d}"
        pt_ids.append(nid)
        eid = eq_ids[p["equipment"]]
        G.add_node(nid, kind="port", x=float(p["xy"][0]), y=float(p["xy"][1]), side=p["side"],
                   network=p["network"], equipment=eid, needs_review=False, reasons=[])
        ex, ey = G.nodes[eid]["x"], G.nodes[eid]["y"]
        G.add_edge(eid, nid, key=f"PE-{k:03d}", kind="equipment_port", network=p["network"],
                   polyline=[[ex, ey], [float(p["xy"][0]), float(p["xy"][1])]], length_px=0.0,
                   origin="port_match", repaired=False, confidence=1.0, flow_direction="unknown",
                   start_node=eid, end_node=nid, needs_review=False, reasons=[])

    node_ids = []
    jc = cc = 0
    for n in nodes:
        if n["kind"] == "junction":
            nid = f"JN-{jc:03d}"
            jc += 1
            attrs = dict(kind="junction", arms=int(n["arms"]))
        else:
            nid = f"CR-{cc:03d}"
            cc += 1
            attrs = dict(kind="crossing", arms_solid=int(n["arms_solid"]), arms_nonsolid=int(n["arms_nonsolid"]))
        node_ids.append(nid)
        G.add_node(nid, x=float(n["xy"][0]), y=float(n["xy"][1]), score=float(n.get("score", 0.0)),
                   needs_review=bool(n["needs_review"]), reason=n["reason"], **attrs)

    terminal = {}
    for (i, e), ni in node_assign.items():
        terminal[(i, e)] = node_ids[ni]
    for (i, e), pi in port_assign.items():
        terminal[(i, e)] = pt_ids[pi]

    leftovers = [(i, e) for i in range(len(segs)) for e in (0, 1) if (i, e) not in terminal]
    unlabeled = 0
    for members in _group_endpoints(segs, leftovers):
        i0, e0 = members[0]
        net = segs[i0]["type"]
        xy = np.mean([endpoint_xy(segs, i, e) for i, e in members], axis=0)
        x, y = float(xy[0]), float(xy[1])
        if len(members) == 1:
            nid = f"EP-{i0:04d}-{e0}"
            G.add_node(nid, kind="dangling_endpoint", x=x, y=y, network=net, needs_review=True, reason="dangling")
        elif len(members) == 2:
            nid = f"BD-{i0:04d}-{e0}"
            G.add_node(nid, kind="bend", x=x, y=y, network=net, needs_review=False, reason="elbow")
        else:
            nid = f"JN-U{unlabeled:03d}"
            unlabeled += 1
            G.add_node(nid, kind="junction", x=x, y=y, network=net, arms=len(members),
                       needs_review=True, reason="unlabeled_branch")
        for m in members:
            terminal[m] = nid

    for i, s in enumerate(segs):
        u, v = terminal[(i, 0)], terminal[(i, 1)]
        G.add_edge(u, v, key=f"SG-{i:04d}", kind="pipe", network=s["type"],
                   polyline=[[float(p[0]), float(p[1])] for p in s["points"]],
                   length_px=float(polyline_length(s["points"])), origin=s["origin"],
                   repaired=bool(s.get("repaired", False)), confidence=float(s.get("confidence", 1.0)),
                   flow_direction="unknown", start_node=u, end_node=v,
                   needs_review=bool(s.get("repaired", False)) or s["type"] == NON_SOLID, reasons=[])
    return G


def _usable(d, network):
    return d.get("network") == network and d.get("kind") in ("pipe", "equipment_port")


def _arm_dir(G, node, other, key):
    d = G.get_edge_data(node, other, key)
    poly = np.asarray(d["polyline"], float)
    if len(poly) < 2:
        return None
    v = poly[1] - poly[0] if d["start_node"] == node else poly[-2] - poly[-1]
    n = unit(v)
    return n if np.linalg.norm(n) > 0 else None


def _reach(G, start, network, straight_cos):
    """Semantic nodes reachable from start in one network, with the edge-key path to each."""
    results = {}
    seen = set()
    stack = []
    for _, m, k, d in G.edges(start, keys=True, data=True):
        if _usable(d, network):
            stack.append((m, k, start, (k,)))
    while stack:
        node, key, prev, path = stack.pop()
        if (node, key) in seen:
            continue
        seen.add((node, key))
        if node == start:
            continue
        kind = G.nodes[node]["kind"]
        if kind in SEMANTIC_KINDS:
            results.setdefault(node, path)
            continue
        if kind == "dangling_endpoint":
            continue
        d_in = _arm_dir(G, node, prev, key) if kind == "crossing" else None
        for _, m, k, d in G.edges(node, keys=True, data=True):
            if k == key or not _usable(d, network):
                continue
            if kind == "crossing":
                if d_in is None:
                    continue
                d_out = _arm_dir(G, node, m, k)
                if d_out is None or float(d_in @ d_out) > straight_cos:
                    continue
            stack.append((m, k, node, path + (k,)))
    return results


def semantic_graph(G, straight_cos):
    S = nx.MultiGraph()
    for n, d in G.nodes(data=True):
        if d["kind"] in SEMANTIC_KINDS:
            S.add_node(n, kind=d["kind"], symbol_class=d.get("symbol_class", "junction"))
    seen = set()
    for s in list(S.nodes):
        for network in (SOLID, NON_SOLID):
            for t, path in _reach(G, s, network, straight_cos).items():
                if t not in S:
                    continue
                key = (min(s, t), max(s, t), network)
                if key in seen:
                    continue
                seen.add(key)
                S.add_edge(s, t, key=network, network=network, path=list(path))
    return S
