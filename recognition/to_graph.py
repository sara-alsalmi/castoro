"""Traced graph (+ text) -> graph.json, with the converter used for the reference graphs.

The converter (simulation/convert/graphml_to_graph.py) marks values that come from its input graph as
source "reference". Here the input graph is a model output, so those become "model", the graph's top-level
source is "predicted", every symbol keeps its detection score as confidence, and every pipe gets the mean
U-Net line probability along its polyline as confidence. These are raw model scores, not calibrated
probabilities; the graph says so in `recognition.confidence_note`.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "simulation" / "convert"))
from graphml_to_graph import convert_graph, prepare_graph  # noqa: E402

log = logging.getLogger("recognition.to_graph")
CONFIDENCE_NOTE = ("Symbol confidence = YOLO score; pipe confidence = mean U-Net line probability along the "
                   "pipe (0 where a gap was bridged). Raw model scores, not calibrated probabilities.")


def load_assumptions() -> dict:
    return yaml.safe_load((ROOT / "simulation" / "data" / "assumptions.yaml").read_text(encoding="utf-8"))


def _relabel_sources(obj):
    """'reference' (came from the input graph) -> 'model' (the input graph is a model output)."""
    if isinstance(obj, dict):
        if obj.get("source") == "reference":
            obj["source"] = "model"
        for v in obj.values():
            _relabel_sources(v)
    elif isinstance(obj, list):
        for v in obj:
            _relabel_sources(v)


def _line_conf(poly, prob: np.ndarray, scale) -> float:
    sx, sy = scale
    h, w = prob.shape
    vals = []
    for (x0, y0), (x1, y1) in zip(poly, poly[1:]):
        n = max(2, int(np.hypot((x1 - x0) * sx, (y1 - y0) * sy) / 2))
        xs = np.clip((np.linspace(x0, x1, n) * sx).astype(int), 0, w - 1)
        ys = np.clip((np.linspace(y0, y1, n) * sy).astype(int), 0, h - 1)
        # the mask is 1-3 px wide: take the best value in a 5 px window across the line
        for x, y in zip(xs, ys):
            vals.append(float(prob[max(0, y - 2):y + 3, max(0, x - 2):x + 3].max()))
    return round(float(np.mean(vals)), 3) if vals else 0.0


def build(traced: nx.Graph, gray: np.ndarray | None, line_prob: np.ndarray, scale, sheet_id: str,
          image_rel: str | None, extra: dict | None = None) -> tuple[dict, dict]:
    scores = {n: d.get("score") for n, d in traced.nodes(data=True)}
    review = {n for n, d in traced.nodes(data=True) if d.get("needs_review")}
    graph, stats = convert_graph(prepare_graph(traced), gray, load_assumptions(), None, None, sheet_id, image_rel)
    _relabel_sources(graph)
    graph["source"] = "predicted"
    for n in graph["nodes"]:
        props = n["props"]
        if "gt_label" in props:
            props["model_label"] = props.pop("gt_label")
        sc = scores.get(n["id"])
        if sc is not None and n["type"] not in ("junction", "boundary"):
            props["model_label"]["confidence"] = round(float(sc), 3)
            props["detection"] = {"value": "yolo", "source": "model", "confidence": round(float(sc), 3)}
            # Review mode and the agent read "what the detector saw" from node.subtype (agent/core/confidence.py)
            sub = n.get("subtype") or {"value": props["model_label"].get("value")}
            n["subtype"] = {**sub, "source": "model", "confidence": round(float(sc), 3), "method": "yolo_detection"}
        if n["id"] in review:
            props["needs_review"] = {"value": True, "source": "rule", "method": "low_confidence_class"}
    for e in graph["edges"]:
        poly = e["props"]["polyline_px"]["value"]
        e["props"]["polyline_px"]["confidence"] = _line_conf(poly, line_prob, scale)
    graph["recognition"] = {"confidence_note": CONFIDENCE_NOTE, **(extra or {})}
    return graph, stats
