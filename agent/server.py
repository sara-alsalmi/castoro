"""Local HTTP bridge between the viewer's Súndoq chat panel and the MOC agent.

  python -m agent.server                 (Claude if ANTHROPIC_API_KEY is set, else offline)
  python -m agent.server --offline       (rule-based, no API calls)

Listens on 127.0.0.1 only. One Orchestrator per sheet, created on first use from
simulation/data/graphs/<sheet_id>.json; all sheets share the output folder (CR numbering is global).

  GET  /api/agent/health  -> {"ok": true, "mode": "claude" | "offline", "model": str | null}
  GET  /api/agent/suggest?sheet_id=...&lang=en|ar  -> {"suggestions": [str, ...]} (example requests built
                          from that sheet, in that language)
  POST /api/agent/chat    {"sheet_id": "<graph file stem>", "message": "...", "lang": "en" | "ar", "context": {...}}
                          -> {"text", "cr_id", "state", "card", "fields", "mode", "area", "graph_updated"};
                          "area" = graph ids of the open CR's affected area and changed items (3D highlight),
                          "graph_updated" = an approval wrote a new graph version (the twin reloads it)
                          "lang" sets the reply language for that turn; "card" is the CR's current card (also when
                          the reply itself shows none, e.g. once it is complete); "fields" gives the card's display labels
                          (short and long, English and Arabic) per field id. Display only: answers and commands
                          are the same in both languages.
                          Also "details" (long part, collapsed in the panel), "stage" (quick | deep), "low_confidence"
                          (items of the area still to review), "values_used" (S1.. stored / reference values),
                          "demo_available" (sheet has illustrative demo data).
  GET  /api/agent/plant?sheet_id=...&lang=..  -> {"plant", "fields", "filled", "total"}: plant data form (the values
                          the core checks need, once per sheet; each field has "stored" or null)
  POST /api/agent/plant   {"sheet_id", "lang", "answers": {field_id: text}} -> the form plus "saved", "errors"
  POST /api/agent/reset   {"sheet_id": "open100_7"} -> forget the chat for that sheet (logs stay on disk)
  GET  /api/agent/graph?sheet_id=...  -> {"graph", "version", "thresholds"}: the graph the agent works on (latest
                          non-demo version under outputs/agent/graphs, review fixes included; else the original)
  POST /api/agent/review  {"sheet_id", "fixes": [{"kind", "id", "field", "action": "correct"|"fix"|"undo", "value"}]}
                          -> {"ok", "version", "entries", "graph", "low_count"}: drawing Review mode; each action is
                          logged (who, when, old, new) and written as a new graph version, never over the original.

Uploaded drawings (history per browser session, header X-Castoro-Session or ?s= for the file):
  GET  /api/agent/uploads[?deleted=1]           -> {"uploads": [...]} newest first (deleted=1: the deleted ones)
  POST /api/agent/uploads?name=<file name>      raw PNG/JPEG/PDF body -> {"upload": {...}} (status ready | failed)
  GET  /api/agent/uploads/<id>                  -> {"upload": {...}}
  GET  /api/agent/uploads/<id>/file             -> the stored original
  POST /api/agent/uploads/<id>/rename {"name"} | /delete | /restore | /retry  -> {"upload": {...}}
  Delete is soft (hidden, kept on disk, restorable).

Test fixtures (agent/tests/fixtures/fixture_*.json) are served for their exact id only; they are never listed.
"""
from __future__ import annotations

import argparse
import collections
import fnmatch
import json
import os
import logging
import re
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs

from .core import short as short_text
from .core.labels import CHOICES_AR, SHORT, VALVE_AR, item_ar
from .core.orchestrator import REPO, Orchestrator
from .settings import Settings, load_settings
from .store import MAX_UPLOAD, UploadError, UploadStore, valid_session

log = logging.getLogger("agent.server")

