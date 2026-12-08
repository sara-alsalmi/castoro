"""M14: what the 3D twin shows after a check and a decision (verdict colours, Before / After, decision card).

Offline server on 127.0.0.1, as in M8. The sizes typed here are test inputs; the demo values are the labelled
illustrative values of sheet 7.
"""
from __future__ import annotations

import pytest

from agent.core.graph_model import GraphIndex, load_graph
from agent.core.parser import parse

from .conftest import GRAPHS
from .test_m8_server import SHEET, _get, _post, base  # noqa: F401  (fixture)

RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"


def _checked_with_demo(base: str) -> dict:  # noqa: F811
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": RESIZE})
    cr = r["cr_id"]
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"confirm {cr}"})
    for _ in range(3):
        _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "load demo data"})
    assert r["state"] == "CHECKED", r["text"]
    return r


def _nps(graph: dict, edge_id: str) -> float:
    e = next(e for e in graph["edges"] if e["id"] == edge_id)
    return e["props"]["nps"]["value"]


def test_area_carries_check_rows_with_their_items(base):  # noqa: F811
    r = _checked_with_demo(base)
    rows = r["area"]["results"]
    assert rows and {row["verdict"] for row in rows} <= {"PASS", "FAIL", "NEEDS DATA", "NOT RUN"}
    ran = [row for row in rows if row["verdict"] != "NOT RUN"]
    assert ran and all(row["nodes"] or row["edges"] for row in ran)
    known = set(r["area"]["nodes"]) | set(r["area"]["changed_nodes"])
    assert all(set(row["nodes"]) <= known for row in ran)


def test_approval_decision_and_before_after(base):  # noqa: F811
    r = _checked_with_demo(base)
    cr = r["cr_id"]
    _, before_graph = _get(f"{base}/graph?sheet_id={SHEET}")
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"approve {cr}"})
    d = r["decision"]
    assert d["cr"] == cr and d["decision"] == "approved" and d["demo"] is True
    assert (d["from"], d["to"]) == ("6 in", "4 in") and "ACW-PU-211A" in d["item"]
    assert d["changed_edges"] and len(d["changed_nodes"]) == len(set(d["changed_nodes"]))
    assert d["report"] == f"{cr}.md"

    code, c = _get(f"{base}/compare?sheet_id={SHEET}&cr={cr}")
    assert code == 200 and c["state"] == "APPROVED"
    edge = d["changed_edges"][0]
    assert _nps(c["before"], edge) == 6 and _nps(c["after"], edge) == 4
    # a version built on demo values is saved but never becomes the working graph
    _, now = _get(f"{base}/graph?sheet_id={SHEET}")
    assert now["version"] == before_graph["version"] and _nps(now["graph"], edge) == 6


def test_rejection_decision_says_nothing_applied(base):  # noqa: F811
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": RESIZE})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"reject {r['cr_id']}"})
    d = r["decision"]
    assert d["decision"] == "rejected" and d["demo"] is False and r["graph_updated"] is False
    assert r["area"] is None


def test_no_decision_while_the_request_is_open(base):  # noqa: F811
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": RESIZE})
    assert r["decision"] is None


@pytest.mark.parametrize("query", ["cr=CR-999", "cr=../x", "cr=", "sheet_id=nope&cr=CR-001"])
def test_compare_refuses_unknown_or_unsafe(base, query: str):  # noqa: F811
    q = query if "sheet_id" in query else f"sheet_id={SHEET}&{query}"
    code, body = _get(f"{base}/compare?{q}")
    assert code == 404 and "error" in body


@pytest.mark.parametrize("text", ["حمّل البيانات التجريبية", "حمل بيانات العرض", "تحميل بيانات التجربة", "load demo data"])
def test_demo_command_in_both_languages(text: str):
    gi = GraphIndex(load_graph(GRAPHS / f"{SHEET}.json"))
    assert parse(text, gi).kind == "demo"
