"""M10: Claude mode guard and metering, API failure fallback, short replies (EN/AR), CLI answer block."""
from __future__ import annotations

import json
import re
from pathlib import Path

from agent import cli
from agent.core.guard import invented_numbers
from agent.core.orchestrator import Orchestrator
from agent.llm.base import LLMCallFailed, LLMTurn
from agent.llm.scripted import ScriptedClient

from .conftest import G7

RESIZE = "Reduce the discharge line of ACW-PU-211A from 6 in to 4 in"
RESIZE_AR = "قلّل خط الطرد للمضخة ACW-PU-211A من 6 إلى 4 إنش"
INTERNAL = re.compile(r"\b(flow_rate|velocity_limit|inside_diameter\w*|static_head|pump_curve|min_continuous_flow|"
                      r"required_flow|dp_limit|expected_flow)\b")


class _Usage(ScriptedClient):
    """Scripted turns with token usage, like the real client reports."""

    def respond(self, system, messages, tools):
        t = super().respond(system, messages, tools)
        t.usage, t.model = {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 900}, "model-x"
        return t


class _Down:
    name = "down"

    def __init__(self, kind: str):
        self.kind = kind

    def respond(self, system, messages, tools) -> LLMTurn:
        raise LLMCallFailed(self.kind)


# ---------------------------------------------------------------- number guard

def test_guard_flags_numbers_not_in_sources():
    assert invented_numbers("Velocity 2.71 m/s on CR-001", ['{"velocity": 2.71}', "CR-001"]) == []
    assert invented_numbers("The new pressure drop is 0.31 bar", ['{"dp": 0.226}']) == ["0.31"]
    assert invented_numbers("١٢ m", ["12 m"]) == []                     # Arabic digits read as numbers
    assert invented_numbers("1. Which pump?\n2. Which size?", []) == []  # list markers are not values


