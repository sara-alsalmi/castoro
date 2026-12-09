"""Upload history: one row per uploaded drawing, soft delete, append-only event log.

Status flow on upload:
  processing -> ready   (the drawing is a known sheet, matched by SHA-256, or the models produced a graph)
             -> failed  (models not connected / model error; "retry" runs recognition again)
With background=True (the server) recognition runs on a worker thread: the upload answers "processing" at once and
the viewer polls. A recognised drawing gets sheet_id = its upload id; its graph is files/graphs/<id>.json.
Delete only sets deleted_at (restore clears it); the file stays on disk.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import struct
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from .files import FileStorage

log = logging.getLogger("agent.store.uploads")

MAX_UPLOAD = 25 * 1024 * 1024
MAX_NAME = 120
SESSION = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
UPLOAD_ID = re.compile(r"^up_[0-9a-f]{16}$")
KINDS = {"png": "image/png", "jpg": "image/jpeg", "pdf": "application/pdf"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
  id TEXT PRIMARY KEY,
  session TEXT NOT NULL,
  name TEXT NOT NULL,
  original_name TEXT NOT NULL,
  content_type TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  file_key TEXT NOT NULL,
  width INTEGER,
  height INTEGER,
  pages INTEGER,
  status TEXT NOT NULL CHECK (status IN ('processing', 'ready', 'failed')),
  error TEXT,
  sheet_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS uploads_session ON uploads (session, deleted_at, created_at);
CREATE TABLE IF NOT EXISTS model_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  upload_id TEXT NOT NULL REFERENCES uploads (id),
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  error TEXT,
  graph_key TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  upload_id TEXT,
  session TEXT NOT NULL,
  kind TEXT NOT NULL,
  detail TEXT,
  at TEXT NOT NULL
);
"""


class UploadError(ValueError):
    """A request the store refuses (bad file, bad name, unknown id)."""


class ModelsNotConnected(RuntimeError):
    """Recognition models are not wired in yet."""


ModelRunner = Callable[[Path], dict]


def no_models(_path: Path) -> dict:
    raise ModelsNotConnected("recognition models are not connected yet")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def valid_session(s: Optional[str]) -> bool:
    return bool(s) and bool(SESSION.match(s))


