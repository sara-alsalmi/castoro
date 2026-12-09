"""One evaluator for V4 and V5 graphs.

V5 exports (graphs/graph_json/<stem>.json) are converted to the Graph Builder format and scored with
graph.evaluation.evaluate_graph, the same function that reproduces the recorded V4 pooled values.
The conversion never reads ground truth. Equipment connectivity remains PENDING (eval_v4.py missing).
"""
from __future__ import annotations

import math

from verified_eval import evaluate_drawing, pool_report

DEFAULT_HALF = 20.0  # px, used only when a V5 node has no finite size (recorded in the output)


def v5_to_builder(v5):
    nodes, dropped, defaulted = [], 0, 0
    for n in v5["nodes"]:
        cls = n.get("class")
        c = n["coordinates"]
        x, y = c.get("x"), c.get("y")
        if x is None or y is None or not (math.isfinite(x) and math.isfinite(y)):
            dropped += 1
            continue
        if n.get("is_equipment") or cls in ("instrumentation", "arrow"):
            w, h = n["size"].get("w"), n["size"].get("h")
            if w is None or h is None or not (math.isfinite(w) and math.isfinite(h)):
                w = h = 2 * DEFAULT_HALF
                defaulted += 1
            box = [x - w / 2, y - h / 2, x + w / 2, y + h / 2]
            nodes.append({"id": n["id"], "kind": "equipment", "symbol_class": cls, "box": box,
                          "score": n.get("detection_confidence")})
        elif cls == "connector":
            nodes.append({"id": n["id"], "kind": "junction", "x": x, "y": y})
        elif cls == "crossing":
            nodes.append({"id": n["id"], "kind": "crossing", "x": x, "y": y})
        else:
            dropped += 1
    keep = {n["id"] for n in nodes}
    semantic = []
    for link in v5.get("equipment_links", []):
        if link.get("status") == "connected" and link["source"] in keep and link["target"] in keep:
            semantic.append({"source": link["source"], "target": link["target"], "network": "solid"})
    return {"nodes": nodes, "edges": [], "semantic_edges": semantic,
            "ground_truth_used_for_build": False,
            "conversion": {"dropped_nodes": dropped, "defaulted_sizes": defaulted,
                           "uncertain_links_excluded": sum(1 for l in v5.get("equipment_links", [])
                                                          if l.get("status") != "connected")}}


def evaluate_v5_export(graph_json_dir, reference_dir, stems):
    from pathlib import Path
    import json
    from v4_adapter import reference_path
    per = {}
    for stem in stems:
        g = json.loads((Path(graph_json_dir) / f"{stem}.json").read_text(encoding="utf-8"))
        per[stem] = evaluate_drawing(v5_to_builder(g), reference_path(reference_dir, stem))
    return per, pool_report(list(per.values()))
