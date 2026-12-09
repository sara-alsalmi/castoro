"""M18: a change that is already in the graph is refused (no CR, no new version); a known size wins over a stated one."""
from __future__ import annotations

import json
from pathlib import Path

from agent.core.orchestrator import Orchestrator

from .conftest import G7

APPROVED = {"value": 4, "unit": "in", "source": "engineer", "method": "CR-001 change request"}


def _graph(tmp_path: Path, nps: dict | None = None, valve_state: dict | None = None) -> Path:
    g = json.loads(G7.read_text(encoding="utf-8"))
    for e in g["edges"]:
        if nps is not None:
            e.setdefault("props", {})["nps"] = dict(nps)
    for n in g["nodes"]:
        if valve_state is not None and n["id"] == "valve74":
            n["state"] = dict(valve_state)
    p = tmp_path / "g.json"
    p.write_text(json.dumps(g), encoding="utf-8")
    return p


def test_resize_to_the_size_the_line_already_has_opens_nothing(tmp_path: Path):
    o = Orchestrator(_graph(tmp_path, APPROVED), tmp_path / "out")
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in")
    assert r.text.startswith("Nothing to change: the discharge line of ACW-PU-211A is already 4 in (CR-001 change request)")
    assert not o.crs and not list((tmp_path / "out").glob("graphs/*.json"))


def test_from_x_to_x_opens_nothing(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 4 in to 4 in")
    assert r.text.startswith("Nothing to change") and not o.crs


def test_known_size_wins_over_a_different_stated_size(tmp_path: Path):
    o = Orchestrator(_graph(tmp_path, APPROVED), tmp_path / "out")
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 3 in")
    note = next(l for l in r.text.splitlines() if l.startswith("Note:"))
    assert note == "Note: you stated 6 in; the graph holds 4 in (engineer). The checks use the graph value."
    cr = next(iter(o.crs.values()))
    assert cr.plan.words["from_used"] == "graph"


def test_assumed_drawing_size_still_uses_the_stated_size(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 8 in to 4 in")
    assert "The checks use the size you stated." in r.text


def test_closing_a_valve_that_is_already_closed_opens_nothing(tmp_path: Path):
    closed = {"value": "closed", "source": "engineer", "method": "CR-002 change request"}
    o = Orchestrator(_graph(tmp_path, valve_state=closed), tmp_path / "out")
    r = o.handle("Close MOV 2111")
    assert r.text.startswith("Nothing to change: MOV 2111") and "already closed" in r.text and not o.crs


def test_arabic_refusal(tmp_path: Path):
    o = Orchestrator(_graph(tmp_path, APPROVED), tmp_path / "out", language="ar")
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in")
    assert r.text.startswith("لا يوجد تغيير") and not o.crs
