"""Build the confidence TEST FIXTURE from the OPEN100 sheet 7 graph.

    python -m agent.tests.fixtures.make_confidence_fixture

Writes agent/tests/fixtures/fixture_confidence_open100_7.json. The sheet graphs carry no confidence (they
come from the dataset reference labels), so this fixture adds MADE-UP confidence values and alternatives to
exercise the Review mode and the agent's confidence gate. It is a fixture: it is never listed as a sheet in the
viewer (dev URL `?fixture=confidence` only) and its values are not plant data. Each changed value has source
"model" and a method that says so. One misreading is planted on purpose: the motor operated valve is read as a
gate valve (62 %), so a fix in Review mode has something real to correct.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SRC = REPO / "simulation" / "data" / "graphs" / "open100_7.json"
OUT = HERE / "fixture_confidence_open100_7.json"
METHOD = "test fixture: made-up confidence, not a model output"

# (node id, field, value read, confidence, alternatives)  - confidence < 0.5 red, 0.5-0.8 amber, >= 0.8 none
NODES = [
    ("valve74", "subtype", "gate", 0.62, ["motor_operated", "globe"]),
    ("valve74", "tag", "MOV 2111", 0.71, ["MOV 2117", "MOV 2141"]),
    ("valve49", "subtype", "gate", 0.44, ["globe", "butterfly"]),
    ("valve10", "subtype", "check", 0.58, ["gate", "ball"]),
    ("instrumentation16", "tag", "PIT 211210", 0.38, ["PIT 211218", "PIT 271210"]),
    ("pump45", "tag", "ACW-PU-211B", 0.66, ["ACW-PU-211E", "ACW-PU-2118"]),
    ("tank81", "subtype", "vertical", 0.74, ["horizontal"]),
    ("general54", "subtype", "orifice_plate", 0.47, ["strainer"]),
    ("valve83", "tag", "FCV XXX", 0.69, ["FCV 2XX"]),
    ("pump44", "tag", "ACW-PU-211A", 0.93, []),          # high: no outline, not listed
    ("valve73", "subtype", "gate", 0.88, ["globe"]),     # high: no outline, not listed
]
# (edge id, field, confidence, alternatives)
EDGES = [
    ("pipe_valve10__valve49", "polyline_px", 0.42,
     [{"from": "valve49", "from_port": "p1", "to": "valve11", "to_port": "p1"}]),
    ("pipe_crossing248__valve10", "nps", 0.55, [4, 8]),
    ("pipe_tank1__valve73", "nps", 0.69, [4, 3]),
]


def build() -> dict:
    g = json.loads(SRC.read_text(encoding="utf-8"))
    g["sheet"] = {**g["sheet"], "id": "FIXTURE/confidence_open100_7"}   # own plant id: never mixed with sheet 7 data
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = {e["id"]: e for e in g["edges"]}
    for nid, f, val, conf, alts in NODES:
        nodes[nid][f] = {"value": val, "source": "model", "method": METHOD, "confidence": conf, "alternatives": alts}
    for eid, f, conf, alts in EDGES:
        p = edges[eid]["props"][f]
        edges[eid]["props"][f] = {**p, "source": "model", "method": METHOD, "confidence": conf, "alternatives": alts}
    g["repairs"] = list(g.get("repairs", [])) + [{
        "kind": "test_fixture", "items": sorted({x[0] for x in NODES} | {x[0] for x in EDGES}),
        "note": "TEST FIXTURE: confidence values and alternatives are made up (agent/tests/fixtures/"
                "make_confidence_fixture.py); valve74 is planted as misread (gate instead of motor operated)."}]
    return g


def main() -> None:
    OUT.write_text(json.dumps(build(), indent=1, ensure_ascii=False), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
