"""Drawing Review mode (Part B3): the engineer confirms or fixes values read with low confidence.

Every action is logged to outputs/agent/review/<sheet>.jsonl (who, when, old, new) and the result is written
as a NEW graph version outputs/agent/graphs/<sheet>_vN.json (+ .meta.json with "review": true). The original
graph files are never edited. After a fix the value has source "engineer" and confidence 1, so it is never
listed again; Undo restores the value recorded as "old" in the log.

Fix shape (from the viewer): {"kind": "node" | "edge", "id": str, "field": "subtype" | "tag" | "nps" |
"polyline_px", "action": "correct" | "fix" | "undo", "value": <new value, for "fix">}. A subtype fix may also change
what the part is: the value "<kind>:<subtype>" (e.g. "valve:check" for a check valve read as equipment) sets the node
type too; Undo restores both. For a connection
(polyline_px) the new value is an end pair {from, from_port, to, to_port}: the current ends or one of the
alternatives the reading offered.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .sandbox import next_version_path, schema_errors

FIELDS = {"node": ("subtype", "tag"), "edge": ("nps", "polyline_px")}
ACTIONS = ("correct", "fix", "undo")
# what a part can be set to in review ("<kind>:<subtype>"); same lists as the viewer (ui/confidence.ts KINDS)
KINDS = {
    "valve": ("gate", "globe", "ball", "butterfly", "check", "control", "motor_operated", "psv", "unknown"),
    "pump": ("centrifugal", "positive_displacement"),
    "tank": ("vertical", "horizontal"),
    "instrument": ("pressure_transmitter", "flow_transmitter", "flow_controller", "flow_orifice", "level_gauge",
                   "level_transmitter", "temperature_element", "temperature_controller", "valve_position"),
    "fitting": ("orifice_plate", "strainer"),
    "equipment": ("unknown",),
}
REKIND_FROM = set(KINDS)        # parts read as one of these can be set to another kind (not junctions, ends, cuts)


class ReviewError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ends(e: dict) -> dict:
    return {k: e[k] for k in ("from", "from_port", "to", "to_port")}


def _target(graph: dict, kind: str, ident: str) -> dict:
    items = graph["nodes"] if kind == "node" else graph["edges"]
    for it in items:
        if it["id"] == ident:
            return it
    raise ReviewError(f"{kind} not found in the graph")


def _get(item: dict, kind: str, field: str) -> Optional[dict]:
    return item.get(field) if kind == "node" else item["props"].get(field)


def _set(item: dict, kind: str, field: str, prop: dict) -> None:
    if kind == "node":
        item[field] = prop
    else:
        item["props"][field] = prop


def _confirmed(old: dict, who: str, how: str, value: Any = None, fixed: bool = False) -> dict:
    p = {"value": old.get("value") if not fixed else value, "source": "engineer", "confidence": 1.0,
         "method": f"drawing review: {how} by {who}"}
    if "unit" in old:
        p["unit"] = old["unit"]
    return p


def _check_value(graph: dict, kind: str, field: str, item: dict, old: dict, value: Any) -> Any:
    if field == "nps":
        try:
            v = float(str(value).replace("in", "").strip())
        except ValueError:
            raise ReviewError("line size must be a number of inches") from None
        if not 0.1 <= v <= 100:
            raise ReviewError("line size out of range (0.1 to 100 in)")
        return int(v) if v.is_integer() else v
    if field == "polyline_px":
        if not isinstance(value, dict):
            raise ReviewError("a connection needs its two ends")
        offered = [_ends(item)] + [a for a in (old.get("alternatives") or []) if isinstance(a, dict)]
        pick = {k: value.get(k) for k in ("from", "from_port", "to", "to_port")}
        if pick not in offered:
            raise ReviewError("the ends must be the current ones or one of the alternatives read from the drawing")
        nodes = {n["id"]: {p["id"] for p in n["ports"]} for n in graph["nodes"]}
        for end in ("from", "to"):
            if pick[end] not in nodes or pick[f"{end}_port"] not in nodes[pick[end]]:
                raise ReviewError("unknown connection end")
        return pick
    text = str(value or "").strip()
    if not text or len(text) > 64:
        raise ReviewError("value must be 1 to 64 characters")
    return text


def review_log_path(out_dir: Path, sheet: str) -> Path:
    return Path(out_dir) / "review" / f"{sheet}.jsonl"


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def apply_fixes(graph: dict, fixes: list[dict], who: str, log_rows: list[dict]) -> tuple[dict, list[dict]]:
    """Apply review actions to a copy of `graph`. Returns (new graph, log entries)."""
    g = copy.deepcopy(graph)
    entries: list[dict] = []
    undone = {r["undoes"] for r in log_rows if r.get("action") == "undo"}
    for fx in fixes:
        kind, ident, field, action = fx.get("kind"), fx.get("id"), fx.get("field"), fx.get("action")
        if kind not in FIELDS or field not in FIELDS[kind] or action not in ACTIONS or not isinstance(ident, str):
            raise ReviewError("bad review action")
        item = _target(g, kind, ident)
        old = _get(item, kind, field)
        if old is None:
            raise ReviewError(f"{field} not present on this {kind}")
        old_rec = {"prop": copy.deepcopy(old)}
        if kind == "node" and field == "subtype":
            old_rec["type"] = item["type"]
        if field == "polyline_px":
            old_rec["ends"] = _ends(item)
        if action == "undo":
            prev = [r for r in log_rows + entries if r.get("kind") == kind and r.get("id") == ident
                    and r.get("field") == field and r.get("action") in ("correct", "fix") and r["seq"] not in undone]
            if not prev:
                raise ReviewError("nothing to undo for this item")
            last = prev[-1]
            _set(item, kind, field, copy.deepcopy(last["old"]["prop"]))
            if "ends" in last["old"]:
                item.update(last["old"]["ends"])
            if "type" in last["old"]:
                item["type"] = last["old"]["type"]
            undone.add(last["seq"])
            new_rec = {"prop": last["old"]["prop"], **({"ends": last["old"]["ends"]} if "ends" in last["old"] else {}),
                       **({"type": last["old"]["type"]} if "type" in last["old"] else {})}
            entry = {"action": "undo", "undoes": last["seq"]}
        elif action == "correct":
            new = _confirmed(old, who, "confirmed")
            _set(item, kind, field, new)
            new_rec = {"prop": new}
            entry = {"action": "correct"}
        else:
            value = _check_value(g, kind, field, item, old, fx.get("value"))
            if field == "polyline_px":
                new = _confirmed(old, who, "connection ends corrected")
                item.update(value)
                new_rec = {"prop": new, "ends": value}
            elif field == "subtype" and ":" in value:
                to_kind, to_sub = value.split(":", 1)
                if item["type"] not in REKIND_FROM or to_kind not in KINDS or to_sub not in KINDS[to_kind]:
                    raise ReviewError("this part cannot be set to that kind")
                read_as = f"{item['type']} {old.get('value')}"
                new = _confirmed(old, who, f"corrected (read as {read_as})", to_sub, fixed=True)
                item["type"] = to_kind
                new_rec = {"prop": new, "type": to_kind}
            else:
                new = _confirmed(old, who, f"corrected (read as {old.get('value')})", value, fixed=True)
                new_rec = {"prop": new}
            _set(item, kind, field, new)
            entry = {"action": "fix"}
        entries.append({"seq": len(log_rows) + len(entries) + 1, "ts": _now(), "who": who, "kind": kind, "id": ident,
                        "field": field, **entry, "old": old_rec, "new": new_rec})
    errs = schema_errors(g)
    if errs:
        raise ReviewError("the reviewed graph would not validate: " + "; ".join(errs[:3]))
    return g, entries


def save_review(out_dir: Path, sheet: str, base_src: str, graph: dict, entries: list[dict], who: str) -> Path:
    """Write the reviewed graph as the next version and append the entries to the review log."""
    graphs_dir = Path(out_dir) / "graphs"
    path = next_version_path(graphs_dir, sheet)
    path.write_text(json.dumps(graph, indent=1, ensure_ascii=False), encoding="utf-8")
    path.with_suffix(".meta.json").write_text(json.dumps(
        {"review": True, "by": who, "at": _now(), "base_graph": base_src, "fixes": entries},
        indent=1, ensure_ascii=False), encoding="utf-8")
    lp = review_log_path(out_dir, sheet)
    lp.parent.mkdir(parents=True, exist_ok=True)
    with lp.open("a", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps({**e, "version": path.name}, ensure_ascii=False) + "\n")
    return path
