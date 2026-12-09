"""Line tracing and topology helpers on the process-pipe network.

A "line" runs from an equipment port through inline items (2-way valves, fittings, tees that only
carry instrument taps) and stops at a real branch (tee with >= 3 process pipes) or at equipment.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Iterable, Optional

import networkx as nx

from .graph_model import GraphIndex

INLINE_TYPES = {"valve", "fitting", "junction"}
SINK_TYPES = {"tank", "vessel", "inlet_outlet", "boundary"}


@dataclass
class Line:
    start: str
    start_port: Optional[str]
    end: str
    edges: list[str]
    nodes: list[str]                      # ordered, start .. end
    direction: str                        # "from_start" | "to_start" | "unknown"
    instruments: list[str] = field(default_factory=list)
    line_numbers: list[str] = field(default_factory=list)

    @property
    def inline(self) -> list[str]:
        return self.nodes[1:-1]


def _inline(gi: GraphIndex, nid: str) -> bool:
    return gi.node_type(nid) in INLINE_TYPES and len(gi.process_edges(nid)) == 2


def trace_from_port(gi: GraphIndex, nid: str, port: str) -> Optional[Line]:
    first = [e for e in gi.process_edges(nid) if gi.port_of(e, nid) == port]
    if not first:
        return None
    edges, nodes, cur, e = [], [nid], nid, first[0]
    while True:
        nxt = gi.other(e, cur)
        edges.append(e["id"])
        nodes.append(nxt)
        if nxt == nid or not _inline(gi, nxt) or len(edges) > 500:
            break
        e = [x for x in gi.process_edges(nxt) if x["id"] != e["id"]][0]
        cur = nxt
    role = gi.port_role(nid, port)
    direction = {"discharge": "from_start", "out": "from_start", "suction": "to_start", "in": "to_start"}.get(role, "unknown")
    line = Line(nid, port, nodes[-1], edges, nodes, direction)
    _decorate(gi, line)
    return line


def line_through_node(gi: GraphIndex, nid: str) -> Optional[Line]:
    """For an inline item (e.g. a valve): extend both ways to the line ends."""
    pe = gi.process_edges(nid)
    if not pe:
        return None
    halves = []
    for e in pe[:2]:
        edges, nodes, cur, cur_e = [], [], nid, e
        while True:
            nxt = gi.other(cur_e, cur)
            edges.append(cur_e["id"])
            nodes.append(nxt)
            if nxt == nid or not _inline(gi, nxt) or len(edges) > 500:
                break
            cur_e = [x for x in gi.process_edges(nxt) if x["id"] != cur_e["id"]][0]
            cur = nxt
        halves.append((edges, nodes))
    a_edges, a_nodes = halves[0]
    b_edges, b_nodes = halves[1] if len(halves) > 1 else ([], [])
    nodes = list(reversed(a_nodes)) + [nid] + b_nodes
    edges = list(reversed(a_edges)) + b_edges
    line = Line(nodes[0], None, nodes[-1], edges, nodes, "unknown")
    _decorate(gi, line)
    return line


def _decorate(gi: GraphIndex, line: Line) -> None:
    for n in line.nodes:
        for t in gi.tap_edges(n):
            o = gi.other(t, n)
            if gi.node_type(o) == "instrument" and o not in line.instruments:
                line.instruments.append(o)
    for eid in line.edges:
        ln = gi.edges[eid]["line_no"].get("value")
        if ln and ln not in line.line_numbers:
            line.line_numbers.append(ln)


def process_graph(gi: GraphIndex, drop: Iterable[str] = ()) -> nx.Graph:
    """Undirected process network (instrument taps excluded)."""
    g = nx.Graph()
    g.add_nodes_from(n for n in gi.nodes if gi.node_type(n) != "instrument")
    for e in gi.graph["edges"]:
        if gi.is_process(e):
            g.add_edge(e["from"], e["to"])
    g.remove_nodes_from([d for d in drop if d in g])
    return g


def port_neighbour(gi: GraphIndex, nid: str, role: str) -> Optional[str]:
    for p in gi.ports_with_role(nid, role):
        for e in gi.process_edges(nid):
            if gi.port_of(e, nid) == p:
                return gi.other(e, nid)
    return None


def pumps(gi: GraphIndex) -> list[str]:
    return [n for n in gi.nodes if gi.node_type(n) == "pump"]


def closed_valves(gi: GraphIndex) -> list[str]:
    return [n for n in gi.nodes if gi.node_type(n) == "valve" and gi.state(n) == "closed"]


def _header_connected(gi: GraphIndex, a: str, b: str) -> bool:
    """a and b joined through tees only (a header), not through valves, pumps or equipment."""
    if a == b:
        return True
    keep = [n for n in gi.nodes if gi.node_type(n) == "junction"] + [a, b]
    h = process_graph(gi).subgraph(keep)
    return a in h and b in h and nx.has_path(h, a, b)


def parallel_pumps(gi: GraphIndex, pump: str) -> list[str]:
    """Pumps whose suction lines and discharge lines both end on the same header
    (line ends joined through tees only)."""
    def ends(p: str) -> Optional[tuple[str, str]]:
        d = [trace_from_port(gi, p, q) for q in gi.ports_with_role(p, "discharge")]
        s = [trace_from_port(gi, p, q) for q in gi.ports_with_role(p, "suction")]
        if not d or not s or d[0] is None or s[0] is None:
            return None
        return d[0].end, s[0].end

    e0 = ends(pump)
    if e0 is None:
        return []
    out = []
    for p in pumps(gi):
        if p == pump:
            continue
        e1 = ends(p)
        if e1 and _header_connected(gi, e0[0], e1[0]) and _header_connected(gi, e0[1], e1[1]):
            out.append(p)
    return out


def discharge_has_outlet(gi: GraphIndex, pump: str, extra_closed: Iterable[str] = ()) -> Optional[bool]:
    """Can the pump discharge still reach a sink (tank, vessel, off-page, line end) or its own suction
    side (minimum-flow line) without passing through a closed valve or another pump?
    None if the pump has no discharge port in the drawing."""
    d0 = port_neighbour(gi, pump, "discharge")
    if d0 is None:
        return None
    blocked = set(closed_valves(gi)) | set(extra_closed) | set(pumps(gi))
    h = process_graph(gi, drop=blocked)
    if d0 not in h:
        return False
    comp = nx.node_connected_component(h, d0)
    s0 = port_neighbour(gi, pump, "suction")
    return any(gi.node_type(n) in SINK_TYPES for n in comp) or (s0 is not None and s0 in comp)


def _check_dir(gi: GraphIndex, nid: str) -> Optional[tuple[str, str]]:
    """(inlet port, outlet port) of a check valve from its port roles, None if not known."""
    ins = gi.ports_with_role(nid, "in")
    outs = gi.ports_with_role(nid, "out")
    return (ins[0], outs[0]) if ins and outs else None


def _downstream(e: dict, n: str) -> bool:
    """Can flow leave node n along pipe e? Uses the drawn flow arrow when known (forward = from -> to)."""
    f = (e["props"].get("flow") or {})
    if f.get("source") in ("assumption", "unknown") or f.get("value") not in ("forward", "backward"):
        return True
    return (e["from"] == n) == (f["value"] == "forward")


def discharge_path_search(gi: GraphIndex, pump: str, closed: Iterable[str] = ()) -> Optional[dict]:
    """Where can the pump discharge still go? Breadth-first over process pipes from the discharge port.

    Respects closed valves (drawing state if not an assumption, plus `closed`), check-valve direction
    (entered only through its inlet port; both ways if its ports have no in/out role), drawn flow arrows
    and other pumps (passed only from suction to discharge, never if stopped). Returns {"has_path", "reached": [...sink ids...], "own_suction": bool,
    "unknown_check_valves": [...]} or None if the pump has no discharge port on the drawing."""
    dports = gi.ports_with_role(pump, "discharge")
    if not dports:
        return None
    blocked = set(closed_valves(gi)) | set(closed)
    suction_side = port_neighbour(gi, pump, "suction")
    start = [e for e in gi.process_edges(pump) if gi.port_of(e, pump) == dports[0]]
    seen: set[str] = set()
    reached: list[str] = []
    unknown_cv: list[str] = []
    own_suction = False
    queue: deque = deque((gi.other(e, pump), gi.port_of(e, gi.other(e, pump))) for e in start)
    while queue:
        n, in_port = queue.popleft()
        if n in seen or n == pump:
            continue
        typ = gi.node_type(n)
        if typ == "valve" and n in blocked:
            continue
        cv_out: Optional[str] = None
        if typ == "pump":                          # pumps in series pass flow from suction to discharge
            sp, dp = gi.ports_with_role(n, "suction"), gi.ports_with_role(n, "discharge")
            if gi.state(n) == "stopped" or not sp or not dp or in_port != sp[0]:
                continue
            cv_out = dp[0]
        elif typ == "valve" and gi.subtype(n) == "check":
            d = _check_dir(gi, n)
            if d is None:
                unknown_cv.append(n)
            elif in_port != d[0]:
                continue                           # reverse flow through a check valve
            else:
                cv_out = d[1]
        seen.add(n)
        if n == suction_side:
            own_suction = True
        if typ in SINK_TYPES:
            reached.append(n)
            continue
        for e in gi.process_edges(n):
            if cv_out is not None and gi.port_of(e, n) != cv_out:
                continue
            if not _downstream(e, n):
                continue
            m = gi.other(e, n)
            if m not in seen:
                queue.append((m, gi.port_of(e, m)))
    return {"has_path": bool(reached) or own_suction, "reached": reached, "own_suction": own_suction,
            "unknown_check_valves": unknown_cv}


def suction_has_source(gi: GraphIndex, pump: str, closed: Iterable[str] = ()) -> Optional[bool]:
    """Can the pump still draw liquid? Breadth-first upstream from the suction port to a tank, vessel or line end.

    Closed valves (drawing state plus `closed`) block; other pumps are not passed; a check valve is passed only
    from its outlet towards its inlet (both ways if its direction is unknown). None if no suction port."""
    sports = gi.ports_with_role(pump, "suction")
    if not sports:
        return None
    blocked = set(closed_valves(gi)) | set(closed)
    start = [e for e in gi.process_edges(pump) if gi.port_of(e, pump) == sports[0]]
    seen: set[str] = {pump}
    queue: deque = deque((gi.other(e, pump), gi.port_of(e, gi.other(e, pump))) for e in start)
    while queue:
        n, in_port = queue.popleft()
        if n in seen:
            continue
        seen.add(n)
        typ = gi.node_type(n)
        if (typ == "valve" and n in blocked) or typ == "pump":
            continue
        if typ in SINK_TYPES:
            return True
        out_port: Optional[str] = None
        if typ == "valve" and gi.subtype(n) == "check":
            d = _check_dir(gi, n)
            if d is not None:
                if in_port != d[1]:
                    continue                       # reached from its inlet: liquid cannot flow back through it
                out_port = d[0]
        for e in gi.process_edges(n):
            if out_port is not None and gi.port_of(e, n) != out_port:
                continue
            m = gi.other(e, n)
            if m not in seen:
                queue.append((m, gi.port_of(e, m)))
    return False


def endpoints_from(gi: GraphIndex, start: str, removed_nodes: Iterable[str] = (),
                   removed_edges: Iterable[str] = ()) -> set[str]:
    """Pumps, sinks and other tanks/vessels reachable from `start` over process pipes, not passing
    through tanks/vessels/pumps (they are endpoints) nor the removed items."""
    rn, re_ = set(removed_nodes), set(removed_edges)
    stop = {"tank", "vessel", "pump"} | SINK_TYPES
    seen, out = {start}, set()
    queue = deque([start])
    while queue:
        n = queue.popleft()
        for e in gi.process_edges(n):
            if e["id"] in re_:
                continue
            m = gi.other(e, n)
            if m in seen or m in rn:
                continue
            seen.add(m)
            if gi.node_type(m) in stop:
                out.add(m)
                continue
            queue.append(m)
    return out


def pumps_feeding(gi: GraphIndex, node: str) -> list[str]:
    """Pumps whose discharge reaches `node` without passing through a tank/vessel or another pump."""
    out = []
    for p in pumps(gi):
        d0 = port_neighbour(gi, p, "discharge")
        if d0 is None:
            continue
        blockers = [n for n in gi.nodes if gi.node_type(n) in ("tank", "vessel") or (gi.node_type(n) == "pump")]
        h = process_graph(gi, drop=blockers)
        if d0 == node or (d0 in h and node in h and nx.has_path(h, d0, node)):
            out.append(p)
    return out


def recirculation_path(gi: GraphIndex, pump: str, closed: str) -> Optional[bool]:
    """With valve `closed` shut, is there a path from the pump discharge back to its suction side
    (a minimum-flow / recirculation line) that avoids the pump itself?"""
    d0, s0 = port_neighbour(gi, pump, "discharge"), port_neighbour(gi, pump, "suction")
    if d0 is None or s0 is None:
        return None
    h = process_graph(gi, drop=[closed] + [n for n in gi.nodes if gi.node_type(n) in ("tank", "vessel", "pump")])
    return d0 in h and s0 in h and nx.has_path(h, d0, s0)
