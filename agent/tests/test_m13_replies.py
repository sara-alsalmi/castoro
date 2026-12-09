"""Every reply: a verdict sentence first, then values with unit and source, then the next step or the exact question.

One test per reply type, in English and Arabic where the wording differs. Numbers typed here are test inputs.
"""
from __future__ import annotations

import re
from pathlib import Path

from agent.core import scope
from agent.core.orchestrator import Orchestrator
from agent.llm.tools_schema import SYSTEM_PROMPT

from .conftest import GRAPHS

G7 = GRAPHS / "open100_7.json"
RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"
RESIZE_AR = "قلل خط الطرد للمضخة ACW-PU-211A من 6 in إلى 4 in"
NEXT = re.compile(r"^(Next:|التالي:)")


def _o(tmp_path: Path, lang: str = "en") -> Orchestrator:
    o = Orchestrator(G7, tmp_path)
    o.language = lang
    return o


def _last(r) -> str:
    return r.full.splitlines()[-1]


def _values_have_unit_and_source(r) -> None:
    for v in r.extra.get("values", []):
        assert v["source"], v
        if re.fullmatch(r"[\d.]+", str(v["value"])):           # a number always carries its unit
            assert v["unit"], v


def _checks_have_source(r) -> None:
    for c in r.extra.get("checks", []):
        if c["verdict"] in ("PASS", "FAIL"):
            assert c["source"], c


# ---------------------------------------------------------------- change request created / corrected

def test_confirmation_reply_shape_en_ar(tmp_path: Path):
    for lang, msg, head in (("en", RESIZE, "CR-001: not checked yet. Please confirm this change."),
                            ("ar", RESIZE_AR, "CR-001: لم يُفحص بعد. يرجى تأكيد هذا التغيير.")):
        o = _o(tmp_path / lang, lang)
        r = o.handle(msg)
        assert r.text.splitlines()[0] == head
        _values_have_unit_and_source(r)
        assert NEXT.match(_last(r)) and _last(r) == r.extra["next"]
        assert not any(NEXT.match(x) for x in r.text.splitlines())       # the next step only at the end


