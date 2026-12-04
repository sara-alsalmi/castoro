"""Validate a graph.json: schema, counts, pump ports, dangling ends, demo checks.

Usage:
  python validate_graph.py <graph.json> [--tags simulation/data/sheet7_tags.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

import jsonschema
import networkx as nx

SCHEMA = Path(__file__).resolve().parents[1] / "schema" / "graph.schema.json"


def schema_errors(graph: dict) -> list[str]:
    validator = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text()))
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validator.iter_errors(graph)]


def pipe_graph(graph: dict, process_only: bool = True) -> nx.MultiGraph:
    """Undirected graph of pipe edges (instrument taps excluded by default)."""
    g = nx.MultiGraph()
    g.add_nodes_from(n["id"] for n in graph["nodes"])
    for e in graph["edges"]:
        if e["kind"] != "pipe":
            continue
        if process_only and e["props"]["role"]["value"] != "process":
            continue
        g.add_edge(e["from"], e["to"], key=e["id"])
    return g


def counts_by_type(graph: dict) -> dict[str, int]:
    return dict(sorted(collections.Counter(n["type"] for n in graph["nodes"]).items()))


def pump_port_problems(graph: dict) -> list[str]:
    """Every pump must have exactly 2 process pipe ports (suction + discharge)."""
    used = collections.Counter()
    for e in graph["edges"]:
        if e["kind"] == "pipe" and e["props"]["role"]["value"] == "process":
            used[e["from"]] += 1
            used[e["to"]] += 1
    bad = []
    for n in graph["nodes"]:
        if n["type"] != "pump":
            continue
        roles = sorted(p["role"]["value"] for p in n["ports"] if p["role"]["value"] != "tap")
        if used[n["id"]] != 2 or roles != ["discharge", "suction"]:
            bad.append(f"{n['id']} pipes={used[n['id']]} roles={roles}")
    return bad


def dangling_ends(graph: dict) -> list[str]:
    """Pipe ends that stop in mid-air (not at equipment, a junction or a section cut)."""
    return [n["id"] for n in graph["nodes"]
            if n["type"] == "boundary" and n["subtype"]["value"] == "open_end"]


def self_loops(graph: dict) -> list[str]:
    """Edges that start and end on the same node (must be none)."""
    return [e["id"] for e in graph["edges"] if e["from"] == e["to"]]


def duplicate_ids(graph: dict) -> list[str]:
    """Node or edge ids used more than once (break the viewer's keys)."""
    ids = [n["id"] for n in graph["nodes"]] + [e["id"] for e in graph["edges"]]
    return sorted({i for i in ids if ids.count(i) > 1})


def demo_check(graph: dict, chk: dict) -> dict[str, bool]:
    """Removing a valve keeps the discharge header fed through the other pumps."""
    g = pipe_graph(graph)
    g.remove_node(chk["remove"])
    header, suction = chk["discharge_header"], chk["suction_header"]
    res = {"header_connected": all(nx.has_path(g, header[0], h) for h in header[1:])}
    for pump in chk["through"]:
        others = [p for p in chk["through"] if p != pump]
        h = g.copy()
        h.remove_nodes_from(others)
        res[f"fed_through_{pump}"] = nx.has_path(h, suction, header[0])
    h = g.copy()
    h.remove_nodes_from(chk["through"])
    res[f"{chk['blocked']}_isolated_by_{chk['remove']}"] = not nx.has_path(h, suction, header[0])
    res["all"] = all(res.values())
    return res


def flow_known_ratio(graph: dict) -> float:
    proc = [e for e in graph["edges"] if e["kind"] == "pipe" and e["props"]["role"]["value"] == "process"]
    known = sum(e["props"]["flow"]["value"] == "forward" for e in proc)
    return known / max(len(proc), 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("graph", type=Path)
    ap.add_argument("--tags", type=Path, help="tags file with a demo_checks block")
    args = ap.parse_args()
    graph = json.loads(args.graph.read_text())

    errs = schema_errors(graph)
    print(f"schema: {'OK' if not errs else f'{len(errs)} errors'}")
    for e in errs[:10]:
        print("   ", e)
    print("nodes by type:", counts_by_type(graph))
    kinds = collections.Counter((e["kind"], e["props"]["role"]["value"]) for e in graph["edges"])
    print("edges:", {f"{k}/{r}": v for (k, r), v in sorted(kinds.items())})
    bad = pump_port_problems(graph)
    print(f"pumps with 2 pipe ports (suction+discharge): {'OK' if not bad else bad}")
    dang = dangling_ends(graph)
    print(f"dangling pipe ends: {len(dang)} {dang if dang else ''}")
    print(f"process pipes with known flow direction: {flow_known_ratio(graph):.0%}")
    for r in graph.get("repairs", []):
        print(f"repair {r['kind']}: {len(r['items'])} {r['items'] if len(r['items']) <= 6 else ''}")
    loops, dups = self_loops(graph), duplicate_ids(graph)
    print(f"self-loops: {len(loops)} {loops if loops else ''}")
    print(f"duplicate ids: {len(dups)} {dups if dups else ''}")
    ok = not errs and not bad and not dang and not loops and not dups
    if args.tags:
        chk = json.loads(args.tags.read_text()).get("demo_checks")
        if chk:
            res = demo_check(graph, chk)
            print(f'demo check "{chk["description"]}": {res["all"]}')
            for k, v in res.items():
                if k != "all":
                    print(f"    {k}: {v}")
            ok = ok and res["all"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
