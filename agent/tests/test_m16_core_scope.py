"""M16: core screening and the plant data form.

Core scope: a resize runs the line check and the pump operating point; a closed valve runs the pump deadhead
check. Every other check that applies is listed in the report as not covered (future work), never as a result.
The plant data form is filled once per sheet; a change then asks only what the form left empty.
Values typed here are test inputs.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from agent.core import checks, plantform
from agent.core.orchestrator import Orchestrator

from .conftest import GRAPHS
from .test_m4_scenario import QUICK
from .test_m11_physics import PUMPS, _blocking_gate

G7 = GRAPHS / "open100_7.json"
RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"
CORE_SCOPE = True                     # the default core screening
PUMP = {"pump_curve": "0:62, 80:56, 120:50, 160:41", "static_head": "30", "required_flow": "70",
        "min_continuous_flow": "25", "pump_carries_line_flow": "yes", "min_flow_protection": "no"}
LINE = {"flow_rate": "80", "length": "35", "elbows": "0"}


def _o(tmp: Path, path: Path = G7, lang: str = "en") -> Orchestrator:
    o = Orchestrator(path, tmp)
    o.language = lang
    return o


def _fill(o: Orchestrator, tag: str) -> dict:
    f = plantform.form(o.base_gi, o.plant, "en")
    want = {"plant": {"fluid": "water 20 degC"}, tag: PUMP, f"discharge line of {tag}": LINE}
    ans = {x["field_id"]: want[x["item_tag"]][x["field"]] for x in f["fields"] if x["item_tag"] in want}
    return plantform.save(o.base_gi, o.plant, ans, "en")


# ---------------------------------------------------------------- core scope

def test_core_scope_is_the_default():
    assert checks.core_only()


def test_resize_asks_only_the_core_pump_values(tmp_path: Path):
    o = _o(tmp_path)
    c = o.handle(RESIZE).cr_id
    o.handle("confirm")
    r = o.handle(f"{c}\n{QUICK}")
    keys = [f["field"] for f in r.card["fields"]]
    assert keys == ["pump_curve", "static_head", "min_continuous_flow", "required_flow", "pump_carries_line_flow"]
    assert not any(x["name"].startswith(("Motor", "NPSH", "Instrument")) for x in r.extra["checks"])


def test_report_lists_the_checks_not_covered(tmp_path: Path):
    o = _o(tmp_path)
    _fill(o, "ACW-PU-211A")
    o.handle(RESIZE)
    assert o.handle("confirm").state == "CHECKED"
    o.handle("approve")
    rep = (tmp_path / "reports" / "CR-001.md").read_text(encoding="utf-8")
    part = next(ln for ln in rep.splitlines() if ln.startswith("*Not covered by this screening"))
    assert "Motor power at the new operating point (ACW-PU-211A)" in part and "NPSH" in part
    assert "| **PASS** |" in rep and not any("Motor power" in ln for ln in rep.splitlines() if ln.startswith("| C"))


def test_close_valve_asks_no_thermal_relief_question(tmp_path: Path):
    o = _o(tmp_path, PUMPS)
    gate = _blocking_gate(o.base_gi, "ACW-PU-211A")
    o.handle(f"Close {gate}")
    r = o.handle("confirm")
    keys = {f["field"] for f in (r.card or {}).get("fields", [])}
    assert "min_flow_protection" in keys and "can_be_blocked_in" not in keys


def test_full_scope_brings_the_other_checks_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(checks, "core_only", lambda: False)
    o = _o(tmp_path)
    c = o.handle(RESIZE).cr_id
    o.handle("confirm")
    r = o.handle(f"{c}\n{QUICK}")
    assert {"pump_efficiency", "motor_rating"} <= {f["field"] for f in r.card["fields"]}


# ---------------------------------------------------------------- plant data form

def test_form_lists_each_pump_and_its_discharge_line(tmp_path: Path):
    f = plantform.form(_o(tmp_path).base_gi, _o(tmp_path).plant, "en")
    tags = {x["item_tag"] for x in f["fields"]}
    assert {"plant", "ACW-PU-211A", "discharge line of ACW-PU-211A"} <= tags
    assert f["filled"] == 0 and all(x["stored"] is None for x in f["fields"])


def test_form_once_then_a_change_asks_nothing(tmp_path: Path):
    o = _o(tmp_path)
    r = _fill(o, "ACW-PU-211A")
    assert r["saved"] == 10 and not r["errors"] and r["filled"] == 10
    o2 = _o(tmp_path)                                     # a later session reads the stored values
    o2.handle(RESIZE)
    r = o2.handle("confirm")
    assert r.state == "CHECKED" and r.card is None, r.text


def test_form_refuses_a_bad_value_and_keeps_the_rest(tmp_path: Path):
    o = _o(tmp_path)
    f = plantform.form(o.base_gi, o.plant, "en")
    ids = {(x["item_tag"], x["field"]): x["field_id"] for x in f["fields"]}
    r = plantform.save(o.base_gi, o.plant, {ids[("ACW-PU-211A", "static_head")]: "30",
                                            ids[("ACW-PU-211A", "pump_curve")]: "62"}, "en")
    assert r["saved"] == 1 and ids[("ACW-PU-211A", "pump_curve")] in r["errors"]


def test_form_empty_answer_is_skipped_not_stored(tmp_path: Path):
    o = _o(tmp_path)
    f = plantform.form(o.base_gi, o.plant, "en")
    r = plantform.save(o.base_gi, o.plant, {f["fields"][0]["field_id"]: "  "}, "en")
    assert r["saved"] == 0 and r["filled"] == 0


# ---------------------------------------------------------------- wording

def test_stated_old_size_is_the_engineers(tmp_path: Path):
    r = _o(tmp_path).handle(RESIZE)
    assert "(assumption)" not in r.text


def test_demo_approval_says_the_twin_is_not_updated(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    o.handle("confirm")
    for _ in range(2):
        o.handle("load demo data")
    r = o.handle("approve")
    lines = r.text.splitlines()
    assert r.state == "APPROVED" and "not loaded into the digital twin" in r.text
    assert lines[-1].startswith("Next:")


# ---------------------------------------------------------------- closing a pump suction valve

def _suction_gate(o: Orchestrator, pump_tag: str) -> str:
    from agent.core.lines import suction_has_source
    gi = o.base_gi
    p = next(n for n in gi.nodes if gi.label(n) == pump_tag)
    return next(n for n in gi.nodes if gi.node_type(n) == "valve" and gi.subtype(n) == "gate"
                and suction_has_source(gi, p, [n]) is False)


@pytest.mark.parametrize("answer, verdict", [("no", "FAIL"), ("yes", "PASS")])
def test_closing_a_pump_suction_valve_asks_if_the_pump_is_stopped(tmp_path: Path, answer: str, verdict: str):
    o = _o(tmp_path, PUMPS)
    gate = _suction_gate(o, "ACW-PU-211C")
    o.handle(f"Close {gate}")
    r = o.handle("confirm")
    assert [f["field"] for f in r.card["fields"]] == ["pump_stopped_before_closing"]
    r = o.handle(f"{r.cr_id} F01 = {answer}")
    row = next(c for c in r.extra["checks"] if c["name"] == "Pump suction")
    assert r.state == "CHECKED" and row["verdict"] == verdict


def test_pump_stopped_answer_is_not_stored_as_plant_data(tmp_path: Path):
    o = _o(tmp_path, PUMPS)
    o.handle(f"Close {_suction_gate(o, 'ACW-PU-211C')}")
    r = o.handle("confirm")
    o.handle(f"{r.cr_id} F01 = yes")
    o.plant.reload()
    assert not any("pump_stopped_before_closing" in it["values"] for it in o.plant.data["items"].values())
