"""M4: main scenario end to end with a ScriptedClient (no API key, no network).

"Reduce the discharge line of ACW-PU-211A from 6 in to 4 in" on OPEN100 sheet 7:
create (LLM tool call) -> correction rebuilds the diff -> confirm -> a quick card (flow, length, fluid),
the pump trigger opens a deep card -> answers -> checks re-run -> approve writes <sheet>_v1.json; a second CR is rejected.
"""
from __future__ import annotations

import json
from pathlib import Path

from agent.core.orchestrator import Orchestrator
from agent.core.sandbox import schema_errors
from agent.llm.scripted import ScriptedClient

from .conftest import G7

QUICK = """F01 = 80
F02 = 35
F03 = water 20 degC
F04 = 0"""

DEEP = """F01 = 0:62, 80:56, 120:50, 160:41
F02 = 30
F03 = 25
F04 = 70
F05 = yes"""

MOTOR = """F01 = 70
F02 = 30"""


VALUES = {"flow_rate": "80", "length": "35", "fluid": "water 20 degC", "elbows": "0",
          "pump_carries_line_flow": "yes", "pump_efficiency": "70", "motor_rating": "30",
          "pump_curve": "0:62, 80:56, 120:50, 160:41", "static_head": "30",
          "min_continuous_flow": "25", "required_flow": "70",
          "range_lower": "0", "range_upper": "10", "setpoints": "PAL=2.0, PAH=8.5",
          "npshr_curve": "20:2.0, 80:3.0, 160:5.5", "suction_surface_pressure": "0",
          "atmospheric_pressure": "1.013", "suction_static_head": "3", "suction_loss": "0.8",
          "npsh_margin": "1.0"}


def answer_all(o: Orchestrator, cr_id: str):
    """Answer whatever the open card asks (values stored by an earlier CR are not asked again)."""
    r = None
    for _ in range(3):
        card = o.crs[cr_id].card
        if card is None or o.crs[cr_id].state != "AWAITING_DATA":
            break
        text = "; ".join(f"{f['field_id']} = {VALUES[f['field']]}" for f in card["fields"] if not f["answer"])
        r = o.handle(f"{cr_id} {text}")
    return r


SCRIPT = [
    # turn 1: the request
    {"tool_calls": [{"name": "create_change_request",
                     "input": {"kind": "resize_line", "target": "ACW-PU-211A", "side": "discharge",
                               "from_nps": 6, "to_nps": 4}}]},
    {"text": "CR-001 opened. Please check the change and write confirm CR-001 or a correction."},
    # turn 2: a correction (3 in)
    {"tool_calls": [{"name": "correct_change_request", "input": {"cr_id": "CR-001", "to_nps": 3}}]},
    {"text": "CR-001 updated to 3 in."},
    # turn 3: correction back to 4 in
    {"tool_calls": [{"name": "correct_change_request", "input": {"cr_id": "CR-001", "to_nps": 4}}]},
    {"text": "CR-001 updated to 4 in."},
    # turn 4: one free-text answer recorded by the LLM (value copied from the message)
    {"tool_calls": [{"name": "record_engineer_answers",
                     "input": {"cr_id": "CR-001", "answers": [{"field_id": "F02", "value": "35"}]}}]},
    {"text": "Length recorded."},
    # turn 5: an invented value is refused (not in the engineer's message)
    {"tool_calls": [{"name": "record_engineer_answers",
                     "input": {"cr_id": "CR-001", "answers": [{"field_id": "F01", "value": "95"}]}}]},
    {"text": "I could not record that value."},
]


def _nps_values(o: Orchestrator) -> set:
    cr = o.crs["CR-001"]
    return {op["value"]["value"] for op in cr.plan.ops if op["op"] == "add"}


