"""Affected-area search with networkx.

Breadth-first over the process-pipe network from the changed items. The search includes but does not
pass through: closed valves, tanks, vessels, line ends, off-page connectors and equipment of unknown
type. Valves whose open state is only an assumption are treated as open (larger area = conservative);
the engineer confirms the bounds. Instruments tapped onto any area item are added.
"""
from __future__ import annotations

from collections import Counter, deque
from typing import Iterable

import networkx as nx

from .graph_model import GraphIndex
from .lines import process_graph

STOP_TYPES = {"tank", "vessel", "boundary", "inlet_outlet", "equipment"}


def affected_area(gi: GraphIndex, seed_nodes: Iterable[str], seed_edges: Iterable[str] = ()) -> dict:
    g: nx.Graph = process_graph(gi)
    seeds = list(dict.fromkeys(list(seed_nodes) + [n for e in seed_edges for n in (gi.edges[e]["from"], gi.edges[e]["to"])]))
    seen: set[str] = set()
    bounds: dict[str, str] = {}
    queue = deque(seeds)
    seed_set = set(seeds)
    while queue:
        n = queue.popleft()
        if n in seen:
            continue
        seen.add(n)
        typ = gi.node_type(n)
        reason = None
        if typ in STOP_TYPES:
            reason = {"tank": "tank", "vessel": "vessel", "boundary": "line end / section cut",
                      "inlet_outlet": "off-page connector", "equipment": "equipment (type unknown)"}[typ]
        elif typ == "valve" and gi.state(n) == "closed":
            reason = "closed valve"
        if reason and n not in seed_set:
            bounds[n] = reason
            continue
        if n in g:
            for m in g.neighbors(n):
                if m not in seen:
                    queue.append(m)
    edges = [e["id"] for e in gi.graph["edges"] if gi.is_process(e)
             and e["from"] in seen and e["to"] in seen
             and not (e["from"] in bounds and e["to"] in bounds)]
    instruments = []
    for n in list(seen):
        for t in gi.tap_edges(n):
            o = gi.other(t, n)
            if gi.node_type(o) == "instrument" and o not in seen:
                instruments.append(o)
                edges.append(t["id"])
    nodes = sorted(seen | set(instruments), key=lambda x: gi.node_pos[x])
    by_type = Counter(gi.node_type(n) for n in nodes)
    loops = [n for n in nodes if gi.subtype(n) in ("flow_controller", "temperature_controller", "level_controller",
                                                     "pressure_controller", "control")]
    unknown_equipment = [n for n in nodes if gi.node_type(n) == "equipment" and not gi.subtype_known(n)]
    return {
        "nodes": nodes,
        "edges": sorted(set(edges), key=lambda x: gi.edge_pos[x]),
        "bounds": [{"id": n, "label": gi.label(n), "reason": r} for n, r in bounds.items()],
        "by_type": dict(sorted(by_type.items())),
        "n_items": len([n for n in nodes if gi.node_type(n) != "junction"]),
        "n_pipes": len([e for e in edges if gi.is_process(gi.edges[e])]),
        "control_loops": [{"id": n, "label": gi.label(n), "subtype": gi.subtype(n)} for n in loops],
        "unknown_equipment": [{"id": n, "label": gi.label(n)} for n in unknown_equipment],
        "assumed_open_valves": len([n for n in nodes if gi.node_type(n) == "valve" and gi.state(n) is None]),
        # off-page connectors: the plant continues on another sheet; the analysis stops there
        "continues": sorted({gi.tag(n) or gi.label(n) for n, r in bounds.items() if r == "off-page connector"}),
    }


def summary_items(gi: GraphIndex, area: dict) -> list[dict]:
    """Rows for the plain-words message and the report (junctions omitted)."""
    rows = []
    for n in area["nodes"]:
        if gi.node_type(n) == "junction":
            continue
        service = ((gi.nodes[n].get("props") or {}).get("service") or {}).get("value")
        rows.append({"id": n, "label": gi.label(n), "type": gi.node_type(n), "subtype": gi.subtype(n), "service": service})
    return rows
