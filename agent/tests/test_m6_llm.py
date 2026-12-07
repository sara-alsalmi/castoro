"""M6: settings, AnthropicClient (offline with a fake SDK) and one live test that runs only with ANTHROPIC_API_KEY."""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

from agent.llm import anthropic_client as ac
from agent.settings import load_settings

from .conftest import G7, REPO

LIVE_KEY = load_settings().has_key        # key from the environment or agent/.env (never printed)


def test_env_example_and_gitignore():
    ex = (REPO / "agent" / ".env.example").read_text(encoding="utf-8")
    for k in ("ANTHROPIC_API_KEY=", "ANTHROPIC_MODEL=claude-sonnet-5-5", "AGENT_MAX_TOKENS=4096", "AGENT_LANGUAGE=auto",
              "STT_BACKEND=none", "STT_MODEL=small"):
        assert k in ex
    assert "ANTHROPIC_API_KEY=\n" in ex                     # placeholder only
    assert any(line.strip() == "agent/.env" for line in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines())


def test_settings_environment_wins_over_file(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text("ANTHROPIC_MODEL=model-from-file\nAGENT_MAX_TOKENS=1000\nANTHROPIC_API_KEY=file-key-123\n", encoding="utf-8")
    s = load_settings(f, environ={"ANTHROPIC_MODEL": "model-from-env"})
    assert s.model == "model-from-env" and s.max_tokens == 1000 and s.api_key == "file-key-123"
    s = load_settings(f, environ={})
    assert s.model == "model-from-file"
    s = load_settings(tmp_path / "missing.env", environ={})
    assert s.model == "claude-sonnet-5-5" and s.api_key is None and s.language == "auto"


def test_settings_never_show_the_key(tmp_path: Path):
    s = load_settings(None, environ={"ANTHROPIC_API_KEY": "sk-secret-value"})
    assert "sk-secret-value" not in repr(s) and "sk-secret-value" not in str(s)
    assert "api_key=set" in repr(s)


def test_model_id_only_in_settings():
    hits = []
    for f in (REPO / "agent").rglob("*.py"):
        if "tests" in f.parts:
            continue
        if "claude-" in f.read_text(encoding="utf-8") and f.name != "settings.py":
            hits.append(f.name)
    assert hits == []


def test_client_requires_key():
    s = load_settings(None, environ={})
    with pytest.raises(ac.LLMUnavailable):
        ac.AnthropicClient(s)


class _Block:
    def __init__(self, **kw):
        self.kw = kw

    def model_dump(self, mode="json", exclude_none=True):
        return dict(self.kw)


class _FakeMessages:
    def __init__(self, log, fail_beta=False):
        self.log, self.fail_beta = log, fail_beta

    def create(self, **kw):
        self.log.append(kw)
        if self.fail_beta and "betas" in kw:
            raise TypeError("fallbacks not supported")
        return types.SimpleNamespace(stop_reason="tool_use", content=[
            _Block(type="text", text="Opening the request."),
            _Block(type="tool_use", id="toolu_1", name="get_status", input={})])


def _fake_sdk(monkeypatch, fail_beta=False):
    calls: list[dict] = []
    fake = types.ModuleType("anthropic")

    class BadRequestError(Exception):
        pass

    class Anthropic:
        def __init__(self, api_key=None, max_retries=None, timeout=None):
            assert api_key == "test-key"
            self.messages = _FakeMessages(calls)
            self.beta = types.SimpleNamespace(messages=_FakeMessages(calls, fail_beta))

    fake.Anthropic, fake.BadRequestError = Anthropic, BadRequestError
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.delenv("TAKWEEN_TESTING", raising=False)
    return calls


@pytest.mark.parametrize("fail_beta", [False, True])
def test_client_turn_conversion_with_fake_sdk(monkeypatch, fail_beta):
    calls = _fake_sdk(monkeypatch, fail_beta)
    s = load_settings(None, environ={"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_MODEL": "model-x"})
    c = ac.AnthropicClient(s)
    turn = c.respond("sys", [{"role": "user", "content": "hi"}], [{"name": "get_status", "input_schema": {"type": "object"}}])
    assert turn.text == "Opening the request." and turn.tool_calls[0].name == "get_status"
    assert turn.assistant_content[1]["type"] == "tool_use"
    assert calls[-1]["model"] == "model-x" and calls[-1]["max_tokens"] == 4096
    assert ("betas" not in calls[-1]) == fail_beta
    assert c.use_fallbacks is (not fail_beta)


def test_orchestrator_loop_with_fake_sdk(monkeypatch, tmp_path):
    from agent.core.orchestrator import Orchestrator
    _fake_sdk(monkeypatch)
    s = load_settings(None, environ={"ANTHROPIC_API_KEY": "test-key"})
    o = Orchestrator(G7, tmp_path, llm=ac.AnthropicClient(s))
    r = o.handle("what is the status?")
    assert r.text                                            # loop ends after max iterations without error
    roles = [m["role"] for m in o.llm_messages]
    assert roles[0] == "user" and roles[1] == "assistant"
    assert o.llm_messages[2]["content"][0]["type"] == "tool_result"


@pytest.mark.api
@pytest.mark.skipif(not LIVE_KEY, reason="ANTHROPIC_API_KEY not set")
def test_live_api_creates_change_request(monkeypatch, tmp_path):
    """Live call: the model must turn the request into create_change_request (no numbers invented)."""
    from agent.core.orchestrator import Orchestrator
    monkeypatch.delenv("TAKWEEN_TESTING", raising=False)
    o = Orchestrator(G7, tmp_path, llm=ac.AnthropicClient(load_settings()))
    r = o.handle("Reduce the discharge line of ACW-PU-211A from 6 in to 4 in")
    assert r.cr_id == "CR-001" and r.state == "AWAITING_CONFIRMATION", r.text
    assert {op["value"]["value"] for op in o.crs["CR-001"].plan.ops if op["op"] == "add"} == {4}
