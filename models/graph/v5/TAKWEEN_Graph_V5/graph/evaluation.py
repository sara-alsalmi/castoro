"""Ground-truth evaluation. Separate from construction: the builder never imports or reads references.

Reports two semantic metrics so that they cannot be confused:
- conditional: only pairs whose both endpoints were matched to a reference node.
- end_to_end: every predicted and reference pair counts; unmatched nodes create FP and FN.

Also reports node detection, reachability, connected components, isolated equipment,
and flow-direction status. The reference GraphML is opened only after the graph is verified frozen.
Development and held-out status are recorded from --exposure; nothing is inferred.

Reference structure assumptions (verify on drawing 7 before trusting):
- node attributes label, xmin, ymin, xmax, ymax (as used by the existing evaluation cells);
- reference crossings are passed straight through using neighbour centres; if a crossing has
  no usable neighbour geometry, it is a barrier. This is a documented assumption, not a fact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import networkx as nx
import numpy as np
from scipy.optimize import linear_sum_assignment

from .schema import iou

REF_SEMANTIC_HYDRAULIC = {"valve", "pump", "tank", "general", "inlet/outlet", "connector"}
REF_SEMANTIC_ALL = REF_SEMANTIC_HYDRAULIC | {"instrumentation"}
REF_EQUIPMENT = {"valve", "pump", "tank", "general", "inlet/outlet", "instrumentation"}
STRAIGHT_COS = -0.9


def verify_frozen(graph_dir):
    graph_dir = Path(graph_dir)
    recorded = (graph_dir / "graph.sha256").read_text().strip()
    actual = hashlib.sha256((graph_dir / "graph.json").read_bytes()).hexdigest()
    if recorded != actual:
        raise RuntimeError("graph.json differs from graph.sha256: graph changed after freezing; refusing to evaluate")
    return actual


def _metric(tp, npred, nref):
    return dict(tp=int(tp), fp=int(npred - tp), fn=int(nref - tp),
                precision=float(tp / max(1, npred)), recall=float(tp / max(1, nref)),
                f1=float(2 * tp / max(1, npred + nref)))


def _box(attrs):
    try:
        return [float(attrs["xmin"]), float(attrs["ymin"]), float(attrs["xmax"]), float(attrs["ymax"])]
    except (KeyError, TypeError, ValueError):
        return None


def load_reference(path):
    ref = nx.read_graphml(path)
    return nx.Graph(ref) if ref.is_multigraph() else ref.to_undirected()


def pred_items(graph):
    items = []
    for n in graph["nodes"]:
        if n["kind"] == "equipment":
            items.append(dict(id=n["id"], cls=n["symbol_class"], box=n["box"]))
        elif n["kind"] == "junction" and n.get("x") is not None:
            items.append(dict(id=n["id"], cls="connector", xy=[n["x"], n["y"]]))
        elif n["kind"] == "crossing":
            items.append(dict(id=n["id"], cls="crossing", xy=[n["x"], n["y"]]))
    for k, f in enumerate(graph.get("flow_evidence", [])):
        items.append(dict(id=f"ARROW-{k:03d}", cls="arrow", box=f["box"]))
    return items


def detect_metrics(pred, ref_items):
    mapping, pred_cls, matched_cls = {}, {p["id"]: p["cls"] for p in pred}, Counter()
    if pred and ref_items:
        C = np.full((len(pred), len(ref_items)), 1e4)
        for i, p in enumerate(pred):
            for j, r in enumerate(ref_items):
                if p["cls"] != r["cls"]:
                    continue
                if "box" in p:
                    s = iou(p["box"], r["box"])
                    if s >= 0.5:
                        C[i, j] = 1 - s
                else:
                    c = np.array([(r["box"][0] + r["box"][2]) / 2, (r["box"][1] + r["box"][3]) / 2])
                    d = float(np.linalg.norm(np.asarray(p["xy"], float) - c))
                    if d <= 12:
                        C[i, j] = d / 12
        ri, ci = linear_sum_assignment(C)
        for i, j in zip(ri, ci):
            if C[i, j] < 1e4:
                mapping[pred[i]["id"]] = ref_items[j]["id"]
                matched_cls[pred[i]["cls"]] += 1
    classes = sorted({p["cls"] for p in pred} | {r["cls"] for r in ref_items})
    per = {}
    for c in classes:
        npred = sum(1 for p in pred if p["cls"] == c)
        nref = sum(1 for r in ref_items if r["cls"] == c)
        per[c] = _metric(matched_cls[c], npred, nref)
    total = _metric(len(mapping), len(pred), len(ref_items))
    return dict(per_class=per, micro=total), mapping


def _center(attrs):
    b = _box(attrs)
    return None if b is None else np.array([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2])


def _ref_dir(ref, a, b):
    ca, cb = _center(ref.nodes[a]), _center(ref.nodes[b])
    if ca is None or cb is None:
        return None
    v = cb - ca
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else None


def ref_pairs(ref, semantic, blocked):
    out = set()
    for s in ref.nodes:
        if ref.nodes[s].get("label") not in semantic:
            continue
        stack = [(m, s) for m in ref[s] if ref.nodes[m].get("label") not in blocked]
        seen = set()
        while stack:
            node, prev = stack.pop()
            if (node, prev) in seen:
                continue
            seen.add((node, prev))
            if node == s:
                continue
            label = ref.nodes[node].get("label")
            if label in semantic:
                out.add(tuple(sorted((s, node))))
                continue
            if label in blocked:
                continue
            nbrs = [m for m in ref[node] if m != prev]
            if label == "crossing":
                d_in = _ref_dir(ref, node, prev)
                allowed = []
                for m in nbrs:
                    d_out = _ref_dir(ref, node, m)
                    if d_in is not None and d_out is not None and float(d_in @ d_out) <= STRAIGHT_COS:
                        allowed.append(m)
                nbrs = allowed
            stack.extend((m, node) for m in nbrs if ref.nodes[m].get("label") not in blocked)
    return out


def pred_pairs(graph, networks):
    return {tuple(sorted((e["source"], e["target"]))) for e in graph["semantic_edges"] if e["network"] in networks}


def semantic_metrics(pred_set, ref_set, mapping):
    matched_ref = set(mapping.values())

    def mapped(p):
        if p[0] in mapping and p[1] in mapping:
            return tuple(sorted((mapping[p[0]], mapping[p[1]])))
        return None

    mapped_pred = {p: mapped(p) for p in pred_set}
    pc = {m for m in mapped_pred.values() if m is not None}
    rc = {r for r in ref_set if r[0] in matched_ref and r[1] in matched_ref}
    conditional = _metric(len(pc & rc), len(pc), len(rc))

    hit = {m for m in mapped_pred.values() if m is not None and m in ref_set}
    end_to_end = _metric(len(hit), len(pred_set), len(ref_set))
    fp = [p for p, m in mapped_pred.items() if m is None or m not in ref_set]
    fn = [r for r in ref_set if r not in hit]
    return conditional, end_to_end, fp, fn


def evaluate_graph(graph, ref_path, exposure="development_unverified"):
    ref = load_reference(ref_path)
    ref_items = []
    for n, a in ref.nodes(data=True):
        if a.get("label") in (None, "background"):
            continue
        box = _box(a)
        if box is not None:
            ref_items.append(dict(id=n, cls=a["label"], box=box))
    if not ref_items:
        raise ValueError("No labelled reference boxes found. Check GraphML schema.")
    pred = pred_items(graph)
    detection, mapping = detect_metrics(pred, ref_items)

    ref_h = ref_pairs(ref, REF_SEMANTIC_HYDRAULIC, {"instrumentation"})
    ref_a = ref_pairs(ref, REF_SEMANTIC_ALL, set())
    pred_h = pred_pairs(graph, {"solid"})
    instrumentation = {n["id"] for n in graph["nodes"] if n.get("symbol_class") == "instrumentation"}
    pred_h = {p for p in pred_h if instrumentation.isdisjoint(p)}
    pred_a = pred_pairs(graph, {"solid", "non-solid"})
    h_cond, h_e2e, h_fp, h_fn = semantic_metrics(pred_h, ref_h, mapping)
    a_cond, a_e2e, a_fp, a_fn = semantic_metrics(pred_a, ref_a, mapping)

    pred_eq = {n["id"] for n in graph["nodes"] if n["kind"] == "equipment"}
    pred_eq_hyd = {n["id"] for n in graph["nodes"] if n["kind"] == "equipment"
                   and n["symbol_class"] != "instrumentation"}
    touched_pred = {x for p in pred_h for x in p}
    touched_ref = {x for p in ref_h for x in p}
    ref_eq = {n for n, a in ref.nodes(data=True) if a.get("label") in REF_EQUIPMENT and a.get("label") != "instrumentation"}
    isolated_pred = sorted(pred_eq_hyd - touched_pred)
    isolated_ref = sorted(ref_eq - touched_ref)

    pg = nx.Graph()
    pg.add_nodes_from(pred_eq_hyd | touched_pred)
    pg.add_edges_from(pred_h)
    rg = nx.Graph()
    rg.add_nodes_from(ref_eq | touched_ref)
    rg.add_edges_from(ref_h)
    pcomp = {n: i for i, c in enumerate(nx.connected_components(pg)) for n in c}
    rcomp = {n: i for i, c in enumerate(nx.connected_components(rg)) for n in c}
    matched_eq = [a for a in mapping if a in pred_eq_hyd and mapping[a] in ref_eq]
    tp = fp_r = fn_r = 0
    for a, b in ((x, y) for i, x in enumerate(matched_eq) for y in matched_eq[i + 1:]):
        same_p = pcomp.get(a) is not None and pcomp.get(a) == pcomp.get(b)
        same_r = rcomp.get(mapping[a]) is not None and rcomp.get(mapping[a]) == rcomp.get(mapping[b])
        if same_p and same_r:
            tp += 1
        elif same_p:
            fp_r += 1
        elif same_r:
            fn_r += 1
    reach = _metric(tp, tp + fp_r, tp + fn_r)

    return dict(
        exposure=exposure,
        ground_truth_used_for_build=bool(graph.get("ground_truth_used_for_build", False)),
        node_detection=detection,
        semantic_hydraulic=dict(conditional=h_cond, end_to_end=h_e2e),
        semantic_all_networks=dict(conditional=a_cond, end_to_end=a_e2e),
        reachability_matched_equipment=reach,
        components=dict(pred_solid_components=nx.number_connected_components(pg),
                        ref_solid_components=nx.number_connected_components(rg)),
        isolated_equipment=dict(pred=len(isolated_pred), ref=len(isolated_ref),
                                pred_ids=isolated_pred, ref_ids=isolated_ref),
        flow_direction="not_available: reference GraphML carries no flow-direction labels",
        mapped_nodes=len(mapping),
        fp_pairs=[list(p) for p in h_fp],
        fn_pairs=[list(p) for p in h_fn],
        limitations=[
            "Single development drawing unless the manifest lists other independent sheets.",
            "Reference crossing handling uses neighbour geometry (assumption; see module docstring).",
            "Instrumentation is excluded from hydraulic metrics and reported in all-networks metrics.",
        ],
    )


def main():
    ap = argparse.ArgumentParser(description="Evaluate a frozen graph against a PID2Graph GraphML reference.")
    ap.add_argument("--graph-dir", required=True)
    ap.add_argument("--reference", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--exposure", default="development_unverified",
                    help="development_unverified | held_out_against_manifest (set by the person, not inferred)")
    a = ap.parse_args()
    verify_frozen(a.graph_dir)
    graph = json.loads((Path(a.graph_dir) / "graph.json").read_text(encoding="utf-8"))
    result = evaluate_graph(graph, a.reference, a.exposure)
    Path(a.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(dict(semantic_hydraulic=result["semantic_hydraulic"],
                          node_detection=result["node_detection"]["micro"]), indent=2))


if __name__ == "__main__":
    main()
