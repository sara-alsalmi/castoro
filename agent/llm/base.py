"""LLMClient interface. The orchestrator owns the tool loop; a client only produces the next turn."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class LLMTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    assistant_content: Any = None          # content blocks to append as the assistant message
    stop_reason: Optional[str] = None


class LLMClient(Protocol):
    name: str

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> LLMTurn:
        """Return the model's next turn: text and/or tool calls."""
        ...
