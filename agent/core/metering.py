"""Metering of Claude requests: model, tokens, API calls and timing per engineer message.

Never records message text, tool inputs, API keys or request headers. One JSON line per request in
outputs/agent/logs/metering.jsonl and one line on the 'agent.meter' logger (server log).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("agent.meter")

FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


@dataclass
class Meter:
    sheet: str
    lang: str = "en"
    model: str = ""
    calls: int = 0
    usage: dict[str, int] = field(default_factory=lambda: {k: 0 for k in FIELDS})
    t0: float = field(default_factory=time.perf_counter)
    ttfr_ms: Optional[int] = None
    error: str = ""

    def add(self, usage: dict[str, int], model: str = "") -> None:
        self.calls += 1
        if self.ttfr_ms is None:
            self.ttfr_ms = int((time.perf_counter() - self.t0) * 1000)
        self.model = model or self.model
        for k in FIELDS:
            self.usage[k] += int(usage.get(k, 0) or 0)

    def record(self, path: Path, cr: Optional[str], tools: list[str], shown: str) -> dict[str, Any]:
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "sheet": self.sheet, "cr": cr, "model": self.model,
               "lang": self.lang, "api_calls": self.calls, **self.usage, "ttfr_ms": self.ttfr_ms,
               "total_ms": int((time.perf_counter() - self.t0) * 1000), "tools": tools,
               "reply": shown, "ok": not self.error, "error": self.error or None}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass
        log.info("claude request: model=%s calls=%d in=%d out=%d cache_read=%d ttfr_ms=%s total_ms=%d cr=%s%s",
                 row["model"], row["api_calls"], row["input_tokens"], row["output_tokens"],
                 row["cache_read_input_tokens"], row["ttfr_ms"], row["total_ms"], cr or "-",
                 f" error={self.error}" if self.error else "")
        return row