def test_correction_reply_shape(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    r = o.handle("correction: 3 in")
    assert r.text.splitlines()[0] == "CR-001: corrected (now 3 in instead of 4 in); not checked yet."
    _values_have_unit_and_source(r)
    assert NEXT.match(_last(r))


# ---------------------------------------------------------------- after confirm: data, fail, pass

def test_data_needed_reply_shape(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    r = o.handle("confirm")
    lines = r.text.splitlines()
    assert lines[0] == "CR-001 is not decided yet: 1 check needs data." and lines[1] == "CR-001 confirmed by the engineer."
    assert _last(r) == "4 values needed for the line check."
    _checks_have_source(r)


def test_fail_reply_names_the_failing_checks_and_sources(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    o.handle("correction: 3 in")
    o.handle("confirm")
    for _ in range(3):
        r = o.handle("load demo data")
    assert r.text.splitlines()[0] == ("CR-001 does not pass: 2 checks fail "
                                      "(Line velocity and pressure drop, Pump operating point).")
    _checks_have_source(r)
    c01 = next(c for c in r.extra["checks"] if c["id"] == "C01")
    assert "m/s" in c01["reason"] and "demo, illustrative" in c01["source"]
    assert _last(r).startswith("Approval is blocked: 2 checks FAIL.")


def test_pass_reply_shape_ar(tmp_path: Path):
    o = _o(tmp_path, "ar")
    o.handle(RESIZE_AR)
    o.handle("أؤكد")
    for _ in range(2):                                                  # line card, then pump and motor card
        r = o.handle("load demo data")
    assert r.state == "CHECKED"
    assert r.text.splitlines()[0].startswith("CR-001 يجتاز الفحص الأولي")
    assert "7 قيم توضيحية" in r.text                                    # Arabic plural for 3-10, not "7 قيمة"
    _checks_have_source(r)
    assert all("computed by" not in c["source"] for c in r.extra["checks"])
    assert NEXT.match(_last(r)) and "اعتماد CR-001" in _last(r)


def test_values_wait_on_card_before_any_check_is_listed(tmp_path: Path):
    o = _o(tmp_path)
    o.handle("Close MOV 2111")
    r = o.handle("confirm")
    assert r.text.splitlines()[0] == "CR-001 is not decided yet: the checks wait for the values on the card."
    assert _last(r) == "1 value needed for the valve check."


# ---------------------------------------------------------------- decisions

def test_approve_blocked_reply(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    r = o.handle("approve")
    assert r.text.startswith("CR-001 cannot be approved in state AWAITING_CONFIRMATION.")


def test_approved_and_rejected_end_with_next_step(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    o.handle("confirm")
    for _ in range(3):
        o.handle("load demo data")
    r = o.handle("approve")
    assert r.state == "APPROVED" and r.text.startswith("CR-001 approved by the engineer.")
    assert _last(r) == "Next: describe another change when you need one."
    o.handle("Close MOV 2111")
    r = o.handle("reject")
    assert r.text.startswith("CR-002 rejected by the engineer;") and NEXT.match(_last(r))


def test_rejected_ar_ends_with_next_step(tmp_path: Path):
    o = _o(tmp_path, "ar")
    o.handle(RESIZE_AR)
    r = o.handle("ارفض")
    assert r.text.startswith("رفض المهندس الطلب CR-001") and _last(r) == "التالي: اكتب التغيير التالي متى احتجت."


# ---------------------------------------------------------------- questions instead of a change request

def test_missing_size_is_one_exact_question(tmp_path: Path):
    for lang, msg in (("en", "Reduce the discharge line of ACW-PU-211A"), ("ar", "قلل خط الطرد للمضخة ACW-PU-211A")):
        r = _o(tmp_path / lang, lang).handle(msg)
        assert r.cr_id is None and len(r.text.splitlines()) == 1 and r.text.rstrip().endswith(("?", "؟"))
        assert r.extra["ask"]["field"] == "to_nps"


def test_tag_not_on_drawing_asks_which_item_with_a_real_example(tmp_path: Path):
    r = _o(tmp_path).handle("Close MOV 9999")
    assert r.cr_id is None
    assert r.text.startswith("No change request yet: 'MOV 9999' is not on this drawing. Which item did you mean?")
    assert r.text.endswith("for example: Close MOV 2111.")
    r = _o(tmp_path / "ar", "ar").handle("أغلق MOV 9999")
    assert "MOV 9999" in r.text and "؟" in r.text and r.text.endswith("أغلق MOV 2111.")


def test_no_change_request_reply_gives_an_example(tmp_path: Path):
    r = _o(tmp_path).handle("hello")
    assert r.text.startswith("No open change request.") and "for example" in r.text


def test_out_of_scope_reply_shape_en_ar(tmp_path: Path):
    for lang, msg in (("en", "what about water hammer?"), ("ar", "ماذا عن المطرقة المائية؟")):
        r = _o(tmp_path / lang, lang).handle(msg)
        lines = r.text.splitlines()
        assert len(lines) == 2 and lines[0] == scope.reply("surge", lang).splitlines()[0]
        assert NEXT.match(lines[1])
        assert r.cr_id is None


def test_status_reply_starts_with_the_state(tmp_path: Path):
    o = _o(tmp_path)
    o.handle(RESIZE)
    o.handle("confirm")
    r = o.handle("status")
    assert r.text.splitlines()[0] == "CR-001: waiting for data on the card."


def test_claude_is_told_the_reply_shape():
    assert "first the direct answer in one sentence" in SYSTEM_PROMPT
    assert "Never a value without its source." in SYSTEM_PROMPT


def test_tag_not_found_from_the_claude_tool_path_asks_which_item(tmp_path: Path):
    o = _o(tmp_path)
    out = o.tool_create_change_request("close_valve", "MOV 9999", text="Close MOV 9999", who="engineer")
    assert not out["ok"] and out["message"].startswith("No change request yet:") and "Which item did you mean?" in out["message"]


def test_claude_next_step_follows_the_state_and_uses_the_arabic_terms():
    assert "AWAITING_DATA -> the engineer fills the values on the card" in SYSTEM_PROMPT
    assert "fail position = وضع الصمام عند العطل" in SYSTEM_PROMPT and "water hammer = المطرقة المائية" in SYSTEM_PROMPT
