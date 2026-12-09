"""Data request card: build (JSON), validate answers, turn valid answers into sandbox patch ops.

Schema: agent/schemas/data_request_card.schema.json. One card per change request round; it holds every
field the selected checks still miss, nothing more.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import jsonschema

from ..tools.instruments import parse_setpoints
from ..tools.units import canonical_unit, convert, dimension
from .graph_model import AR_DIGITS, GraphIndex
from .jsonpatch import pointer
from .requirements import FIELDS, Need

CARD_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "data_request_card.schema.json"

AR_YES = {"نعم", "ايوه", "أيوه", "اي", "أجل"}
AR_NO = {"لا", "كلا"}
AR_CHOICES = {"يفتح عند العطل": "fail open", "يُغلق عند العطل": "fail closed", "يبقى على وضعه عند العطل": "fail last",
              "يغلق عند العطل": "fail closed", "مفتوح عند الفشل": "fail open", "مغلق عند الفشل": "fail closed",
              "يبقى كما هو": "fail last",
              "لا يوجد": "none", "شمسي": "solar", "مغلق": "closed", "مفتوح": "open", "آخر وضع": "last",
              "اخر وضع": "last"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ref_json(ref: tuple) -> dict:
    return {"kind": "node", "id": ref[1]} if ref[0] == "node" else {"kind": "line", "edges": list(ref[1])}


def build_card(cr_id: str, seq: int, needs: list[Need], lang: str, stage: str = "quick") -> dict:
    from .plantdata import PLANT_LEVEL
    fields = []
    for i, nd in enumerate(needs, 1):
        f = nd.fdef
        rng = {"min": f.min, "max": f.max} if f.input_type == "number" else None
        hint = None
        text, src = (nd.hint, nd.hint_source) if nd.hint else (f.hint, f.hint_source)
        if text:
            hint = {"text": text, "label": "typical, for reference", "source": src}
        fields.append({
            "field_id": f"F{i:02d}",
            "item_tag": "plant" if nd.key in PLANT_LEVEL else nd.item_tag,
            "item_ref": ref_json(nd.ref),
            "field": nd.key,
            "label": f.label_ar if lang == "ar" else f.label_en,
            "unit": nd.the_unit,
            "current": nd.current or {"value": None, "unit": None, "source": "missing"},
            "why": nd.checks,
            "input_type": f.input_type,
            "range": rng,
            "choices": list(f.choices) if f.input_type == "choice" else None,
            "format": f.fmt or None,
            "hint": hint,
            "datasheet_upload": True,
            "answer": None,
            "error": None,
        })
    card = {"card_id": f"{cr_id}-card-{seq}", "cr_id": cr_id, "language": lang, "created": now(),
            "status": "open", "stage": stage, "fields": fields}
    validate_card(card)
    return card


def validate_card(card: dict) -> None:
    jsonschema.validate(card, json.loads(CARD_SCHEMA.read_text(encoding="utf-8")))


# ------------------------------------------------------------------ answer parsing

NUM = r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?"


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def parse_curve(text: str, min_points: int) -> list[tuple[float, float]]:
    """'0:62, 150:55, 250:41' -> [(0, 62), (150, 55), (250, 41)] (card units). Raises ValueError."""
    pts = []
    for part in re.split(r"[,;]", text.strip().translate(AR_DIGITS)):
        if not part.strip():
            continue
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)\s*", part)
        if not m:
            raise ValueError(f"point '{part.strip()}' must be Q:H with numbers >= 0")
        pts.append((float(m.group(1)), float(m.group(2))))
    if len(pts) < min_points:
        raise ValueError(f"need at least {min_points} points")
    qs = [q for q, _ in pts]
    if any(b <= a for a, b in zip(qs, qs[1:])):
        raise ValueError("flows must increase from point to point")
    if any(q < 0 or h < 0 for q, h in pts):
        raise ValueError("flows and heads must be >= 0")
    return pts


def validate_answer(fld: dict, raw: Any) -> tuple[Optional[Any], Optional[str]]:
    """Return (value in the card unit, None) or (None, reason)."""
    f = FIELDS[fld["field"]]
    text = str(raw).strip().translate(AR_DIGITS)
    if not text:
        return None, "empty answer"
    if f.input_type == "choice":
        low = text.lower().strip(" .")
        if low in AR_YES:
            low = "yes"
        elif low in AR_NO:
            low = "no"
        low = AR_CHOICES.get(low, low).replace("-", " ")
        for c in f.choices:
            if low == c.lower() or low.replace(" ", "_") == c.lower():
                return c, None
        tail = [c for c in f.choices if c.lower().endswith(" " + low)]   # 'closed' -> 'fail closed'
        if len(tail) == 1:
            return tail[0], None
        return None, f"choose one of: {', '.join(f.choices)}"
    if f.input_type == "text":
        try:
            if fld["field"] in ("pump_curve", "npshr_curve"):
                pts = parse_curve(text, 3 if fld["field"] == "pump_curve" else 2)
                return ", ".join(f"{_g(q)}:{_g(h)}" for q, h in pts), None
            if fld["field"] == "setpoints":
                sp = parse_setpoints(text)
                return ("none" if not sp else ", ".join(f"{k}={_g(v)}" for k, v in sp.items())), None
        except ValueError as exc:
            return None, str(exc)
        return text, None
    # number with optional unit
    m = re.fullmatch(rf"({NUM})\s*(.*)", text)
    if not m:
        return None, f"expected a number in {fld['unit']}"
    val = _num(m.group(1))
    unit = m.group(2).strip()
    if unit and fld["unit"] not in ("-", ""):
        cu = canonical_unit(unit)
        target = canonical_unit(fld["unit"]) or fld["unit"]
        if cu is None:
            return None, f"unknown unit '{unit}', use {fld['unit']}"
        if cu != target:
            if dimension(cu) != dimension(target) or dimension(cu) is None:
                return None, f"unit '{unit}' is not compatible with {fld['unit']}"
            if {cu, target} & {"barg", "bara"}:
                return None, f"give the value in {fld['unit']} (gauge/absolute must be explicit)"
            val = convert(val, cu, target)
    rng = fld.get("range") or {}
    if rng.get("min") is not None and val < rng["min"]:
        return None, f"below allowed range ({rng['min']} {fld['unit']})"
    if rng.get("max") is not None and val > rng["max"]:
        return None, f"above allowed range ({rng['max']} {fld['unit']})"
    return val, None


def _g(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(round(x, 6))


def answer_ops(gi: GraphIndex, fld: dict, value: Any, method: str) -> list[dict]:
    """Patch ops writing one validated answer into the sandbox as {value, unit, source: engineer}."""
    f = FIELDS[fld["field"]]
    prop: dict[str, Any] = {"value": value, "source": "engineer", "method": method}
    if fld["unit"] not in ("-", ""):
        prop["unit"] = fld["unit"]
    ref = fld["item_ref"]
    if ref["kind"] == "node":
        i = gi.node_pos[ref["id"]]
        if f.writes_subtype:
            return [{"op": "replace", "path": pointer("nodes", i, "subtype"),
                     "value": {"value": value, "source": "engineer", "method": method}}]
        return [{"op": "add", "path": pointer("nodes", i, "props", fld["field"]), "value": prop}]
    return [{"op": "add", "path": pointer("edges", gi.edge_pos[e], "props", fld["field"]), "value": prop}
            for e in ref["edges"]]


def open_fields(card: dict) -> list[dict]:
    return [f for f in card["fields"] if f["answer"] is None]
