"""M8: local HTTP server for the viewer's Castor panel (offline, real sockets on 127.0.0.1)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import pytest

from agent.server import AgentService, make_server
from agent.settings import load_settings

from .conftest import GRAPHS

SHEET = "open100_7"


@pytest.fixture()
def base(tmp_path: Path) -> Iterator[str]:
    service = AgentService(tmp_path, load_settings(None, environ={}), offline=True, graphs_dir=GRAPHS)
    srv = make_server(service, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/api/agent"
    finally:
        srv.shutdown()
        srv.server_close()


def _get(url: str) -> tuple[int, Any]:
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _post(url: str, body: Any) -> tuple[int, Any]:
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_health_offline_and_no_key_needed(base):
    code, h = _get(f"{base}/health")
    assert code == 200 and h["ok"] and h["mode"] == "offline" and h["model"] is None
    assert h["thresholds"] == {"review_below": 0.8, "needs_review_below": 0.5}


def test_suggestions_come_from_the_sheet(base):
    code, body = _get(f"{base}/suggest?sheet_id={SHEET}")
    assert code == 200 and body["suggestions"]
    assert body["suggestions"][0].startswith("Reduce the discharge line of ")


def test_chat_flow_to_card(base, tmp_path: Path):
    code, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111"})
    assert code == 200 and r["state"] == "AWAITING_CONFIRMATION" and r["cr_id"] == "CR-001"
    code, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "confirm CR-001"})
    assert r["state"] == "AWAITING_DATA" and r["card"]["cr_id"] == "CR-001"
    assert r["card"]["stage"] == "quick" and [f["field"] for f in r["card"]["fields"]] == ["can_be_blocked_in"]
    # the panel's card form sends "CR-xxx" then one "Fnn = value" per line
    code, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "CR-001\nF01 = yes"})
    assert r["card"]["stage"] == "deep" and r["card"]["card_id"] == "CR-001-card-2"
    assert "details" in r and "low_confidence" in r and "values_used" in r
    assert (tmp_path / "logs" / "CR-001.jsonl").exists()


def test_sheets_are_separate_sessions_with_global_numbering(base):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111"})
    code, other = _get(f"{base}/suggest?sheet_id=open100_3")
    _, r = _post(f"{base}/chat", {"sheet_id": "open100_3", "message": other["suggestions"][0]})
    assert r["cr_id"] == "CR-002"
    _, r = _post(f"{base}/chat", {"sheet_id": "open100_3", "message": "status"})
    assert r["cr_id"] == "CR-002"                      # sheet 3 does not see sheet 7's CR


@pytest.mark.parametrize("sheet", ["../secrets", "open100_99", "", "a/b", "..\\x"])
def test_unknown_or_unsafe_sheet_refused(base, sheet: str):
    code, body = _post(f"{base}/chat", {"sheet_id": sheet, "message": "status"})
    assert code == 404 and "no graph" in body["error"]


def test_bad_requests(base):
    assert _post(f"{base}/chat", b"not json")[0] == 400
    assert _post(f"{base}/chat", {"sheet_id": SHEET, "message": "  "})[0] == 400
    assert _post(f"{base}/chat", {"sheet_id": SHEET, "message": "x" * 9000})[0] == 400
    assert _post(f"{base}/other", {})[0] == 404
    assert _get(f"{base}/nothing")[0] == 404


def test_reset_forgets_the_chat(base):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111"})
    assert _post(f"{base}/reset", {"sheet_id": SHEET}) == (200, {"ok": True})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "status"})
    assert r["cr_id"] is None


# ---------------------------------------------------------------- language (panel switch EN / ع)

ARABIC = "؀-ۿ"


def _has_arabic(text: str) -> bool:
    import re
    return re.search(f"[{ARABIC}]", text) is not None


def test_suggestions_in_both_languages(base):
    _, en = _get(f"{base}/suggest?sheet_id={SHEET}&lang=en")
    _, ar = _get(f"{base}/suggest?sheet_id={SHEET}&lang=ar")
    assert not any(_has_arabic(s) for s in en["suggestions"])
    assert all(_has_arabic(s) for s in ar["suggestions"]) and "ACW-PU-211A" in ar["suggestions"][0]
    _, bad = _get(f"{base}/suggest?sheet_id={SHEET}&lang=xx")       # unknown language -> English
    assert bad == en


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_arabic_suggestions_are_understood(base, lang: str):
    _, body = _get(f"{base}/suggest?sheet_id={SHEET}&lang={lang}")
    for i, s in enumerate(body["suggestions"]):
        code, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": s, "lang": lang})
        assert code == 200 and r["state"] == "AWAITING_CONFIRMATION", r["text"]
        _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"reject {r['cr_id']}", "lang": lang})


def test_untagged_items_named_by_type_and_id(base):
    _, body = _get(f"{base}/suggest?sheet_id=open100_3&lang=en")
    assert any(" (valve" in s and "valve (" in s for s in body["suggestions"])
    assert not any(s.startswith("Close valve") and "(" not in s for s in body["suggestions"])


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_chat_reply_and_card_follow_lang(base, lang: str):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in",
                           "lang": lang})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "confirm CR-001", "lang": lang})
    assert r["state"] == "AWAITING_DATA"
    assert _has_arabic(r["text"]) == (lang == "ar")
    assert r["card"]["language"] == lang
    f01 = r["fields"]["F01"]
    assert f01["short_en"] and _has_arabic(f01["short_ar"]) and _has_arabic(f01["label_ar"])
    assert set(r["fields"]) == {f["field_id"] for f in r["card"]["fields"]}
    line = next(v for v in r["fields"].values() if v["item_en"].startswith("discharge line of"))
    assert _has_arabic(line["item_ar"]) and "ACW-PU-211A" in line["item_ar"]


def test_lang_can_change_per_turn_and_commands_stay_the_same(base):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111", "lang": "en"})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "confirm CR-001", "lang": "ar"})
    assert r["state"] == "AWAITING_DATA" and _has_arabic(r["text"])
    choice = next(f for f in r["card"]["fields"] if f["input_type"] == "choice")
    assert r["fields"][choice["field_id"]]["choices_ar"]["yes"] == "نعم"
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"CR-001\n{choice['field_id']} = نعم", "lang": "ar"})
    assert r["card"]["stage"] == "deep" and _has_arabic(r["text"])
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "status CR-001", "lang": "en"})
    assert not _has_arabic(r["text"].split("\n")[0])


def test_complete_card_is_returned_after_the_last_answers(base):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "confirm CR-001"})
    assert r["demo_available"] is True
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "load demo data"})
    assert r["card"]["stage"] == "deep"
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "load demo data"})
    assert r["state"] == "CHECKED"
    assert r["card"] is not None and r["card"]["status"] == "complete" and r["fields"]


# ---------------------------------------------------------------- drawing review (confidence fixture)

FIX = "fixture_confidence_open100_7"


def test_graph_endpoint_serves_fixture_by_exact_id_only(base):
    code, r = _get(f"{base}/graph?sheet_id={FIX}")
    assert code == 200 and r["version"] is None and r["graph"]["sheet"]["id"].startswith("FIXTURE/")
    assert r["thresholds"]["review_below"] == 0.8
    assert _get(f"{base}/graph?sheet_id=fixture_other")[0] == 404
    assert _get(f"{base}/graph?sheet_id={SHEET}")[1]["graph"]["sheet"]["id"] == "OPEN100/7"


def test_review_endpoint_fix_and_undo(base, tmp_path: Path):
    _, g = _get(f"{base}/graph?sheet_id={FIX}")
    vid = next(n["id"] for n in g["graph"]["nodes"] if (n.get("tag") or {}).get("value") == "MOV 2111" and n["type"] == "valve")
    fix = {"kind": "node", "id": vid, "field": "subtype", "action": "fix", "value": "motor_operated"}
    code, r = _post(f"{base}/review", {"sheet_id": FIX, "fixes": [fix]})
    assert code == 200 and r["version"] == f"{FIX}_v1.json" and r["entries"][0]["who"] == "engineer"
    node = next(n for n in r["graph"]["nodes"] if n["id"] == vid)
    assert node["subtype"] == {"value": "motor_operated", "source": "engineer", "confidence": 1.0,
                               "method": "drawing review: corrected (read as gate) by engineer"}
    _, g2 = _get(f"{base}/graph?sheet_id={FIX}")
    assert g2["version"] == f"{FIX}_v1.json"
    code, r = _post(f"{base}/review", {"sheet_id": FIX, "fixes": [{**fix, "action": "undo"}]})
    assert code == 200 and r["version"] == f"{FIX}_v2.json"
    assert (tmp_path / "review" / f"{FIX}.jsonl").exists()
    assert _post(f"{base}/review", {"sheet_id": FIX, "fixes": [{**fix, "field": "state"}]})[0] == 400
    assert _post(f"{base}/review", {"sheet_id": FIX, "fixes": []})[0] == 400


def test_chat_on_fixture_lists_low_confidence_first(base):
    _, r = _post(f"{base}/chat", {"sheet_id": FIX, "message": "Close MOV 2111"})
    assert r["low_confidence"] and r["low_confidence"][0]["confidence"] <= r["low_confidence"][-1]["confidence"]
    assert r["demo_available"] is False