GRAPHS_DIR = REPO / "simulation" / "data" / "graphs"
FIXTURES_DIR = REPO / "agent" / "tests" / "fixtures"
DEMO_DIR = REPO / "simulation" / "demo"           # demo drawings + their readings: open at once, per visitor
SHEET_INDEX = REPO / "simulation" / "viewer" / "public" / "graphs" / "index.json"
UPLOAD_ROUTE = re.compile(r"^/api/agent/uploads(?:/(up_[0-9a-f]{16})(?:/(file|rename|delete|restore|retry))?)?$")
SHEET_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
MAX_BODY = 64 * 1024
MAX_MESSAGE = 8000
LANGS = ("en", "ar")


# ----------------------------------------------------------------------------- public deployment
# All of these are off by default (local use). The hosted API sets them in its environment:
#   CASTORO_ALLOWED_ORIGINS  comma-separated site origins allowed to call the API (fnmatch patterns,
#                            e.g. "https://castoro.vercel.app,https://castoro-*.vercel.app")
#   CASTORO_CHAT_PER_HOUR    agent requests (chat, normalize, transcribe) per visitor per hour; 0 = no limit
#   CASTORO_UPLOADS_PER_HOUR drawings uploaded per visitor per hour; 0 = no limit
#   CASTORO_TRUST_PROXY      1 = the visitor address is the first X-Forwarded-For entry (behind a proxy)
def _origins() -> list[str]:
    return [o.strip().rstrip("/") for o in os.environ.get("CASTORO_ALLOWED_ORIGINS", "").split(",") if o.strip()]


def _per_hour(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name, "0")))
    except ValueError:
        return 0


class RateLimit:
    """At most `limit` hits per key in a sliding hour (in memory: one server process)."""

    def __init__(self, limit: int, window_s: float = 3600.0):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, collections.deque] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        with self.lock:
            q = self.hits.setdefault(key, collections.deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self.hits) > 20000:                       # forget idle visitors
                for k in [k for k, v in self.hits.items() if not v]:
                    del self.hits[k]
            return True

def thresholds() -> dict[str, float]:
    from .core import triggers

    c = triggers.config()["confidence"]
    return {"review_below": float(c["review_below"]), "needs_review_below": float(c["needs_review_below"])}


def field_labels(card: Optional[dict]) -> dict[str, dict[str, Any]]:
    """Display labels per field id for the viewer's card form."""
    from .core.requirements import FIELDS

    out: dict[str, dict[str, Any]] = {}
    for f in (card or {}).get("fields", []):
        fd = FIELDS.get(f["field"])
        short = SHORT.get(f["field"], (f["label"], f["label"]))
        out[f["field_id"]] = {
            "short_en": short[0], "short_ar": short[1],
            "label_en": fd.label_en if fd else f["label"], "label_ar": fd.label_ar if fd else f["label"],
            "item_en": f["item_tag"], "item_ar": item_ar(f["item_tag"]),
            "choices_ar": {c: CHOICES_AR.get(c, c) for c in (f["choices"] or [])},
        }
    return out


