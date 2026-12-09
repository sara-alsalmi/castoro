"""M17: uploaded drawings: SQLite history, file storage, soft delete, HTTP API (offline, temp folders)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import struct
import threading
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest

from agent.server import AgentService, make_server
from agent.settings import load_settings
from agent.store import ModelsNotConnected, UploadError, UploadStore, sniff_kind

from .conftest import GRAPHS

SESSION = "test-session-0001"
OTHER = "test-session-0002"


def png(w: int = 4, h: int = 3, seed: int = 0) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\x00" + bytes([seed % 256]) * (w * 3) for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PDF = b"%PDF-1.4\n1 0 obj<</Type /Pages /Count 2>>endobj\n2 0 obj<</Type /Page>>endobj\n3 0 obj<</Type/Page>>endobj\n%%EOF"


@pytest.fixture()
def index(tmp_path: Path) -> tuple[Path, bytes]:
    known = png(seed=7)
    p = tmp_path / "index.json"
    p.write_text(json.dumps([
        {"id": "open100_7", "drawing": {"sha256": hashlib.sha256(known).hexdigest(), "section_px": None}},
        {"id": "open100_7_pumps", "drawing": {"sha256": "x", "section_px": [0, 0, 1, 1]}},
    ]), encoding="utf-8")
    return p, known


@pytest.fixture()
def store(tmp_path: Path, index) -> UploadStore:
    (tmp_path / "out" / "graphs").mkdir(parents=True)
    for n in (1, 2):
        (tmp_path / "out" / "graphs" / f"open100_7_v{n}.json").write_text("{}")
    (tmp_path / "out" / "graphs" / "open100_7_v1.meta.json").write_text("{}")
    return UploadStore(tmp_path / "out", sheet_index=index[0], versions_dir=tmp_path / "out" / "graphs")


def test_sniff_kind_uses_magic_bytes_only():
    assert sniff_kind(png()) == "png" and sniff_kind(b"\xff\xd8\xff\xe0") == "jpg" and sniff_kind(PDF) == "pdf"
    assert sniff_kind(b"<svg>") is None and sniff_kind(b"GIF89a") is None


def test_known_drawing_is_ready_with_sheet_and_versions(store, index):
    u = store.add(SESSION, "Unit 200.png", index[1])
    assert u["status"] == "ready" and u["sheet_id"] == "open100_7" and u["error"] is None
    assert u["versions"] == 2 and u["width"] == 4 and u["height"] == 3 and u["kind"] == "png"
    assert "session" not in u and "file_key" not in u
    data, ctype, name = store.file(SESSION, u["id"])
    assert data == index[1] and ctype == "image/png" and name == "Unit 200.png"


def test_unknown_drawing_fails_until_models_are_connected(store):
    u = store.add(SESSION, "new.pdf", PDF)
    assert u["status"] == "failed" and u["error"] == "models_not_connected" and u["sheet_id"] is None
    assert u["pages"] == 2 and u["content_type"] == "application/pdf"
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("SELECT status FROM model_runs").fetchall() == [("not_connected",)]
    store.run_models = lambda path: {"nodes": [], "edges": [], "src": path.name}
    r = store.retry(SESSION, u["id"])
    assert r["status"] == "ready" and r["error"] is None
    assert json.loads(store.files.get(f"graphs/{u['id']}.json"))["src"] == f"{u['id']}.pdf"


def test_model_crash_is_recorded_not_raised(store):
    def boom(_p: Path) -> dict:
        raise RuntimeError("model blew up")
    store.run_models = boom
    assert store.add(SESSION, "a.png", png(seed=1))["error"] == "model_error"


def test_bad_files_are_refused(store):
    for data, name in ((b"", "a.png"), (b"MZ\x90\x00", "a.png"), (png(), "   ")):
        with pytest.raises(UploadError):
            store.add(SESSION, name, data)


def test_same_file_twice_returns_the_existing_upload(store):
    a = store.add(SESSION, "a.png", png(seed=2))
    b = store.add(SESSION, "again.png", png(seed=2))
    assert b["id"] == a["id"] and b["duplicate"] is True
    assert len(store.list(SESSION)) == 1
    assert store.add(OTHER, "a.png", png(seed=2))["id"] != a["id"]  # other session: own copy


def test_list_is_per_session_newest_first(store):
    a = store.add(SESSION, "a.png", png(seed=3))
    b = store.add(SESSION, "b.png", png(seed=4))
    store.add(OTHER, "c.png", png(seed=5))
    assert [u["id"] for u in store.list(SESSION)] == [b["id"], a["id"]]
    with pytest.raises(UploadError):
        store.get(OTHER, a["id"])
    with pytest.raises(UploadError):
        store.file(OTHER, a["id"])


def test_soft_delete_and_restore_keep_the_file(store):
    a = store.add(SESSION, "a.png", png(seed=6))
    d = store.delete(SESSION, a["id"])
    assert d["deleted_at"] and store.list(SESSION) == []
    assert [u["id"] for u in store.list(SESSION, deleted=True)] == [a["id"]]
    assert store.file(SESSION, a["id"])[0] == png(seed=6)
    with pytest.raises(UploadError):
        store.retry(SESSION, a["id"])
    assert store.restore(SESSION, a["id"])["deleted_at"] is None
    assert [u["id"] for u in store.list(SESSION)] == [a["id"]]
    # deleting re-uploads a fresh row instead of reviving the hidden one
    store.delete(SESSION, a["id"])
    assert store.add(SESSION, "a.png", png(seed=6))["id"] != a["id"]


def test_rename_cleans_text_and_is_logged(store):
    a = store.add(SESSION, "a.png", png(seed=8))
    r = store.rename(SESSION, a["id"], "  Plant A\n/ unit 200  ")
    assert r["name"] == "Plant A unit 200" and r["original_name"] == "a.png"
    with sqlite3.connect(store.db_path) as db:
        kinds = [k for (k,) in db.execute("SELECT kind FROM events WHERE upload_id = ? ORDER BY id", (a["id"],))]
    assert kinds == ["upload", "processed", "rename"]


def test_bad_ids_are_unknown(store):
    for bad in ("", "../x", "up_zz", "up_0000000000000000"):
        with pytest.raises(UploadError):
            store.get(SESSION, bad)


def test_storage_keys_never_take_user_text(store):
    with pytest.raises(ValueError):
        store.files.path("uploads/../../x.png")


# ---- HTTP -------------------------------------------------------------------------------------------
@pytest.fixture()
def base(tmp_path: Path, index) -> Iterator[str]:
    service = AgentService(tmp_path / "out", load_settings(None, environ={}), offline=True, graphs_dir=GRAPHS,
                           sheet_index=index[0])
    srv = make_server(service, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/api/agent/uploads"
    finally:
        srv.shutdown()
        srv.server_close()


def call(url: str, data: Optional[bytes] = None, session: Optional[str] = SESSION,
         ctype: str = "application/octet-stream") -> tuple[int, Any, dict]:
    headers = {"Content-Type": ctype}
    if session:
        headers["X-Castoro-Session"] = session
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req) as r:
            body = r.read()
            h = dict(r.headers)
            return r.status, (json.loads(body) if "json" in h.get("Content-Type", "") else body), h
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), dict(e.headers)


def test_api_upload_list_file_delete_restore(base, index):
    code, body, _ = call(f"{base}?name=Unit%20200.png", index[1])
    assert code == 200 and body["upload"]["status"] == "ready" and body["upload"]["sheet_id"] == "open100_7"
    uid = body["upload"]["id"]
    assert [u["id"] for u in call(base)[1]["uploads"]] == [uid]
    code, data, h = call(f"{base}/{uid}/file?s={SESSION}", session=None)
    assert code == 200 and data == index[1] and h["Content-Type"] == "image/png" and h["X-Content-Type-Options"] == "nosniff"
    j = "application/json"
    assert call(f"{base}/{uid}/rename", json.dumps({"name": "P&ID 200"}).encode(), ctype=j)[1]["upload"]["name"] == "P&ID 200"
    assert call(f"{base}/{uid}/delete", b"{}", ctype=j)[1]["upload"]["deleted_at"]
    assert call(base)[1]["uploads"] == [] and len(call(f"{base}?deleted=1")[1]["uploads"]) == 1
    assert call(f"{base}/{uid}/restore", b"{}", ctype=j)[1]["upload"]["deleted_at"] is None


def test_api_refuses_without_session_or_for_other_session(base, index):
    assert call(base, session=None)[0] == 400
    assert call(base, session="short")[0] == 400
    uid = call(f"{base}?name=a.png", index[1])[1]["upload"]["id"]
    assert call(f"{base}/{uid}", session=OTHER)[0] == 404
    assert call(f"{base}/{uid}/delete", b"{}", session=OTHER)[0] == 404


def test_api_unknown_drawing_and_bad_file(base):
    # the server reads unknown drawings in the background: "processing" at once, then the outcome
    # (a PDF is refused by the recognition step, or the models are missing on this machine)
    code, body, _ = call(f"{base}?name=x.pdf", PDF)
    assert code == 200 and body["upload"]["status"] in ("processing", "failed")
    uid = body["upload"]["id"]
    for _ in range(100):
        u = call(f"{base}/{uid}")[1]["upload"]
        if u["status"] != "processing":
            break
        time.sleep(0.05)
    assert u["status"] == "failed" and u["error"] in ("model_error", "models_not_connected") and u["sheet_id"] is None
    assert call(f"{base}?name=x.exe", b"MZ\x90\x00")[0] == 400
    assert call(f"{base}/up_0000000000000000/file")[0] == 404


def test_models_not_connected_is_the_default():
    from agent.store.uploads import no_models
    with pytest.raises(ModelsNotConnected):
        no_models(Path("x.png"))


def test_background_run_gives_the_upload_its_own_graph(tmp_path):
    store = UploadStore(tmp_path / "bg", run_models=lambda path: {"nodes": [], "edges": [], "src": path.stem},
                        background=True)
    u = store.add(SESSION, "plant.png", png(seed=7))
    for _ in range(100):
        u = store.get(SESSION, u["id"])
        if u["status"] != "processing":
            break
        time.sleep(0.02)
    assert u["status"] == "ready" and u["sheet_id"] == u["id"]
    assert json.loads(store.graph_file(u["id"]).read_text())["src"] == u["id"]
    assert store.graph_file("up_0000000000000000") is None and store.graph_file("../x") is None


def test_a_run_cut_by_a_restart_can_be_retried(tmp_path):
    import threading as th
    gate = th.Event()
    store = UploadStore(tmp_path / "rs", run_models=lambda p: gate.wait(5) and {}, background=True)
    u = store.add(SESSION, "a.png", png(seed=8))
    assert u["status"] == "processing"
    again = UploadStore(tmp_path / "rs", background=True)       # the server restarted mid-run
    assert again.get(SESSION, u["id"])["status"] == "failed"
    gate.set()



def test_the_same_image_again_opens_its_earlier_reading(tmp_path):
    calls = []

    def run(path):
        calls.append(path.stem)
        return {"nodes": [], "edges": []}

    store = UploadStore(tmp_path / "re", run_models=run)
    first = store.add(SESSION, "plant.png", png(seed=9))
    second = store.add("another-session-0001", "plant again.png", png(seed=9))   # someone else, same file
    assert calls == [first["id"]] and second["id"] != first["id"]   # the models ran once
    assert second["status"] == "ready" and second["sheet_id"] == second["id"]   # its own copy of the reading
    assert json.loads(store.graph_file(second["id"]).read_text())["sheet"]["id"] == second["id"]


def test_a_demo_drawing_opens_at_once_with_its_own_copy(tmp_path):
    demo = tmp_path / "demo"
    demo.mkdir()
    image = png(seed=11)
    (demo / "sample.png").write_bytes(image)
    (demo / "sample.json").write_text(json.dumps({"sheet": {"id": "sample"}, "nodes": [], "edges": []}))
    store = UploadStore(tmp_path / "dm", run_models=lambda p: (_ for _ in ()).throw(AssertionError("no model run")),
                        demo_dir=demo)
    a = store.add(SESSION, "sample.png", image)
    b = store.add("another-visitor-0001", "sample.png", image)
    assert a["status"] == b["status"] == "ready" and a["sheet_id"] == a["id"] and b["sheet_id"] == b["id"]
    assert a["sheet_id"] != b["sheet_id"]                           # two visitors never share one twin
    assert json.loads(store.graph_file(b["id"]).read_text())["sheet"]["id"] == b["id"]
