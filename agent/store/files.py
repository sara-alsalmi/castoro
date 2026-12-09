"""Local file storage addressed by ASCII keys such as "uploads/up_ab12.png"."""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Optional

log = logging.getLogger("agent.store.files")

KEY = re.compile(r"^[a-z]+/[A-Za-z0-9_\-]{1,80}\.[a-z0-9]{1,8}$")


class FileStorage:
    """Writes are atomic (temp file then rename). Keys never contain user text."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def path(self, key: str) -> Path:
        if not KEY.match(key or ""):
            raise ValueError(f"bad storage key: {key!r}")
        return self.root / key

    def put(self, key: str, data: bytes) -> None:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def get(self, key: str) -> Optional[bytes]:
        p = self.path(key)
        return p.read_bytes() if p.is_file() else None

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()
