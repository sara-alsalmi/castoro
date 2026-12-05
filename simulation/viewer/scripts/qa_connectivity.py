"""Connection audit (QA): graph.json vs the reference GraphML, plus pump-bank engineering checks.

(c) Rebuilds the item/tee network straight from the raw GraphML (background dropped, 4-way crossings
    split into straight pass-throughs, chains of 2-way points walked) and compares it edge by edge
    with graph.json. Every difference is attributed to a logged converter repair or reported as
    unexplained.
(d) Pumps A/B/C: suction from the suction header, discharge to the discharge header, gate valve then
    check valve on each discharge, and the discharge header still connected with valve50 removed.

Usage: python scripts/qa_connectivity.py <graphml> <graph.json> <pumps graph.json> <out.json>
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import networkx as nx
import numpy as np

POINTS = {"connector", "crossing", "arrow", "border_node"}


def centre(d: dict) -> np.ndarray:
    return np.array([(d["xmin"] + d["xmax"]) / 2, (d["ymin"] + d["ymax"]) / 2])


def logged_fixes(gj: dict) -> tuple[dict[str, str], set[str]]:
    """Corrections the converter logged ('reference-fix' / 'rule'): nozzles merged into their vessel
    (nozzle -> vessel) and symbols that are not equipment (removed)."""
    merges, removed = {}, set()
    for r in gj.get("repairs", []):
        if r["kind"] == "nozzle_of_vessel":
            m = re.match(r"part of (\S+?):", r.get("note", ""))
            if m:
                merges.update({n: m.group(1) for n in r["items"]})
        elif r["kind"] == "not_equipment":
            removed.update(r["items"])
    return merges, removed


def raw_network(path: Path, merges: dict[str, str] | None = None, removed: set[str] | None = None) -> tuple[Counter, dict]:
    """Item/tee edges from the raw GraphML: a multiset of sorted (end, end) pairs. Logged corrections
    (vessel nozzles contracted into the vessel, non-equipment symbols removed) are applied first."""
    g = nx.read_graphml(path)
    g.remove_nodes_from([n for n, d in g.nodes(data=True) if d["label"] == "background"])
    g.remove_nodes_from([n for n in (removed or ()) if n in g])
    for n, host in (merges or {}).items():
        if n in g and host in g:
            g = nx.contracted_nodes(g, host, n, self_loops=False)
    pt = lambda n: g.nodes[n]["label"] in POINTS  # noqa: E731
    # crossings are pass-throughs, not connections: pair the most opposite legs
    for n in [n for n in g if pt(n) and g.degree(n) == 4]:
        nb = list(g[n])
        dirs = [(centre(g.nodes[m]) - centre(g.nodes[n])) for m in nb]
        dirs = [v / (np.linalg.norm(v) or 1) for v in dirs]
        pairs = min([((0, 1), (2, 3)), ((0, 2), (1, 3)), ((0, 3), (1, 2))],
                    key=lambda pr: sum(float(dirs[i] @ dirs[j]) for i, j in pr))
        attrs = dict(g.nodes[n])
        for k, (i, j) in enumerate(pairs):
            g.add_node(f"{n}_{'ab'[k]}", **attrs)
            g.add_edge(f"{n}_{'ab'[k]}", nb[i]); g.add_edge(f"{n}_{'ab'[k]}", nb[j])
        g.remove_node(n)
    anchor = lambda n: not pt(n) or g.degree(n) >= 3  # noqa: E731  items and tees
    edges: Counter = Counter()
    open_ends, seen = [], set()
    for a in [n for n in g if anchor(n)]:
        for first in g[a]:
            prev, cur, chain = a, first, []
            while not anchor(cur) and g.degree(cur) == 2:
                chain.append(cur)
                prev, cur = cur, next(m for m in g[cur] if m != prev)
            key = (a, first, cur, chain[-1] if chain else a)
            if anchor(cur):
                k = tuple(sorted((a, cur))) + (min(first, chain[-1] if chain else a),)
                if k in seen:
                    continue
                seen.add(k)
                edges[tuple(sorted((a, cur)))] += 1
            else:
                open_ends.append({"from": a, "open_end": cur})
    # chains with no anchor at all (annotation leaders) never show up above; count them
    orphan = [sorted(c) for c in nx.connected_components(g) if not any(anchor(n) for n in c) and len(c) > 1]
    labels = {n: g.nodes[n]["label"] for n in g}
    return edges, {"open_ends": open_ends, "orphan_chains": orphan, "labels": labels,
                   "isolated_items": [n for n in g if not pt(n) and g.degree(n) == 0]}


def json_network(gj: dict) -> Counter:
    return Counter(tuple(sorted((e["from"], e["to"]))) for e in gj["edges"])


def compare(graphml: Path, gj: dict) -> dict:
    merges, removed = logged_fixes(gj)
    raw, info = raw_network(graphml, merges, removed)
    mine = json_network(gj)
    repairs = {r["kind"]: r["items"] for r in gj.get("repairs", [])}
    snapped = set(repairs.get("snapped_dangling_end", []))
    loops = {s.split(" ")[0] for s in repairs.get("dropped_self_loop", [])}
    base = lambda n: n.split("_")[0] if n.endswith(("_a", "_b")) else n  # noqa: E731
    only_raw = []
    for (a, b), k in (raw - mine).items():
        why = None
        if a == b and a in loops:
            why = "self-loop on one symbol (tracing artefact), dropped by converter"
        elif snapped & {a, b} or any(o["open_end"] in snapped for o in info["open_ends"]):
            # a snapped end splits one raw edge into two through a new tee
            if any(s in (a, b) for s in snapped) or any((a, b) == tuple(sorted((u, v))) for u in (a, b) for v in snapped):
                why = "split by a snapped tee"
        only_raw.append({"edge": [a, b], "count": k, "explained": why})
    only_json = []
    for (a, b), k in (mine - raw).items():
        why = "new tee from a snapped dangling end" if ({a, b} & snapped) else None
        only_json.append({"edge": [a, b], "count": k, "explained": why})
    # raw edges that snapping replaced: a-b in raw, a-s and s-b in json for a snapped s
    for r in only_raw:
        a, b = r["edge"]
        if r["explained"] is None:
            for s in snapped:
                if mine.get(tuple(sorted((a, s)))) and mine.get(tuple(sorted((s, b)))):
                    r["explained"] = f"split by snapped tee {s}"
    # item-to-item reachability (tees are connections, crossings are not): same partition?
    def comps(edges: Counter, keep) -> list[frozenset]:
        h = nx.Graph(); h.add_edges_from(e for e in edges if e[0] != e[1])
        return [frozenset(n for n in c if keep(n)) for c in nx.connected_components(h)]
    items = {n["id"] for n in gj["nodes"] if n["type"] not in ("junction", "boundary")}
    rc = {c for c in comps(raw, lambda n: n in items) if c}
    jc = {c for c in comps(mine, lambda n: n in items) if c}
    return {
        "raw_edges": sum(raw.values()), "json_edges": sum(mine.values()),
        "common_edges": sum((raw & mine).values()),
        "only_in_graphml": only_raw, "only_in_graph_json": only_json,
        "raw_open_ends": info["open_ends"], "raw_orphan_chains": len(info["orphan_chains"]),
        "item_groups_raw": len(rc), "item_groups_json": len(jc),
        "item_groups_differ": [sorted(c) for c in rc ^ jc],
    }


def pump_checks(gj: dict) -> dict:
    g = nx.MultiGraph()
    node = {n["id"]: n for n in gj["nodes"]}
    for e in gj["edges"]:
        g.add_edge(e["from"], e["to"], key=e["id"], fp=e["from_port"], tp=e["to_port"], role=e["props"].get("role", {}).get("value"))
    role = lambda nid, pid: next((p.get("role", {}).get("value") for p in node[nid]["ports"] if p["id"] == pid), None)  # noqa: E731
    sub = lambda nid: (node[nid].get("subtype") or {}).get("value")  # noqa: E731
    pumps = {"A": "pump44", "B": "pump45", "C": "pump46"}

    def side(pump: str, want: str) -> list[str]:
        """Items in order from the pump's <want> port to the first header tee (a tee with 2 process legs on the far side)."""
        for u, v, k, d in g.edges(pump, keys=True, data=True):
            pid = d["fp"] if gj_edge[k]["from"] == pump else d["tp"]
            if role(pump, pid) != want:
                continue
            path, prev, cur = [], pump, v
            while True:
                path.append(cur)
                if node[cur]["type"] == "boundary":
                    return path
                nxt = [w for _, w, kk, dd in g.edges(cur, keys=True, data=True) if w != prev and dd["role"] != "instrument_tap"]
                if node[cur]["type"] == "junction" and len(nxt) >= 2:
                    return path  # header tee: the line splits / joins here
                if not nxt:
                    return path
                prev, cur = cur, nxt[0]
        return []

    gj_edge = {e["id"]: e for e in gj["edges"]}
    out = {}
    suct_heads, dis_heads = {}, {}
    for name, p in pumps.items():
        s, d = side(p, "suction"), side(p, "discharge")
        suct_heads[name], dis_heads[name] = s[-1] if s else None, d[-1] if d else None
        valves = [(x, sub(x)) for x in d if node[x]["type"] == "valve"]
        out[name] = {"pump": p, "tag": (node[p].get("tag") or {}).get("value"),
                     "suction_path": s, "discharge_path": d,
                     "discharge_valves": valves,
                     "gate_then_check": [v[1] for v in valves] == ["gate", "check"]}
    # the two header nets: tees reachable from the header tees without passing through a pump or valve
    def net(start: str) -> set[str]:
        seen, todo = {start}, [start]
        while todo:
            c = todo.pop()
            for w in g[c]:
                if w not in seen and node[w]["type"] in ("junction", "boundary"):
                    seen.add(w); todo.append(w)
        return seen
    sn = set().union(*(net(h) for h in suct_heads.values() if h))
    dn = set().union(*(net(h) for h in dis_heads.values() if h))
    for name in pumps:
        out[name]["suction_on_suction_header"] = suct_heads[name] in sn and suct_heads[name] not in dn
        out[name]["discharge_on_discharge_header"] = dis_heads[name] in dn and dis_heads[name] not in sn
    out["suction_header"], out["discharge_header"] = sorted(sn), sorted(dn)
    out["headers_separate"] = not (sn & dn)
    # remove valve50 (pump B discharge gate): header must stay one piece, fed by A and C. Pumps are
    # removed too, so nothing counts as "connected" by going backwards through another pump's casing.
    h = nx.Graph(g); h.remove_nodes_from(["valve50", *pumps.values()])
    comp = nx.node_connected_component(h, sorted(dn)[0])
    first = {k: out[k]["discharge_path"][0] for k in pumps}
    out["without_valve50"] = {
        "discharge_header_one_piece": dn <= comp,
        "pump_A_discharge_reaches_header": first["A"] in comp,
        "pump_C_discharge_reaches_header": first["C"] in comp,
        "pump_B_discharge_isolated": first["B"] not in comp,
    }
    return out


def main() -> None:
    graphml, full, pumps, out = (Path(a) for a in sys.argv[1:5])
    gj = json.loads(full.read_text(encoding="utf-8"))
    gp = json.loads(pumps.read_text(encoding="utf-8"))
    res = {"graphml_vs_graph_json": compare(graphml, gj), "pump_bank": pump_checks(gp), "pump_bank_full_sheet": pump_checks(gj)}
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    c = res["graphml_vs_graph_json"]
    print(json.dumps({k: v for k, v in c.items() if k not in ("raw_open_ends",)}, indent=1))
    print("raw open ends:", c["raw_open_ends"])
    for k in ("A", "B", "C"):
        print(k, json.dumps(res["pump_bank"][k]))
    print(json.dumps({k: res["pump_bank"][k] for k in ("suction_header", "discharge_header", "headers_separate", "without_valve50")}))
    print("full sheet:", json.dumps({k: res["pump_bank_full_sheet"][k] for k in ("headers_separate", "without_valve50")}))


if __name__ == "__main__":
    main()
