"""Server-side voice: transcribe an uploaded recording (local Whisper when installed) and normalise text.

The viewer records with the browser (MediaRecorder) and posts the audio here. Without a local Whisper model
the server says so (backend "none") and the viewer uses the browser's own speech recognition instead.
Text is never sent to the chat by this module: it goes back to the input box for the engineer to edit.
"""
from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..core.graph_model import GraphIndex
from ..settings import Settings
from .base import SpeechUnavailable
from .normalize import normalize_text
from .voice import check_tags

log = logging.getLogger(__name__)

MAX_AUDIO = 8 * 1024 * 1024          # 8 MB, about 4 minutes of webm/opus
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/wave", "audio/mp4", "audio/mpeg")


class Transcriber:
    name = "none"

    def transcribe(self, audio: bytes, content_type: str, lang: Optional[str]) -> str:
        raise SpeechUnavailable("no server speech backend")


@dataclass
class FakeFileTranscriber(Transcriber):
    """Development and tests: returns a fixed transcript for any valid recording (no model, no network)."""
    text: str
    name: str = "fake"

    def transcribe(self, audio: bytes, content_type: str, lang: Optional[str]) -> str:
        return self.text


class WhisperFile(Transcriber):
    """faster-whisper on the uploaded file (local model only, never downloaded at run time)."""
    name = "whisper"

    def __init__(self, model_size: str):
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise SpeechUnavailable("faster-whisper is not installed") from exc
        try:
            self.model = WhisperModel(model_size, device="cpu", compute_type="int8", local_files_only=True)
        except Exception as exc:
            raise SpeechUnavailable(f"whisper model '{model_size}' is not available locally") from exc

    def transcribe(self, audio: bytes, content_type: str, lang: Optional[str]) -> str:
        suffix = ".wav" if "wav" in content_type else ".webm" if "webm" in content_type else ".ogg"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / f"rec{suffix}"
            p.write_bytes(audio)
            segments, _ = self.model.transcribe(str(p), language=lang if lang in ("en", "ar") else None,
                                                vad_filter=True)
            return " ".join(s.text.strip() for s in segments).strip()


def make_transcriber(settings: Settings, fake_text: Optional[str] = None) -> Transcriber:
    if fake_text:
        return FakeFileTranscriber(fake_text)
    if settings.stt_backend in ("whisper", "faster-whisper", "whisper_local"):
        try:
            return WhisperFile(settings.stt_model)
        except SpeechUnavailable as exc:
            log.warning("server speech not available (%s): the viewer uses browser speech recognition", exc)
    return Transcriber()


def looks_like_audio(audio: bytes, content_type: str) -> bool:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct not in AUDIO_TYPES or not audio or len(audio) > MAX_AUDIO:
        return False
    head = audio[:12]
    return head[:4] in (b"RIFF", b"OggS", b"\x1aE\xdf\xa3", b"ID3\x03", b"ID3\x04") or head[4:8] == b"ftyp" \
        or head[:2] == b"\xff\xfb"


def prepare(raw: str, gi: GraphIndex) -> dict[str, Any]:
    """Normalise numbers, units and spoken tags; spell exact tags as on the drawing; list unmatched tags
    (highlighted in the input box, never guessed)."""
    norm = normalize_text(raw)
    text, issues, replaced = check_tags(norm, gi)
    return {"raw": raw, "text": text, "replaced": [list(x) for x in replaced],
            "unknown": [{"token": i.token, "suggestions": i.suggestions[:3]} for i in issues]}
