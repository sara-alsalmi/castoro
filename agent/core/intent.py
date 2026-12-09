"""Change intent -> classification, JSON Patch (sandbox) and plain-words description.

No tag or node id is hard-coded: targets come from the request and the graph index.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from .graph_model import GraphIndex, usable
from .jsonpatch import pointer
from .lines import Line, line_through_node, trace_from_port

KINDS = ("resize_line", "close_valve", "open_valve", "replace_like_for_like")
LFL_ATTRIBUTES = ("type", "size", "pressure class", "materials", "fail position")
# A replaced item is physical: when a tag is shared by an item and its instrument bubble, take the item.
PHYSICAL = ["valve", "pump", "tank", "vessel", "heat_exchanger", "equipment", "fitting"]


@dataclass
class ChangeIntent:
    kind: str                                   # one of KINDS
    target: str                                 # tag or node id as written by the engineer
    side: Optional[str] = None                  # discharge | suction (resize of a pump line)
    from_nps: Optional[float] = None
    to_nps: Optional[float] = None
    same_attributes: list[str] = field(default_factory=list)
    text: str = ""

    def merged(self, other: "ChangeIntent") -> "ChangeIntent":
        d = asdict(self)
        for k, v in asdict(other).items():
            if v not in (None, "", []):
                d[k] = v
        return ChangeIntent(**d)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    ok: bool
    problem: Optional[dict] = None              # {"key": msg key, ...args}
    classification: str = ""                    # "like-for-like replacement" | "real change"
    target: Optional[str] = None
    line: Optional[Line] = None
    ops: list[dict] = field(default_factory=list)
    words: dict[str, Any] = field(default_factory=dict)
    seeds: list[str] = field(default_factory=list)
    seed_edges: list[str] = field(default_factory=list)


def _fmt_nps(v: Optional[float]) -> str:
    if v is None:
        return "?"
    return str(int(v)) if float(v).is_integer() else str(v)


def build_plan(gi: GraphIndex, intent: ChangeIntent, cr_id: str) -> Plan:
    if intent.kind not in KINDS:
        return Plan(False, {"key": "unsupported_kind", "kind": intent.kind})
    prefer = ["pump"] if intent.kind == "resize_line" and intent.side else (
        ["valve"] if intent.kind in ("close_valve", "open_valve") else PHYSICAL)
    m = gi.find(intent.target, prefer)
    if not m.exact:
        if m.suggestions:
            return Plan(False, {"key": "tag_suggest", "target": intent.target,
                                "suggestions": [f"{t} ({n})" for t, n in m.suggestions]})
        return Plan(False, {"key": "tag_not_found", "target": intent.target})
    if len(m.exact) > 1:
        return Plan(False, {"key": "tag_ambiguous", "target": intent.target,
                            "candidates": [f"{gi.label(n)} ({n}, {gi.node_type(n)})" for n in m.exact]})
    nid = m.exact[0]
    if intent.kind == "resize_line":
        return _plan_resize(gi, intent, nid, cr_id)
    if intent.kind in ("close_valve", "open_valve"):
        return _plan_valve_state(gi, intent, nid, cr_id)
    return _plan_lfl(gi, intent, nid, cr_id)


def _plan_resize(gi: GraphIndex, it: ChangeIntent, nid: str, cr_id: str) -> Plan:
    if it.to_nps is None:
        return Plan(False, {"key": "need_new_size", "target": gi.label(nid)})
    line: Optional[Line] = None
    if gi.node_type(nid) == "pump" or it.side:
        side = it.side or "discharge"
        ports = gi.ports_with_role(nid, side)
        if not ports:
            return Plan(False, {"key": "no_port", "target": gi.label(nid), "side": side})
        line = trace_from_port(gi, nid, ports[0])
    else:
        line = line_through_node(gi, nid)
    if line is None or not line.edges:
        return Plan(False, {"key": "no_line", "target": gi.label(nid)})
    line_name = f"{it.side or 'discharge'} line of {gi.label(nid)}" if gi.node_type(nid) == "pump" else f"line through {gi.label(nid)}"
    known = [gi.edges[e]["props"].get("nps") for e in line.edges]
    known = [p for p in known if usable(p)]
    to_v = float(it.to_nps)
    # nothing to change: the line already has the new size (a known, not assumed, value), or "from X to X"
    if (known and all(float(p["value"]) == to_v for p in known)) or (it.from_nps is not None and float(it.from_nps) == to_v):
        src = known[0].get("method") or known[0].get("source") if known else "as stated"
        return Plan(False, {"key": "already_size", "line": line_name, "size": f"{_fmt_nps(to_v)} in", "src": src})
    ops: list[dict] = []
    currents = []
    for eid in line.edges:
        i = gi.edge_pos[eid]
        old = gi.edges[eid]["props"].get("nps")
        path = pointer("edges", i, "props", "nps")
        if old is not None:
            ops.append({"op": "test", "path": path, "value": old})
            currents.append(old)
        new_v = int(it.to_nps) if float(it.to_nps).is_integer() else it.to_nps
        ops.append({"op": "add", "path": path, "value": {"value": new_v, "unit": "in", "source": "engineer",
                                                         "method": f"{cr_id} change request"}})
    cur = currents[0] if currents else None
    cur_txt = f"{_fmt_nps(cur['value'])} in ({cur['source']})" if cur else "not on the drawing"
    if it.from_nps is not None and (cur is None or float(cur["value"]) == float(it.from_nps)):
        cur_txt = f"{_fmt_nps(it.from_nps)} in (engineer)"     # the engineer stated the old size; the checks use it
    words = {
        "action": "resize_line",
        "line": line_name,
        "line_numbers": line.line_numbers,
        "from": cur_txt,
        "stated_from": _fmt_nps(it.from_nps) + " in" if it.from_nps is not None else None,
        "from_mismatch": bool(cur and it.from_nps is not None and float(cur["value"]) != float(it.from_nps)),
        # a known size in the graph (an approved change) wins over a different stated one; an assumed one does not
        "from_used": "graph" if usable(cur) else "stated",
        "to": f"{_fmt_nps(it.to_nps)} in",
        "start": f"{gi.label(line.start)} {gi.port_role(line.start, line.start_port) if line.start_port else ''}".strip(),
        "end": f"{gi.label(line.end)}" + (" (branch)" if gi.node_type(line.end) == "junction" else ""),
        "inline": [gi.label(n) for n in line.inline if gi.node_type(n) != "junction"],
        "instruments": [gi.label(n) for n in line.instruments],
        "n_pipes": len(line.edges),
        "edges": line.edges,
    }
    return Plan(True, None, "real change", nid, line, ops, words, [nid] + line.nodes, line.edges)


def _plan_valve_state(gi: GraphIndex, it: ChangeIntent, nid: str, cr_id: str) -> Plan:
    if gi.node_type(nid) != "valve":
        return Plan(False, {"key": "not_a_valve", "target": gi.label(nid), "type": gi.node_type(nid)})
    new = "closed" if it.kind == "close_valve" else "open"
    i = gi.node_pos[nid]
    old = gi.nodes[nid]["state"]
    if usable(old) and old.get("value") == new:
        return Plan(False, {"key": "already_state", "target": gi.label(nid), "state": new,
                            "src": old.get("method") or old.get("source")})
    ops = [{"op": "test", "path": pointer("nodes", i, "state"), "value": old},
           {"op": "replace", "path": pointer("nodes", i, "state"),
            "value": {"value": new, "source": "engineer", "method": f"{cr_id} change request"}}]
    line = line_through_node(gi, nid)
    words = {
        "action": it.kind, "valve": gi.label(nid), "id": nid, "subtype": gi.subtype(nid),
        "from": f"{old.get('value')} ({old.get('source')})", "to": new,
        "start": gi.label(line.start) if line else "?", "end": gi.label(line.end) if line else "?",
        "line_numbers": line.line_numbers if line else [],
    }
    return Plan(True, None, "real change", nid, line, ops, words, [nid], [])


def _plan_lfl(gi: GraphIndex, it: ChangeIntent, nid: str, cr_id: str) -> Plan:
    same = list(LFL_ATTRIBUTES) if not it.same_attributes or "all" in it.same_attributes else it.same_attributes
    missing = [a for a in LFL_ATTRIBUTES if a not in same]
    i = gi.node_pos[nid]
    note = f"like-for-like replacement ({cr_id}): same {', '.join(same)}"
    ops = [{"op": "add", "path": pointer("nodes", i, "props", "replacement"),
            "value": {"value": note, "source": "engineer", "method": f"{cr_id} change request"}}]
    words = {"action": "replace_like_for_like", "item": gi.label(nid), "id": nid,
             "type": f"{gi.subtype(nid)} {gi.node_type(nid)}".replace("_", " "),
             "same": same, "not_stated": missing}
    cls = "like-for-like replacement" if not missing else "real change"
    return Plan(True, None, cls, nid, None, ops, words, [nid], [])
