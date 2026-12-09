"""Attach what OCR+NLP read to the graph: tags to symbols, line numbers and specs to pipes.

Rules (distances in original sheet pixels; v7 values where v7 had one):
  instrument_tag     -> the instrument/valve whose box holds the text, else the nearest within 40 px
  equipment_tag      -> the pump/tank/equipment box that holds the text, else the nearest within 300 px
  drawing_reference  -> the inlet/outlet box that holds it, else the nearest within 60 px
  valve_state        -> the nearest valve within 60 px
  line_number, line_spec, pipe_size -> the nearest pipe within 60 px (a vertical label prefers a vertical pipe)
Everything written carries source "ocr" and the OCR confidence; an existing value is kept unless it is a default
assumption (a valve state 'open' assumed, 'N.C.' read on the drawing).
Two texts that claim the same field: the closer one wins and the other is kept as an alternative.
Values (pressures, flows, set points) are listed in the text file as candidates only: the engineer confirms them.
"""
from __future__ import annotations

import logging
import math

from . import nlp

log = logging.getLogger("recognition.text_link")

TAG_MAX, EQUIP_MAX, REF_MAX, STATE_MAX, LINE_MAX = 40.0, 300.0, 60.0, 60.0, 60.0
ORIENT_PENALTY = 25.0

INSTR_TYPES = ("instrument", "valve")
EQUIP_TYPES = ("pump", "tank", "vessel", "heat_exchanger", "equipment")


def _box_dist(p, b) -> float:
    return math.hypot(max(b[0] - p[0], 0.0, p[0] - b[2]), max(b[1] - p[1], 0.0, p[1] - b[3]))


