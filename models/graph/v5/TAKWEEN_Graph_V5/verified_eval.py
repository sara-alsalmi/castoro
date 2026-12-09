"""Verified metrics for the TAKWEEN Graph Builder exports.

Three metrics are taken from graph/evaluation.py, which was checked against the recorded
Graph Builder V4 pooled results on the 11 development drawings (see tools/repro_eval.py):

  node                  node detection (class-aware one-to-one IoU/centre matching)   REPRODUCED
  reachability          matched-equipment pairs connected in predicted vs reference   REPRODUCED
  edge_full_orig        full-graph semantic pairs (hydraulic end-to-end)              REPRODUCED

Equipment connectivity (equipment-level link F1, recorded V4 140/43/164) is NOT reproduced:
its definition lives in eval_v4.py, which is not available. It is reported as PENDING and
never computed by a substitute definition.

Graph data never reaches the evaluator unless its freeze hash verifies (graph.sha256).
"""
from __future__ import annotations

import json
from pathlib import Path

from graph.evaluation import evaluate_graph, verify_frozen

EQUIPMENT_CONNECTIVITY_STATUS = {
    "status": "PENDING",
    "reason": "Equipment-level link metric is defined in eval_v4.py, which is not available. "
              "Not computed.",
}


def _prf(tp, fp, fn):
    npred, nref = tp + fp, tp + fn
    return dict(tp=tp, fp=fp, fn=fn,
                precision=tp / max(1, npred), recall=tp / max(1, nref),
                f1=2 * tp / max(1, npred + nref))


def load_frozen_graph(graph_dir):
    """Return the graph dict from <graph_dir>/graph.json after the freeze hash is verified."""
    graph_dir = Path(graph_dir)
    verify_frozen(graph_dir)
    return json.loads((graph_dir / "graph.json").read_text(encoding="utf-8"))


def evaluate_drawing(graph, reference_graphml, exposure="development_unverified"):
    """Per-drawing verified metrics. `graph` is the frozen graph dict."""
    res = evaluate_graph(graph, reference_graphml, exposure)
    node = res["node_detection"]["micro"]
    reach = res["reachability_matched_equipment"]
    edge = res["semantic_hydraulic"]["end_to_end"]
    return {
        "exposure": res["exposure"],
        "node": {k: node[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")},
        "node_per_class": res["node_detection"]["per_class"],
        "reachability": {k: reach[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")},
        "edge_full_orig": {k: edge[k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")},
        "equipment_connectivity": dict(EQUIPMENT_CONNECTIVITY_STATUS),
        "semantic_conditional": res["semantic_hydraulic"]["conditional"],
        "components": res["components"],
        "isolated_equipment": {k: res["isolated_equipment"][k] for k in ("pred", "ref")},
    }


def pool_counts(per_drawing, key):
    """Pool tp/fp/fn over drawings and recompute P/R/F1 (the V4 pooling rule)."""
    tp = sum(d[key]["tp"] for d in per_drawing)
    fp = sum(d[key]["fp"] for d in per_drawing)
    fn = sum(d[key]["fn"] for d in per_drawing)
    return _prf(tp, fp, fn)


def pool_report(per_drawing):
    return {k: pool_counts(per_drawing, k) for k in ("node", "reachability", "edge_full_orig")} | {
        "equipment_connectivity": dict(EQUIPMENT_CONNECTIVITY_STATUS)}