def test_main_scenario_end_to_end(tmp_path: Path):
    llm = ScriptedClient(SCRIPT)
    o = Orchestrator(G7, tmp_path, llm=llm)

    r = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in")
    assert r.cr_id == "CR-001" and r.state == "AWAITING_CONFIRMATION"
    assert "ACW-PU-211A" in r.text and "4 in" in r.text
    assert _nps_values(o) == {4}
    cr = o.crs["CR-001"]
    assert len(cr.plan.line.edges) == 4 and cr.plan.classification == "real change"

    # correction rebuilds the diff
    r = o.handle("No, make it 3 in")
    assert _nps_values(o) == {3} and r.state == "AWAITING_CONFIRMATION"
    r = o.handle("Sorry, 4 in is right")
    assert _nps_values(o) == {4}
    ev = list(cr.log.events())
    assert sum(e["type"] == "correction" for e in ev) == 2
    assert sum(e["type"] == "diff" for e in ev) == 3

    # confirm (deterministic, never an LLM tool) -> one card
    n_calls = len(llm.calls)
    r = o.handle("confirm CR-001")
    assert len(llm.calls) == n_calls
    assert r.state == "AWAITING_DATA" and r.card["card_id"] == "CR-001-card-1"
    fields = {f["field"]: f for f in r.card["fields"]}
    assert r.card["stage"] == "quick" and list(fields) == ["flow_rate", "length", "fluid", "elbows"]
    assert fields["length"]["unit"] == "m" and fields["length"]["current"]["unit"] == "px"
    assert all(v["verdict"] == "NEEDS DATA" for v in cr.results)

    # one answer via the LLM in free text; an invented one is refused
    r = o.handle("The real length of the line is 35 m")
    assert fields["length"]["answer"]["value"] == 35.0
    r = o.handle("I am not sure about the flow")
    assert fields["flow_rate"]["answer"] is None and fields["flow_rate"]["error"]

    # quick answers in the card form -> quick check runs, the pump trigger opens the deep card
    o.llm = None
    r = o.handle("CR-001 F01 = 80; F03 = water 20 degC; F04 = 0")
    assert r.card["stage"] == "deep" and r.card["card_id"] == "CR-001-card-2", r.text
    assert [f["field"] for f in r.card["fields"]] == ["pump_curve", "static_head", "min_continuous_flow", "required_flow",
                                                     "pump_carries_line_flow"]
    r = o.handle("CR-001 " + DEEP)
    assert [f["field"] for f in r.card["fields"]] == ["pump_efficiency", "motor_rating"]
    r = o.handle("CR-001 " + MOTOR)
    assert r.state == "CHECKED", r.text
    verdicts = {c["id"]: c["verdict"] for c in cr.results}
    assert verdicts == {"C01": "PASS", "C02": "PASS", "C03": "PASS", "C04": "NOT RUN", "C05": "NOT RUN", "C06": "NOT RUN"}
    assert all(c["reason"] for c in cr.results if c["verdict"] == "NOT RUN")
    c02 = next(c for c in cr.results if c["id"] == "C02")
    assert c02["outputs"]["new_flow_m3h"] < 80        # smaller line -> less flow
    for res in cr.results:                            # every input carries its source
        if res["verdict"] == "NOT RUN":
            continue
        assert res["inputs"] and all(i["source"] in ("engineer", "drawing", "drawing topology")
                                     or i["source"].startswith(("computed", "reference", "rule", "drawing")) for i in res["inputs"]), res

    # approve -> new version, report, decision
    r = o.handle("approve CR-001")
    assert r.state == "APPROVED", r.text
    v1 = tmp_path / "graphs" / "open100_7_v1.json"
    assert v1.exists()
    g = json.loads(v1.read_text(encoding="utf-8"))
    assert schema_errors(g) == []
    for eid in cr.plan.line.edges:
        e = next(x for x in g["edges"] if x["id"] == eid)
        assert e["props"]["nps"]["value"] == 4 and e["props"]["nps"]["source"] == "engineer"
        assert e["props"]["length"] == {"value": 35.0, "unit": "m", "source": "engineer",
                                        "method": e["props"]["length"]["method"]}
    report = (tmp_path / "reports" / "CR-001.md").read_text(encoding="utf-8")
    assert "does not certify" in report and "PSSR" in report
    log_types = [e["type"] for e in cr.log.events()]
    for t in ("confirmation", "card", "answer", "answer_rejected", "verdict", "report", "decision"):
        assert t in log_types, t
    # original graph untouched
    assert json.loads(G7.read_text(encoding="utf-8"))["edges"][0]["props"]["nps"]["source"] == "assumption"

    # second CR on the same sheet: rejected, sandbox discarded, version numbering unaffected
    o.llm = None
    r = o.handle("Reduce the discharge line of ACW-PU-211B from 6 in to 4 in")
    assert r.cr_id == "CR-002"
    r = o.handle("reject CR-002")
    assert r.state == "REJECTED"
    assert sorted(p.name for p in (tmp_path / "graphs").glob("*_v*.json") if "meta" not in p.name) == ["open100_7_v1.json"]
    assert (tmp_path / "reports" / "CR-002.md").exists()


def test_second_approval_keeps_previous_version(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    for pump in ("ACW-PU-211A", "ACW-PU-211B"):
        r = o.handle(f"Reduce the discharge line of {pump} from 6 in to 4 in")
        o.handle(f"confirm {r.cr_id}")
        r = answer_all(o, r.cr_id)
        assert r.state == "CHECKED", r.text
        assert o.handle(f"approve {r.cr_id}").state == "APPROVED"
    names = sorted(p.name for p in (tmp_path / "graphs").glob("open100_7_v*.json") if "meta" not in p.name)
    assert names == ["open100_7_v1.json", "open100_7_v2.json"]
    v2 = json.loads((tmp_path / "graphs" / "open100_7_v2.json").read_text(encoding="utf-8"))
    first = o.crs["CR-001"].plan.line.edges
    assert all(next(e for e in v2["edges"] if e["id"] == eid)["props"]["nps"]["value"] == 4 for eid in first)


def test_conflicting_cr_is_not_approved(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    a = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in").cr_id
    b = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 5 in").cr_id
    for cr_id in (a, b):
        o.handle(f"confirm {cr_id}")
        answer_all(o, cr_id)
        assert o.crs[cr_id].state == "CHECKED"
    assert o.handle(f"approve {a}").state == "APPROVED"
    r = o.handle(f"approve {b}")
    assert r.state == "CHECKED" and "no longer applies" in r.text
    assert not (tmp_path / "graphs" / "open100_7_v2.json").exists()
