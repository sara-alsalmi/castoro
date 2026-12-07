"""AnthropicClient: the official SDK, one Messages API call per respond(); the tool loop lives in the orchestrator.

The model id comes only from settings (ANTHROPIC_MODEL). The API key is read by the SDK from the
ANTHROPIC_API_KEY value in settings and is never logged.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from ..settings import Settings, load_settings
from .base import LLMCallFailed, LLMTurn, ToolCall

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
        self.client = anthropic.Anthropic(api_key=self.settings.api_key, max_retries=2, timeout=60.0)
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

    def _error_kind(self, exc: Exception) -> str:
        a = self._anthropic
        for cls, kind in (("APITimeoutError", "timeout"), ("APIConnectionError", "no_network"),
                          ("RateLimitError", "rate_limit"), ("AuthenticationError", "bad_key"),
                          ("PermissionDeniedError", "bad_key"), ("InternalServerError", "server_error"),
                          ("APIStatusError", "api_error")):
            c = getattr(a, cls, None)
            if c is not None and isinstance(exc, c):
                return kind
        return "api_error"

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> LLMTurn:
        # the system prompt and tools are the same every call: cache them (prompt caching)
        sys_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        # and the conversation so far: a breakpoint on the last block, so the next call reads it from cache
        msgs = [dict(m) for m in messages]
        if msgs and isinstance(msgs[-1].get("content"), list) and msgs[-1]["content"]:
            content = [dict(b) for b in msgs[-1]["content"]]
            content[-1]["cache_control"] = {"type": "ephemeral"}
            msgs[-1]["content"] = content
        try:
            resp = self._create(model=self.settings.model, max_tokens=self.settings.max_tokens,
                                system=sys_blocks, messages=msgs, tools=tools)
        except getattr(self._anthropic, "APIError", ()) as exc:  # type: ignore[misc]
            kind = self._error_kind(exc)
            log.warning("Claude API call failed: %s", kind)      # kind only: never headers, key or message text
            raise LLMCallFailed(kind) from None
        u = getattr(resp, "usage", None)
        usage = {k: int(getattr(u, k, 0) or 0) for k in
                 ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")} if u else {}
        model = str(getattr(resp, "model", "") or self.settings.model)
        stop = getattr(resp, "stop_reason", None) or ""
        blocks = [_block_to_param(b) for b in resp.content]
        if stop == "refusal":
            return LLMTurn(text="The assistant declined this request. Use the structured commands "
                                "(confirm / approve / reject CR-xxx, or the card form).",
                           tool_calls=[], assistant_content=[{"type": "text", "text": "(declined)"}], stop_reason=stop,
                           usage=usage, model=model)
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        calls = [ToolCall(id=b["id"], name=b["name"], input=b.get("input") or {})
                 for b in blocks if b.get("type") == "tool_use"]
        if stop == "max_tokens" and calls:
            # a tool call cut off mid-way may carry a truncated input: do not run it
            log.warning("response hit max_tokens with tool calls; dropping them")
            calls = []
            blocks = [b for b in blocks if b.get("type") == "text"] or [{"type": "text", "text": "."}]
        return LLMTurn(text=text, tool_calls=calls, assistant_content=blocks, stop_reason=stop, usage=usage, model=model)
