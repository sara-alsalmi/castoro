"""AnthropicClient: the official SDK, one Messages API call per respond(); the tool loop lives in the orchestrator.

The model id comes only from settings (ANTHROPIC_MODEL). The API key is read by the SDK from the
ANTHROPIC_API_KEY value in settings and is never logged.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from ..settings import Settings, load_settings
from .base import LLMTurn, ToolCall

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMUnavailable(RuntimeError):
    pass


def _block_to_param(block: Any) -> dict:
    """SDK content block -> request param dict (kept unchanged so thinking/tool_use blocks round-trip)."""
    if hasattr(block, "model_dump"):
        return block.model_dump(mode="json", exclude_none=True)
    return dict(block)


class AnthropicClient:
    name = "anthropic"

    def __init__(self, settings: Optional[Settings] = None, use_fallbacks: bool = True):
        self.settings = settings or load_settings()
        if not self.settings.has_key:
            raise LLMUnavailable("ANTHROPIC_API_KEY is not set (environment or agent/.env); use --offline")
        if os.environ.get("TAKWEEN_TESTING") == "1":
            raise LLMUnavailable("API calls are disabled while TAKWEEN_TESTING=1")
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=self.settings.api_key, max_retries=3)
        self.use_fallbacks = use_fallbacks

    def _create(self, **kw: Any) -> Any:
        if self.use_fallbacks:
            try:
                return self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
            except (self._anthropic.BadRequestError, TypeError) as exc:
                # server-side fallbacks not available for this account/model: plain request from now on
                log.info("server-side fallbacks unavailable (%s); using plain Messages API", type(exc).__name__)
                self.use_fallbacks = False
        return self.client.messages.create(**kw)

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> LLMTurn:
        resp = self._create(model=self.settings.model, max_tokens=self.settings.max_tokens,
                            system=system, messages=messages, tools=tools)
        stop = getattr(resp, "stop_reason", None) or ""
        blocks = [_block_to_param(b) for b in resp.content]
        if stop == "refusal":
            return LLMTurn(text="The assistant declined this request. Use the structured commands "
                                "(confirm / approve / reject CR-xxx, or the card form).",
                           tool_calls=[], assistant_content=[{"type": "text", "text": "(declined)"}], stop_reason=stop)
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        calls = [ToolCall(id=b["id"], name=b["name"], input=b.get("input") or {})
                 for b in blocks if b.get("type") == "tool_use"]
        if stop == "max_tokens" and calls:
            # a tool call cut off mid-way may carry a truncated input: do not run it
            log.warning("response hit max_tokens with tool calls; dropping them")
            calls = []
            blocks = [b for b in blocks if b.get("type") == "text"] or [{"type": "text", "text": "."}]
        return LLMTurn(text=text, tool_calls=calls, assistant_content=blocks, stop_reason=stop)