class AgentService:
    """Holds one Orchestrator per sheet. Calls are serialised (one lock): the agent is single-user."""

    def __init__(self, out_dir: Path, settings: Settings, offline: bool, graphs_dir: Path = GRAPHS_DIR,
                 engineer: str = "engineer", fixtures_dir: Path = FIXTURES_DIR, fake_stt: Optional[str] = None,
                 sheet_index: Path = SHEET_INDEX):
        self.out_dir = Path(out_dir)
        self.fixtures_dir = Path(fixtures_dir)
        self.settings = settings
        self.graphs_dir = Path(graphs_dir)
        self.engineer = engineer
        self.lock = threading.Lock()
        self.sessions: dict[str, Orchestrator] = {}
        from .store.recognition import make_runner

        self.uploads = UploadStore(self.out_dir, sheet_index=sheet_index, versions_dir=self.out_dir / "graphs",
                                   run_models=make_runner(self.out_dir / "recognition"), background=True,
                                   demo_dir=DEMO_DIR)
        self.llm = None
        from .speech.service import make_transcriber

        self.stt = make_transcriber(settings, fake_stt)
        if not offline and settings.has_key:
            from .llm.anthropic_client import AnthropicClient, LLMUnavailable

            try:
                self.llm = AnthropicClient(settings)
            except LLMUnavailable as exc:
                log.warning("Claude not available (%s): offline mode", exc)

    @property
    def mode(self) -> str:
        return "claude" if self.llm is not None else "offline"

    def health(self) -> dict[str, Any]:
        return {"ok": True, "mode": self.mode, "model": self.settings.model if self.llm else None,
                "thresholds": thresholds(), "stt": self.stt.name}

    def transcribe(self, sheet_id: str, audio: bytes, content_type: str, lang: Optional[str]) -> dict[str, Any]:
        from .speech.service import prepare

        raw = self.stt.transcribe(audio, content_type, lang)
        with self.lock:
            gi = self.session(sheet_id).base_gi
        return {**prepare(raw, gi), "backend": self.stt.name}

    def normalize(self, sheet_id: str, text: str) -> dict[str, Any]:
        from .speech.service import prepare

        with self.lock:
            gi = self.session(sheet_id).base_gi
        return prepare(text, gi)

    def graph_path(self, sheet_id: str) -> Optional[Path]:
        if not SHEET_ID.match(sheet_id or ""):
            return None
        if sheet_id.startswith("up_"):              # a drawing recognised from an upload
            return self.uploads.graph_file(sheet_id)
        folder = self.fixtures_dir if sheet_id.startswith("fixture_") else self.graphs_dir
        p = folder / f"{sheet_id}.json"
        return p if p.is_file() else None

    def session(self, sheet_id: str) -> Orchestrator:
        o = self.sessions.get(sheet_id)
        if o is None:
            path = self.graph_path(sheet_id)
            if path is None:
                raise KeyError(sheet_id)
            o = Orchestrator(path, self.out_dir, llm=self.llm, language=self.settings.language,
                             engineer=self.engineer)
            self.sessions[sheet_id] = o
        return o

    def suggestions(self, sheet_id: str, lang: str = "en") -> list[str]:
        """Example requests for this sheet, built from its own graph (never hard-coded tags). An item is
        named by its tag; without one by its type and id ('gate valve (<id>)')."""
        ar = lang == "ar"
        with self.lock:
            gi = self.session(sheet_id).base_gi

        def ref(nid: str) -> tuple[int, str]:
            tag = gi.tag(nid)
            if tag and len(gi.by_tag.get(re.sub(r"[\s\-_./]+", "", tag.upper()), [])) <= 2:
                return 0, tag                       # tagged items first (a valve may share its tag with a bubble)
            n = gi.nodes[nid]
            sub = (n.get("subtype") or {}).get("value")
            if n["type"] == "valve":
                kind = VALVE_AR.get(sub, "صمام") if ar else (f"{sub} valve" if sub and sub not in ("other", "unknown") else "valve")
            else:
                kind = "مضخة" if ar else "pump"
            return 1, f"{kind} ({nid})"

        pumps = sorted(ref(nid) for nid, n in gi.nodes.items()
                       if n["type"] == "pump" and gi.ports_with_role(nid, "discharge") and gi.process_edges(nid))
        valves = sorted((((n.get("subtype") or {}).get("value") == "check",) + ref(nid))
                        for nid, n in gi.nodes.items() if n["type"] == "valve" and gi.process_edges(nid))
        out: list[str] = []
        if pumps:
            p = pumps[0][1]
            out.append(f"قلل خط الطرد للمضخة {p} من 6 in إلى 4 in" if ar
                       else f"Reduce the discharge line of {p} from 6 in to 4 in")
        if valves:
            v = valves[0][2]
            out.append(f"أغلق {v}" if ar else f"Close {v}")
            out.append(f"استبدل {v} بمثيل مطابق: نفس النوع والقطر والفئة والمواد ووضع الصمام عند العطل" if ar
                       else f"Replace {v} like for like, same type, size, pressure class, materials and fail position")
        return out

    def chat(self, sheet_id: str, message: str, lang: Optional[str] = None) -> dict[str, Any]:
        with self.lock:
            o = self.session(sheet_id)
            # the panel's language sets the reply language of this turn; without one, the settings decide
            o.language = lang if lang in LANGS else self.settings.language
            r = o.handle(message)
            card = r.card
            if card is None and r.cr_id and r.cr_id in o.crs and r.state != "REJECTED":
                cr = o.crs[r.cr_id]                 # the CR's latest card, so the panel can mark it complete
                card = cr.card or (cr.cards[-1] if cr.cards else None)
            cr = o.crs.get(r.cr_id) if r.cr_id else None
            data = r.data or {}
            return {"text": r.text, "cr_id": r.cr_id, "state": r.state, "card": card, "fields": field_labels(card),
                    "mode": self.mode, "details": r.details or "",
                    "stage": (card or {}).get("stage") or (cr.stage if cr else None),
                    "low_confidence": data.get("low_confidence", []),
                    "values_used": data.get("values_used", []),
                    "demo_available": o.demo is not None, "extra": r.extra or {}, "llm": data.get("llm"),
                    "area": area_ids(cr) if cr and r.state not in ("APPROVED", "REJECTED") else None,
                    "graph_updated": r.state == "APPROVED",
                    "decision": decision_summary(cr, f"{r.cr_id}.md") if cr else None}

    def graph(self, sheet_id: str) -> dict[str, Any]:
        with self.lock:
            g, version = self.session(sheet_id).latest_graph()
        return {"graph": g, "version": version, "thresholds": thresholds()}

    def plant_form(self, sheet_id: str, lang: str) -> dict[str, Any]:
        """Plant data form of the sheet: fields the core checks need, with the stored value of each."""
        from .core import plantform

        with self.lock:
            o = self.session(sheet_id)
            return plantform.form(o.base_gi, o.plant, lang)

    def plant_save(self, sheet_id: str, answers: dict[str, Any], lang: str) -> dict[str, Any]:
        from .core import plantform

        with self.lock:
            o = self.session(sheet_id)
            return plantform.save(o.base_gi, o.plant, answers, lang)

    def compare(self, sheet_id: str, cr_id: str) -> Optional[dict[str, Any]]:
        """The graph before and after one change request (the Before / After switch of the twin)."""
        with self.lock:
            cr = self.session(sheet_id).crs.get(cr_id)
            if cr is None:
                return None
            return {"cr": cr.id, "state": cr.state, "before": cr.sandbox.base, "after": cr.sandbox.graph}

    def report(self, cr_id: str) -> Optional[str]:
        """Markdown screening report of one change request, or None (id validated: no path from the client)."""
        if not re.fullmatch(r"CR-\d{1,6}", cr_id):
            return None
        p = self.out_dir / "reports" / f"{cr_id}.md"
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def review(self, sheet_id: str, fixes: list[dict]) -> dict[str, Any]:
        with self.lock:
            return self.session(sheet_id).review(fixes, self.engineer)

    def reset(self, sheet_id: str) -> None:
        with self.lock:
            self.sessions.pop(sheet_id, None)


