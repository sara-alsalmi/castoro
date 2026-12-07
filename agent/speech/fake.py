"""FakeTranscriber: returns prepared transcripts (tests and demos; no microphone, no model)."""
from __future__ import annotations

from typing import Callable, Iterable


class FakeTranscriber:
    name = "fake"

    def __init__(self, transcripts: Iterable[str]):
        self.transcripts = list(transcripts)

    def listen(self, wait_for_stop: Callable[[], object]) -> str:
        wait_for_stop()
        if not self.transcripts:
            return ""
        return self.transcripts.pop(0)
