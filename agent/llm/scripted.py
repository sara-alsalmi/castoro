"""ScriptedClient: replays a fixed sequence of turns (tool calls and/or text). For tests and offline demos."""
from __future__ import annotations

from typing import Any

from .base import LLMTurn, ToolCall


class ScriptedClient:
    name = "scripted"

    def __init__(self, script: list[dict[str, Any]]):
        """script: list of turns, each {"tool_calls": [{"name": ..., "input": {...}}], "text": "..."}."""
        self.script = list(script)
        self.calls: list[dict] = []
        self._n = 0

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> LLMTurn:
        self.calls.append({"system": system, "messages": len(messages), "tools": [t["name"] for t in tools]})
        if not self.script:
            return LLMTurn(text="", stop_reason="end_turn")
        step = self.script.pop(0)
        calls = []
        blocks: list[dict] = []
        if step.get("text"):
            blocks.append({"type": "text", "text": step["text"]})
        for c in step.get("tool_calls", []):
            self._n += 1
            tc = ToolCall(id=f"toolu_scripted_{self._n:03d}", name=c["name"], input=c.get("input", {}))
            calls.append(tc)
            blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.input})
        return LLMTurn(text=step.get("text", ""), tool_calls=calls, assistant_content=blocks,
                       stop_reason="tool_use" if calls else "end_turn")
