"""Agent settings: the real environment first, then agent/.env (python-dotenv). The API key is never logged."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

AGENT_DIR = Path(__file__).resolve().parent
ENV_FILE = AGENT_DIR / ".env"
DEFAULTS = {
    "ANTHROPIC_MODEL": "claude-sonnet-5-5",
    "AGENT_MAX_TOKENS": "4096",
    "AGENT_LANGUAGE": "auto",
    "STT_BACKEND": "none",
    "STT_MODEL": "small",
}


@dataclass(frozen=True)
class Settings:
    api_key: Optional[str]
    model: str
    max_tokens: int
    language: str
    stt_backend: str
    stt_model: str

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def __repr__(self) -> str:  # never show the key
        key = "set" if self.api_key else "not set"
        return (f"Settings(api_key={key}, model={self.model!r}, max_tokens={self.max_tokens}, "
                f"language={self.language!r}, stt_backend={self.stt_backend!r}, stt_model={self.stt_model!r})")

    __str__ = __repr__


def _file_values(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    from dotenv import dotenv_values

    return {k: v for k, v in dotenv_values(path).items() if v is not None}


def load_settings(env_file: Optional[Path] = ENV_FILE, environ: Optional[Mapping[str, str]] = None) -> Settings:
    """Environment variables win over agent/.env; agent/.env wins over the defaults. os.environ is not modified."""
    env = dict(os.environ if environ is None else environ)
    merged = {**DEFAULTS, **(_file_values(env_file) if env_file else {}),
              **{k: v for k, v in env.items() if v != ""}}
    try:
        max_tokens = int(merged["AGENT_MAX_TOKENS"])
    except ValueError:
        max_tokens = int(DEFAULTS["AGENT_MAX_TOKENS"])
    lang = merged["AGENT_LANGUAGE"].strip().lower()
    return Settings(
        api_key=(merged.get("ANTHROPIC_API_KEY") or "").strip() or None,
        model=merged["ANTHROPIC_MODEL"].strip(),
        max_tokens=max_tokens,
        language=lang if lang in ("auto", "en", "ar") else "auto",
        stt_backend=merged["STT_BACKEND"].strip().lower(),
        stt_model=merged["STT_MODEL"].strip(),
    )
