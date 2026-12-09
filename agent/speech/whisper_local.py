"""WhisperLocal: offline speech-to-text with faster-whisper (optional dependency, CPU int8).

Install: pip install -r agent/requirements-speech.txt. The model is loaded with local_files_only=True, so
nothing is downloaded at run time; fetch it once yourself (see docs/agent_design.md, "Enabling speech").
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Callable

from .base import SpeechUnavailable

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


class WhisperLocal:
    name = "whisper"

    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8"):
        try:
            import numpy  # noqa: F401
            import sounddevice  # noqa: F401
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise SpeechUnavailable(f"speech packages missing ({exc.name}); pip install -r agent/requirements-speech.txt") from exc
        try:
            self.model = WhisperModel(model_size, device=device, compute_type=compute_type, local_files_only=True)
        except Exception as exc:  # model not in the local cache
            raise SpeechUnavailable(f"whisper model '{model_size}' is not available locally ({type(exc).__name__}); "
                                    "see docs/agent_design.md") from exc
        self.model_size = model_size

    def _record(self, wait_for_stop: Callable[[], object]) -> Any:
        import numpy as np
        import sounddevice as sd

        frames: "queue.Queue[Any]" = queue.Queue()

        def cb(indata, n, t, status):  # noqa: ANN001
            if status:
                log.debug("audio status: %s", status)
            frames.put(indata.copy())

        done = threading.Event()
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=cb):
            wait_for_stop()
            done.set()
        chunks = []
        while not frames.empty():
            chunks.append(frames.get())
        return np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype="float32")

    def listen(self, wait_for_stop: Callable[[], object]) -> str:
        audio = self._record(wait_for_stop)
        if audio.size == 0:
            return ""
        segments, info = self.model.transcribe(audio, language=None, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        log.info("transcribed %.1f s of audio (language %s)", audio.size / SAMPLE_RATE, info.language)
        return text
