"""M9: quick check first, deep checks on deterministic triggers, plant data store, demo data, off-page
connectors, short replies without internal ids, the confidence gate and the drawing Review mode."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agent.core.orchestrator import Orchestrator
from agent.core.plantdata import PlantData
from agent.tools import water

from .conftest import G7, REPO

FIXTURE = REPO / "agent" / "tests" / "fixtures" / "fixture_confidence_open100_7.json"
RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"
QUICK = "CR-001 F01 = 80; F02 = 35; F03 = water 20 degC; F04 = 0"
# internal graph ids (valve49, crossing161, pipe_x__y, inlet/outlet30 ...) must never reach the engineer
INTERNAL_ID = re.compile(r"\b(?:valve|crossing|instrumentation|pump|tank|general|connector|arrow|border_node)\d+\b"
                         r"|inlet/outlet\d+|\bpipe_\w+__\w+")


def _fields(r) -> list[str]:
    return [f["field"] for f in r.card["fields"]] if r.card else []


# ---------------------------------------------------------------- water properties (cited formulations)

def test_water_properties_match_the_iapws_check_values():
    assert water.specific_volume_region1(300.0, 3.0) == pytest.approx(0.100215168e-2, rel=1e-8)   # IF97 table 5
    assert water.saturation_pressure_mpa(500.0) == pytest.approx(0.263889776e1, rel=1e-8)         # IF97 table 35
    assert water.viscosity_pa_s(998.0, 298.15) * 1e6 == pytest.approx(889.735100, rel=1e-7)        # IAPWS 2008
    p = water.fluid_properties("water 20 degC")
    assert p["density_kg_m3"] == pytest.approx(998.2, abs=0.1) and set(p["sources"]) >= {"density", "viscosity"}


# ---------------------------------------------------------------- quick check, deep triggers

def test_quick_resize_asks_at_most_four_fields_on_a_fresh_plant(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    r = o.handle("confirm CR-001")
    assert r.card["stage"] == "quick" and len(r.card["fields"]) <= 4
    assert _fields(r) == ["flow_rate", "length", "fluid", "elbows"]


def test_pump_trigger_asks_pump_data(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    r = o.handle(QUICK)
    c01 = o.crs["CR-001"].results[0]
    assert c01["verdict"] == "PASS" and c01["outputs"]["loss_increase_pct"] > 20     # the trigger condition
    assert r.card["stage"] == "deep"
    assert _fields(r) == ["pump_curve", "static_head", "min_continuous_flow", "required_flow", "pump_carries_line_flow",
                          "pump_efficiency", "motor_rating"]   # motor data on the same card
    assert all(f["item_tag"] == "ACW-PU-211A" for f in r.card["fields"])


def test_not_run_is_shown_with_its_reason_and_does_not_block(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    r = o.handle(QUICK)
    not_run = [c for c in o.crs["CR-001"].results if c["verdict"] == "NOT RUN"]
    assert not_run and all(c["reason"] for c in not_run)
    for c in not_run:
        assert f"| {c['id']} |" in r.details and "NOT RUN" in r.details and c["reason"] in r.details
        row = next(x for x in r.extra["checks"] if x["id"] == c["id"])
        assert row["verdict"] == "NOT RUN" and row["reason"]          # one short line per check in the reply
    assert "PASS" not in {c["verdict"] for c in not_run}
    r = o.handle("CR-001 F01 = 0:62, 80:56, 120:50, 160:41; F02 = 30; F03 = 25; F04 = 70; F05 = yes; F06 = 70; F07 = 30")
    assert r.state == "CHECKED"
    not_run = [c for c in o.crs["CR-001"].results if c["verdict"] == "NOT RUN"]
    assert {c["name"].split()[0] for c in not_run} == {"NPSH", "Instrument", "Tank"}
    r = o.handle("approve CR-001")
    assert r.state == "APPROVED"                         # NOT RUN does not block approval
    report = (tmp_path / "reports" / "CR-001.md").read_text(encoding="utf-8")
    assert "*Not run:*" in report and not_run[0]["reason"] in report


def test_npsh_is_not_asked_on_a_discharge_reduction(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    o.handle(QUICK)
    r = o.handle("CR-001 F01 = 0:62, 80:56, 120:50, 160:41; F02 = 30; F03 = 25; F04 = 70; F05 = yes")
    asked = {f["field"] for c in o.crs["CR-001"].cards for f in c["fields"]}
    assert not asked & {"npshr_curve", "suction_static_head", "suction_loss", "suction_surface_pressure"}
    npsh = next(c for c in o.crs["CR-001"].results if c["name"].startswith("NPSH"))
    assert npsh["verdict"] == "NOT RUN" and "discharge side" in npsh["reason"]


def test_deadhead_is_asked_only_for_blocked_pumps(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle("Close MOV 2111")
    r = o.handle("confirm CR-001")
    assert "min_flow_protection" not in _fields(r) and "min_continuous_flow" not in _fields(r)
    assert "every pump keeps a discharge path" in r.text


# ---------------------------------------------------------------- plant data store

def test_stored_values_survive_a_rejected_cr(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    o.handle(QUICK)
    assert o.handle("reject CR-001").state == "REJECTED"
    store = json.loads((tmp_path / "plant_data" / "open100_7.json").read_text(encoding="utf-8"))
    entry = store["plant_level"]["fluid"]
    assert entry["value"] == "water 20 degC"
    assert set(entry) >= {"value", "unit", "source", "by", "at"} and entry["source"] == "engineer"

    o2 = Orchestrator(G7, tmp_path)                       # new session, same plant
    r = o2.handle(RESIZE)
    used = {x["key"]: x for x in r.data["values_used"]}
    assert {"flow_rate", "length", "fluid"} <= set(used)  # listed at confirmation, can be changed
    assert "S1" in r.full and "stored" in used["fluid"]["source"]
    r = o2.handle(f"confirm {r.cr_id}")
    assert r.card is None or r.card["stage"] == "deep"    # 0 quick fields asked


def test_stored_value_can_be_changed_before_confirm(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    o.handle(QUICK)
    o.handle("reject CR-001")
    r = o.handle(RESIZE)
    sid = next(x["sid"] for x in r.data["values_used"] if x["key"] == "length")
    r = o.handle(f"{sid} = 40")
    assert "1 stored value" in r.text
    assert PlantData.for_sheet(tmp_path, "OPEN100/7").get("length", ("line", tuple(o.crs["CR-002"].plan.line.edges)))["value"] == 40.0


# ---------------------------------------------------------------- demo data

def test_demo_data_is_labelled_everywhere_and_not_stored(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    r = o.handle("confirm CR-001")
    assert "load demo data" in r.full
    r = o.handle("load demo data")
    assert "illustrative" in r.text
    cr = o.crs["CR-001"]
    assert all(f["answer"]["source"] == "demo (illustrative)" for f in cr.cards[0]["fields"])
    assert any("demo" in i["source"] for c in cr.results for i in c["inputs"])
    o.handle("load demo data")
    o.handle("load demo data")
    o.handle("approve CR-001")
    report = (tmp_path / "reports" / "CR-001.md").read_text(encoding="utf-8")
    assert "Demo data was used" in report.split("## Change", 1)[0]
    assert not (tmp_path / "plant_data" / "open100_7.json").exists()   # never stored as plant data
    assert o.latest_version_path() is None                              # a demo version is never a base


def test_field_counts_with_and_without_demo(tmp_path):
    """Sheet 7 resize: 4 quick + 7 deep fields (pump and motor on one card) typed without demo data; 0 typed with it."""
    o = Orchestrator(G7, tmp_path / "a")
    o.handle(RESIZE)
    n_quick = len(o.handle("confirm CR-001").card["fields"])
    n_deep = len(o.handle(QUICK).card["fields"])
    assert (n_quick, n_deep) == (4, 7)
    o = Orchestrator(G7, tmp_path / "b")
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    o.handle("load demo data")
    o.handle("load demo data")
    assert o.handle("load demo data").state == "CHECKED"


# ---------------------------------------------------------------- off-page connectors, short replies

def test_off_page_connectors_are_listed_not_joined(tmp_path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    r = o.handle("confirm CR-001")
    assert "Continues on another sheet, not analysed:" in r.details
    assert "TBS PID 250-1" in r.details and "FWS PID 170-2" in r.details
    assert o.crs["CR-001"].area["continues"]


def test_confirmation_is_short_with_details_apart(tmp_path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle(RESIZE)
    head = r.text.split("\n")
    assert head[1] == "Change the discharge line of ACW-PU-211A from 6 in to 4 in."
    assert head[2] == "Affected area: 48 items, shown in 3D."
    assert "Items in the affected area" in r.details and "Items in the affected area" not in r.text
    r = o.handle("No, make it 3 in")
    assert "now 3 in instead of 4 in" in r.text


def test_no_internal_ids_in_replies(tmp_path):
    o = Orchestrator(G7, tmp_path)
    texts = []
    for msg in (RESIZE, "confirm CR-001", QUICK, "status CR-001", "reject CR-001",
                "Close MOV 2111", "confirm CR-002", "CR-002 F01 = yes", "reject CR-002",
                "Replace MOV 2111 like for like: same type, size, pressure class, materials and fail position",
                "confirm CR-003"):
        r = o.handle(msg)
        texts += [r.text, r.details]                     # status included: plain words, no internal ids
    found = sorted({m.group(0) for t in texts for m in INTERNAL_ID.finditer(t)})
    assert found == [], found


# ---------------------------------------------------------------- confidence gate and Review mode (fixture)

def test_fixture_is_named_as_such_and_valid():
    from agent.core.sandbox import schema_errors

    g = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert g["sheet"]["id"].startswith("FIXTURE/") and schema_errors(g) == []
    assert any(r["kind"] == "test_fixture" for r in g["repairs"])
    index = REPO / "simulation" / "viewer" / "public" / "graphs" / "index.json"
    if index.exists():                                   # never offered as a sheet in the viewer
        assert "fixture" not in index.read_text(encoding="utf-8")


def test_confidence_gate_blocks_checks_until_reviewed(tmp_path):
    o = Orchestrator(FIXTURE, tmp_path)
    r = o.handle(RESIZE)
    low = r.data["low_confidence"]
    assert low and [x["confidence"] for x in low] == sorted(x["confidence"] for x in low)
    assert "11 parts in this change to confirm first (Review now)." in r.text and "%" not in r.text
    assert "check valve (type read as check)" in r.details and "%" not in r.details
    r = o.handle("confirm CR-001")
    assert r.state == "AWAITING_CONFIRMATION" and r.card is None and r.data["low_confidence"]
    assert not o.crs["CR-001"].results                   # no check ran
    fixes = [{"kind": x["kind"], "id": x["id"], "field": x["field"], "action": "correct"} for x in r.data["low_confidence"]]
    out = o.review(fixes, "engineer")
    assert out["version"] == "fixture_confidence_open100_7_v1.json"
    r = o.handle("confirm CR-001")
    assert r.state == "AWAITING_DATA" and r.card["stage"] == "quick"


def test_review_fix_undo_and_log(tmp_path):
    original = FIXTURE.read_bytes()
    o = Orchestrator(FIXTURE, tmp_path)
    vid = next(n for n in o.base_gi.nodes if o.base_gi.tag(n) == "MOV 2111" and o.base_gi.node_type(n) == "valve")
    out = o.review([{"kind": "node", "id": vid, "field": "subtype", "action": "fix", "value": "motor_operated"}], "engineer")
    g, version = o.latest_graph()
    node = next(n for n in g["nodes"] if n["id"] == vid)
    assert node["subtype"]["value"] == "motor_operated" and node["subtype"]["source"] == "engineer"
    assert node["subtype"]["confidence"] == 1.0 and version == out["version"]
    n_before = out["low_count"]
    out = o.review([{"kind": "node", "id": vid, "field": "subtype", "action": "undo"}], "engineer")
    g, _ = o.latest_graph()
    node = next(n for n in g["nodes"] if n["id"] == vid)
    assert node["subtype"]["value"] == "gate" and node["subtype"]["confidence"] == 0.62
    assert out["low_count"] == n_before + 1
    rows = [json.loads(x) for x in (tmp_path / "review" / "fixture_confidence_open100_7.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["action"] for r in rows] == ["fix", "undo"]
    assert all(r["who"] == "engineer" and r["ts"] and r["old"] and r["new"] for r in rows)
    assert rows[0]["old"]["prop"]["value"] == "gate" and rows[0]["new"]["prop"]["value"] == "motor_operated"
    assert FIXTURE.read_bytes() == original              # the original file is never edited


def test_review_connection_ends_must_be_offered(tmp_path):
    from agent.core.review import ReviewError

    o = Orchestrator(FIXTURE, tmp_path)
    edge = "pipe_valve10__valve49"
    alt = o.base_gi.edges[edge]["props"]["polyline_px"]["alternatives"][0]
    with pytest.raises(ReviewError):
        o.review([{"kind": "edge", "id": edge, "field": "polyline_px", "action": "fix",
                   "value": {**alt, "to": "pump44"}}], "engineer")
    o.review([{"kind": "edge", "id": edge, "field": "polyline_px", "action": "fix", "value": alt}], "engineer")
    g, _ = o.latest_graph()
    e = next(x for x in g["edges"] if x["id"] == edge)
    assert (e["to"], e["props"]["polyline_px"]["source"]) == (alt["to"], "engineer")


def test_answers_separated_by_commas():
    from agent.core.parser import parse_answers
    assert parse_answers("F01 = 300, F02 = 40, F03 = water 20 degC") == {"F01": "300", "F02": "40", "F03": "water 20 degC"}
    assert parse_answers("F01 = 1,500 m3/h\nF02: 30 m") == {"F01": "1,500 m3/h", "F02": "30 m"}
    assert parse_answers("F01 = 0:62, 80:56, 120:50; F02 = 30") == {"F01": "0:62, 80:56, 120:50", "F02": "30"}
    assert parse_answers("F01 = ٣٠٠، F02 = ٤٠") == {"F01": "300", "F02": "40"}


def test_report_follows_the_cr_language_and_lists_unknown_values(tmp_path):
    o = Orchestrator(G7, tmp_path, language="ar")
    r = o.handle("قلل خط الطرد للمضخة ACW-PU-211A من 6 in إلى 4 in")
    o.handle(f"confirm {r.cr_id}")
    o.handle(f"{r.cr_id}\nF01 = 80\nF02 = unknown")
    o.handle(f"reject {r.cr_id}")
    report = (tmp_path / "reports" / f"{r.cr_id}.md").read_text(encoding="utf-8")
    head = report.split("## ", 2)[1]
    assert head.startswith("القرار") and "رفضه المهندس" in head
    assert "غير معروفة (لم تُستخدم)" in report and "## مراجعة السلامة قبل التشغيل" not in report   # rejected: no PSSR
    assert not INTERNAL_ID.search(report) and "RFC 6902" not in report and "triggers.yaml" not in report


def test_review_can_change_what_a_part_is_and_undo_it(tmp_path):
    """The demo drawing's check valve on pump B's discharge was read as equipment (s20, confidence 0.32): the
    engineer sets it to a check valve in review, and Undo gives back the reading."""
    from agent.core.review import ReviewError

    demo = REPO / "simulation" / "demo" / "acw_pid_301.json"
    o = Orchestrator(demo, tmp_path)
    assert o.base_gi.node_type("s20") == "equipment"
    o.review([{"kind": "node", "id": "s20", "field": "subtype", "action": "fix", "value": "valve:check"}], "engineer")
    g, _ = o.latest_graph()
    node = next(n for n in g["nodes"] if n["id"] == "s20")
    assert (node["type"], node["subtype"]["value"], node["subtype"]["source"]) == ("valve", "check", "engineer")
    assert "equipment unknown" in node["subtype"]["method"]
    o.review([{"kind": "node", "id": "s20", "field": "subtype", "action": "undo"}], "engineer")
    g, _ = o.latest_graph()
    node = next(n for n in g["nodes"] if n["id"] == "s20")
    assert (node["type"], node["subtype"]["value"]) == ("equipment", "unknown")
    junction = next(n["id"] for n in g["nodes"] if n["type"] == "junction")
    with pytest.raises(ReviewError):                     # a pipe tee is not turned into a valve
        o.review([{"kind": "node", "id": junction, "field": "subtype", "action": "fix", "value": "valve:gate"}], "engineer")
    with pytest.raises(ReviewError):                     # only the listed kinds and subtypes
        o.review([{"kind": "node", "id": "s20", "field": "subtype", "action": "fix", "value": "valve:teleporter"}], "engineer")
