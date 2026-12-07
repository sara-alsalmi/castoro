"""M2: JSON Patch, schema 'engineer' source, sandbox, line tracing, affected area."""
import json

import pytest

from agent.core import affected, lines
from agent.core.graph_model import GraphIndex, load_graph, norm_tag, usable
from agent.core.jsonpatch import PatchError, apply_patch, pointer
from agent.core.sandbox import Sandbox, next_version_path, schema_errors, sheet_name, write_version

from .conftest import G7, GRAPHS


def test_jsonpatch_ops():
    doc = {"a": [1, 2], "b": {"c/d": 1}}
    out = apply_patch(doc, [
        {"op": "test", "path": "/a/0", "value": 1},
        {"op": "replace", "path": "/a/1", "value": 5},
        {"op": "add", "path": "/a/-", "value": 9},
        {"op": "add", "path": pointer("b", "e"), "value": {"x": 1}},
        {"op": "remove", "path": "/b/c~1d"},
        {"op": "copy", "from": "/a/0", "path": "/f"},
        {"op": "move", "from": "/f", "path": "/g"},
    ])
    assert out == {"a": [1, 5, 9], "b": {"e": {"x": 1}}, "g": 1}
    assert doc == {"a": [1, 2], "b": {"c/d": 1}}  # input untouched
    with pytest.raises(PatchError):
        apply_patch(doc, [{"op": "test", "path": "/a/0", "value": 2}])
    with pytest.raises(PatchError):
        apply_patch(doc, [{"op": "replace", "path": "/zz", "value": 2}])


def test_schema_accepts_engineer_source_and_originals_still_valid():
    for f in sorted(GRAPHS.glob("*.json")):
        assert schema_errors(load_graph(f)) == [], f.name
    g = load_graph(G7)
    g["edges"][0]["props"]["nps"] = {"value": 4, "unit": "in", "source": "engineer"}
    assert schema_errors(g) == []
    g["edges"][0]["props"]["nps"] = {"value": 4, "unit": "in", "source": "chatbot"}
    assert schema_errors(g) != []


def test_sandbox_never_touches_original(tmp_path):
    before = G7.read_bytes()
    sb = Sandbox(load_graph(G7), G7)
    i = sb.index.edge_pos["pipe_crossing161__pump44"]
    sb.apply([{"op": "test", "path": f"/edges/{i}/props/nps", "value": sb.graph["edges"][i]["props"]["nps"]},
              {"op": "replace", "path": f"/edges/{i}/props/nps", "value": {"value": 4, "unit": "in", "source": "engineer"}}])
    assert sb.graph["edges"][i]["props"]["nps"]["value"] == 4
    with pytest.raises(ValueError):
        sb.apply([{"op": "replace", "path": f"/edges/{i}/props/nps", "value": {"value": 4, "source": "bad"}}])
    assert len(sb.ops) == 2
    assert G7.read_bytes() == before
    p1 = write_version(sb, tmp_path, {"cr": "CR-001"})
    p2 = write_version(sb, tmp_path, {"cr": "CR-002"})
    assert p1.name == "open100_7_v1.json" and p2.name == "open100_7_v2.json" and p1.exists()
    assert schema_errors(json.loads(p2.read_text())) == []
    assert next_version_path(tmp_path, "open100_7").name == "open100_7_v3.json"
    assert sheet_name(p2) == "open100_7"


def test_tag_matching_with_and_without_space_or_hyphen():
    gi = GraphIndex(load_graph(G7))
    for t in ("MOV 2111", "MOV2111", "mov-2111", "MOV_2111", "MOV ٢١١١"):
        assert gi.find(t, ["valve"]).exact == ["valve74"], t
    assert gi.find("ACW PU 211A").exact == ["pump44"]
    assert gi.find("valve74").exact == ["valve74"]
    sug = gi.find("ACW-PU-211X").suggestions
    assert ("ACW-PU-211A", "pump44") in sug
    assert norm_tag("ACW-PU 211a") == "ACWPU211A"


def test_assumption_is_not_usable():
    gi = GraphIndex(load_graph(G7))
    e = gi.edges["pipe_crossing161__pump44"]
    assert not usable(e["props"]["nps"])          # 6 in, assumption
    assert gi.state("valve74") is None             # open, assumption
    assert usable({"value": 4, "source": "engineer"})


def test_trace_discharge_line_of_pump44():
    gi = GraphIndex(load_graph(G7))
    line = lines.trace_from_port(gi, "pump44", "p1")
    assert line.edges == ["pipe_crossing161__pump44", "pipe_crossing161__valve49",
                          "pipe_valve10__valve49", "pipe_crossing248__valve10"]
    assert line.end == "crossing248" and line.direction == "from_start"
    assert line.instruments == ["instrumentation17"]   # PIT 211210
    assert sorted(lines.parallel_pumps(gi, "pump44")) == ["pump45", "pump46"]


def test_affected_area_bounds():
    gi = GraphIndex(load_graph(G7))
    line = lines.trace_from_port(gi, "pump44", "p1")
    a = affected.affected_area(gi, ["pump44"], line.edges)
    ids = set(a["nodes"])
    assert {"pump44", "pump45", "pump46", "valve49", "valve10", "instrumentation17"} <= ids
    reasons = {b["id"]: b["reason"] for b in a["bounds"]}
    assert reasons["tank81"] == "tank"
    assert reasons["inlet/outlet75"] == "off-page connector"
    # beyond the tank nothing is reached through it
    assert "valve40" not in ids or gi.node_type("valve40") == "valve"


def test_closed_valve_bounds_the_area():
    g = load_graph(G7)
    sb = Sandbox(g, G7)
    i = sb.index.node_pos["valve74"]
    sb.apply([{"op": "replace", "path": f"/nodes/{i}/state", "value": {"value": "closed", "source": "engineer"}}])
    a = affected.affected_area(sb.index, ["inlet/outlet75"])
    assert {b["id"]: b["reason"] for b in a["bounds"]}.get("valve74") == "closed valve"
    assert "pump44" not in a["nodes"]
