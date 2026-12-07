"""Per-CR event log: outputs/agent/logs/CR-xxx.jsonl (one JSON object per line).

Event types: message, agent_message, classification, diff, confirmation, correction, affected_area,
tool_call, card, answer, answer_rejected, verdict, decision, report, report_rejected, speech_raw,
speech_confirmed, error. Never contains API keys.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

log = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Logbook:
    def __init__(self, path: Path, cr_id: str):
        self.path = path
        self.cr_id = cr_id
        path.parent.mkdir(parents=True, exist_ok=True)

    def event(self, kind: str, who: str, **payload: Any) -> dict:
        ev = {"ts": utc_now(), "cr": self.cr_id, "type": kind, "who": who, **payload}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        log.debug("%s %s", self.cr_id, kind)
        return ev

    def events(self) -> Iterator[dict]:
        if not self.path.exists():
            return iter(())
        return (json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip())


def next_cr_number(logs_dir: Path) -> int:
    nums = []
    if logs_dir.exists():
        for p in logs_dir.glob("CR-*.jsonl"):
            try:
                nums.append(int(p.stem.split("-")[1]))
            except (IndexError, ValueError):
                continue
    return max(nums, default=0) + 1
