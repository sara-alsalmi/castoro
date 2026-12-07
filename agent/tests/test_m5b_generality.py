"""M5b: generality smoke test over every graph in simulation/data/graphs (no hard-coded tags in agent code)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from agent.core.card import validate_card
from agent.core.graph_model import GraphIndex, load_graph
from agent.core.orchestrator import Orchestrator
from agent.core.sandbox import schema_errors

from .conftest import GRAPHS, REPO

ALL_GRAPHS = sorted(GRAPHS.glob("*.json"))


def test_all_graphs_found():
    assert len(ALL_GRAPHS) == 13


def _request(gi: GraphIndex) -> str:
    """A change for any sheet: a pump discharge line if there is one, else a valve closure."""
    for nid, n in gi.nodes.items():
        if n["type"] == "pump" and gi.ports_with_role(nid, "discharge") and gi.process_edges(nid):
            return f"Reduce the discharge line of {gi.tag(nid) or nid} from 6 in to 4 in"
    for nid, n in gi.nodes.items():
        if n["type"] == "valve" and gi.process_edges(nid):
            ref = gi.tag(nid) if gi.tag(nid) and len(gi.by_tag.get(re.sub(r"[\s\-_./]+", "", gi.tag(nid).upper()), [])) == 1 else nid
            return f"Close {ref}"
    pytest.skip("no pump or valve on this sheet")


@pytest.mark.parametrize("path", ALL_GRAPHS, ids=lambda p: p.stem)
def test_sheet_runs_to_card(path: Path, tmp_path: Path):
    gi = GraphIndex(load_graph(path))
    o = Orchestrator(path, tmp_path)
    r = o.handle(_request(gi))
    assert r.state == "AWAITING_CONFIRMATION", r.text
    cr = o.crs[r.cr_id]
    assert schema_errors(cr.sandbox.graph) == []
    assert cr.area["n_items"] >= 1
    r = o.handle(f"confirm {cr.id}")
    assert r.state in ("AWAITING_DATA", "CHECKED")
    if r.card is not None:
        validate_card(r.card)
        assert all(c["verdict"] in ("PASS", "FAIL", "NEEDS DATA") for c in cr.results + cr.whatif)
    assert (tmp_path / "logs" / f"{cr.id}.jsonl").exists()
    r = o.handle(f"reject {cr.id}")
    assert r.state == "REJECTED"


def test_no_hard_coded_tags_in_agent_code():
    """Tags, node ids and sheet names come from the graph and the engineer, never from the agent code."""
    pat = re.compile(r"ACW|FWS|TBS|MOV\s?2111|PU-\d|open100|pump\d+|valve\d+|instrumentation\d+|crossing\d+|tank\d+")
    offenders = []
    for folder in ("core", "tools", "llm", "speech"):
        for f in (REPO / "agent" / folder).glob("*.py"):
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if pat.search(line) and "example" not in line.lower() and "e.g." not in line:
                    offenders.append(f"{f.name}:{i}: {line.strip()}")
    assert offenders == []
