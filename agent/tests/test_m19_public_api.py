"""M19: settings for the hosted API (allowed site origins, per-visitor limits). Off by default."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

import pytest

from agent.server import AgentService, RateLimit, make_server
from agent.settings import load_settings

from .conftest import GRAPHS

SHEET = "open100_7"
SITE = "https://castoro.vercel.app"


@pytest.fixture()
def base(tmp_path: Path, monkeypatch) -> Iterator[str]:
    monkeypatch.setenv("CASTORO_ALLOWED_ORIGINS", f"{SITE},https://castoro-*.vercel.app")
    monkeypatch.setenv("CASTORO_CHAT_PER_HOUR", "2")
    service = AgentService(tmp_path, load_settings(None, environ={}), offline=True, graphs_dir=GRAPHS)
    srv = make_server(service, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/api/agent"
    finally:
        srv.shutdown()
        srv.server_close()


def _req(url: str, method: str = "GET", origin: str | None = None, body: dict | None = None):
    headers = {"Origin": origin} if origin else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.headers


def test_the_site_origin_is_allowed_and_others_are_not(base):
    code, h = _req(f"{base}/health", origin=SITE)
    assert code == 200 and h["Access-Control-Allow-Origin"] == SITE
    code, h = _req(f"{base}/health", origin="https://castoro-git-main.vercel.app")
    assert h["Access-Control-Allow-Origin"] == "https://castoro-git-main.vercel.app"
    code, h = _req(f"{base}/health", origin="https://evil.example")
    assert h["Access-Control-Allow-Origin"] is None


def test_preflight_answers_only_the_site(base):
    code, h = _req(f"{base}/chat", method="OPTIONS", origin=SITE)
    assert code == 204 and "X-Castoro-Session" in h["Access-Control-Allow-Headers"]
    code, _ = _req(f"{base}/chat", method="OPTIONS", origin="https://evil.example")
    assert code == 403


def test_agent_messages_are_limited_per_visitor(base):
    body = {"sheet_id": SHEET, "message": "hello"}
    codes = [_req(f"{base}/chat", "POST", SITE, body)[0] for _ in range(3)]
    assert codes[:2] == [200, 200] and codes[2] == 429


def test_rate_limit_window_and_off_switch():
    lim = RateLimit(1, window_s=-1.0)
    assert lim.allow("a") and lim.allow("a")          # negative window: every earlier hit has expired
    off = RateLimit(0)
    assert all(off.allow("a") for _ in range(100))
