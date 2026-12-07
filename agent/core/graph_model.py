"""Graph access: load, index, tag matching, provenance rules.

Provenance rule (CLAUDE.md + agent spec): a value is usable by a check only if it is not None and its
source is not 'assumption' or 'unknown'. Pixel polylines are never a length.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

UNUSABLE_SOURCES = {"assumption", "unknown"}
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

TYPE_WORDS = {
    "pump": "pump", "valve": "valve", "instrument": "instrument", "tank": "tank", "vessel": "vessel",
    "heat_exchanger": "heat exchanger", "equipment": "equipment", "inlet_outlet": "off-page connector",
    "junction": "tee", "boundary": "line end", "fitting": "fitting",
}


def load_graph(path: Path | str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm_tag(s: str) -> str:
    """Tag key for matching: upper case, Arabic digits -> Latin, no spaces/hyphens/underscores/dots."""
    return re.sub(r"[\s\-_./]+", "", s.translate(AR_DIGITS)).upper()


def usable(prop: Optional[dict]) -> bool:
    return bool(prop) and prop.get("value") is not None and prop.get("source") not in UNUSABLE_SOURCES


@dataclass
class TagMatch:
    exact: list[str]
    suggestions: list[tuple[str, str]]  # (tag text, node id)


class GraphIndex:
    """Read-only index over a graph dict (rebuild after patching)."""

    def __init__(self, graph: dict):
        self.graph = graph
        self.nodes: dict[str, dict] = {n["id"]: n for n in graph["nodes"]}
        self.node_pos: dict[str, int] = {n["id"]: i for i, n in enumerate(graph["nodes"])}
        self.edges: dict[str, dict] = {e["id"]: e for e in graph["edges"]}
        self.edge_pos: dict[str, int] = {e["id"]: i for i, e in enumerate(graph["edges"])}
        self.adj: dict[str, list[dict]] = {nid: [] for nid in self.nodes}
        for e in graph["edges"]:
            self.adj.setdefault(e["from"], []).append(e)
            self.adj.setdefault(e["to"], []).append(e)
        self.by_tag: dict[str, list[str]] = {}
        for n in graph["nodes"]:
            t = n["tag"].get("value")
            if t:
                self.by_tag.setdefault(norm_tag(str(t)), []).append(n["id"])

    # ------------------------------------------------------------------ basics
    @property
    def sheet_id(self) -> str:
        return self.graph["sheet"]["id"]

    def node_type(self, nid: str) -> str:
        return self.nodes[nid]["type"]

    def subtype(self, nid: str) -> str:
        v = self.nodes[nid]["subtype"].get("value")
        return str(v) if v is not None else "unknown"

    def subtype_known(self, nid: str) -> bool:
        p = self.nodes[nid]["subtype"]
        return usable(p) and p.get("value") != "unknown"

    def tag(self, nid: str) -> Optional[str]:
        t = self.nodes[nid]["tag"].get("value")
        return str(t) if t else None

    def label(self, nid: str) -> str:
        """Human label shown to the engineer: the tag if present, else '<subtype> <type>'.
        Internal node ids are never shown (they stay in the log)."""
        t = self.tag(nid)
        if t:
            return t
        typ = TYPE_WORDS.get(self.node_type(nid), self.node_type(nid))
        st = self.subtype(nid)
        st = "" if st in ("unknown", "tee", "open_end", "off_page", "section_cut") else st.replace("_", " ") + " "
        return f"{st}{typ}".strip()

    def is_process(self, e: dict) -> bool:
        return e["kind"] == "pipe" and e["props"]["role"]["value"] == "process"

    def process_edges(self, nid: str) -> list[dict]:
        return [e for e in self.adj.get(nid, []) if self.is_process(e)]

    def tap_edges(self, nid: str) -> list[dict]:
        return [e for e in self.adj.get(nid, []) if not self.is_process(e)]

    def other(self, e: dict, nid: str) -> str:
        return e["to"] if e["from"] == nid else e["from"]

    def port_of(self, e: dict, nid: str) -> str:
        return e["to_port"] if e["to"] == nid else e["from_port"]

    def port_role(self, nid: str, port_id: str) -> str:
        for p in self.nodes[nid]["ports"]:
            if p["id"] == port_id:
                return str(p["role"].get("value"))
        return "unknown"

    def ports_with_role(self, nid: str, role: str) -> list[str]:
        return [p["id"] for p in self.nodes[nid]["ports"] if p["role"].get("value") == role]

    def state(self, nid: str) -> Optional[str]:
        """Valve/pump state only if it does not rest on an assumption."""
        p = self.nodes[nid]["state"]
        return str(p["value"]) if usable(p) else None

    def node_prop(self, nid: str, key: str) -> Optional[dict]:
        return self.nodes[nid]["props"].get(key)

    def edge_prop(self, eid: str, key: str) -> Optional[dict]:
        return self.edges[eid]["props"].get(key)

    def tags(self) -> list[tuple[str, str]]:
        return [(self.tag(n) or "", n) for n in self.nodes if self.tag(n)]

    # ------------------------------------------------------------------ tag matching
    def find(self, text: str, prefer_types: Iterable[str] = ()) -> TagMatch:
        """Exact match on tag (ignoring space/hyphen/case) or node id; else close suggestions."""
        key = norm_tag(text)
        exact = list(self.by_tag.get(key, []))
        if not exact and text.strip() in self.nodes:
            exact = [text.strip()]
        prefer = list(prefer_types)
        if exact and prefer:
            pref = [n for n in exact if self.node_type(n) in prefer]
            exact = pref or exact
        if exact:
            return TagMatch(exact, [])
        cands = {norm_tag(t): (t, n) for t, n in self.tags()}
        close = difflib.get_close_matches(key, list(cands), n=3, cutoff=0.75)
        return TagMatch([], [cands[c] for c in close])

    def find_in_text(self, text: str, prefer_types: Iterable[str] = ()) -> TagMatch:
        """Longest tag or node id that occurs in a free-text request."""
        ntext = norm_tag(text)
        hits = sorted({k for k in self.by_tag if k and k in ntext}, key=len, reverse=True)
        if hits:
            return self.find(hits[0], prefer_types)
        for tok in re.findall(r"[A-Za-z_/]+\d+", text):
            if tok in self.nodes:
                return TagMatch([tok], [])
        # suggestions from tag-like tokens (letters + digits)
        best: list[tuple[str, str]] = []
        for tok in re.findall(r"[A-Za-z][A-Za-z\- ]{0,10}\d[\dA-Za-z\-]*", text.translate(AR_DIGITS)):
            words = tok.split()
            for i in range(len(words)):              # 'close MOV 2112' -> also try 'MOV 2112', '2112'
                for s in self.find(" ".join(words[i:]), prefer_types).suggestions:
                    if s not in best:
                        best.append(s)
        return TagMatch([], best[:3])


def jsonable(x: Any) -> Any:
    return json.loads(json.dumps(x))