def area_ids(cr: Any) -> Optional[dict[str, list[str]]]:
    """Graph ids of an open change request for the 3D twin: the affected area and the changed items (seeds)."""
    a = getattr(cr, "area", None)
    plan = getattr(cr, "plan", None)
    if not a or plan is None:
        return None
    lang = getattr(cr, "lang", "en")
    rows = list(getattr(cr, "results", []) or []) + list(getattr(cr, "whatif", []) or [])
    results = [{**row, "nodes": r.get("nodes", []), "edges": r.get("edges", [])}
               for row, r in zip(short_text.check_rows(rows, lang), rows)]
    return {"nodes": list(a.get("nodes", [])), "edges": list(a.get("edges", [])),
            "changed_nodes": list(getattr(plan, "seeds", []) or []), "changed_edges": list(getattr(plan, "seed_edges", []) or []),
            "results": results}


STATE_AR = {"open": "مفتوح", "closed": "مغلق"}


def decision_summary(cr: Any, rel_report: str) -> Optional[dict[str, Any]]:
    """What the twin shows after a decision: the change as before -> after, and where the report is."""
    if cr is None or cr.state not in ("APPROVED", "REJECTED"):
        return None
    w, ar = cr.plan.words, cr.lang == "ar"
    a = w.get("action")
    if a == "resize_line":
        from .core.render import _line_ar
        item = _line_ar(w["line"]) if ar else w["line"]
        frm, to = (w.get("stated_from") or w["from"].split(" (")[0]), w["to"]
    elif a in ("close_valve", "open_valve"):
        item = w["valve"]
        frm, to = w["from"].split(" (")[0], w["to"]
        if ar:
            frm, to = STATE_AR.get(frm, frm), STATE_AR.get(to, to)
    else:
        item = w.get("item", "")
        frm, to = ("القطعة الحالية", "بديل مطابق") if ar else ("existing item", "identical replacement")
    ids = area_ids(cr) or {}
    uniq = lambda xs: list(dict.fromkeys(xs))  # noqa: E731  (a node can be listed by two ops)
    return {"cr": cr.id, "decision": cr.state.lower(), "item": item, "from": frm, "to": to,
            "changed_nodes": uniq(ids.get("changed_nodes", [])), "changed_edges": uniq(ids.get("changed_edges", [])),
            "demo": bool(getattr(cr, "demo_used", False)), "report": rel_report}