def _seg_dist(p, a, b) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _center(box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _nearest_node(p, nodes, types, max_d):
    best = None
    for n in nodes:
        if n["type"] in types:
            d = _box_dist(p, n["bbox_px"])
            if d <= max_d and (best is None or (d, types.index(n["type"])) < best[0]):
                best = ((d, types.index(n["type"])), n)
    return (best[1], best[0][0]) if best else (None, None)


def _nearest_edge(p, vertical, edges, max_d):
    best = None
    for e in edges:
        if e["kind"] != "pipe":
            continue
        pl = e["props"].get("polyline_px", {}).get("value") or []
        for a, b in zip(pl, pl[1:]):
            d = _seg_dist(p, a, b)
            if d > max_d:
                continue
            seg_vertical = abs(b[1] - a[1]) > abs(b[0] - a[0])
            cost = d + (0.0 if seg_vertical == vertical else ORIENT_PENALTY)
            if best is None or cost < best[0]:
                best = (cost, d, e)
    return (best[2], best[1]) if best else (None, None)


def _is_vertical(it) -> bool:
    b = it["box"]
    return it.get("rotation") in (90, 270) or (b[3] - b[1]) > 1.5 * (b[2] - b[0])


def _prop(value, it, method, unit=None) -> dict:
    p = {"value": value, "source": "ocr", "confidence": round(float(it["confidence"]), 3), "method": method}
    if unit:
        p["unit"] = unit
    return p


class _Claims:
    """Several texts may claim one field: keep the closest, list the others as alternatives."""

    def __init__(self) -> None:
        self.by_field: dict[tuple, list] = {}

    def add(self, holder: dict, key: str, prop: dict, dist: float, it: dict) -> None:
        self.by_field.setdefault((id(holder), key), [holder, key, []])[2].append((dist, prop, it))

    def write(self) -> int:
        n = 0
        for holder, key, claims in self.by_field.values():
            claims.sort(key=lambda c: (c[0], -c[1]["confidence"]))
            cur = holder.get(key)
            # a value already there stays, unless it is only a default assumption (the drawing says otherwise)
            if isinstance(cur, dict) and cur.get("value") not in (None, "") and cur.get("source") != "assumption":
                for _, _, it in claims:
                    it["link"]["applied"] = False
                    it["link"]["why"] = "field already set"
                continue
            d, prop, it = claims[0]
            alts = [c[1]["value"] for c in claims[1:] if c[1]["value"] != prop["value"]]
            if alts:
                prop["alternatives"] = alts
            holder[key] = prop
            it["link"]["applied"] = True
            for _, _, other in claims[1:]:
                other["link"]["applied"] = False
                other["link"]["why"] = "another text is closer"
            n += 1
        return n


LINE_FIELDS = ("nps", "material", "pressure_rating")
RUN_THROUGH = ("valve", "instrument", "junction")   # a line keeps its number through these; equipment ends it


def _is_tap(e: dict) -> bool:
    return (e["props"].get("role") or {}).get("value") == "instrument_tap"


STUB_MAX_PX = 100.0


def _dead_end_stub(e: dict, types: dict) -> bool:
    """A short piece ending at a line end (a nozzle or a tracing leftover) is not a branch of the run."""
    if "boundary" not in (types.get(e["from"]), types.get(e["to"])):
        return False
    pts = (e["props"].get("polyline_px") or {}).get("value") or []
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return 0 < length < STUB_MAX_PX


def carry_line_numbers(graph: dict) -> int:
    """A line number labels one pipe segment on the drawing but names the whole run: carry its size, material and
    rating to the next segments through inline valves and instruments, up to equipment, a tee (three process pipes)
    or another line number. Only values that are still assumptions are filled; each says it was carried."""
    types = {n["id"]: n["type"] for n in graph["nodes"]}
    process = [e for e in graph["edges"] if not _is_tap(e) and not _dead_end_stub(e, types)]
    at: dict[str, list[dict]] = {}
    for e in process:
        at.setdefault(e["from"], []).append(e)
        at.setdefault(e["to"], []).append(e)
    labelled = [e for e in process if (e.get("line_no") or {}).get("source") == "ocr"]
    filled = 0
    for start in labelled:
        seen, stack = {id(start)}, [start]
        while stack:
            e = stack.pop()
            for node in (e["from"], e["to"]):
                if types.get(node) not in RUN_THROUGH or len(at.get(node, [])) != 2:
                    continue
                for nxt in at[node]:
                    if id(nxt) in seen or (nxt.get("line_no") or {}).get("source") == "ocr":
                        continue
                    seen.add(id(nxt))
                    stack.append(nxt)
                    for key in LINE_FIELDS:
                        src = start["props"].get(key)
                        cur = nxt["props"].get(key)
                        if src and src.get("source") == "ocr" and (cur is None or cur.get("source") == "assumption"):
                            nxt["props"][key] = {**src, "method": f"{src.get('method', 'ocr')}, carried along the run "
                                                                  f"from {start['id']}"}
                            filled += 1
                    if not nxt.get("line_no"):
                        nxt["line_no"] = {**start["line_no"], "method": f"carried along the run from {start['id']}"}
    return filled


def apply_to_graph(graph: dict, texts: list[dict]) -> dict:
    """Write tags, line numbers and line specs into graph.json (in place); record each text's link."""
    nodes, edges = graph["nodes"], graph["edges"]
    claims = _Claims()
    for it in texts:
        it["link"] = None
        cat, p = it["category"], it["parsed"] or {}
        c = _center(it["box"])
        if cat == "instrument_tag":
            n, d = _nearest_node(c, nodes, INSTR_TYPES, TAG_MAX)
            if n:
                it["link"] = {"node": n["id"], "distance": round(d, 1)}
                claims.add(n, "tag", _prop(it["text"], it, "ocr:instrument_tag"), d, it)
        elif cat == "equipment_tag":
            n, d = _nearest_node(c, nodes, EQUIP_TYPES, EQUIP_MAX)
            if n:
                it["link"] = {"node": n["id"], "distance": round(d, 1)}
                claims.add(n, "tag", _prop(it["text"], it, "ocr:equipment_tag"), d, it)
        elif cat == "drawing_reference":
            n, d = _nearest_node(c, nodes, ("inlet_outlet",), REF_MAX)
            if n:
                it["link"] = {"node": n["id"], "distance": round(d, 1)}
                claims.add(n, "tag", _prop(it["text"], it, "ocr:drawing_reference"), d, it)
        elif cat == "valve_state":
            n, d = _nearest_node(c, nodes, ("valve",), STATE_MAX)
            if n:
                it["link"] = {"node": n["id"], "distance": round(d, 1)}
                claims.add(n, "state", _prop(p["meaning"], it, "ocr:valve_state"), d, it)
        elif cat in ("line_number", "line_spec", "pipe_size"):
            e, d = _nearest_edge(c, _is_vertical(it), edges, LINE_MAX)
            if not e:
                continue
            it["link"] = {"edge": e["id"], "distance": round(d, 1)}
            if cat == "line_number":
                claims.add(e, "line_no", _prop(it["text"], it, "ocr:line_number"), d, it)
                if p.get("size_in"):
                    claims.add(e["props"], "nps", _prop(p["size_in"], it, "ocr:line_number", "in"), d, it)
                spec = nlp.parse_line_spec(f'1" {str(p.get("spec") or "").replace("-", " ")}')   # 'PVC-PN10'
                if spec and spec.get("material"):
                    claims.add(e["props"], "material", _prop(spec["material"], it, "ocr:line_number"), d, it)
                if spec and spec.get("pn"):
                    claims.add(e["props"], "pressure_rating", _prop(f"PN{spec['pn']}", it, "ocr:line_number"), d, it)
                if spec and spec.get("asme_class"):
                    claims.add(e["props"], "pressure_rating", _prop(f"Class {spec['asme_class']}", it,
                                                                    "ocr:line_number"), d, it)
            else:
                if p.get("size_in"):
                    claims.add(e["props"], "nps", _prop(p["size_in"], it, f"ocr:{cat}", "in"), d, it)
                if p.get("nominal_dn"):
                    claims.add(e["props"], "nominal_dn", _prop(p["nominal_dn"], it, f"ocr:{cat}"), d, it)
                if p.get("material"):
                    claims.add(e["props"], "material", _prop(p["material"], it, f"ocr:{cat}"), d, it)
                if p.get("pn"):
                    claims.add(e["props"], "pressure_rating", _prop(f"PN{p['pn']}", it, f"ocr:{cat}"), d, it)
                if p.get("asme_class"):
                    claims.add(e["props"], "pressure_rating", _prop(f"Class {p['asme_class']}", it, f"ocr:{cat}"),
                               d, it)
    written = claims.write()
    written += carry_line_numbers(graph)
    counts: dict[str, int] = {}
    for it in texts:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    summary = {"texts": len(texts), "by_category": dict(sorted(counts.items())),
               "linked": sum(1 for it in texts if it.get("link")), "fields_written": written,
               "note": "Text read by OCR (PaddleOCR) and classified by rules; every field written has source 'ocr' "
                       "and needs the engineer's review. Values (pressures, flows, set points) are not written."}
    graph.setdefault("recognition", {})["text"] = summary
    log.info("text: %s", summary)
    return summary
