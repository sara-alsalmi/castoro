"""M3: data request card, answer validation, state machine, logs and the report verifier."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from agent.core.card import validate_answer, validate_card
from agent.core.orchestrator import Orchestrator
from agent.core.report import allowed_numbers, numbers_in_report, verify_report

from .conftest import G7, REPO

CARD_SCHEMA = REPO / "agent" / "schemas" / "data_request_card.schema.json"
REQUEST = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"


def _open(tmp_path: Path) -> tuple[Orchestrator, dict]:
    o = Orchestrator(G7, tmp_path)
    o.handle(REQUEST)
    r = o.handle("confirm CR-001")
    assert r.card is not None
    return o, r.card


def _field(card: dict, name: str) -> dict:
    return next(f for f in card["fields"] if f["field"] == name)


# ---------------------------------------------------------------- card

def test_card_matches_schema(tmp_path):
    _, card = _open(tmp_path)
    schema = json.loads(CARD_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(card, schema)
    validate_card(card)
    for f in card["fields"]:
        for key in ("item_tag", "field", "unit", "current", "why", "input_type", "range", "datasheet_upload"):
            assert key in f
        assert f["why"], f"field {f['field_id']} has no reason"
        if f["hint"] is not None:
            assert f["hint"]["label"] == "typical, for reference"


def _deep(tmp_path: Path) -> tuple[Orchestrator, dict]:
    """Answer the quick card; the pump trigger fires and the deep card asks for pump data."""
    o, _ = _open(tmp_path)
    r = o.handle("CR-001 F01=80 F02=35 F03=water 20 degC F04=0")
    assert r.card is not None and r.card["stage"] == "deep"
    return o, r.card


def test_card_asks_size_and_real_length(tmp_path):
    _, card = _open(tmp_path)
    assert card["stage"] == "quick"
    assert [f["field"] for f in card["fields"]] == ["flow_rate", "length", "fluid", "elbows"]
    length = _field(card, "length")
    assert length["unit"] == "m"
    assert "length" in length["label"].lower()
    assert length["current"]["unit"] == "px"           # pixel polyline shown, never used
    assert _field(card, "fluid")["item_tag"] == "plant"


def test_card_schema_rejects_bad_card(tmp_path):
    _, card = _open(tmp_path)
    bad = json.loads(json.dumps(card))
    del bad["fields"][0]["unit"]
    with pytest.raises(Exception):
        validate_card(bad)


# ---------------------------------------------------------------- answer validation

def test_validate_answer_number_units_ranges(tmp_path):
    _, card = _open(tmp_path)
    flow = _field(card, "flow_rate")
    assert validate_answer(flow, "80") == (80.0, None)
    v, err = validate_answer(flow, "80 m3/h")
    assert err is None and v == pytest.approx(80.0)
    assert validate_answer(flow, "abc")[1]
    assert validate_answer(flow, "-5")[1]
    assert "unit" in validate_answer(flow, "80 kg")[1]
    fluid = _field(card, "fluid")
    assert validate_answer(fluid, "water 20 degC")[1] is None
    assert validate_answer(fluid, "oil")[1]


def test_validate_answer_curves_and_arabic_digits(tmp_path):
    _, card = _deep(tmp_path)
    curve = _field(card, "pump_curve")
    assert validate_answer(curve, "0:62, 80:56, 160:41")[1] is None
    assert validate_answer(curve, "80:56, 0:62")[1]                 # too few points / not increasing
    flow = _field(card, "required_flow")
    assert validate_answer(flow, "٨٠")[0] == 80.0


def test_invalid_answer_returns_on_card_with_reason(tmp_path):
    o, card = _open(tmp_path)
    r = o.handle("CR-001 F01=abc F02=35")
    c = o.crs["CR-001"].card
    f01, f02 = c["fields"][0], c["fields"][1]
    assert f01["answer"] is None and f01["error"]
    assert f02["answer"]["value"] == 35.0 and f02["error"] is None
    assert c["status"] == "open"
    assert "F01" in r.text
    kinds = [e["type"] for e in o.crs["CR-001"].log.events()]
    assert "answer_rejected" in kinds and "answer" in kinds


def test_answer_written_with_engineer_source_and_not_asked_again(tmp_path):
    o, _ = _open(tmp_path)
    o.handle("CR-001 F02=35")
    cr = o.crs["CR-001"]
    for eid in cr.plan.line.edges:
        p = cr.sandbox.index.edge_prop(eid, "length")
        assert p["value"] == 35.0 and p["source"] == "engineer" and p["unit"] == "m"
    assert all(f["field"] != "length" or f["answer"] for f in cr.card["fields"])
    # base graph untouched
    base = json.loads(G7.read_text(encoding="utf-8"))
    assert all("length" not in e["props"] or e["props"]["length"].get("source") != "engineer" for e in base["edges"])


def test_llm_answers_must_appear_in_engineer_text(tmp_path):
    o, card = _open(tmp_path)
    o._last_engineer_text = "flow is 80 m3/h"
    out = o.tool_record_engineer_answers("CR-001", [{"field_id": "F01", "value": "80"},
                                                    {"field_id": "F02", "value": "35"}])
    assert out["accepted"] == 1 and out["refused"] == 1
    assert o.crs["CR-001"].card["fields"][1]["error"] == "value not found in the engineer's message"


# ---------------------------------------------------------------- state machine

def test_state_machine_blocks_out_of_order(tmp_path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle(REQUEST)
    assert r.state == "AWAITING_CONFIRMATION"
    r = o.handle("approve CR-001")
    assert r.state == "AWAITING_CONFIRMATION" and not list((tmp_path / "graphs").glob("*.json"))
    r = o.handle("confirm CR-001")
    assert r.state == "AWAITING_DATA"
    r = o.handle("confirm CR-001")                     # second confirm is refused
    assert r.state == "AWAITING_DATA"
    r = o.handle("approve CR-001")                     # NEEDS DATA blocks approval
    assert r.state == "AWAITING_DATA" and not (tmp_path / "graphs").exists()


def test_reject_discards_sandbox_and_writes_report(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(REQUEST)
    o.handle("confirm CR-001")
    r = o.handle("reject CR-001")
    assert r.state == "REJECTED"
    assert not (tmp_path / "graphs").exists()
    assert (tmp_path / "reports" / "CR-001.md").exists()
    ev = list(o.crs["CR-001"].log.events())
    assert any(e["type"] == "decision" and e.get("decision") == "rejected" for e in ev)


def test_log_is_jsonl_with_confirmation(tmp_path):
    o, _ = _open(tmp_path)
    path = tmp_path / "logs" / "CR-001.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    events = [json.loads(x) for x in lines]
    types = [e["type"] for e in events]
    for t in ("classification", "diff", "confirmation", "card", "sandbox"):
        assert t in types, t
    assert any(e["type"] == "tool_call" and e["tool"] == "find_affected_area" for e in events)
    conf = next(e for e in events if e["type"] == "confirmation")
    assert conf["who"] == "engineer" and "confirm" in conf["text"]
    assert all(e["cr"] == "CR-001" and e["ts"] for e in events)


def test_cr_ids_increment(tmp_path):
    o = Orchestrator(G7, tmp_path)
    assert o.handle(REQUEST).cr_id == "CR-001"
    assert o.handle("Reduce the discharge line of ACW-PU-211B from 6 in to 4 in").cr_id == "CR-002"
    o2 = Orchestrator(G7, tmp_path)                    # numbering continues from the logs on disk
    assert o2.handle(REQUEST).cr_id == "CR-003"


# ---------------------------------------------------------------- verifier

EVENTS = [
    {"ts": "2026-01-01T00:00:00+00:00", "cr": "CR-009", "type": "answer", "who": "engineer", "value": 80.0, "unit": "m3/h"},
    {"ts": "2026-01-01T00:00:01+00:00", "cr": "CR-009", "type": "tool_call", "who": "agent",
     "outputs": {"velocity_m_s": 2.7046, "dp_bar_per_100m": 0.645}},
    {"ts": "2026-01-01T00:00:02+00:00", "cr": "CR-009", "type": "message", "who": "agent", "text": "maybe 99"},
]


def test_verifier_accepts_logged_numbers():
    text = "# CR-009\nOpened 2026-01-01T00:00:00+00:00\nflow 80 m3/h, velocity 2.7 m/s, dp 0.645 bar/100 m, PIT 211210"
    assert verify_report(text, EVENTS, ["CR-009", "PIT 211210"]) == []


def test_verifier_rejects_invented_number():
    text = "flow 80 m3/h, velocity 3.1 m/s"
    assert verify_report(text, EVENTS, []) == ["3.1"]


def test_verifier_ignores_agent_messages_as_sources():
    assert verify_report("head 99 m", EVENTS, []) == ["99"]
    assert 99.0 not in allowed_numbers(EVENTS)


def test_verifier_masks_identifiers_and_timestamps():
    found = numbers_in_report("TE 210207A at 2026-12-07T00:49:47+00:00 in open100_7", ["TE 210207A", "open100_7"])
    assert found == []


def test_report_rejected_is_logged(tmp_path, monkeypatch):
    import agent.core.orchestrator as orch
    o = Orchestrator(G7, tmp_path)
    o.handle(REQUEST)
    o.handle("confirm CR-001")
    monkeypatch.setattr(orch, "verify_report", lambda text, ev, ids: ["123.4"])
    r = o.handle("reject CR-001")
    assert "123.4" in r.text
    ev = [e["type"] for e in o.crs["CR-001"].log.events()]
    assert "report_rejected" in ev and "error" in ev
    assert not (tmp_path / "reports" / "CR-001.md").exists()


def test_design_doc_embeds_the_card_schema():
    doc = (REPO / "docs" / "agent_design.md").read_text(encoding="utf-8")
    block = doc.split("## Data request card - JSON Schema", 1)[1].split("```json", 1)[1].split("```", 1)[0]
    assert json.loads(block) == json.loads(CARD_SCHEMA.read_text(encoding="utf-8"))