def make_handler(service: AgentService) -> type[BaseHTTPRequestHandler]:
    origins = _origins()
    trust_proxy = os.environ.get("CASTORO_TRUST_PROXY") == "1"
    chat_limit = RateLimit(_per_hour("CASTORO_CHAT_PER_HOUR"))
    upload_limit = RateLimit(_per_hour("CASTORO_UPLOADS_PER_HOUR"))

    class Handler(BaseHTTPRequestHandler):
        server_version = "TakweenAgent/1"

        def _origin_ok(self) -> Optional[str]:
            o = (self.headers.get("Origin") or "").rstrip("/")
            return o if o and any(fnmatch.fnmatchcase(o, p) for p in origins) else None

        def end_headers(self) -> None:
            o = self._origin_ok()
            if o:
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Vary", "Origin")
            super().end_headers()

        def do_OPTIONS(self) -> None:  # noqa: N802  (CORS preflight)
            self.send_response(HTTPStatus.NO_CONTENT if self._origin_ok() else HTTPStatus.FORBIDDEN)
            if self._origin_ok():
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Castoro-Session")
                self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _visitor(self) -> str:
            if trust_proxy:
                fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
                if fwd:
                    return fwd
            return self.client_address[0]

        def _limited(self, limit: RateLimit) -> bool:
            if limit.allow(self._visitor()):
                return False
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "rate_limited",
                       "message": "Too many requests from this device; please try again later."})
            return True

        def log_message(self, fmt: str, *args: Any) -> None:  # route to logging, not stderr spam
            log.info("%s - " + fmt, self.address_string(), *args)

        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> Optional[dict[str, Any]]:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                return None
            try:
                body = json.loads(self.rfile.read(n).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return body if isinstance(body, dict) else None

        def do_GET(self) -> None:  # noqa: N802
            route, _, query = self.path.partition("?")
            if UPLOAD_ROUTE.match(route):
                self._uploads("GET", route, parse_qs(query))
                return
            if route == "/api/agent/health":
                self._send(HTTPStatus.OK, service.health())
            elif route == "/api/agent/suggest":
                q = parse_qs(query)
                sheet = q.get("sheet_id", [""])[0]
                lang = q.get("lang", ["en"])[0]
                if service.graph_path(sheet) is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": f"no graph for sheet '{sheet}'"})
                else:
                    self._send(HTTPStatus.OK, {"suggestions": service.suggestions(sheet, lang if lang in LANGS else "en")})
            elif route == "/api/agent/report":
                cr = parse_qs(query).get("cr", [""])[0]
                text = service.report(cr)
                if text is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "no report"})
                else:
                    self._send(HTTPStatus.OK, {"cr": cr, "text": text})
            elif route == "/api/agent/compare":
                q = parse_qs(query)
                sheet, cr_id = q.get("sheet_id", [""])[0], q.get("cr", [""])[0]
                body = (service.compare(sheet, cr_id) if service.graph_path(sheet) is not None
                        and re.fullmatch(r"CR-\d{1,6}", cr_id) else None)
                if body is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "no such change request"})
                else:
                    self._send(HTTPStatus.OK, body)
            elif route == "/api/agent/plant":
                q = parse_qs(query)
                sheet, lang = q.get("sheet_id", [""])[0], q.get("lang", ["en"])[0]
                if service.graph_path(sheet) is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": f"no graph for sheet '{sheet}'"})
                else:
                    self._send(HTTPStatus.OK, service.plant_form(sheet, lang if lang in LANGS else "en"))
            elif route == "/api/agent/graph":
                sheet = parse_qs(query).get("sheet_id", [""])[0]
                if service.graph_path(sheet) is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": f"no graph for sheet '{sheet}'"})
                else:
                    self._send(HTTPStatus.OK, service.graph(sheet))
            else:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            route, _, query = self.path.partition("?")
            if route in ("/api/agent/transcribe", "/api/agent/chat", "/api/agent/normalize") and self._limited(chat_limit):
                return
            if route == "/api/agent/transcribe":
                self._transcribe(parse_qs(query))
                return
            if UPLOAD_ROUTE.match(route):
                if route == "/api/agent/uploads" and self._limited(upload_limit):
                    return
                self._uploads("POST", route, parse_qs(query))
                return
            if route not in ("/api/agent/chat", "/api/agent/reset", "/api/agent/review", "/api/agent/normalize",
                             "/api/agent/plant"):
                self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            body = self._body()
            if body is None:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "expected a JSON object"})
                return
            sheet = str(body.get("sheet_id") or "")
            if service.graph_path(sheet) is None:
                self._send(HTTPStatus.NOT_FOUND, {"error": f"no graph for sheet '{sheet}'"})
                return
            if route == "/api/agent/normalize":
                text = body.get("text")
                if not isinstance(text, str) or len(text) > MAX_MESSAGE:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "text must be a string"})
                else:
                    self._send(HTTPStatus.OK, service.normalize(sheet, text))
                return
            if route == "/api/agent/plant":
                answers = body.get("answers")
                lang = body.get("lang")
                if not isinstance(answers, dict) or len(answers) > 500 or                         not all(isinstance(v, (str, int, float)) and len(str(v)) <= 500 for v in answers.values()):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "answers must be an object of short values"})
                else:
                    self._send(HTTPStatus.OK, service.plant_save(sheet, answers, lang if lang in LANGS else "en"))
                return
            if route == "/api/agent/reset":
                service.reset(sheet)
                self._send(HTTPStatus.OK, {"ok": True})
                return
            if route == "/api/agent/review":
                from .core.review import ReviewError

                fixes = body.get("fixes")
                if not isinstance(fixes, list) or not fixes or len(fixes) > 200 or not all(isinstance(f, dict) for f in fixes):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "fixes must be a non-empty list"})
                    return
                try:
                    self._send(HTTPStatus.OK, service.review(sheet, fixes))
                except ReviewError as exc:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception:
                    log.exception("review failed")
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "review failed; see the server log"})
                return
            msg = body.get("message")
            if not isinstance(msg, str) or not msg.strip() or len(msg) > MAX_MESSAGE:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "message must be non-empty text"})
                return
            try:
                lang = body.get("lang")
                self._send(HTTPStatus.OK, service.chat(sheet, msg, lang if lang in LANGS else None))
            except Exception:  # keep the server up; details go to the log (never the key)
                log.exception("chat failed")
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "the agent failed on this message; see the server log"})

        def _send_file(self, data: bytes, ctype: str, name: str) -> None:
            ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:100] or "drawing"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'inline; filename="{ascii_name}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(data)

        def _uploads(self, method: str, route: str, q: dict[str, list[str]]) -> None:
            """Upload history; every call is scoped to the caller's session id."""
            m = UPLOAD_ROUTE.match(route)
            uid, action = m.group(1), m.group(2)
            session = self.headers.get("X-Castoro-Session") or q.get("s", [""])[0]
            if not valid_session(session):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "missing session id"})
                return
            store = service.uploads
            try:
                if method == "GET":
                    if uid is None:
                        self._send(HTTPStatus.OK, {"uploads": store.list(session, q.get("deleted", ["0"])[0] == "1")})
                    elif action is None:
                        self._send(HTTPStatus.OK, {"upload": store.get(session, uid)})
                    elif action == "file":
                        self._send_file(*store.file(session, uid))
                    else:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})
                    return
                if uid is None:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n <= 0 or n > MAX_UPLOAD:
                        self._send(HTTPStatus.BAD_REQUEST, {"error": "expected a drawing up to 25 MB"})
                        return
                    data = self.rfile.read(n)
                    self._send(HTTPStatus.OK, {"upload": store.add(session, q.get("name", ["drawing"])[0], data)})
                elif action == "rename":
                    body = self._body() or {}
                    self._send(HTTPStatus.OK, {"upload": store.rename(session, uid, str(body.get("name") or ""))})
                elif action in ("delete", "restore", "retry"):
                    self._send(HTTPStatus.OK, {"upload": getattr(store, action)(session, uid)})
                else:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})
            except UploadError as exc:
                code = HTTPStatus.NOT_FOUND if str(exc) in ("unknown upload", "file missing") else HTTPStatus.BAD_REQUEST
                self._send(code, {"error": str(exc)})
            except Exception:
                log.exception("upload request failed")
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "upload failed; see the server log"})

        def _transcribe(self, q: dict[str, list[str]]) -> None:
            """Raw audio body (audio/webm, audio/ogg or audio/wav); ?sheet_id=..&lang=.. ."""
            from .speech.base import SpeechUnavailable
            from .speech.service import MAX_AUDIO, looks_like_audio

            sheet = q.get("sheet_id", [""])[0]
            lang = q.get("lang", [""])[0]
            if service.graph_path(sheet) is None:
                self._send(HTTPStatus.NOT_FOUND, {"error": f"no graph for sheet '{sheet}'"})
                return
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_AUDIO:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "expected a short recording"})
                return
            audio = self.rfile.read(n)
            ctype = self.headers.get("Content-Type") or ""
            if not looks_like_audio(audio, ctype):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "not an audio recording"})
                return
            if service.stt.name == "none":
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "no server speech backend", "backend": "none"})
                return
            try:
                self._send(HTTPStatus.OK, service.transcribe(sheet, audio, ctype, lang if lang in LANGS else None))
            except SpeechUnavailable as exc:
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc), "backend": service.stt.name})
            except Exception:
                log.exception("transcription failed")
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "transcription failed; see the server log"})

    return Handler


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind the same port silently (two agents answering at
    # random): there, a busy port must fail instead.
    allow_reuse_address = os.name != "nt"


def make_server(service: AgentService, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return _Server((host, port), make_handler(service))


def main(argv: Optional[list[str]] = None) -> int:
    for stream_name in ("stdout", "stderr"):
        try:
            getattr(__import__("sys"), stream_name).reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="python -m agent.server", description="TAKWEEN MOC agent - local server for the viewer")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--offline", action="store_true", help="rule-based mode, no API calls")
    ap.add_argument("--out", help="output folder (default outputs/agent)")
    ap.add_argument("--engineer", default="engineer", help="name recorded in the logs")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--fake-stt", metavar="TEXT", help="development/tests only: transcribe every recording as TEXT")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    # metering lines (model, tokens, times; never text, keys or headers) are always in the server log
    logging.getLogger("agent.meter").setLevel(logging.INFO)
    for noisy in ("httpx", "httpcore", "anthropic"):           # these could log request details: keep quiet
        logging.getLogger(noisy).setLevel(logging.WARNING)
    service = AgentService(Path(args.out) if args.out else REPO / "outputs" / "agent", load_settings(),
                           args.offline, engineer=args.engineer, fake_stt=args.fake_stt)
    srv = make_server(service, port=args.port)
    print(f"TAKWEEN MOC agent server on http://127.0.0.1:{args.port} - {service.mode}"
          + (f" ({service.settings.model})" if service.llm else "") + f". Outputs: {service.out_dir}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
