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


# ---------------------------------------------------------------- voice: transcription endpoint (no network)

SAMPLE = Path(__file__).parent / "fixtures" / "voice_sample.wav"


@pytest.fixture()
def voice_base(tmp_path: Path) -> Iterator[str]:
    service = AgentService(tmp_path, load_settings(None, environ={}), offline=True, graphs_dir=GRAPHS,
                           fake_stt="close mov twenty-one eleven")
    srv = make_server(service, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/api/agent"
    finally:
        srv.shutdown()
        srv.server_close()


def _post_audio(url: str, data: bytes, ctype: str = "audio/wav") -> tuple[int, Any]:
    req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_transcribe_sample_file_normalises_and_never_sends(voice_base):
    code, h = _get(f"{voice_base}/health")
    assert h["stt"] == "fake"
    code, body = _post_audio(f"{voice_base}/transcribe?sheet_id={SHEET}&lang=en", SAMPLE.read_bytes())
    assert code == 200, body
    assert body["raw"] == "close mov twenty-one eleven" and body["text"] == "close MOV 2111"
    assert body["unknown"] == [] and body["backend"] == "fake"
    code, st = _post(f"{voice_base}/chat", {"sheet_id": SHEET, "message": "status"})
    assert st["cr_id"] is None                                # transcription alone creates nothing


def test_transcribe_rejects_non_audio_and_reports_no_backend(base, voice_base):
    code, body = _post_audio(f"{voice_base}/transcribe?sheet_id={SHEET}", b"hello there", "audio/wav")
    assert code == 400
    code, body = _post_audio(f"{base}/transcribe?sheet_id={SHEET}", SAMPLE.read_bytes())
    assert code == 503 and body["backend"] == "none"         # the viewer then uses browser speech recognition
    code, h = _get(f"{base}/health")
    assert h["stt"] == "none"


def test_normalize_endpoint_flags_unknown_tags(base):
    code, body = _post(f"{base}/normalize", {"sheet_id": SHEET, "text": "اغلق MOV ألفين ومية وإحدى عشر"})
    assert code == 200 and body["text"] == "اغلق MOV 2111" and body["unknown"] == []
    code, body = _post(f"{base}/normalize", {"sheet_id": SHEET, "text": "close MOV 2112"})
    assert body["unknown"] == [{"token": "MOV 2112", "suggestions": ["MOV 2111"]}]


def test_chat_returns_short_rows(base):
    code, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"})
    assert code == 200 and r["extra"]["values"] and r["extra"]["assumptions"]
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "reject " + r["cr_id"]})


@pytest.mark.parametrize("cr", ["../secrets", "CR-001.md", "CR-1/../x", "", "cr-001"])
def test_report_endpoint_refuses_anything_but_a_cr_id(base, cr: str):
    assert _get(f"{base}/report?cr={cr}")[0] == 404


def test_report_endpoint_serves_the_rejected_cr_report(base):
    _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111"})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "reject CR-001"})
    assert "rejected by the engineer" in r["text"]
    code, body = _get(f"{base}/report?cr=CR-001")
    assert code == 200 and body["cr"] == "CR-001" and body["text"].startswith("# CR-001")


def test_chat_sends_the_change_area_for_the_3d_twin(base):
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "Close MOV 2111"})
    a = r["area"]
    assert a and a["changed_nodes"] and set(a["changed_nodes"]) <= set(a["nodes"]) and a["edges"]
    assert r["graph_updated"] is False
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": "reject CR-001"})
    assert r["area"] is None and r["graph_updated"] is False


def test_approval_tells_the_twin_to_load_the_new_version(base):
    _, before = _get(f"{base}/graph?sheet_id={SHEET}")
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message":
                 "Replace MOV 2111 like for like, same type, size, pressure class, materials and fail position"})
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"confirm {r['cr_id']}"})
    assert r["state"] == "CHECKED", r["text"]
    _, r = _post(f"{base}/chat", {"sheet_id": SHEET, "message": f"approve {r['cr_id']}"})
    assert r["state"] == "APPROVED" and r["graph_updated"] is True and r["area"] is None
    _, after = _get(f"{base}/graph?sheet_id={SHEET}")
    assert after["version"] != before["version"]
