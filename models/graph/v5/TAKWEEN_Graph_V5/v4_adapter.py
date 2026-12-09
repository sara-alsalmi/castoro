"""Native adapter for Graph Builder V4 exports and PID2Graph GraphML references.

V4 graph.json uses the Graph Builder schema (nodes, edges, semantic_edges, freeze hash).
This adapter checks the schema and freeze status; it does not reinterpret the graph.
"""
from __future__ import annotations

import json
from pathlib import Path

from graph.evaluation import verify_frozen

REQUIRED_TOP = ("nodes", "edges", "semantic_edges", "ground_truth_used_for_build")
# Observed in the 11 V4 development exports (verified): equipment, port, dangling_endpoint, crossing, junction, bend
NODE_KINDS = {"equipment", "port", "dangling_endpoint", "crossing", "junction", "bend"}


class AdapterError(ValueError):
    pass


def validate_v4_graph(graph):
    errors = []
    for key in REQUIRED_TOP:
        if key not in graph:
            errors.append(f"missing top-level key '{key}'")
    if graph.get("ground_truth_used_for_build") is not False:
        errors.append("ground_truth_used_for_build is not false")
    kinds = {n.get("kind") for n in graph.get("nodes", [])}
    unknown = kinds - NODE_KINDS
    if unknown:
        errors.append(f"unknown node kinds: {sorted(unknown)}")
    for e in graph.get("semantic_edges", []):
        if not {"source", "target", "network"} <= set(e):
            errors.append("semantic edge without source/target/network")
            break
    return errors


def load_v4_drawing(graph_dir):
    """Load one V4 export directory after verifying the freeze hash and the schema."""
    graph_dir = Path(graph_dir)
    verify_frozen(graph_dir)
    graph = json.loads((graph_dir / "graph.json").read_text(encoding="utf-8"))
    errors = validate_v4_graph(graph)
    if errors:
        raise AdapterError(f"{graph_dir}: " + "; ".join(errors))
    return graph


def discover_v4_drawings(export_root):
    """Return {stem: graph_dir} for every <stem>/graph/graph.json under export_root."""
    root = Path(export_root)
    out = {}
    for gj in sorted(root.glob("*/graph/graph.json")):
        out[gj.parent.parent.name] = gj.parent
    return out


def reference_path(reference_dir, stem):
    p = Path(reference_dir) / f"{stem}.graphml"
    if not p.exists():
        raise AdapterError(f"reference GraphML missing: {p}")
    return p
