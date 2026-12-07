"""M5: like-for-like replacement (fast path), closing a valve with what-if review, Arabic input, tag variants."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agent.core.graph_model import GraphIndex, load_graph
from agent.core.orchestrator import Orchestrator
from agent.core.sandbox import schema_errors

from .conftest import G7

ARABIC = re.compile(r"[؀-ۿ]")


def _valve_id(o: Orchestrator, tag: str) -> str:
    return next(n for n in o.base_gi.find(tag, ["valve"]).exact)


# ---------------------------------------------------------------- like-for-like

def test_like_for_like_fast_path(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Replace MOV 2111 like for like: same type, size, pressure class, materials and fail position")
    assert r.state == "AWAITING_CONFIRMATION"
    cr = o.crs[r.cr_id]
    assert cr.plan.classification == "like-for-like replacement"
    assert o.base_gi.node_type(cr.plan.target) == "valve"           # the valve, not its instrument bubble
    r = o.handle(f"confirm {r.cr_id}")
    assert r.state == "CHECKED" and r.card is None                  # no card: nothing to calculate
    assert [c["verdict"] for c in cr.results] == ["PASS"]
    r = o.handle(f"approve {cr.id}")
    assert r.state == "APPROVED"
    g = json.loads((tmp_path / "graphs" / "open100_7_v1.json").read_text(encoding="utf-8"))
    assert schema_errors(g) == []
    node = next(n for n in g["nodes"] if n["id"] == cr.plan.target)
    assert node["props"]["replacement"]["source"] == "engineer"


def test_partial_like_for_like_is_a_real_change(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Replace MOV 2111, same type and size")
    assert o.crs[r.cr_id].plan.classification == "real change"
    assert "pressure class" in o.crs[r.cr_id].plan.words["not_stated"]


# ---------------------------------------------------------------- close a valve

def test_close_valve_checks_and_what_if(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Close MOV 2111")
    cr = o.crs[r.cr_id]
    vid = _valve_id(o, "MOV 2111")
    assert cr.plan.target == vid
    state_op = [op for op in cr.plan.ops if op["op"] == "replace"][0]
    assert state_op["value"]["value"] == "closed" and state_op["value"]["source"] == "engineer"
    assert cr.sandbox.index.state(vid) == "closed"
    assert o.base_gi.state(vid) is None                            # original state rests on an assumption

    # quick check: graph path search only; every pump keeps a discharge path -> one yes/no field
    r = o.handle(f"confirm {cr.id}")
    assert r.state == "AWAITING_DATA" and r.card["stage"] == "quick"
    assert [f["field"] for f in r.card["fields"]] == ["can_be_blocked_in"]
    assert "every pump keeps a discharge path" in r.text

    # "yes" fires the thermal-relief trigger; the tank trigger fires (its path goes through the valve)
    r = o.handle(f"{cr.id} F01 = yes")
    assert r.card["stage"] == "deep"
    v = {c["name"].split()[0]: c for c in cr.results}
    assert v["Fail"]["verdict"] == "NOT RUN" and "motor operated" in v["Fail"]["reason"]
    assert v["Flange"]["verdict"] == "NOT RUN" and v["Flange"]["reason"]   # no pump sees shut-off pressure
    assert v["Thermal"]["verdict"] == "NEEDS DATA"
    assert v["Tank"]["verdict"] == "NEEDS DATA" and v["Tank"]["item"] == "ACW-TK-212"
    assert not any(c["tool"] == "min_flow_check" for c in cr.results)   # no pump is deadheaded
    fields = {f["field"] for f in r.card["fields"]}
    assert {"heat_source", "relief_installed", "volume_now"} <= fields
    assert "min_continuous_flow" not in fields and "fail_position" not in fields
    texts = " ".join(w["what_if"] for w in cr.whatif)
    assert "trips" in texts and "standby" in texts


def test_close_valve_deadhead_only_for_blocked_pumps(tmp_path: Path):
    """Closing the gate valve on one pump discharge leaves only that pump without a path."""
    o = Orchestrator(G7, tmp_path)
    gi = o.base_gi
    pump = next(n for n in gi.graph["nodes"] if gi.tag(n["id"]) == "ACW-PU-211A")["id"]
    from agent.core.lines import discharge_path_search
    gate = next(n for n in gi.graph["nodes"] if gi.node_type(n["id"]) == "valve" and gi.subtype(n["id"]) == "gate"
                and not discharge_path_search(gi, pump, closed={n["id"]})["has_path"])["id"]
    r = o.handle(f"Close {gate}")
    cr = o.crs[r.cr_id]
    r = o.handle(f"confirm {cr.id}")
    asked = [(f["field"], f["item_tag"]) for f in r.card["fields"]]
    assert ("min_flow_protection", "ACW-PU-211A") in asked
    assert not any(f == "min_flow_protection" and t != "ACW-PU-211A" for f, t in asked)
    assert "ACW-PU-211A" in r.text and "without a discharge path" in r.text


def test_fail_position_mismatch_fails(tmp_path: Path):
    from agent.tools.valves import fail_position_check
    assert fail_position_check("fail open", "fail closed").verdict == "FAIL"
    assert fail_position_check("fail closed", "fail closed").verdict == "PASS"


# ---------------------------------------------------------------- Arabic

def test_arabic_scenario(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("قلل خط الطرد للمضخة ACW-PU-211A من ٦ انش إلى ٤ انش")
    assert r.state == "AWAITING_CONFIRMATION" and ARABIC.search(r.text)
    assert "ACW-PU-211A" in r.text and "4 in" in r.text            # tags, units, numbers stay in English
    r = o.handle(f"أؤكد {r.cr_id}")
    assert r.state == "AWAITING_DATA" and ARABIC.search(r.text) and r.card["language"] == "ar"
    for f in r.card["fields"]:
        if f["hint"] is not None:
            assert f["hint"]["label"] == "typical, for reference"
    from .test_m4_scenario import VALUES
    ar = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    cr = o.crs["CR-001"]
    for _ in range(3):
        if cr.state != "AWAITING_DATA":
            break
        r = o.handle("\n".join(f"{f['field_id']} = {VALUES[f['field']].translate(ar)}"
                               for f in cr.card["fields"] if not f["answer"]))
    assert r.state == "CHECKED", r.text
    assert ARABIC.search(r.text)
    r = o.handle(f"اعتماد {r.cr_id}")
    assert r.state == "APPROVED"
    assert (tmp_path / "reports" / "CR-001.md").exists()


def test_arabic_choice_answers(tmp_path: Path):
    from agent.core.card import validate_answer
    fld = {"field": "fail_position", "unit": "-", "range": None}
    assert validate_answer(fld, "مغلق") == ("fail closed", None)
    assert validate_answer(fld, "closed") == ("fail closed", None)
    assert validate_answer(fld, "half")[1]


# ---------------------------------------------------------------- tag variants

@pytest.mark.parametrize("variant", ["ACW-PU-211A", "ACW PU 211A", "acw-pu-211a", "ACWPU211A", "ACW_PU_211A",
                                     "ACW-PU-211 A", "ACW-PU-٢١١A"])
def test_tag_variants_resolve(variant: str):
    gi = GraphIndex(load_graph(G7))
    m = gi.find(variant, ["pump"])
    assert len(m.exact) == 1 and gi.tag(m.exact[0]) == "ACW-PU-211A"


def test_near_miss_tag_asks_for_confirmation(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Close MOV 2112")
    assert r.cr_id is None and "MOV 2111" in r.text and not o.crs
    r = o.handle("yes")
    assert r.state == "AWAITING_CONFIRMATION"
    assert o.crs[r.cr_id].plan.target == _valve_id(o, "MOV 2111")


def test_unknown_cr_is_not_replaced_by_another(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    o.handle("Close MOV 2111")
    r = o.handle("confirm CR-007")
    assert r.cr_id is None and o.crs["CR-001"].state == "AWAITING_CONFIRMATION"
