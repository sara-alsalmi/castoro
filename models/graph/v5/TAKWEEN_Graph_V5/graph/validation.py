"""Graph validation. Detects defects and reports them; it never edits the graph.

Hard errors are structural problems the builder should not hide (invalid ports, self-loops on pipes).
Everything else is a review item with an explanation for the engineer.
"""
from __future__ import annotations

from collections import Counter

import networkx as nx

from .ports import box_boundary_distance
from .schema import SIGNAL_EQUIPMENT, SOLID
from .topology import SEMANTIC_KINDS


def validate(G, S, cfg):
    errors, review = [], []
    equipment = [n for n, d in G.nodes(data=True) if d["kind"] == "equipment"]

    solid_deg, any_deg = Counter(), Counter()
    for u, v, d in S.edges(data=True):
        for n in (u, v):
            any_deg[n] += 1
            if d["network"] == SOLID:
                solid_deg[n] += 1

    isolated_hyd = [n for n in equipment
                    if G.nodes[n]["symbol_class"] not in SIGNAL_EQUIPMENT and solid_deg[n] == 0]
    isolated_any = [n for n in equipment if any_deg[n] == 0]
    for n in isolated_hyd:
        review.append(dict(kind="isolated_equipment", node=n, symbol_class=G.nodes[n]["symbol_class"],
                           needs_review=True))

    dangling = [n for n, d in G.nodes(data=True) if d["kind"] == "dangling_endpoint"]
    for n in dangling:
        review.append(dict(kind="dangling_endpoint", node=n, x=G.nodes[n]["x"], y=G.nodes[n]["y"],
                           needs_review=True))
        for eq in equipment:
            if _near_box(G.nodes[n], G.nodes[eq]["box"], cfg.port_tol_px):
                review.append(dict(kind="possible_missing_connection", node=n, equipment=eq,
                                   needs_review=True))
                break

    H = nx.Graph()
    for u, v, d in G.edges(data=True):
        if d.get("network") == SOLID:
            H.add_edge(u, v)
    solid_components = [c for c in nx.connected_components(H) if len(c) > 1]

    dup_nodes = Counter((d["kind"], round(d["x"], 1), round(d["y"], 1)) for _, d in G.nodes(data=True)
                        if "x" in d and "y" in d)
    for key, count in dup_nodes.items():
        if count > 1:
            review.append(dict(kind="duplicate_node_position", key=list(map(str, key)), count=count,
                               needs_review=True))

    dup_edges = Counter()
    for u, v, d in G.edges(data=True):
        if d["kind"] == "pipe":
            dup_edges[(min(u, v), max(u, v), d["network"], round(d["length_px"], 1))] += 1
    for key, count in dup_edges.items():
        if count > 1:
            review.append(dict(kind="possible_duplicate_edge", key=list(map(str, key)), count=count,
                               needs_review=True))

    for u, v, k, d in G.edges(keys=True, data=True):
        if u == v and d["kind"] == "pipe":
            errors.append(dict(kind="pipe_self_loop", edge=str(k)))

    for n, d in G.nodes(data=True):
        if d["kind"] != "port":
            continue
        eq = G.nodes[d["equipment"]]
        dist = box_boundary_distance((d["x"], d["y"]), eq["box"])
        if dist > 1.5:
            errors.append(dict(kind="invalid_port_position", node=n, distance_px=round(dist, 2)))

    for n, d in G.nodes(data=True):
        if d["kind"] in ("crossing", "junction") and d.get("needs_review"):
            review.append(dict(kind=f"{d['kind']}_review", node=n, reason=d.get("reason"), needs_review=True))

    for u, v, k, d in G.edges(keys=True, data=True):
        if d.get("flow_direction") == "conflict":
            review.append(dict(kind="conflicting_flow_evidence", edge=str(k), needs_review=True))

    stats = dict(
        equipment=len(equipment),
        ports=sum(1 for _, d in G.nodes(data=True) if d["kind"] == "port"),
        junctions=sum(1 for _, d in G.nodes(data=True) if d["kind"] == "junction"),
        crossings=sum(1 for _, d in G.nodes(data=True) if d["kind"] == "crossing"),
        dangling_endpoints=len(dangling),
        pipe_edges=sum(1 for _, _, d in G.edges(data=True) if d["kind"] == "pipe"),
        solid_components=len(solid_components),
        isolated_equipment_hydraulic=len(isolated_hyd),
        isolated_equipment_any_network=len(isolated_any),
        semantic_nodes=S.number_of_nodes(),
        semantic_edges=S.number_of_edges(),
        self_loops=sum(1 for u, v in G.edges() if u == v),
        review_items=len(review),
        hard_errors=len(errors),
    )
    return dict(stats=stats, errors=errors, review=review)


def _near_box(node, box, tol):
    x1, y1, x2, y2 = box
    return (x1 - tol <= node["x"] <= x2 + tol) and (y1 - tol <= node["y"] <= y2 + tol)
