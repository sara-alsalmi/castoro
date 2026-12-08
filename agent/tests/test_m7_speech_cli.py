"""M7: speech normalisation, voice confirm-before-send flow (FakeTranscriber), CLI (offline, demo, voice)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from agent import cli
from agent.core.graph_model import GraphIndex, load_graph
from agent.core.orchestrator import Orchestrator
from agent.settings import load_settings
from agent.speech.base import NoSpeech, SpeechUnavailable, make_speech
from agent.speech.fake import FakeTranscriber
from agent.speech.normalize import normalize_text
from agent.speech.voice import check_tags, voice_turn

from .conftest import G7


@pytest.fixture(scope="module")
def gi() -> GraphIndex:
    return GraphIndex(load_graph(G7))


def _inputs(*answers: str):
    it = iter(answers)
    return lambda prompt="": next(it)


# ---------------------------------------------------------------- normalisation

@pytest.mark.parametrize("spoken,expected", [
    ("reduce the discharge line from six inch to four inch", "reduce the discharge line from 6 in to 4 in"),
    ("X V twenty-one eleven", "XV 2111"),
    ("four point five bar", "4.5 bar"),
    ("من ست انش إلى أربع انش", "من 6 in إلى 4 in"),
    ("اكس في ٢١١١", "XV 2111"),
])
def test_normalize(spoken: str, expected: str):
    assert " ".join(normalize_text(spoken).split()) == expected


def test_check_tags_exact_and_fuzzy(gi):
    text, issues, replaced = check_tags("close mov 2111 and reduce acw pu 211a", gi)
    assert "MOV 2111" in text and "ACW-PU-211A" in text and not issues
    assert ("acw pu 211a", "ACW-PU-211A") in replaced
    text, issues, _ = check_tags("close MOV 2112", gi)
    assert issues and issues[0].token == "MOV 2112" and issues[0].suggestions[0] == "MOV 2111"


# ---------------------------------------------------------------- voice flow

def test_voice_turn_confirm_fuzzy_tag(gi):
    out: list[str] = []
    vr = voice_turn(FakeTranscriber(["close M O V twenty-one twelve"]), gi, _inputs("", "y", ""), out.append)
    assert vr is not None and vr.confirmed == "close MOV 2111"
    assert vr.raw == "close M O V twenty-one twelve"
    assert any("Heard:" in x for x in out) and any("Text:" in x for x in out)


def test_voice_turn_edit_and_cancel(gi):
    vr = voice_turn(FakeTranscriber(["close mov 2111"]), gi, _inputs("", "e", "open MOV 2111"), lambda s: None)
    assert vr.confirmed == "open MOV 2111" and vr.normalized != vr.confirmed
    assert voice_turn(FakeTranscriber(["close mov 2111"]), gi, _inputs("", "c"), lambda s: None) is None
    assert voice_turn(FakeTranscriber([""]), gi, _inputs(""), lambda s: None) is None


def test_voice_turn_arabic(gi):
    raw = "قلل خط الطرد للمضخة ايه سي دبليو بي يو ٢١١ ايه من ست انش إلى أربع انش"
    vr = voice_turn(FakeTranscriber([raw]), gi, _inputs("", "y", "y", ""), lambda s: None, lang="ar")
    assert vr is not None and "6 in" in vr.confirmed and "4 in" in vr.confirmed


def test_speech_events_logged_separately(tmp_path: Path, gi):
    o = Orchestrator(G7, tmp_path)
    vr = voice_turn(FakeTranscriber(["close mov twenty-one eleven"]), gi, _inputs("", ""), lambda s: None)
    r = o.handle_speech(vr.raw, vr.normalized, vr.confirmed, backend="fake")
    assert r.state == "AWAITING_CONFIRMATION"
    ev = list(o.crs[r.cr_id].log.events())
    raw = next(e for e in ev if e["type"] == "speech_raw")
    conf = next(e for e in ev if e["type"] == "speech_confirmed")
    assert raw["raw"] == "close mov twenty-one eleven" and conf["text"] == "close MOV 2111"
    # speech without any CR goes to the session log
    Orchestrator(G7, tmp_path / "s2").handle_speech("hello", "hello", "hello")
    tmp_path = tmp_path / "s2"
    assert (tmp_path / "logs" / "session.jsonl").exists()


def test_speech_backends():
    assert isinstance(make_speech(load_settings(None, environ={})), NoSpeech)
    with pytest.raises(SpeechUnavailable):
        NoSpeech().listen(lambda: None)
    with pytest.raises(SpeechUnavailable):
        make_speech(load_settings(None, environ={"STT_BACKEND": "something"}))
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        with pytest.raises(SpeechUnavailable):            # optional package absent: clear message, no crash
            make_speech(load_settings(None, environ={"STT_BACKEND": "whisper"}))


# ---------------------------------------------------------------- CLI

def _args(tmp_path: Path, **kw) -> argparse.Namespace:
    base = dict(graph=str(G7), offline=True, voice=False, demo=False, demo_file=None, out=str(tmp_path),
                lang=None, engineer=None, verbose=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_cli_demo_runs_main_scenario(tmp_path: Path):
    out: list[str] = []
    assert cli.run(_args(tmp_path, demo=True), print_fn=out.append) == 0
    text = "\n".join(out)
    assert "approved by demo engineer (illustrative values)" in text
    assert (tmp_path / "graphs" / "open100_7_v1.json").exists()
    assert (tmp_path / "reports" / "CR-001.md").exists()
    log = [json.loads(x) for x in (tmp_path / "logs" / "CR-001.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sum(e["type"] == "correction" for e in log) == 2


def test_cli_repl_with_answer_block(tmp_path: Path):
    lines = ["Close MOV 2111", "confirm", "F01 = fail closed", "F02 = fail closed", "", "status", "quit"]
    out: list[str] = []
    cli.run(_args(tmp_path), input_fn=_inputs(*lines), print_fn=out.append)
    text = "\n".join(out)
    assert "CR-001" in text and "waiting for data on the card" in text


def test_cli_voice_mode(tmp_path: Path, monkeypatch):
    import agent.speech.base as sb
    monkeypatch.setattr(sb, "make_speech", lambda s: FakeTranscriber(["close mov twenty-one eleven"]))
    out: list[str] = []
    cli.run(_args(tmp_path, voice=True), input_fn=_inputs("", "", "", "quit"), print_fn=out.append)
    assert any("CR-001: not checked yet." in x for x in out)
    ev = (tmp_path / "logs" / "CR-001.jsonl").read_text(encoding="utf-8")
    assert "speech_raw" in ev and "speech_confirmed" in ev


def test_demo_file_parsing():
    msgs = cli.demo_messages()
    assert msgs[0].startswith("Reduce the discharge line") and msgs[-1] == "approve"
    assert all(not m.startswith("#") for m in msgs)


@pytest.mark.parametrize("spoken,expected", [
    ("اغلق MOV ألفين ومية وإحدى عشر", "اغلق MOV 2111"),
    ("واحد وعشرين", "21"),
    ("ثلاث آلاف وخمسمية", "3500"),
    ("عشرين متر", "20 m"),
    ("قلّل خط الطرد من ستة إلى أربعة إنش", "قلّل خط الطرد من 6 إلى 4 in"),
    ("الضغط ٤٫٥ بار", "الضغط 4.5 bar"),
    ("ستة وأربعين", "46"),
    ("من ستة إلى أربعة", "من 6 إلى 4"),                    # two numbers apart are never merged
    ("close mov twenty-one eleven", "close mov 2111"),
])
def test_normalize_arabic_compound_numbers(spoken: str, expected: str):
    assert normalize_text(spoken) == expected


def test_spoken_tags_spelled_as_on_drawing_or_flagged(gi):
    from agent.speech.service import prepare
    assert prepare("close mov twenty-one eleven", gi)["text"] == "close MOV 2111"
    assert prepare("reduce the discharge line of ACW PU 211 A from six inch to four inch", gi)["text"] == \
        "reduce the discharge line of ACW-PU-211A from 6 in to 4 in"
    assert prepare("close XYZ 9999", gi)["unknown"] == [{"token": "XYZ 9999", "suggestions": []}]
