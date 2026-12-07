"""Speech input interface. A backend records until the engineer stops it and returns the raw transcript."""
from __future__ import annotations

from typing import Callable, Optional, Protocol

from ..settings import Settings


class SpeechUnavailable(RuntimeError):
    pass


class SpeechInput(Protocol):
    name: str

    def listen(self, wait_for_stop: Callable[[], object]) -> str:
        """Record until wait_for_stop() returns (e.g. the engineer presses Enter); return the raw transcript."""
        ...


class NoSpeech:
    """STT_BACKEND=none: voice input is off."""

    name = "none"

    def listen(self, wait_for_stop: Callable[[], object]) -> str:
        raise SpeechUnavailable("speech input is off (STT_BACKEND=none); see docs/agent_status.md to enable it")


def make_speech(settings: Settings) -> SpeechInput:
    """Backend from settings. 'whisper' needs requirements-speech.txt and a local model (never auto-downloaded)."""
    backend = settings.stt_backend
    if backend in ("", "none"):
        return NoSpeech()
    if backend in ("whisper", "faster-whisper", "whisper_local"):
        from .whisper_local import WhisperLocal

        return WhisperLocal(settings.stt_model)
    raise SpeechUnavailable(f"unknown STT_BACKEND '{backend}' (use none or whisper)")


def speech_or_none(settings: Settings) -> Optional[SpeechInput]:
    try:
        s = make_speech(settings)
    except SpeechUnavailable:
        return None
    return None if isinstance(s, NoSpeech) else s
