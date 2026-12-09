"""Overlay rendering and an interactive HTML view. Both read only the exported graph dictionary."""
from __future__ import annotations

import json

from PIL import Image, ImageDraw

COLORS = {
    "solid": "#1e293b",
    "signal": "#7c3aed",
    "repaired": "#f97316",
    "conflict": "#dc2626",
    "equipment": "#16a34a",
    "equipment_flag": "#dc2626",
    "isolated": "#dc2626",
    "port": "#2563eb",
    "junction": "#9333ea",
    "crossing": "#ea580c",
    "dangling": "#6b7280",
    "flow": "#eab308",
    "proposal": "#facc15",
    "fp": "#ef4444",
    "fn": "#3b82f6",
}


def render_overlay(graph, out_path, image=None, isolated=(), diff=None):
    """diff: dict(fp=[(x1,y1,x2,y2)], fn=[(x1,y1,x2,y2)]) of predicted-only and reference-only pairs."""
    w, h = graph["size"]
    base = Image.fromarray(image).convert("RGB") if image is not None else Image.new("RGB", (w, h), "white")
    dr = ImageDraw.Draw(base)
    isolated = set(isolated)

    for e in graph["edges"]:
        if e["kind"] == "equipment_port":
            continue
        if e.get("flow_direction") == "conflict":
            color = COLORS["conflict"]
        elif e.get("repaired"):
            color = COLORS["repaired"]
        elif e["network"] == "solid":
            color = COLORS["solid"]
        else:
            color = COLORS["signal"]
        pts = [tuple(p) for p in e["polyline"]]
        if len(pts) >= 2:
            dr.line(pts, fill=color, width=2)

    for n in graph["nodes"]:
        kind = n["kind"]
        if kind == "equipment":
            x1, y1, x2, y2 = n["box"]
            color = COLORS["isolated"] if n["id"] in isolated else (
                COLORS["equipment_flag"] if n.get("needs_review") else COLORS["equipment"])
            dr.rectangle((x1, y1, x2, y2), outline=color, width=3 if n["id"] in isolated else 2)
            dr.text((x1 + 2, y1 + 2), str(n.get("symbol_class", "")), fill="black")
        elif kind == "port":
            x, y = n["x"], n["y"]
            dr.ellipse((x - 4, y - 4, x + 4, y + 4), fill=COLORS["port"])
        elif kind == "junction":
            x, y = n["x"], n["y"]
            dr.ellipse((x - 4, y - 4, x + 4, y + 4), fill=COLORS["junction"])
        elif kind == "crossing":
            x, y = n["x"], n["y"]
            dr.line((x - 5, y - 5, x + 5, y + 5), fill=COLORS["crossing"], width=2)
            dr.line((x - 5, y + 5, x + 5, y - 5), fill=COLORS["crossing"], width=2)
        elif kind == "dangling_endpoint":
            x, y = n["x"], n["y"]
            dr.line((x - 3, y - 3, x + 3, y + 3), fill=COLORS["dangling"], width=2)
            dr.line((x - 3, y + 3, x + 3, y - 3), fill=COLORS["dangling"], width=2)

    for f in graph.get("flow_evidence", []):
        dr.rectangle(tuple(f["box"]), outline=COLORS["flow"], width=2)

    for p in graph.get("gap_proposals", []):
        dr.line([tuple(p["start"]), tuple(p["end"])], fill=COLORS["proposal"], width=2)

    if diff:
        for x1, y1, x2, y2 in diff.get("fp", []):
            dr.line((x1, y1, x2, y2), fill=COLORS["fp"], width=3)
        for x1, y1, x2, y2 in diff.get("fn", []):
            dr.line((x1, y1, x2, y2), fill=COLORS["fn"], width=3)

    legend = ("black/grey pipes: solid | purple: signal | orange: auto gap repair | yellow: proposal | "
              "blue dots: ports | purple dots: junctions | X: crossings | red box: isolated | "
              "red line: FP | blue line: FN")
    dr.rectangle((0, 0, min(w, 900), 14), fill="white")
    dr.text((2, 2), legend[:160], fill="black")
    base.save(out_path)


_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>TAKWEEN graph</title>
<script src="https://cdn.jsdelivr.net/npm/vis-network/standalone/umd/vis-network.min.js"></script>
<style>body{margin:0;font-family:sans-serif} #g{width:100vw;height:100vh;background:#fafafa}</style>
</head><body><div id="g"></div>
<script>
const nodes = new vis.DataSet(__NODES__);
const edges = new vis.DataSet(__EDGES__);
new vis.Network(document.getElementById('g'), {nodes, edges},
  {physics: false, nodes: {shape: 'dot', size: 6}, edges: {smooth: false},
   interaction: {hover: true}});
</script></body></html>
"""


def write_interactive_html(graph, out_path):
    nodes = []
    for n in graph["nodes"]:
        item = dict(id=n["id"], label=n["id"], title=f"{n['kind']} {n.get('symbol_class', '')}".strip())
        if n.get("x") is not None and n.get("y") is not None:
            item["x"], item["y"] = float(n["x"]), float(n["y"])
        nodes.append(item)
    edges = [dict(**{"from": e["source"], "to": e["target"]}, title=f"{e['kind']} {e.get('network', '')}")
             for e in graph["edges"]]
    html = _HTML.replace("__NODES__", json.dumps(nodes)).replace("__EDGES__", json.dumps(edges))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
