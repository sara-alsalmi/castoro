"""Plant data form: the values the core checks need, filled once per sheet instead of once per change.

The form lists, for the sheet: the fluid (plant level), and for every pump its curve and duty values and
the size-independent data of its discharge line. Values are stored in the same plant data store a change
request reads (agent/core/plantdata.py), so a later change asks only what the form left empty.
Nothing here is a default: an empty field stays empty until the engineer fills it.
"""
from __future__ import annotations

from typing import Any, Optional

from .card import build_card, validate_answer
from .graph_model import GraphIndex
from .lines import pumps, trace_from_port
from .plantdata import PLANT_LEVEL, PlantData
from .requirements import Need

PLANT_KEYS = ["fluid"]
PUMP_KEYS = ["pump_curve", "static_head", "required_flow", "min_continuous_flow", "pump_carries_line_flow",
             "min_flow_protection"]
LINE_KEYS = ["flow_rate", "length", "elbows"]
WHY = {"en": "plant data form", "ar": "نموذج بيانات المصنع"}
BY = "plant data form"


def _refs(gi: GraphIndex) -> list[tuple[str, tuple, str]]:
    """(key, item ref, item tag) for every field of the form, in display order."""
    ps = pumps(gi)
    if not ps:
        return []
    out = [(k, ("node", ps[0]), "plant") for k in PLANT_KEYS]
    for p in ps:
        tag = gi.label(p)
        out += [(k, ("node", p), tag) for k in PUMP_KEYS]
        ports = gi.ports_with_role(p, "discharge")
        line = trace_from_port(gi, p, ports[0]) if ports else None
        if line is not None and line.edges:
            out += [(k, ("line", tuple(line.edges)), f"discharge line of {tag}") for k in LINE_KEYS]
    return out


def _shown(entry: Optional[dict]) -> Optional[dict]:
    if not entry:
        return None
    v = entry["value"]
    if isinstance(v, list):                                   # curve: [[q, h], ...] -> "q:h, ..."
        v = ", ".join(f"{a:g}:{b:g}" for a, b in v)
    return {"value": v, "unit": entry.get("unit"), "by": entry.get("by"), "at": str(entry.get("at", ""))[:10]}


def form(gi: GraphIndex, plant: PlantData, lang: str) -> dict[str, Any]:
    """The form as a card (same field shape as a data request card) plus the stored value of each field."""
    plant.reload()
    refs = _refs(gi)
    needs = [Need(ref, key, tag, checks=[WHY.get(lang, WHY["en"])]) for key, ref, tag in refs]
    if not needs:
        return {"plant": plant.plant, "fields": [], "filled": 0, "total": 0}
    card = build_card("CR-000", 1, needs, lang)          # card shape (validated); not a change request
    for fld, (key, ref, _) in zip(card["fields"], refs):
        fld["stored"] = _shown(plant.get(key, None if key in PLANT_LEVEL else ref))
    filled = sum(1 for f in card["fields"] if f["stored"])
    return {"plant": plant.plant, "fields": card["fields"], "filled": filled, "total": len(card["fields"])}


def save(gi: GraphIndex, plant: PlantData, answers: dict[str, Any], lang: str) -> dict[str, Any]:
    """Validate and store the answers {field_id: text}; empty answers are skipped. Returns the form and errors."""
    f0 = form(gi, plant, lang)
    by_id = {f["field_id"]: f for f in f0["fields"]}
    errors: dict[str, str] = {}
    saved = 0
    for fid, raw in answers.items():
        fld = by_id.get(fid)
        if fld is None:
            errors[fid] = "unknown field"
            continue
        if raw is None or not str(raw).strip():
            continue
        val, err = validate_answer(fld, raw)
        if err:
            errors[fid] = err
            continue
        ref = ("node", fld["item_ref"]["id"]) if fld["item_ref"]["kind"] == "node" else \
            ("line", tuple(fld["item_ref"]["edges"]))
        plant.put(fld["field"], ref, fld["item_tag"], val, fld["unit"], "engineer", BY)
        saved += 1
    return {**form(gi, plant, lang), "saved": saved, "errors": errors}
