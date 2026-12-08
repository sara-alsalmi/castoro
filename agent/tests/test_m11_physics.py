"""M11: fittings in the line loss, motor power, named assumptions, recirculation, open-valve run-out note,
out-of-scope replies, the 'limit' of every result, and worked scenarios on Sheet 07 (pump bank).

Numbers typed into these tests are test inputs for the logic. Expected verdicts that need real plant data are
marked TODO and skipped until the engineer gives the data.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from agent.core import scope
from agent.core.lines import discharge_path_search
from agent.core.orchestrator import Orchestrator
from agent.tools import pipes, pumps
from agent.tools.common import FAIL, NEEDS_DATA, PASS, G

from .conftest import GRAPHS

PUMPS = GRAPHS / "open100_7_pumps.json"
RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"


def _answer(o: Orchestrator, cr_id: str, by_field: dict[str, str]):
    """Answer the open card by field name (only the fields it asks)."""
    card = o.crs[cr_id].card
    parts = [f"{f['field_id']} = {by_field[f['field']]}" for f in card["fields"] if not f["answer"] and f["field"] in by_field]
    return o.handle(f"{cr_id} " + "; ".join(parts))


# the rest of the close-valve deep card (flange rating), test inputs only
FLANGE = {"flange_class": "150", "design_temperature": "50", "material_group": "1.1", "shutoff_head": "62",
          "max_suction_pressure": "0.3", "fluid": "water 20 degC"}


def _fields(r) -> list[str]:
    return [f["field"] for f in r.card["fields"]] if r.card else []


def _pump(gi, tag: str) -> str:
    return next(n["id"] for n in gi.graph["nodes"] if gi.tag(n["id"]) == tag)


def _blocking_gate(gi, pump_tag: str) -> str:
    """The gate valve whose closing leaves the pump without a discharge path."""
    p = _pump(gi, pump_tag)
    return next(n["id"] for n in gi.graph["nodes"] if gi.node_type(n["id"]) == "valve" and gi.subtype(n["id"]) == "gate"
                and not discharge_path_search(gi, p, closed={n["id"]})["has_path"])


# ---------------------------------------------------------------- tools: fittings and motor power

def test_fitting_resistance_is_n_times_the_fully_turbulent_friction_factor():
    eps, d = 0.045e-3, 0.10226
    ft = 0.25 / math.log10(eps / (3.7 * d)) ** 2
    assert pipes.f_turbulent(eps, d) == pytest.approx(ft)
    fit = {"gate": 1, "check": 1, "elbow": 2}
    assert pipes.fittings_n(fit, d) == pipes.K_N["gate"] + pipes.K_N["check"] + 2 * pipes.K_N["elbow"]
    v, rho = 2.0, 998.0
    assert pipes.fittings_dp(pipes.fittings_n(fit, d), eps, d, rho, v) == pytest.approx(
        pipes.fittings_n(fit, d) * ft * rho * v * v / 2)
    assert pipes.butterfly_n(0.15) == 45 and pipes.butterfly_n(0.30) == 35 and pipes.butterfly_n(0.50) == 25


def test_fitting_list_parsing_rejects_unknown_kinds():
    assert pipes.parse_fittings("gate=1, check=1, tee_run=2") == {"gate": 1, "check": 1, "tee_run": 2}
    assert pipes.parse_fittings("none") == {}
    for bad in ("weird=1", "gate", "gate=1.5", "gate=-1"):
        with pytest.raises(ValueError):
            pipes.parse_fittings(bad)


def test_fittings_add_to_the_line_pressure_drop_and_are_named():
    args = (80 / 3600, 0.10226, 35.0, 0.045e-3, 998.2, 1.0e-3, 3.86)
    bare = pipes.line_change_check(*args)
    with_fit = pipes.line_change_check(*args, fittings={"gate": 1, "check": 1})
    assert with_fit.outputs["dp_new_bar"] > bare.outputs["dp_new_bar"]
    assert any("gate valve 1" in n and "not verified" in n for n in with_fit.notes)
    assert any("pipe friction only" in n for n in bare.notes)
    assert with_fit.limit.startswith("velocity <= 3.86 m/s")
    missing = pipes.line_change_check(*args, fittings_missing=True)
    assert missing.verdict == NEEDS_DATA and "fittings" in missing.missing


def test_motor_power_is_rho_g_q_h_over_efficiency():
    q, h, rho = 80 / 3600, 55.0, 998.2
    p_kw = rho * G * q * h / 0.70 / 1000
    ok = pumps.motor_power_check(q, h, rho, 70, p_kw * 1.01)
    bad = pumps.motor_power_check(q, h, rho, 70, p_kw * 0.99)
    assert ok.verdict == PASS and bad.verdict == FAIL
    assert ok.outputs["shaft_power_kw"] == pytest.approx(p_kw, rel=1e-3)
    assert "motor rated power" in ok.limit and ok.notes
    assert pumps.motor_power_check(q, h, rho, None, 30).verdict == NEEDS_DATA


# ---------------------------------------------------------------- change types end to end (pump bank)

def test_resize_counts_fittings_on_the_drawing_and_shows_them(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    r = o.handle(RESIZE)
    row = next(x for x in r.extra["values"] if x["label"] == "Valves and fittings")
    assert row["value"] == "tee_run=1, gate=1, check=1, tee_branch=1" and row["source"] == "counted on the P&ID"
    r = o.handle(f"confirm {r.cr_id}")
    assert _fields(r) == ["flow_rate", "length", "fluid", "elbows"]          # elbows are not on a P&ID: asked
    o.handle(f"reject {r.cr_id}")


def test_engineer_can_correct_the_fitting_count(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    r = o.handle(RESIZE)
    row = next(x for x in r.extra["values"] if x["label"] == "Valves and fittings")
    r = o.handle(f"{row['sids'][0]} = gate=2, check=1")
    assert "1 stored value" in r.text
    r = o.handle(RESIZE) if not o.crs else r
    cr = next(iter(o.crs.values()))
    o.handle(f"confirm {cr.id}")
    _answer(o, cr.id, {"flow_rate": "80", "length": "35", "fluid": "water 20 degC", "elbows": "0"})
    c01 = cr.results[0]
    used = {i["field"]: i for i in c01["inputs"]}
    assert used["fittings"]["value"] == "gate=2, check=1" and used["fittings"]["source"].startswith("stored plant data (engineer")
    o.handle(f"reject {cr.id}")


def test_resize_runs_pump_and_motor_checks_with_named_assumptions(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    c = o.handle(RESIZE).cr_id
    o.handle(f"confirm {c}")
    r = _answer(o, c, {"flow_rate": "80", "length": "35", "fluid": "water 20 degC", "elbows": "2"})
    assert _fields(r) == ["pump_curve", "static_head", "min_continuous_flow", "required_flow", "pump_carries_line_flow",
                          "pump_efficiency", "motor_rating"]   # motor data on the same card
    r = _answer(o, c, {"pump_curve": "0:62, 80:55, 150:41", "static_head": "20", "min_continuous_flow": "30",
                       "required_flow": "50", "pump_carries_line_flow": "yes",
                       "pump_efficiency": "70", "motor_rating": "15"})
    res = {x["name"]: x for x in o.crs[c].results}
    op = res["Pump head at the new operating point (system curve vs pump curve)"]
    assert op["verdict"] == PASS and any("calibrated" in n for n in op["notes"]) and op["limit"]
    motor = res["Motor power at the new operating point"]
    assert motor["verdict"] in (PASS, FAIL) and motor["limit"].startswith("shaft power <=")
    line = res["Line velocity and pressure drop, old vs new size"]
    assert any("API RP 14E" in n and "not verified" in n for n in line["notes"])
    assert any("1.01325 bara" in i["source"] for i in line["inputs"] if i["field"] == "density")
    for x in o.crs[c].results:                                   # every result carries the new fields
        assert {"limit", "notes", "formula", "inputs", "verdict"} <= set(x)
    o.handle(f"reject {c}")


def test_pump_sharing_the_line_is_not_modelled_and_says_so(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    c = o.handle(RESIZE).cr_id
    o.handle(f"confirm {c}")
    _answer(o, c, {"flow_rate": "80", "length": "35", "fluid": "water 20 degC", "elbows": "0"})
    _answer(o, c, {"pump_curve": "0:62, 80:55, 150:41", "static_head": "20", "min_continuous_flow": "30",
                   "required_flow": "50", "pump_carries_line_flow": "no", "pump_efficiency": "70", "motor_rating": "30"})
    op = next(x for x in o.crs[c].results if x["name"].startswith("Pump head"))
    assert op["verdict"] == NEEDS_DATA and "hydraulic network model" in op["reason"]
    assert "cannot be approved" in o.handle(f"approve {c}").text
    o.handle(f"reject {c}")


def test_close_valve_with_protection_asks_the_recirculation_flow(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"Close {gate}").cr_id
    r = o.handle(f"confirm {c}")
    assert "The flow that moves to other paths is not calculated." in r.full
    r = _answer(o, c, {"min_flow_protection": "yes", "can_be_blocked_in": "no"})
    assert "recirculation_flow" in _fields(r) and "min_continuous_flow" in _fields(r)
    _answer(o, c, {"min_continuous_flow": "25", "recirculation_flow": "10", **FLANGE})
    dead = next(x for x in o.crs[c].results if x["name"] == "Pump minimum flow / deadhead")
    assert dead["verdict"] == FAIL and "below minimum continuous flow" in dead["reason"]
    o.handle(f"reject {c}")


def test_open_valve_says_pump_run_out_is_not_calculated(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"Open {gate}").cr_id
    o.handle(f"confirm {c}")
    _answer(o, c, {"expected_flow": "50", "length": "20", "fluid": "water 20 degC", "existing_nps": "6", "elbows": "1"})
    run_out = [x for x in o.crs[c].results if x["name"] == "Pump flow after opening (run-out)"]
    assert run_out and all(x["verdict"] == "NOT RUN" and "hydraulic model" in x["reason"] for x in run_out)
    o.handle(f"reject {c}")


def test_like_for_like_end_to_end(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"Replace {gate} like for like: same type, size, pressure class, materials and fail position").cr_id
    r = o.handle(f"confirm {c}")
    assert r.state == "CHECKED" and o.crs[c].results[0]["verdict"] == PASS
    o.handle(f"reject {c}")


def test_missing_data_path_names_every_missing_input(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    c = o.handle(RESIZE).cr_id
    o.handle(f"confirm {c}")
    c01 = o.crs[c].results[0]
    assert c01["verdict"] == NEEDS_DATA
    assert {"flow", "length", "fittings"} <= set(c01["missing"]) | set(c01["reason"].replace(",", " ").split())
    o.handle(f"reject {c}")


# ---------------------------------------------------------------- out of scope

OOS = [
    ("surge", "What about water hammer when this valve closes?", "هل يسبب الإغلاق مطرقة مائية؟"),
    ("two_phase", "Is this line OK in two-phase flow?", "هل الخط مناسب لتدفق ثنائي الطور؟"),
    ("heat", "What is the heat loss of this line?", "كم الفقد الحراري في الخط؟"),
    ("relief_sizing", "Please size the PSV for this pump", "ما حجم صمام الأمان المطلوب؟"),
    ("pipe_stress", "Check the pipe stress after the resize", "افحص إجهادات الأنابيب بعد التغيير"),
    ("control", "Retune the PID tuning of the flow loop", "ما هي معاملات المتحكم بعد التغيير؟"),
    ("interlock", "Does this affect the ESD interlocks?", "هل يؤثر على الإيقاف الطارئ؟"),
    ("fluid", "Can this line carry crude oil?", "هل يتحمل الخط نقل الديزل؟"),
]


@pytest.mark.parametrize("key,en,ar", OOS)
def test_out_of_scope_topics_get_one_sentence_naming_who_checks(tmp_path: Path, key: str, en: str, ar: str):
    assert scope.topic(en) == key and scope.topic(ar) == key
    o = Orchestrator(PUMPS, tmp_path)
    r = o.handle(en)
    assert r.text == scope.reply(key, "en") and r.text.count(".") >= 1 and "should check it" in r.text
    o.language = "ar"
    r = o.handle(ar)
    assert r.text == scope.reply(key, "ar") and "خارج ما يفحصه كاستور" in r.text


def test_in_scope_messages_are_not_taken_as_out_of_scope():
    for t in (RESIZE, "Close MOV 2111", "What is the vapour pressure used?", "ما ضغط البخار المستخدم؟",
              "Replace the gate valve like for like"):
        assert scope.topic(t) is None, t


# ---------------------------------------------------------------- Sheet 07 (pump bank): worked scenarios

def test_s07_1_like_for_like_gate_valve_passes_from_the_statement(tmp_path: Path):
    """Expected: PASS (identical replacement stated by the engineer; no process data needed)."""
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211B")
    c = o.handle(f"Replace {gate} like for like: same type, size, pressure class, materials and fail position").cr_id
    o.handle(f"confirm {c}")
    assert [x["verdict"] for x in o.crs[c].results] == [PASS]


def test_s07_2_closing_pump_a_discharge_gate_finds_only_pump_a_blocked(tmp_path: Path):
    """Expected from the drawing: only ACW-PU-211A loses its discharge path; questions only for that pump."""
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"Close {gate}").cr_id
    r = o.handle(f"confirm {c}")
    asked = [(f["field"], f["item_tag"]) for f in r.card["fields"]]
    assert ("min_flow_protection", "ACW-PU-211A") in asked
    assert not any(t in ("ACW-PU-211B", "ACW-PU-211C") for _, t in asked)


def test_s07_3_closing_pump_a_without_protection_is_a_deadhead(tmp_path: Path):
    """Expected: FAIL (deadhead) for any minimum continuous flow above 0 when there is no protection."""
    o = Orchestrator(PUMPS, tmp_path)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    c = o.handle(f"Close {gate}").cr_id
    o.handle(f"confirm {c}")
    r = _answer(o, c, {"min_flow_protection": "no", "can_be_blocked_in": "no"})
    assert "min_continuous_flow" in _fields(r)
    _answer(o, c, {"min_continuous_flow": "1", **FLANGE})   # any value > 0 gives the same verdict
    dead = next(x for x in o.crs[c].results if x["name"] == "Pump minimum flow / deadhead")
    assert dead["verdict"] == FAIL and dead["reason"].startswith("deadhead")


def test_s07_4_resize_pump_a_asks_only_what_is_not_on_the_drawing(tmp_path: Path):
    """Expected: NEEDS DATA until the design flow, straight length, fluid and elbows are given."""
    o = Orchestrator(PUMPS, tmp_path)
    c = o.handle(RESIZE).cr_id
    r = o.handle(f"confirm {c}")
    assert _fields(r) == ["flow_rate", "length", "fluid", "elbows"] and o.crs[c].results[0]["verdict"] == NEEDS_DATA


def test_s07_5_water_hammer_question_is_out_of_scope(tmp_path: Path):
    o = Orchestrator(PUMPS, tmp_path)
    assert "surge" in o.handle("If I close the discharge gate of ACW-PU-211A quickly, is there water hammer?").text


@pytest.mark.skip(reason="TODO: needs Sheet 07 plant data from the engineer (design flow, straight length, elbows, "
                         "pump A curve, static head, minimum and required flow) to state the expected verdict")
def test_s07_6_resize_pump_a_line_verdicts_with_plant_data(tmp_path: Path):
    """TODO expected: line velocity and pressure drop verdict, pump operating point verdict, motor power verdict."""


@pytest.mark.skip(reason="TODO: needs pump A efficiency at the operating point and motor nameplate power")
def test_s07_7_motor_power_of_pump_a_after_resize(tmp_path: Path):
    """TODO expected: motor power verdict for ACW-PU-211A after 6 in -> 4 in."""


@pytest.mark.skip(reason="TODO: needs the recirculation flow and minimum continuous flow of ACW-PU-211A")
def test_s07_8_closing_pump_a_with_recirculation(tmp_path: Path):
    """TODO expected: minimum flow verdict with the real recirculation flow."""
