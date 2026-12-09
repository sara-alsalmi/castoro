"""Run the recognition models on an uploaded drawing (ModelRunner for UploadStore).

The models live in their own environment (recognition/.venv: torch, ultralytics, paddleocr), so they run as a
separate process:  recognition/.venv/Scripts/python.exe -m recognition.run <file> --out <dir> --sheet-id <id>
The child gets a short allow-list of environment variables (paths and temp folders only), so no secret set for the
agent server reaches it.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

from .uploads import ModelsNotConnected

log = logging.getLogger("agent.store.recognition")

REPO = Path(__file__).resolve().parents[2]
TIMEOUT_S = 45 * 60
ENV_ALLOW = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "HOMEDRIVE",
             "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


def _python(repo: Path) -> Path:
    win = repo / "recognition" / ".venv" / "Scripts" / "python.exe"
    return win if win.exists() or sys.platform == "win32" else repo / "recognition" / ".venv" / "bin" / "python"


def available(repo: Path = REPO) -> bool:
    w = repo / "recognition" / "weights"
    return _python(repo).exists() and (w / "yolo_final_all9.pt").exists() and (w / "structure_unet_v3_all12.pt").exists()


# one model process at a time: two drawings read together share the CPU and both finish late
_ONE_AT_A_TIME = threading.Lock()


def make_runner(out_root: Path, repo: Path = REPO) -> Callable[[Path], dict]:
    """A ModelRunner in two stages. run(path): symbols, lines and pipes, no text (the twin can open);
    run.add_text(path): OCR on top, reusing the cached model output. The upload id is the file name."""

    def _call(path: Path, stage: str, extra: list[str]) -> dict:
        if not available(repo):
            raise ModelsNotConnected("recognition environment or weights missing (see recognition/README.md)")
        if path.suffix.lower() == ".pdf":
            raise RuntimeError("PDF drawings are not supported by the recognition step yet; upload a PNG or JPEG")
        uid = path.stem
        out = Path(out_root) / uid
        out.mkdir(parents=True, exist_ok=True)
        env = {k: os.environ[k] for k in ENV_ALLOW if k in os.environ}
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [str(_python(repo)), "-m", "recognition.run", str(path), "--out", str(out), "--sheet-id", uid, *extra]
        with _ONE_AT_A_TIME:
            log.info("recognition (%s) started for %s", stage, uid)
            proc = subprocess.run(cmd, cwd=str(repo), env=env, capture_output=True, text=True, timeout=TIMEOUT_S,
                                  encoding="utf-8", errors="replace")
        (out / f"run_{stage}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        if proc.returncode != 0:
            raise RuntimeError(f"recognition ({stage}) exited with {proc.returncode}; see {out / f'run_{stage}.log'}")
        graph = json.loads((out / f"{uid}.graph.json").read_text(encoding="utf-8"))
        log.info("recognition (%s) finished for %s: %d nodes, %d edges", stage, uid, len(graph["nodes"]),
                 len(graph["edges"]))
        return graph

    def run(path: Path) -> dict:
        return _call(path, "models", ["--no-text"])

    def add_text(path: Path) -> dict:
        return _call(path, "text", ["--from-cache"])

    run.add_text = add_text  # type: ignore[attr-defined]
    return run