def test_claude_reply_with_invented_number_is_not_shown(tmp_path: Path):
    llm = _Usage([{"text": "The velocity on the new line will be about 7.5 m/s."}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    r = o.handle("what will the velocity be after the change?")
    assert "7.5" not in r.full                                          # guarded: deterministic reply instead
    assert r.data["llm"]["shown"] == "guarded"


def test_claude_text_without_numbers_is_shown_short(tmp_path: Path):
    llm = _Usage([{"text": "Which pump and which change do you mean?"}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    r = o.handle("make the pumps safer")
    assert r.text == "Which pump and which change do you mean?" and r.cr_id is None and not o.crs


def test_deterministic_reply_wins_over_claude_text(tmp_path: Path):
    llm = _Usage([{"text": "Creating it.", "tool_calls": [{"name": "create_change_request", "input": {
        "kind": "resize_line", "target": "ACW-PU-211A", "side": "discharge", "from_nps": 6, "to_nps": 4}}]},
        {"text": "Here is the change: inside diameter goes from 154 to 99 mm."}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    r = o.handle(RESIZE)
    assert r.cr_id == "CR-001" and r.text.startswith("CR-001: not checked yet.") and "99" not in r.full
    assert r.extra["values"] and r.data["llm"]["shown"] == "deterministic"


def test_metering_has_tokens_and_times_but_no_text(tmp_path: Path):
    llm = _Usage([{"text": "Which pump do you mean?"}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    o.handle("make the pumps safer, key sk-secret-123")
    rows = [json.loads(x) for x in (tmp_path / "logs" / "metering.jsonl").read_text(encoding="utf-8").splitlines()]
    row = rows[-1]
    assert row["api_calls"] == 1 and row["input_tokens"] == 1000 and row["output_tokens"] == 50
    assert row["model"] == "model-x" and row["total_ms"] >= 0 and row["ttfr_ms"] is not None
    raw = (tmp_path / "logs" / "metering.jsonl").read_text(encoding="utf-8")
    assert "pumps" not in raw and "sk-secret" not in raw and "Which pump" not in raw


def test_api_failure_says_so_and_continues_offline(tmp_path: Path):
    o = Orchestrator(G7, tmp_path, llm=_Down("no_network"))
    r = o.handle(RESIZE)
    first, rest = r.text.split("\n", 1)
    assert first == "Claude is not reachable (no network); answered offline."
    assert r.cr_id == "CR-001" and rest.startswith("CR-001: not checked yet.")
    assert o.llm_messages == []                                         # conversation left valid
    r = o.handle("confirm CR-001")                                     # deterministic in every mode
    assert r.state == "AWAITING_DATA"
    o.llm = _Down("rate_limit")
    r = o.handle("what is the weather")
    assert r.text.startswith("Claude is rate-limited right now; answered offline.")
    o.handle("reject CR-001")


# ---------------------------------------------------------------- short replies

def test_confirmation_values_one_line_each_with_assumption(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle(RESIZE)
    assert len(r.text.splitlines()) <= 5
    vals = r.extra["values"]
    d = next(v for v in vals if "Inside diameter" in v["label"])
    assert __import__("agent.core.short", fromlist=["value_line"]).value_line(d).endswith(
        "Inside diameter 154.1 -> 102.3 mm (ASME B36.10M, STD wall assumed)")
    assert d["assumption"] and d["full"]                                # full source kept for Details
    a = r.extra["assumptions"][0]
    assert a["action"] == "valves open confirmed"
    r = o.handle(a["action"])                                           # one click: the engineer confirms it
    assert r.text.startswith("18 valves open by assumption confirmed open by the engineer.")
    assert r.extra["assumptions"] == []
    o.handle("reject CR-001")


def test_after_confirm_one_line_and_card_without_internal_names(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    r = o.handle("confirm CR-001")
    assert r.text.splitlines()[0] == "CR-001 is not decided yet: 1 check needs data."
    assert r.extra["next"] == "4 values needed for the line check." and r.full.endswith(r.extra["next"])
    assert "NEEDS DATA |" not in r.text and not INTERNAL.search(r.full) and not INTERNAL.search(r.details)
    assert r.card and len(r.card["fields"]) == 4
    r = o.handle("F01 = 80 m3/h\nF02 = 35 m\nF03 = water 25 degC\nF04 = 0")
    assert r.extra["next"].startswith("Line loss rose ") and r.extra["next"].endswith("so I need 7 values to check the pump operating point and motor power.")
    rows = {c["id"]: c for c in r.extra["checks"]}
    assert rows["C01"]["verdict"] == "PASS" and rows["C01"]["reason"].startswith("velocity ")
    assert "formula" not in r.full and "Swamee" in r.details                 # formulas and sources in Details
    o.handle("reject CR-001")


def test_unknown_answer_is_never_used_and_not_asked_again(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    r = o.handle("F01 = 80 m3/h\nF02 = 35 m\nF03 = water 25 degC\nF04 = 0")
    assert r.card and r.card["stage"] == "deep" and len(r.card["fields"]) == 7      # pump and motor data
    r = o.handle("F01 = unknown\nF02 = unknown\nF03 = unknown\nF04 = unknown\nF05 = unknown\nF06 = unknown\nF07 = unknown")
    assert r.text.startswith("CR-001 is not decided yet: 1 check needs data.\nNoted: 7 values left as unknown.")
    assert r.card is None and r.state == "CHECKED"                       # the same values are not asked again
    assert "cannot be approved yet" in r.extra["next"]
    rows = {c["id"]: c for c in r.extra["checks"]}
    assert rows["C02"]["verdict"] == "NEEDS DATA"                         # the pump check stays without data
    assert "cannot be approved" in o.handle("approve CR-001").text        # approval still blocked
    plant = (tmp_path / "plant_data").glob("*.json")
    assert not any("unknown" in p.read_text(encoding="utf-8") for p in plant)   # nothing stored as a value
    o.handle("reject CR-001")


def test_arabic_check_names_and_verdicts(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle(RESIZE_AR)
    assert r.cr_id == "CR-001"
    r = o.handle("أؤكد CR-001")
    assert re.search("(قيم|قيمتان|قيمة) مطلوب", r.extra["next"])
    row = r.extra["checks"][0]
    assert row["name"] == "فحص سرعة الخط وفقد الضغط" or re.search(r"[؀-ۿ]", row["name"])
    assert row["verdict_label"] == "تنقصه بيانات" and re.search(r"[؀-ۿ]", row["reason"])
    o.handle("رفض CR-001")


def test_missing_new_size_asks_in_card(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Reduce the discharge line of ACW-PU-211A")
    assert r.cr_id is None and not o.crs                                  # never assumed
    ask = r.extra["ask"]
    assert ask["unit"] == "in" and "4" in ask["choices"] and ask["resend"].endswith("ACW-PU-211A")
    r = o.handle(ask["resend"] + ask["suffix"].format(v="4"))
    assert r.cr_id == "CR-001"
    o.handle("reject CR-001")


def test_missing_new_size_shows_card_in_claude_mode(tmp_path: Path):
    llm = _Usage([{"text": "What new size do you want for that line?"}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    r = o.handle("Reduce the discharge line of ACW-PU-211A")
    assert r.cr_id is None and not o.crs and r.extra["ask"]["field"] == "to_nps"
    assert r.data["llm"]["shown"] == "deterministic"


# ---------------------------------------------------------------- CLI answer block (F03)

def _args(tmp_path: Path):
    import argparse
    return argparse.Namespace(graph=str(G7), offline=True, voice=False, demo=False, demo_file=None,
                              out=str(tmp_path), lang=None, engineer=None, verbose=False)


def test_cli_multiline_answer_block_f03_accepted(tmp_path: Path):
    lines = [RESIZE, "confirm", "F01 = 80 m3/h", "F02 = 35 m", "F03 = water 25 degC", "F04 = 0", "", "reject", "quit"]
    it = iter(lines)
    out: list[str] = []
    cli.run(_args(tmp_path), input_fn=lambda p="": next(it), print_fn=out.append)
    text = "\n".join(out)
    assert "Got it, 4 values saved." in text and "not accepted" not in text


def test_answer_for_a_field_not_on_the_card_is_named(tmp_path: Path):
    """The CLI case: fluid already stored, so the card has F01-F02 only; 'F03 = ...' was reported as
    '1 answer(s) were not accepted ()' with no id. Now the reply names the field and the card's fields."""
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.handle("confirm CR-001")
    o.handle("F03 = water 25 degC")                                      # fluid stored as plant data
    o.handle("reject CR-001")
    o.handle(RESIZE)
    r = o.handle("confirm CR-002")
    assert [f["field"] for f in r.card["fields"]] == ["flow_rate", "length", "elbows"]
    r = o.handle("F01 = 80 m3/h\nF04 = water 25 degC")
    assert "F04 is not on D02-1" in r.text or re.search(r"F04 is not on \S+ \(fields F01-F03\)", r.text), r.text
    assert "()" not in r.text
    o.handle("reject CR-002")


def test_version_built_on_a_demo_version_is_not_a_base(tmp_path: Path):
    """v1 approved on demo values, v2 approved by the engineer on top of v1: neither may be the base."""
    from agent.core.orchestrator import is_demo_version
    g = tmp_path / "graphs"
    g.mkdir()
    (g / "open100_7_v1.meta.json").write_text(json.dumps({"approved_by": "demo engineer (illustrative values)",
                                                          "applied_on": "simulation/data/graphs/open100_7.json"}))
    (g / "open100_7_v2.meta.json").write_text(json.dumps({"approved_by": "engineer",
                                                          "applied_on": "outputs/agent/graphs/open100_7_v1.json"}))
    (g / "open100_7_v3.meta.json").write_text(json.dumps({"approved_by": "engineer",
                                                          "applied_on": "simulation/data/graphs/open100_7.json"}))
    assert is_demo_version(g / "open100_7_v1.meta.json") and is_demo_version(g / "open100_7_v2.meta.json")
    assert not is_demo_version(g / "open100_7_v3.meta.json")


def test_stated_size_differs_from_graph_is_said_up_front(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 8 in to 4 in")
    assert r.text.splitlines()[2].startswith("Note: you stated 8 in; the graph holds 6 in")
    o.handle("reject CR-001")


def test_guard_accepts_drawing_tags_and_earlier_tool_results(tmp_path: Path):
    llm = _Usage([{"text": "Which pump: ACW-PU-211A, ACW-PU-211B or ACW-PU-211C, and what change?"}])
    o = Orchestrator(G7, tmp_path, llm=llm)
    r = o.handle("make the pumps safer")
    assert r.data["llm"]["shown"] == "claude" and r.text.startswith("Which pump")


def test_history_is_trimmed_at_an_engineer_message(tmp_path: Path):
    o = Orchestrator(G7, tmp_path)
    o.llm_messages = []
    for i in range(30):
        o.llm_messages += [{"role": "user", "content": [{"type": "text", "text": f"q{i}"}]},
                           {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "get_status", "input": {}}]},
                           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "{}"}]}]
    o._trim_history(40)
    assert len(o.llm_messages) <= 40 and o.llm_messages[0]["content"][0]["type"] == "text"


def test_natural_count_lines_en_ar():
    from agent.core import render
    assert render.t("en", "answers_ok", cr="CR-001", n=3) == "Got it, 3 values saved."
    assert render.t("en", "answers_ok", cr="CR-001", n=1) == "Got it, 1 value saved."
    assert render.t("ar", "answers_ok", cr="CR-001", n=1) == "تمام، حفظتُ قيمة واحدة."
    assert render.t("ar", "answers_ok", cr="CR-001", n=2) == "تمام، حفظتُ قيمتين."
    assert render.t("ar", "answers_ok", cr="CR-001", n=3) == "تمام، حفظتُ 3 قيم."
    assert render.t("ar", "answers_ok", cr="CR-001", n=12) == "تمام، حفظتُ 12 قيمة."
    for lang in ("en", "ar"):
        for key, d in render.T[lang].items():
            assert "(s)" not in d, (lang, key)


def test_after_change_diameter_not_reused_by_a_later_change(tmp_path: Path):
    """An inside diameter typed for one change must not replace the size-derived value of the next change."""
    o = Orchestrator(G7, tmp_path)
    o.handle(RESIZE)
    o.plant.put("inside_diameter", ("line", tuple(o.crs["CR-001"].plan.line.edges)),
                "discharge line of ACW-PU-211A", 50.0, "mm", "engineer", "CR-001")     # e.g. an older store
    o.handle("reject CR-001")
    o2 = Orchestrator(G7, tmp_path)
    r = o2.handle(RESIZE)
    d = next(v for v in r.extra["values"] if "Inside diameter" in v["label"])
    assert "102.3" in __import__("agent.core.short", fromlist=["value_line"]).value_line(d)
    o2.handle("reject " + r.cr_id)