def sniff_kind(data: bytes) -> Optional[str]:
    """File type from magic bytes only (the client's name and content type are not trusted)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"%PDF-"):
        return "pdf"
    return None


def image_size(data: bytes, kind: str) -> tuple[Optional[int], Optional[int]]:
    try:
        if kind == "png" and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            return w, h
        if kind == "jpg":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except struct.error:
        pass
    return None, None


def pdf_pages(data: bytes) -> Optional[int]:
    """Rough page count (page objects in the file); None when it cannot tell."""
    n = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
    return n or None


def clean_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\]", " ", name or "").strip()
    name = re.sub(r"\s+", " ", name)[:MAX_NAME].strip()
    if not name:
        raise UploadError("name is empty")
    return name


class UploadStore:
    """SQLite at <root>/castoro.db, files under <root>/files. One lock: writes are serialised."""

    def __init__(self, root: Path, sheet_index: Optional[Path] = None, versions_dir: Optional[Path] = None,
                 run_models: ModelRunner = no_models, background: bool = False, demo_dir: Optional[Path] = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "castoro.db"
        self.files = FileStorage(self.root / "files")
        self.sheet_index = Path(sheet_index) if sheet_index else None
        self.versions_dir = Path(versions_dir) if versions_dir else None
        self.run_models = run_models
        self.background = background
        self.lock = threading.Lock()
        self.demos = self._demo_graphs(Path(demo_dir)) if demo_dir else {}
        with self._db() as db:
            db.executescript(SCHEMA)
            if background:  # a run cut off by a server restart will never finish: let the user retry it
                db.execute("UPDATE uploads SET status = 'failed', error = 'model_error', updated_at = ?"
                           " WHERE status = 'processing'", (now(),))

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            yield db
            db.commit()
        finally:
            db.close()

    def _event(self, db: sqlite3.Connection, session: str, kind: str, upload_id: Optional[str],
               detail: Optional[dict] = None) -> None:
        db.execute("INSERT INTO events (upload_id, session, kind, detail, at) VALUES (?, ?, ?, ?, ?)",
                   (upload_id, session, kind, json.dumps(detail, ensure_ascii=False) if detail else None, now()))

    # ---- known sheets (demo drawings) ---------------------------------------------------------
    def known_sheet(self, sha: str) -> Optional[str]:
        """The sheet whose drawing has this SHA-256 (same rule as the viewer: whole sheets only)."""
        if not self.sheet_index or not self.sheet_index.is_file():
            return None
        try:
            entries = json.loads(self.sheet_index.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            log.warning("sheet index unreadable: %s", self.sheet_index)
            return None
        for e in entries if isinstance(entries, list) else []:
            d = e.get("drawing") or {}
            if d.get("sha256") == sha and not d.get("section_px") and "_pumps" not in str(e.get("id", "")):
                return str(e["id"])
        return None

    def versions(self, sheet_id: Optional[str]) -> int:
        if not sheet_id or not self.versions_dir or not self.versions_dir.is_dir():
            return 0
        pat = re.compile(rf"^{re.escape(sheet_id)}_v\d+\.json$")
        return sum(1 for p in self.versions_dir.iterdir() if pat.match(p.name))

    # ---- reads ----------------------------------------------------------------------------------
    def _row(self, db: sqlite3.Connection, session: str, upload_id: str) -> sqlite3.Row:
        if not UPLOAD_ID.match(upload_id or ""):
            raise UploadError("unknown upload")
        r = db.execute("SELECT * FROM uploads WHERE id = ? AND session = ?", (upload_id, session)).fetchone()
        if r is None:
            raise UploadError("unknown upload")
        return r

    def _public(self, r: sqlite3.Row) -> dict[str, Any]:
        d = {k: r[k] for k in r.keys() if k not in ("session", "file_key")}
        d["kind"] = r["file_key"].rsplit(".", 1)[-1]
        d["versions"] = self.versions(r["sheet_id"])
        return d

    def list(self, session: str, deleted: bool = False) -> list[dict[str, Any]]:
        q = ("SELECT * FROM uploads WHERE session = ? AND deleted_at IS "
             + ("NOT NULL ORDER BY deleted_at DESC" if deleted else "NULL ORDER BY created_at DESC, rowid DESC"))
        with self._db() as db:
            return [self._public(r) for r in db.execute(q, (session,)).fetchall()]

    def get(self, session: str, upload_id: str) -> dict[str, Any]:
        with self._db() as db:
            return self._public(self._row(db, session, upload_id))

    def file(self, session: str, upload_id: str) -> tuple[bytes, str, str]:
        """(bytes, content type, display name) of the stored original; deleted uploads too (for restore)."""
        with self._db() as db:
            r = self._row(db, session, upload_id)
        data = self.files.get(r["file_key"])
        if data is None:
            raise UploadError("file missing")
        return data, r["content_type"], r["name"]

    # ---- writes ---------------------------------------------------------------------------------
    def add(self, session: str, name: str, data: bytes) -> dict[str, Any]:
        if not data:
            raise UploadError("empty file")
        if len(data) > MAX_UPLOAD:
            raise UploadError("file too large")
        kind = sniff_kind(data)
        if kind is None:
            raise UploadError("only PNG, JPEG or PDF drawings")
        name = clean_name(name)
        sha = hashlib.sha256(data).hexdigest()
        with self.lock, self._db() as db:
            same = db.execute("SELECT * FROM uploads WHERE session = ? AND sha256 = ? AND deleted_at IS NULL",
                              (session, sha)).fetchone()
            if same is not None:
                out = self._public(same)
                out["duplicate"] = True
                return out
            uid = "up_" + secrets.token_hex(8)
            key = f"uploads/{uid}.{kind}"
            self.files.put(key, data)
            w, h = image_size(data, kind) if kind != "pdf" else (None, None)
            t = now()
            db.execute("INSERT INTO uploads (id, session, name, original_name, content_type, size, sha256, file_key,"
                       " width, height, pages, status, created_at, updated_at) VALUES"
                       " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'processing', ?, ?)",
                       (uid, session, name, name, KINDS[kind], len(data), sha, key, w, h,
                        pdf_pages(data) if kind == "pdf" else 1, t, t))
            self._event(db, session, "upload", uid, {"size": len(data), "kind": kind})
        log.info("upload %s stored (%s, %d bytes)", uid, kind, len(data))
        return self._process(session, uid)

    @staticmethod
    def _demo_graphs(folder: Path) -> dict[str, Path]:
        """Demo drawings shipped with the app: <name>.png (or .jpg) next to <name>.json, its reading.
        Keyed by the SHA-256 of the image, so the demo drawing opens at once like any drawing read before."""
        out: dict[str, Path] = {}
        for g in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                img = g.with_suffix(ext)
                if img.is_file():
                    out[hashlib.sha256(img.read_bytes()).hexdigest()] = g
                    break
        return out

    def read_before(self, uid: str, sha: str) -> Optional[Path]:
        """The reading of the same file (same SHA-256) done before: a demo drawing or an earlier upload. The
        models give the same result on the same image, so it opens at once instead of being read again."""
        if sha in self.demos:
            return self.demos[sha]
        with self._db() as db:
            rows = db.execute("SELECT sheet_id FROM uploads WHERE sha256 = ? AND id != ? AND status = 'ready'"
                              " AND sheet_id IS NOT NULL ORDER BY created_at DESC", (sha, uid)).fetchall()
        for row in rows:
            path = self.graph_file(row["sheet_id"])
            if path is not None:
                log.info("upload %s: same file as %s, its reading is reused", uid, row["sheet_id"])
                return path
        return None

    def _copy_reading(self, uid: str, src: Path) -> str:
        """The upload gets its own copy of the reading: changes, plant data and chat on it stay with this upload
        (another visitor who uploads the same file starts from the clean reading)."""
        graph = json.loads(src.read_text(encoding="utf-8"))
        graph.setdefault("sheet", {})["id"] = uid
        self.files.put(f"graphs/{uid}.json", json.dumps(graph, ensure_ascii=False).encode("utf-8"))
        return uid

    def _process(self, session: str, uid: str) -> dict[str, Any]:
        with self._db() as db:
            r = self._row(db, session, uid)
        sheet = self.known_sheet(r["sha256"])
        if sheet is None:
            before = self.read_before(uid, r["sha256"])
            sheet = self._copy_reading(uid, before) if before is not None else None
        if sheet is None and self.background:
            threading.Thread(target=self._recognise, args=(session, uid, r["file_key"]), daemon=True,
                             name=f"recognise-{uid}").start()
            return self.get(session, uid)
        if sheet is None:
            return self._recognise(session, uid, r["file_key"])
        return self._finish(session, uid, "ready", None, sheet)

    def _recognise(self, session: str, uid: str, file_key: str) -> dict[str, Any]:
        started = now()
        status, error, graph_key, sheet = "ready", None, None, None
        try:
            graph = self.run_models(self.files.path(file_key))
            graph_key = f"graphs/{uid}.json"
            self.files.put(graph_key, json.dumps(graph, ensure_ascii=False).encode("utf-8"))
            run_status, sheet = "ok", uid
        except ModelsNotConnected:
            status, error, run_status = "failed", "models_not_connected", "not_connected"
        except Exception:  # a model failure must not take the server down
            log.exception("recognition failed for %s", uid)
            status, error, run_status = "failed", "model_error", "error"
        with self.lock, self._db() as db:
            db.execute("INSERT INTO model_runs (upload_id, started_at, finished_at, status, error, graph_key)"
                       " VALUES (?, ?, ?, ?, ?, ?)", (uid, started, now(), run_status, error, graph_key))
        done = self._finish(session, uid, status, error, sheet)
        add_text = getattr(self.run_models, "add_text", None)
        if graph_key and add_text:
            # second stage: the twin is already open; the text (tags, sizes) is read now and the graph replaced
            try:
                self.files.put(graph_key, json.dumps(add_text(self.files.path(file_key)), ensure_ascii=False).encode("utf-8"))
            except Exception:  # the graph without text stays usable
                log.exception("text reading failed for %s", uid)
        return done

    def _finish(self, session: str, uid: str, status: str, error: Optional[str], sheet: Optional[str]) -> dict[str, Any]:
        with self.lock, self._db() as db:
            db.execute("UPDATE uploads SET status = ?, error = ?, sheet_id = ?, updated_at = ? WHERE id = ?",
                       (status, error, sheet, now(), uid))
            self._event(db, session, "processed", uid, {"status": status, "sheet_id": sheet, "error": error})
            return self._public(self._row(db, session, uid))

    def graph_file(self, upload_id: str) -> Optional[Path]:
        """The recognised graph of an upload (any session: the upload id is the secret), or None."""
        if not UPLOAD_ID.match(upload_id or ""):
            return None
        p = self.files.path(f"graphs/{upload_id}.json")
        return p if p.is_file() else None

    def rename(self, session: str, upload_id: str, name: str) -> dict[str, Any]:
        name = clean_name(name)
        with self.lock, self._db() as db:
            r = self._row(db, session, upload_id)
            db.execute("UPDATE uploads SET name = ?, updated_at = ? WHERE id = ?", (name, now(), upload_id))
            self._event(db, session, "rename", upload_id, {"old": r["name"], "new": name})
            return self._public(self._row(db, session, upload_id))

    def delete(self, session: str, upload_id: str) -> dict[str, Any]:
        """Soft delete: hidden from the list, kept on disk, restorable."""
        with self.lock, self._db() as db:
            r = self._row(db, session, upload_id)
            if r["deleted_at"] is None:
                db.execute("UPDATE uploads SET deleted_at = ?, updated_at = ? WHERE id = ?", (now(), now(), upload_id))
                self._event(db, session, "delete", upload_id)
            return self._public(self._row(db, session, upload_id))

    def restore(self, session: str, upload_id: str) -> dict[str, Any]:
        with self.lock, self._db() as db:
            r = self._row(db, session, upload_id)
            if r["deleted_at"] is not None:
                db.execute("UPDATE uploads SET deleted_at = NULL, updated_at = ? WHERE id = ?", (now(), upload_id))
                self._event(db, session, "restore", upload_id)
            return self._public(self._row(db, session, upload_id))

    def retry(self, session: str, upload_id: str) -> dict[str, Any]:
        with self.lock, self._db() as db:
            r = self._row(db, session, upload_id)
            if r["deleted_at"] is not None:
                raise UploadError("restore it first")
            if r["status"] in ("ready", "processing"):
                return self._public(r)
            db.execute("UPDATE uploads SET status = 'processing', error = NULL, updated_at = ? WHERE id = ?",
                       (now(), upload_id))
            self._event(db, session, "retry", upload_id)
        return self._process(session, upload_id)
