"""M15: the four change types end to end on the pump-bank sheet, driven by Arabic and English commands.

Each scenario: describe the change, confirm, give the data (labelled demo values where the sheet has them),
then approve or reject. Sizes and values typed here are test inputs.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from agent.core.graph_model import GraphIndex, load_graph
from agent.core.orchestrator import Orchestrator
from agent.core.parser import parse

from .conftest import GRAPHS
from .test_m11_physics import PUMPS, _answer, _blocking_gate

G7 = GRAPHS / "open100_7.json"
CORE_SCOPE = True                     # the default core screening
RESIZE = {"en": "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in",
          "ar": "قلل خط الطرد للمضخة ACW-PU-211A من 6 in إلى 4 in"}
CMD = {"en": {"confirm": "confirm", "demo": "load demo data", "approve": "approve", "reject": "reject"},
       "ar": {"confirm": "أكّد", "demo": "حمّل بيانات العرض", "approve": "اعتمد", "reject": "ارفض"}}


def _o(path: Path, tmp: Path, lang: str) -> Orchestrator:
    o = Orchestrator(path, tmp)
    o.language = lang
    return o


# ---------------------------------------------------------------- commands

@pytest.mark.parametrize("text, kind", [
    ("أكّد", "confirm"), ("أكد", "confirm"), ("نعم، أكّد", "confirm"), ("تأكيد", "confirm"),
    ("اعتمد", "approve"), ("اعتمِد", "approve"), ("ارفض", "reject"), ("رفض", "reject"),
    ("حمّل بيانات العرض", "demo"), ("حمّل البيانات التجريبية", "demo"),
    ("الحالة", "status"), ("وش الحالة", "status"), ("حالة الطلب", "status"),
    ("confirm", "confirm"), ("approve", "approve"), ("reject", "reject"), ("status", "status"),
])
def test_commands_in_both_languages(text: str, kind: str):
    assert parse(text, GraphIndex(load_graph(G7))).kind == kind


def test_command_keeps_a_named_cr():
    p = parse("أكّد CR-012", GraphIndex(load_graph(G7)))
    assert (p.kind, p.cr) == ("confirm", "CR-012")


# ---------------------------------------------------------------- resize: data asked in as few cards as possible

@pytest.mark.parametrize("lang", ["en", "ar"])
def test_resize_end_to_end_with_two_data_cards(tmp_path: Path, lang: str):
    o = _o(G7, tmp_path, lang)
    c = o.handle(RESIZE[lang]).cr_id
    r = o.handle(CMD[lang]["confirm"])
    assert r.state == "AWAITING_DATA" and r.card is not None          # card 1: line data for the quick check
    r = o.handle(CMD[lang]["demo"])
    assert r.state == "AWAITING_DATA"
    keys = {f["field"] for f in r.card["fields"]}                         # card 2: the pump operating point only
    assert {"pump_curve", "static_head", "required_flow"} <= keys and "motor_rating" not in keys
    r = o.handle(CMD[lang]["demo"])
    assert r.state == "CHECKED", r.text
    assert len(o.crs[c].cards) == 2
    r = o.handle(CMD[lang]["approve"])
    assert r.state == "APPROVED"


def test_deep_card_reason_names_the_check_it_is_for(tmp_path: Path):
    o = _o(G7, tmp_path, "ar")
    o.handle(RESIZE["ar"])
    o.handle("أكّد")
    r = o.handle("حمّل بيانات العرض")
    assert "نقطة تشغيل المضخة" in r.extra["next"] and "قدرة المحرك" not in r.extra["next"]


# ---------------------------------------------------------------- valves and like-for-like on the pump bank

@pytest.mark.parametrize("lang", ["en", "ar"])
def test_close_valve_confirm_then_reject(tmp_path: Path, lang: str):
    o = _o(PUMPS, tmp_path, lang)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    r = o.handle(f"Close {gate}" if lang == "en" else f"أغلق {gate}")
    assert r.state == "AWAITING_CONFIRMATION", r.text
    r = o.handle(CMD[lang]["confirm"])
    assert r.state in ("AWAITING_DATA", "CHECKED")
    r = o.handle(CMD[lang]["reject"])
    assert r.state == "REJECTED"


def test_open_valve_confirm_and_answer(tmp_path: Path):
    o = _o(PUMPS, tmp_path, "ar")
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"افتح {gate}").cr_id
    o.handle("أكّد")
    _answer(o, c, {"expected_flow": "50", "length": "20", "fluid": "water 20 degC", "existing_nps": "6", "elbows": "1"})
    assert o.crs[c].state in ("AWAITING_DATA", "CHECKED")
    assert o.handle("ارفض").state == "REJECTED"


def test_like_for_like_confirm_and_approve(tmp_path: Path):
    o = _o(PUMPS, tmp_path, "en")
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    o.handle(f"Replace {gate} like for like: same type, size, pressure class, materials and fail position")
    r = o.handle("confirm")
    assert r.state == "CHECKED", r.text
    assert o.handle("approve").state == "APPROVED"


def test_bare_command_without_open_cr_says_so(tmp_path: Path):
    o = _o(G7, tmp_path, "ar")
    r = o.handle("أكّد")
    assert r.cr_id is None and r.text
