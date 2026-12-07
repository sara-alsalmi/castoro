"""Drawing-reading confidence (Part B): which values the vision / OCR reading is unsure of.

A value is "low" when it carries confidence < review_below (agent/data/triggers.yaml, 0.8) and its source
is not 'engineer' (the engineer confirmed or fixed it in Review mode). Today's sheet graphs carry no
confidence (they come from the dataset reference labels); only the test fixture has values.

Groups (same as the viewer's Review list):
  equipment and valves  node.subtype   (what the detector read the symbol as)
  tags                  node.tag       (OCR)
  connections           edge.props.polyline_px (the detected line between two items)
  line sizes            edge.props.nps
"""
from __future__ import annotations

from typing import Iterable, Optional

from .graph_model import GraphIndex
from . import triggers as trg

GROUPS = {"subtype": "equipment and valves", "tag": "tags", "polyline_px": "connections", "nps": "line sizes"}


def _low(p: Optional[dict], below: float) -> Optional[float]:
    if not p or p.get("source") == "engineer":
        return None
    c = p.get("confidence")
    return float(c) if isinstance(c, (int, float)) and c < below else None


def low_confidence(gi: GraphIndex, node_ids: Iterable[str] = (), edge_ids: Iterable[str] = (),
                   below: Optional[float] = None) -> list[dict]:
    """Rows sorted from the lowest confidence. Node and edge ids are kept for the viewer and the log;
    the text shown to the engineer uses `label` and `read` only."""
    below = float(trg.config()["confidence"]["review_below"]) if below is None else below
    rows: list[dict] = []
    for n in node_ids:
        nd = gi.nodes[n]
        for f in ("subtype", "tag"):
            c = _low(nd.get(f), below)
            if c is not None:
                rows.append({"kind": "node", "id": n, "field": f, "group": GROUPS[f], "label": gi.label(n),
                             "read": str(nd[f].get("value")).replace("_", " "), "confidence": c})
    for e in edge_ids:
        ed = gi.edges[e]
        for f in ("polyline_px", "nps"):
            c = _low(ed["props"].get(f), below)
            if c is not None:
                read = (f"{gi.label(ed['from'])} - {gi.label(ed['to'])}" if f == "polyline_px"
                        else f"{ed['props'][f].get('value')} in")
                rows.append({"kind": "edge", "id": e, "field": f, "group": GROUPS[f],
                             "label": f"line {gi.label(ed['from'])} - {gi.label(ed['to'])}", "read": read,
                             "confidence": c})
    return sorted(rows, key=lambda r: r["confidence"])


def row_text(r: dict, pct: bool = False) -> str:
    """Chat shows no score (it stays in the data, the log and the Sheet info panel)."""
    what = {"subtype": "type", "tag": "tag", "polyline_px": "connection", "nps": "size"}[r["field"]]
    return f"{r['label']} ({what} read as {r['read']}" + (f", {round(r['confidence'] * 100)} %)" if pct else ")")
