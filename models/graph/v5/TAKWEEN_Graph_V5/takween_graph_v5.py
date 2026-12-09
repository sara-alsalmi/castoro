#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TAKWEEN Graph Builder V5: audit, candidate edges, learned edge selection, global link selection,
freezing, external inference, export and report. Resumable: finished stages are skipped on re-run.

Stages (in order):
  prepare    load V4 graphs and reference graphs (development only), build candidate equipment links and features
  audit      verify V4 metrics against the recorded values, candidate-recall ceiling, schema/class/coordinate checks
  select     out-of-fold (drawing-grouped) comparison of XGBoost and GNN (GATv2, GraphSAGE), fusion, threshold choice
  final_fit  refit the selected models on all development drawings
  dev_export export development graphs from OUT-OF-FOLD scores and report development metrics
  external   freeze, check independence, run inference on external graphs without ground truth, evaluate if annotated
  report     write FINAL_REPORT.md from measured values only

Rules enforced by the code:
  * Ground truth is used only for labels (training) and evaluation, never as inference input.
  * Model selection uses out-of-fold development predictions only; external data is never used for selection.
  * External evaluation refuses to run unless the freeze file matches the current config, code and model files.
  * Metrics that could not be measured are reported as NOT MEASURED, never as zero or as success.
"""

import argparse
import csv
import hashlib
import json
import logging
import math
import pickle
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx
import numpy as np
import yaml
from scipy.spatial import cKDTree
from sklearn.model_selection import KFold

try:
    import cv2
except ImportError:  # overlays and pipe-mask support are skipped without OpenCV
    cv2 = None

log = logging.getLogger("takween_v5")

FEATURE_NAMES = [
    "dist_px", "dist_norm", "abs_sin", "abs_cos", "cls_min", "cls_max", "conf_min", "conf_max",
    "cand_deg_min", "cand_deg_max", "v4_link", "pipe_support", "pipe_avail", "size_ratio",
]
PIPE_COL = FEATURE_NAMES.index("pipe_support")
PIPE_AVAIL_COL = FEATURE_NAMES.index("pipe_avail")


# ----------------------------------------------------------------------------------------------
# Utilities
# ----------------------------------------------------------------------------------------------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_obj(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def save_json(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str, ensure_ascii=False), encoding="utf-8")


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def save_pkl(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump(obj, f)


def load_pkl(path):
    with open(path, "rb") as f:
        return pickle.load(f)


def f1_from(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": int(tp), "fp": int(fp), "fn": int(fn), "precision": p, "recall": r, "f1": f}


def set_prf(pred, ref):
    tp = len(pred & ref)
    return f1_from(tp, len(pred) - tp, len(ref) - tp)


class RunState:
    """Stage status persisted to disk so an interrupted Kaggle session can resume."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data = load_json(self.path) if self.path.exists() else {"stages": {}, "errors": []}

    def done(self, name):
        return self.data["stages"].get(name, {}).get("status") == "done"

    def mark(self, name, status, **info):
        self.data["stages"][name] = {"status": status, "time": time.strftime("%Y-%m-%d %H:%M:%S"), **info}
        self.save()

    def error(self, where, text):
        self.data["errors"].append({"where": where, "error": text[-4000:]})
        self.save()

    def save(self):
        save_json(self.data, self.path)


# ----------------------------------------------------------------------------------------------
# Paths and discovery
# ----------------------------------------------------------------------------------------------
def find_first(roots, pattern):
    for r in roots:
        if Path(r).exists():
            for p in Path(r).rglob(pattern):
                return p
    return None


def resolve_paths(cfg):
    P = dict(cfg["paths"])
    roots = P.get("roots", ["/kaggle/input", "/kaggle/working"])
    if P.get("dev_graph_dir") == "auto":
        hits = []
        for r in roots:
            if Path(r).exists():
                for p in Path(r).rglob("graph.json"):
                    if p.parent.name == "graph":
                        hits.append(p.parent.parent.parent)
        if not hits:
            raise FileNotFoundError("dev_graph_dir: no <stem>/graph/graph.json found under " + str(roots))
        if len(set(hits)) > 1:
            log.warning("dev_graph_dir: several candidates %s; using %s", sorted(set(map(str, hits))), hits[0])
        P["dev_graph_dir"] = str(hits[0])
    if P.get("eval_csv") == "auto":
        hit = find_first(roots, "evaluation_pooled.csv")
        P["eval_csv"] = str(hit) if hit else None
    if P.get("reference_dir") == "auto":
        stems = sorted(d.name for d in Path(P["dev_graph_dir"]).iterdir() if (d / "graph" / "graph.json").exists())
        cands = []
        for r in roots:
            if Path(r).exists():
                for d in Path(r).rglob("*"):
                    if d.is_dir() and re.search(r"(reference|ground|gt)", d.name, re.I):
                        if stems and any((d / f"{s}.json").exists() for s in stems[:3]):
                            cands.append(str(d))
        if len(cands) != 1:
            raise RuntimeError(f"reference_dir: expected exactly one ground-truth folder, found {cands}. "
                               f"Set paths.reference_dir in config.yaml.")
        P["reference_dir"] = cands[0]
    return P


def list_stems(graph_dir):
    graph_dir = Path(graph_dir)
    return sorted(d.name for d in graph_dir.iterdir() if (d / "graph" / "graph.json").exists())


# ----------------------------------------------------------------------------------------------
# Graph adapter (keys are configurable; unknown layouts raise with the keys actually found)
# ----------------------------------------------------------------------------------------------
def first_key(d, keys):
    if not isinstance(d, dict):
        return None
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def node_center(n):
    if "x" in n and "y" in n:
        return float(n["x"]), float(n["y"])
    if "center" in n:
        return float(n["center"][0]), float(n["center"][1])
    if "bbox" in n:
        b = n["bbox"]
        return (float(b[0]) + float(b[2])) / 2.0, (float(b[1]) + float(b[3])) / 2.0
    raise KeyError("node has no x/y, center or bbox; keys=" + str(list(n)))


def node_size(n):
    if "w" in n and "h" in n:
        return float(n["w"]), float(n["h"])
    if "bbox" in n:
        b = n["bbox"]
        return abs(float(b[2]) - float(b[0])), abs(float(b[3]) - float(b[1]))
    return float("nan"), float("nan")


def norm_cls(c):
    return str(c).strip().lower()


def load_graphml_reference(path):
    """PID2Graph GraphML reference -> (nodes, edges, info) in the same format as the JSON adapter.

    Mirrors graph/evaluation.py: nodes with no label or label 'background' are dropped; box
    attributes xmin, ymin, xmax, ymax give the centre and size. Labels are kept as the class.
    """
    import networkx as nx
    g = nx.read_graphml(path)
    nodes, keep = [], set()
    for n, a in g.nodes(data=True):
        lab = a.get("label")
        if lab in (None, "", "background"):
            continue
        try:
            x1, y1 = float(a["xmin"]), float(a["ymin"])
            x2, y2 = float(a["xmax"]), float(a["ymax"])
        except (KeyError, TypeError, ValueError):
            continue
        nodes.append({"id": str(n), "cls": norm_cls(lab), "x": (x1 + x2) / 2, "y": (y1 + y2) / 2,
                      "w": abs(x2 - x1), "h": abs(y2 - y1), "conf": float("nan")})
        keep.add(str(n))
    edges = [(str(u), str(v)) for u, v in g.edges() if str(u) in keep and str(v) in keep]
    info = {"n_nodes_raw": g.number_of_nodes(), "n_nodes": len(nodes), "dropped_nonfinite": 0,
            "duplicate_ids_renamed": 0, "n_edges": len(edges), "top_keys": ["graphml"],
            "node_keys": ["label", "xmin", "ymin", "xmax", "ymax"], "source": "graphml"}
    return nodes, edges, info


V4_NODE_CLASS = {"junction": "connector", "crossing": "crossing"}


def load_v4_native(d, path=""):
    """Native Graph Builder V4 / builder export -> (nodes, edges, info).

    Nodes: equipment (class = symbol_class, centre from box) and junction/crossing points
    (class connector/crossing). bend, port and dangling_endpoint are geometric helpers of V4 and
    are not nodes of this learning task. Edges: V4 semantic_edges (solid network), which are
    already equipment-to-equipment through pass-through nodes, so no pass-through is re-derived.
    """
    nodes, dropped = [], Counter()
    for n in d["nodes"]:
        kind = n.get("kind")
        if kind == "equipment" and n.get("box"):
            x1, y1, x2, y2 = (float(v) for v in n["box"])
            cls, x, y, w, h = norm_cls(n.get("symbol_class")), (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1), abs(y2 - y1)
        elif kind in V4_NODE_CLASS and n.get("x") is not None and n.get("y") is not None:
            cls, x, y, w, h = V4_NODE_CLASS[kind], float(n["x"]), float(n["y"]), float("nan"), float("nan")
        else:
            dropped[str(kind)] += 1
            continue
        nodes.append({"id": str(n["id"]), "cls": cls, "x": x, "y": y, "w": w, "h": h,
                      "conf": float(n["score"]) if n.get("score") is not None else float("nan")})
    # V4 node detection also counts flow arrows (flow_evidence) and instrumentation. V5 does not change
    # node detection, so both are carried through unchanged; they never enter hydraulic links.
    for k, f in enumerate(d.get("flow_evidence", [])):
        box = f.get("box")
        if box:
            x1, y1, x2, y2 = (float(v) for v in box)
            nodes.append({"id": f"ARROW-{k:03d}", "cls": "arrow", "x": (x1 + x2) / 2, "y": (y1 + y2) / 2,
                          "w": abs(x2 - x1), "h": abs(y2 - y1), "conf": float(f.get("score", float("nan")))})
    keep = {n["id"] for n in nodes}
    edges = [(str(e["source"]), str(e["target"])) for e in d["semantic_edges"]
             if e.get("network") == "solid" and str(e["source"]) in keep and str(e["target"]) in keep]
    info = {"n_nodes_raw": len(d["nodes"]), "n_nodes": len(nodes), "dropped_nonfinite": 0,
            "dropped_by_kind": dict(dropped), "duplicate_ids_renamed": 0, "n_edges": len(edges),
            "top_keys": list(d)[:30], "node_keys": sorted(d["nodes"][0].keys()) if d["nodes"] else [],
            "source": "v4_native", "path": str(path)}
    return nodes, edges, info


def load_graph(path, S):
    """Return (nodes, edges, info). Node ids are made unique; duplicates are counted in info."""
    if str(path).lower().endswith(".graphml"):
        return load_graphml_reference(path)
    d = load_json(path)
    if isinstance(d, dict) and "semantic_edges" in d and "nodes" in d:
        return load_v4_native(d, path)
    nl = first_key(d, S["nodes_keys"])
    el = first_key(d, S["edges_keys"])
    if nl is None or el is None:
        raise KeyError(f"{path}: need node list under {S['nodes_keys']} and edge list under {S['edges_keys']}; "
                       f"top-level keys = {list(d)[:30]}")
    nodes, seen, dup = [], Counter(), 0
    for i, n in enumerate(nl):
        raw_id = first_key(n, S["id_keys"])
        nid = str(raw_id) if raw_id is not None else str(i)
        if nid in seen:
            dup += 1
            nid = f"{nid}__dup{seen[nid]}"
        seen[nid] += 1
        x, y = node_center(n)
        w, h = node_size(n)
        conf = first_key(n, S["conf_keys"])
        nodes.append({"id": nid, "cls": norm_cls(first_key(n, S["class_keys"]) or "unknown"),
                      "x": x, "y": y, "w": w, "h": h,
                      "conf": float(conf) if conf is not None else float("nan")})
    edges = []
    for e in el:
        if isinstance(e, (list, tuple)):
            u, v = e[0], e[1]
        else:
            u, v = first_key(e, S["src_keys"]), first_key(e, S["dst_keys"])
        if u is None or v is None:
            raise KeyError(f"{path}: edge without endpoints; sample={str(e)[:200]}")
        edges.append((str(u), str(v)))
    finite = [n for n in nodes if math.isfinite(n["x"]) and math.isfinite(n["y"])]
    info = {"n_nodes_raw": len(nodes), "n_nodes": len(finite), "dropped_nonfinite": len(nodes) - len(finite),
            "duplicate_ids_renamed": dup, "n_edges": len(edges),
            "top_keys": list(d)[:30], "node_keys": sorted(nl[0].keys()) if nl else []}
    keep = {n["id"] for n in finite}
    edges = [(u, v) for u, v in edges if u in keep and v in keep]
    return finite, edges, info


# ----------------------------------------------------------------------------------------------
# Engineering semantics and metrics (equipment-level definitions follow the V4 ablation document)
# ----------------------------------------------------------------------------------------------
class ClassSets:
    def __init__(self, cdict):
        self.equipment = {norm_cls(c) for c in cdict["equipment"]}
        self.pass_through = {norm_cls(c) for c in cdict["pass_through"]}
        self.excluded = {norm_cls(c) for c in cdict["excluded"]}

    def is_eq(self, c):
        return norm_cls(c) in self.equipment

    def is_pass(self, c):
        return norm_cls(c) in self.pass_through

    def is_excl(self, c):
        return norm_cls(c) in self.excluded

    def unmapped(self, classes):
        known = self.equipment | self.pass_through | self.excluded
        return sorted(c for c in classes if c not in known)


def equipment_links(nodes, edges, C):
    """Equipment pairs joined by a path whose interior nodes are pass-through (connectors, junctions, crossings).
    Instrumentation and unmapped classes are not traversed. Self-loops are excluded and counted separately."""
    cls = {n["id"]: n["cls"] for n in nodes}
    eq = {i for i, c in cls.items() if C.is_eq(c)}
    adj = defaultdict(set)
    for u, v in edges:
        if u != v:
            adj[u].add(v)
            adj[v].add(u)
    links = set()
    for s in eq:
        seen, stack = {s}, [s]
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v in seen or C.is_excl(cls.get(v, "")):
                    continue
                seen.add(v)
                if v in eq:
                    links.add(tuple(sorted((s, v))))
                elif C.is_pass(cls.get(v, "")):
                    stack.append(v)
    return links


def reach_pairs(links, eq_nodes):
    G = nx.Graph()
    G.add_nodes_from(eq_nodes)
    G.add_edges_from(links)
    pairs = set()
    for comp in nx.connected_components(G):
        members = sorted(x for x in comp if x in eq_nodes)
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pairs.add((members[i], members[j]))
    return pairs


def median_diag(nodes, default):
    v = [math.hypot(n["w"], n["h"]) for n in nodes
         if math.isfinite(n["w"]) and math.isfinite(n["h"]) and n["w"] > 0 and n["h"] > 0]
    return float(np.median(v)) if v else float(default)


def diag(n):
    d = math.hypot(n["w"], n["h"]) if math.isfinite(n["w"]) and math.isfinite(n["h"]) else float("nan")
    return d if d > 0 else float("nan")


def _has_box(n):
    return math.isfinite(n["w"]) and math.isfinite(n["h"]) and n["w"] > 0 and n["h"] > 0


def _iou_c(p, r):
    iw = max(0.0, min(p["x"] + p["w"] / 2, r["x"] + r["w"] / 2) - max(p["x"] - p["w"] / 2, r["x"] - r["w"] / 2))
    ih = max(0.0, min(p["y"] + p["h"] / 2, r["y"] + r["h"] / 2) - max(p["y"] - p["h"] / 2, r["y"] - r["h"] / 2))
    inter = iw * ih
    return inter / max(1e-9, p["w"] * p["h"] + r["w"] * r["h"] - inter)


MATCH_RULE = "box_iou"   # LOCAL CHANGE 2026-12-09 (approved): "centre" restores the shipped V5 rule
BOX_IOU_MIN = 0.5


def match_nodes(pred, ref, tol_frac, default_diag):
    """One-to-one greedy matching. Returns (pred_id -> ref_id, centre tolerance px).
    box_iou: symbols with boxes on both sides match at IoU >= BOX_IOU_MIN; box-less nodes (points) by
    centre distance <= tol. centre: the shipped V5 rule (centre distance only)."""
    if not pred or not ref:
        return {}, 0.0
    tol = tol_frac * median_diag(ref, default_diag)
    if MATCH_RULE == "box_iou":
        tree = cKDTree(np.array([[n["x"], n["y"]] for n in ref]))
        reach = max([math.hypot(n["w"], n["h"]) for n in ref + pred if _has_box(n)] + [tol])
        cand = []
        for i, n in enumerate(pred):
            for j in tree.query_ball_point([n["x"], n["y"]], reach):
                r = ref[j]
                if _has_box(n) and _has_box(r):
                    iou = _iou_c(n, r)
                    if iou >= BOX_IOU_MIN:
                        cand.append((0, -iou, i, j))
                else:
                    d = math.hypot(n["x"] - r["x"], n["y"] - r["y"])
                    if d <= tol:
                        cand.append((1, d, i, j))
        cand.sort()
        used_p, used_r, m = set(), set(), {}
        for _, _, i, j in cand:
            if i in used_p or j in used_r:
                continue
            used_p.add(i)
            used_r.add(j)
            m[pred[i]["id"]] = ref[j]["id"]
        return m, tol
    tree = cKDTree(np.array([[n["x"], n["y"]] for n in ref]))
    cand = []
    for i, n in enumerate(pred):
        for j in tree.query_ball_point([n["x"], n["y"]], tol):
            cand.append((math.hypot(n["x"] - ref[j]["x"], n["y"] - ref[j]["y"]), i, j))
    cand.sort()
    used_p, used_r, m = set(), set(), {}
    for _, i, j in cand:
        if i in used_p or j in used_r:
            continue
        used_p.add(i)
        used_r.add(j)
        m[pred[i]["id"]] = ref[j]["id"]
    return m, tol


def node_metrics(pred, ref, match):
    """Node detection: a matched pair counts as correct when the classes agree.
    Per-class counts: TP/FP by predicted class, FN by reference class."""
    pred_cls = {p["id"]: p["cls"] for p in pred}
    ref_to_pred = {v: k for k, v in match.items()}
    per_cls = defaultdict(lambda: [0, 0, 0])  # class -> [tp, fp, fn]
    tp = 0
    for p in pred:
        r = match.get(p["id"])
        ref_cls = next((n["cls"] for n in ref if n["id"] == r), None) if r is not None else None
        if ref_cls == p["cls"]:
            tp += 1
            per_cls[p["cls"]][0] += 1
        else:
            per_cls[p["cls"]][1] += 1
    for n in ref:
        p_id = ref_to_pred.get(n["id"])
        if p_id is None or pred_cls[p_id] != n["cls"]:
            per_cls[n["cls"]][2] += 1
    res = f1_from(tp, len(pred) - tp, len(ref) - tp)
    res["per_class"] = {c: f1_from(*v) for c, v in per_cls.items()}
    return res


def eval_links(rec, links):
    """Score a set of predicted equipment links (pairs of predicted equipment ids) against the reference."""
    match, ref_links, ref_eq = rec["match"], rec["ref_links"], rec["ref_eq"]
    mapped, self_loops = set(), 0
    for a, b in links:
        ma = match.get(a, "unmatched:" + a)
        mb = match.get(b, "unmatched:" + b)
        if ma == mb:
            self_loops += 1
            continue
        mapped.add(tuple(sorted((ma, mb))))
    link = set_prf(mapped, ref_links)
    reach = set_prf(reach_pairs(mapped, ref_eq), reach_pairs(ref_links, ref_eq))
    linked = set()
    for a, b in links:
        linked.add(a)
        linked.add(b)
    isolated = sum(1 for e in rec["eq_ids"] if e not in linked)
    return {"link": link, "reach": reach, "isolated": isolated, "n_links": len(links), "self_loops": self_loops}


def pool(per_rec):
    def agg(key):
        tp = sum(p[key]["tp"] for p in per_rec)
        fp = sum(p[key]["fp"] for p in per_rec)
        fn = sum(p[key]["fn"] for p in per_rec)
        return f1_from(tp, fp, fn)
    return {"equipment_link": agg("link"), "reachability": agg("reach"),
            "isolated_equipment": sum(p["isolated"] for p in per_rec),
            "n_links": sum(p["n_links"] for p in per_rec), "self_loops": sum(p["self_loops"] for p in per_rec)}


def pool_node(recs):
    tp = sum(r["node_m"]["tp"] for r in recs)
    fp = sum(r["node_m"]["fp"] for r in recs)
    fn = sum(r["node_m"]["fn"] for r in recs)
    return f1_from(tp, fp, fn)


# ----------------------------------------------------------------------------------------------
# Candidate edges and features
# ----------------------------------------------------------------------------------------------
def build_pairs(eq, radius_mult, knn, scale):
    n = len(eq)
    if n < 2:
        return set()
    pts = np.array([[e["x"], e["y"]] for e in eq])
    tree = cKDTree(pts)
    _, idx = tree.query(pts, k=min(knn + 1, n))
    idx = np.asarray(idx).reshape(n, -1)
    out = set()
    for i in range(n):
        for j in idx[i][1:]:
            j = int(j)
            if j != i:
                out.add((min(i, j), max(i, j)))
    for i, j in tree.query_pairs(radius_mult * scale):
        out.add((min(i, j), max(i, j)))
    return out


def pipe_support(mask, a, b, samples):
    if mask is None:
        return float("nan")
    t = np.linspace(0.0, 1.0, samples)
    xs = np.clip(np.round(a["x"] + (b["x"] - a["x"]) * t).astype(int), 0, mask.shape[1] - 1)
    ys = np.clip(np.round(a["y"] + (b["y"] - a["y"]) * t).astype(int), 0, mask.shape[0] - 1)
    return float(np.mean(mask[ys, xs] > 127))


def feature_matrix(pairs, eq, scale, vocab, deg, v4set, mask, samples):
    X = np.full((len(pairs), len(FEATURE_NAMES)), np.nan)
    for r, (i, j) in enumerate(pairs):
        a, b = eq[i], eq[j]
        dx, dy = b["x"] - a["x"], b["y"] - a["y"]
        dist = math.hypot(dx, dy)
        ang = math.atan2(dy, dx)
        ca, cb = vocab.get(a["cls"], -1), vocab.get(b["cls"], -1)
        da, db = diag(a), diag(b)
        ratio = min(da, db) / max(da, db) if math.isfinite(da) and math.isfinite(db) else float("nan")
        ps = pipe_support(mask, a, b, samples)
        X[r] = [dist, dist / scale, abs(math.sin(ang)), abs(math.cos(ang)), min(ca, cb), max(ca, cb),
                np.fmin(a["conf"], b["conf"]), np.fmax(a["conf"], b["conf"]),
                min(deg[i], deg[j]), max(deg[i], deg[j]),
                1.0 if (i, j) in v4set else 0.0, ps, 0.0 if math.isnan(ps) else 1.0, ratio]
    return X


def node_features(eq, vocab, deg, extent):
    F = np.zeros((len(eq), len(vocab) + 4))
    for i, e in enumerate(eq):
        k = vocab.get(e["cls"], -1)
        if k >= 0:
            F[i, k] = 1.0
        F[i, len(vocab)] = 0.0 if math.isnan(e["conf"]) else e["conf"]
        F[i, len(vocab) + 1] = e["x"] / extent
        F[i, len(vocab) + 2] = e["y"] / extent
        F[i, len(vocab) + 3] = math.log1p(deg[i])
    return F


def load_mask(mask_dir, stem):
    if not mask_dir or cv2 is None:
        return None
    for ext in (".png", ".tif", ".jpg"):
        p = Path(mask_dir) / f"{stem}{ext}"
        if p.exists():
            return cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    return None


def build_record(stem, nodes, edges, info, graph_ref, ctx, with_labels):
    """Build one drawing record. Inference-safe fields come from the V4 graph only; labels need the reference."""
    C = ctx.C
    eq = [n for n in nodes if C.is_eq(n["cls"])]
    v4_links = equipment_links(nodes, edges, C)
    rec = {"stem": stem, "graph_info": info, "n_nodes": len(nodes), "nodes": nodes,
           "v4_self_loops": sum(1 for u, v in edges if u == v),
           "eq_ids": [e["id"] for e in eq], "eq_cls": {e["id"]: e["cls"] for e in eq},
           "v4_links": v4_links, "unmapped_classes": C.unmapped({n["cls"] for n in nodes})}
    scale = median_diag(eq, ctx.default_diag)
    rec["scale"] = scale
    pairs_idx = build_pairs(eq, ctx.radius_mult, ctx.knn, scale)
    id2i = {e["id"]: i for i, e in enumerate(eq)}
    v4set = set()
    for a, b in v4_links:
        if a in id2i and b in id2i:
            v4set.add(tuple(sorted((id2i[a], id2i[b]))))
    pairs_idx |= v4set
    pairs_idx = sorted(pairs_idx)
    deg = np.zeros(len(eq), dtype=int)
    for i, j in pairs_idx:
        deg[i] += 1
        deg[j] += 1
    mask = load_mask(ctx.P.get("pipe_mask_dir"), stem)
    rec["pidx"] = np.array(pairs_idx, dtype=np.int64).reshape(-1, 2)
    rec["pair_ids"] = [(eq[i]["id"], eq[j]["id"]) for i, j in pairs_idx]
    rec["X"] = feature_matrix(pairs_idx, eq, scale, ctx.vocab, deg, v4set, mask, ctx.pipe_samples)
    extent = max(1.0, max(max(n["x"] for n in nodes), max(n["y"] for n in nodes)))
    rec["nfeat"] = node_features(eq, ctx.vocab, deg, extent)
    rec["v4_flag"] = np.array([1.0 if (i, j) in v4set else 0.0 for i, j in pairs_idx])
    if not with_labels:
        return rec

    ref_nodes, ref_edges, ref_info = load_graph(graph_ref, ctx.S)
    C_ref_links = equipment_links(ref_nodes, ref_edges, C)
    ref_eq = {n["id"] for n in ref_nodes if C.is_eq(n["cls"])}
    match, tol = match_nodes(nodes, ref_nodes, ctx.tol_frac, ctx.default_diag)
    rec.update({"ref_links": C_ref_links, "ref_eq": ref_eq, "match": match, "match_tol_px": tol,
                "ref_info": ref_info, "n_ref_nodes": len(ref_nodes),
                "ref_unmapped_classes": C.unmapped({n["cls"] for n in ref_nodes})})
    rec["node_m"] = node_metrics(nodes, ref_nodes, match)
    rec["v4_eval"] = eval_links(rec, v4_links)
    rec["match_rate"] = len(match) / max(1, len(nodes))

    # candidate recall ceiling: reference links whose both ends are candidates
    inv = {v: k for k, v in match.items()}
    cand_set = set(rec["pair_ids"])
    in_cand = 0
    for ra, rb in C_ref_links:
        if ra in inv and rb in inv and tuple(sorted((inv[ra], inv[rb]))) in cand_set:
            in_cand += 1
    rec["ref_link_count"] = len(C_ref_links)
    rec["ref_link_in_cand"] = in_cand

    y = np.zeros(len(pairs_idx))
    for k, (a, b) in enumerate(rec["pair_ids"]):
        if a in match and b in match and tuple(sorted((match[a], match[b]))) in C_ref_links:
            y[k] = 1.0
    rec["y"] = y
    return rec


def prepare_records(ctx, graph_dir, ref_dir, stems, with_labels):
    recs, errors = [], []
    for stem in stems:
        try:
            nodes, edges, info = load_graph(Path(graph_dir) / stem / "graph" / "graph.json", ctx.S)
            ref_path = None
            if ref_dir:
                ref_path = Path(ref_dir) / f"{stem}.graphml"
                if not ref_path.exists():
                    ref_path = Path(ref_dir) / f"{stem}.json"
            if with_labels and (ref_path is None or not ref_path.exists()):
                raise FileNotFoundError(f"reference file missing: {ref_path}")
            recs.append(build_record(stem, nodes, edges, info, ref_path, ctx, with_labels))
        except Exception as e:  # one bad drawing is recorded, not allowed to stop the others
            errors.append({"stem": stem, "error": f"{type(e).__name__}: {e}"})
            log.error("drawing %s skipped: %s", stem, e)
    return recs, errors


# ----------------------------------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------------------------------
class ConstModel:
    backend = "constant"

    def __init__(self, p):
        self.p = p

    def predict(self, X):
        return np.full(len(X), self.p)


class TabModel:
    """Edge classifier. Columns that are entirely missing in the training data are dropped
    (sklearn's histogram booster cannot bin them); missing values elsewhere are passed through as NaN."""

    def __init__(self, backend, model, keep):
        self.backend = backend
        self.model = model
        self.keep = keep

    def predict(self, X):
        return self.model.predict_proba(X[:, self.keep])[:, 1]


def fit_tabular(X, y, params, seed):
    if len(y) == 0 or y.sum() == 0 or y.sum() == len(y):
        return ConstModel(float(y.mean()) if len(y) else 0.5)
    pos = float(y.sum())
    neg = float(len(y) - pos)
    keep = np.isfinite(X).any(axis=0)
    Xk = X[:, keep]
    try:
        import xgboost as xgb
        m = xgb.XGBClassifier(**params, scale_pos_weight=neg / pos, tree_method="hist",
                              eval_metric="logloss", random_state=seed, n_jobs=-1)
        m.fit(Xk, y)
        return TabModel("xgboost", m, keep)
    except ImportError:
        from sklearn.ensemble import HistGradientBoostingClassifier
        m = HistGradientBoostingClassifier(learning_rate=params["learning_rate"],
                                           max_iter=params["n_estimators"], max_depth=params["max_depth"],
                                           l2_regularization=params["reg_lambda"],
                                           class_weight="balanced", random_state=seed)
        m.fit(Xk, y)
        return TabModel("hist_gradient_boosting_FALLBACK_xgboost_not_installed", m, keep)


def fit_stats(X):
    if len(X) == 0:
        return {"mean": np.zeros(len(FEATURE_NAMES)), "std": np.ones(len(FEATURE_NAMES))}
    with np.errstate(all="ignore"):
        mean = np.nan_to_num(np.nanmean(X, axis=0))
        std = np.nan_to_num(np.nanstd(X, axis=0))
    std[std < 1e-8] = 1.0
    return {"mean": mean, "std": std}


def gnn_available():
    try:
        import torch  # noqa: F401
        import torch_geometric  # noqa: F401
        return True
    except Exception:
        return False


def build_net(arch, in_dim, g):
    import torch
    from torch import nn
    from torch_geometric.nn import GATv2Conv, SAGEConv
    H, L, hd, dp = g["hidden_dim"], g["layers"], g["heads"], g["dropout"]

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.convs = nn.ModuleList()
            d = in_dim
            for _ in range(L):
                if arch == "gatv2":
                    self.convs.append(GATv2Conv(d, H // hd, heads=hd, dropout=dp))
                    d = (H // hd) * hd
                else:
                    self.convs.append(SAGEConv(d, H))
                    d = H
            self.drop = nn.Dropout(dp)
            self.head = nn.Sequential(nn.Linear(2 * d + len(FEATURE_NAMES), H), nn.ReLU(),
                                      nn.Dropout(dp), nn.Linear(H, 1))

        def forward(self, x, ei, pidx, ea):
            h = x
            for c in self.convs:
                h = self.drop(torch.relu(c(h, ei)))
            return self.head(torch.cat([h[pidx[:, 0]], h[pidx[:, 1]], ea], dim=1)).squeeze(1)

    return Net()


def gnn_tensors(rec, stats, dev):
    import torch
    x = torch.tensor(rec["nfeat"], dtype=torch.float32, device=dev)
    pidx = torch.tensor(rec["pidx"], dtype=torch.long, device=dev)
    ei = torch.cat([pidx, pidx.flip(1)], dim=0).t().contiguous()
    Xs = np.nan_to_num((rec["X"] - stats["mean"]) / stats["std"], nan=0.0)
    ea = torch.tensor(Xs, dtype=torch.float32, device=dev)
    y = torch.tensor(rec.get("y", np.zeros(len(rec["pidx"]))), dtype=torch.float32, device=dev)
    return {"x": x, "ei": ei, "pidx": pidx, "ea": ea, "y": y}


def train_gnn(train_recs, arch, lr, cfg, seed):
    """Train on the given drawings. An inner split of drawings is used for early stopping only."""
    import copy
    import torch
    from torch import nn
    g = cfg["models"]["gnn"]
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(seed)
    recs = [r for r in train_recs if len(r["pidx"]) > 0]
    if not recs:
        raise RuntimeError("GNN: no candidate pairs in training drawings")
    rng = np.random.RandomState(seed)
    order = rng.permutation(len(recs))
    n_val = int(round(len(recs) * cfg["models"]["inner_val_frac"])) if len(recs) >= 4 else 0
    va = [recs[i] for i in order[:n_val]]
    tr = [recs[i] for i in order[n_val:]]
    stats = fit_stats(np.vstack([r["X"] for r in tr]))
    T = [gnn_tensors(r, stats, dev) for r in tr]
    V = [gnn_tensors(r, stats, dev) for r in va]
    in_dim = recs[0]["nfeat"].shape[1]
    net = build_net(arch, in_dim, g).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=g["weight_decay"])
    ytr = np.concatenate([r["y"] for r in tr])
    pos = max(1.0, float(ytr.sum()))
    neg = max(1.0, float(len(ytr) - ytr.sum()))
    lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(neg / pos, device=dev))
    best_loss, best_state, best_ep, bad = float("inf"), None, -1, 0
    for ep in range(g["max_epochs"]):
        net.train()
        for t in T:
            opt.zero_grad()
            loss = lossf(net(t["x"], t["ei"], t["pidx"], t["ea"]), t["y"])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), g["grad_clip"])
            opt.step()
        if not V:
            best_state = copy.deepcopy({k: v.detach().cpu() for k, v in net.state_dict().items()})
            best_ep = ep
            continue
        net.eval()
        tot, n = 0.0, 0
        with torch.no_grad():
            for t in V:
                lg = net(t["x"], t["ei"], t["pidx"], t["ea"])
                tot += float(nn.functional.binary_cross_entropy_with_logits(lg, t["y"], reduction="sum"))
                n += len(t["y"])
        vl = tot / max(n, 1)
        if vl < best_loss - 1e-5:
            best_loss, best_ep, bad = vl, ep, 0
            best_state = copy.deepcopy({k: v.detach().cpu() for k, v in net.state_dict().items()})
        else:
            bad += 1
            if bad >= g["patience"]:
                break
    art = {"arch": arch, "state": best_state, "stats": stats, "in_dim": in_dim, "gcfg": g}
    info = {"arch": arch, "lr": lr, "best_epoch": best_ep, "inner_val_logloss": best_loss if V else None,
            "n_train_drawings": len(tr), "n_inner_val_drawings": len(va), "device": dev}
    return art, info


def predict_gnn(art, recs):
    import torch
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    net = build_net(art["arch"], art["in_dim"], art["gcfg"]).to(dev)
    net.load_state_dict({k: v.to(dev) for k, v in art["state"].items()})
    net.eval()
    out = []
    with torch.no_grad():
        for r in recs:
            if len(r["pidx"]) == 0:
                out.append(np.zeros(0))
                continue
            t = gnn_tensors(r, art["stats"], dev)
            out.append(torch.sigmoid(net(t["x"], t["ei"], t["pidx"], t["ea"])).cpu().numpy())
    return out


def predict_tab(model, recs):
    return [model.predict(r["X"]) if len(r["X"]) else np.zeros(0) for r in recs]


def kfold_indices(n, folds, seed):
    k = min(folds, n)
    return list(KFold(n_splits=k, shuffle=True, random_state=seed).split(np.arange(n)))


# ----------------------------------------------------------------------------------------------
# Global link selection
# ----------------------------------------------------------------------------------------------
def select_links(rec, scores, t_accept, floor, caps, optimizer):
    """Returns (accepted pairs, uncertain (a, b, score) list). Uses only the scores and degree caps.
    No link is accepted because it reduces the number of isolated equipment."""
    pairs = rec["pair_ids"]
    if len(pairs) == 0:
        return [], []
    if optimizer == "cpsat":
        return cpsat_select(rec, scores, t_accept, floor, caps)
    accepted, uncertain, deg = [], [], Counter()
    for k in np.argsort(-scores):
        p = float(scores[k])
        if p < floor:
            break
        a, b = pairs[k]
        if p >= t_accept:
            ok = all(caps.get(rec["eq_cls"][x]) is None or deg[x] < caps[rec["eq_cls"][x]] for x in (a, b))
            if ok:
                accepted.append((a, b))
                deg[a] += 1
                deg[b] += 1
            else:
                uncertain.append((a, b, p))
        else:
            uncertain.append((a, b, p))
    return accepted, uncertain


def cpsat_select(rec, scores, t_accept, floor, caps):
    from ortools.sat.python import cp_model
    pairs = rec["pair_ids"]
    m = cp_model.CpModel()
    x = [m.NewBoolVar(f"x{k}") for k in range(len(pairs))]
    eps = 1e-6
    t_logit = math.log(t_accept / (1 - t_accept))
    terms = []
    for k, p in enumerate(scores):
        if p < floor:
            m.Add(x[k] == 0)
            continue
        pc = min(max(float(p), eps), 1 - eps)
        terms.append(int(round(1000 * (math.log(pc / (1 - pc)) - t_logit))) * x[k])
    m.Maximize(sum(terms))
    for node, cls in rec["eq_cls"].items():
        if caps.get(cls) is None:
            continue
        inc = [x[k] for k, (a, b) in enumerate(pairs) if node in (a, b)]
        if inc:
            m.Add(sum(inc) <= int(caps[cls]))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10.0
    solver.parameters.num_workers = 8
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT returned status {solver.StatusName(status)} for {rec['stem']}")
    accepted = [pairs[k] for k in range(len(pairs)) if solver.Value(x[k])]
    acc_set = set(accepted)
    uncertain = [(a, b, float(scores[k])) for k, (a, b) in enumerate(pairs)
                 if (a, b) not in acc_set and scores[k] >= floor]
    return accepted, uncertain


def ortools_available():
    try:
        from ortools.sat.python import cp_model  # noqa: F401
        return True
    except Exception:
        return False


def evaluate_scores(recs, scores, t, floor, caps, optimizer):
    per, per_rec = [], []
    for rec, s in zip(recs, scores):
        acc, unc = select_links(rec, s, t, floor, caps, optimizer)
        e = eval_links(rec, acc)
        per.append(e)
        per_rec.append({"stem": rec["stem"], "accepted": acc, "uncertain": unc, "eval": e})
    return pool(per), per_rec


def search_threshold(recs, scores, cfg, caps, optimizer):
    floor = cfg["threshold"]["uncertain_floor"]
    rows = []
    for t in cfg["threshold"]["grid"]:
        if t <= floor:
            continue
        pooled, _ = evaluate_scores(recs, scores, t, floor, caps, optimizer)
        rows.append({"threshold": t, "eq_f1": pooled["equipment_link"]["f1"],
                     "eq_precision": pooled["equipment_link"]["precision"],
                     "eq_recall": pooled["equipment_link"]["recall"],
                     "reach_f1": pooled["reachability"]["f1"], "n_links": pooled["n_links"],
                     "isolated": pooled["isolated_equipment"]})
    best = max(rows, key=lambda r: (round(r["eq_f1"], 6), r["eq_precision"]))
    return best, rows


# ----------------------------------------------------------------------------------------------
# Context
# ----------------------------------------------------------------------------------------------
class Ctx:
    def __init__(self, cfg, config_path):
        self.cfg = cfg
        self.config_path = Path(config_path).resolve()
        self.S = cfg["schema"]
        self.C = ClassSets(cfg["classes"])
        ev = cfg["evaluation"]
        self.tol_frac = ev["match_tol_frac"]
        self.default_diag = ev["default_diag_px"]
        self.radius_mult = cfg["candidates"]["radius_mult"]
        self.knn = cfg["candidates"]["knn"]
        self.pipe_samples = cfg["candidates"]["pipe_samples"]
        self.P = resolve_paths(cfg)
        self.out = Path(self.P["output_dir"])
        for sub in ["checkpoints", "logs", "models", "graphs/graph_json", "graphs/graphml", "graphs/nodes_csv",
                    "graphs/edges_csv", "evaluation", "visualizations", "external_tests"]:
            (self.out / sub).mkdir(parents=True, exist_ok=True)
        self.ck = self.out / "checkpoints"
        self.state = RunState(self.ck / "state.json")
        if (self.out / "candidate_graphs").exists():  # set by stage_prepare in an earlier run (resume)
            self.P["train_graph_dir"] = str(self.out / "candidate_graphs")
        vocab_path = self.ck / "vocab.json"
        self.vocab = load_json(vocab_path) if vocab_path.exists() else {}
        self.dev = None
        self.np_seed = cfg["models"]["seed"]

    def dev_records(self):
        if self.dev is None:
            self.dev = load_pkl(self.ck / "dev_records.pkl")
        return self.dev

    def build_vocab(self, graph_dir, stems):
        classes = set()
        for s in stems:
            nodes, _, _ = load_graph(Path(graph_dir) / s / "graph" / "graph.json", self.S)
            classes |= {n["cls"] for n in nodes}
        self.vocab = {c: i for i, c in enumerate(sorted(classes))}
        save_json(self.vocab, self.ck / "vocab.json")


# ----------------------------------------------------------------------------------------------
# Stages
# ----------------------------------------------------------------------------------------------
def stage_prepare(ctx):
    """Training graphs come only from candidates generated from model predictions.

    V4 graphs are NOT used here (they are compared in verified_eval). Any missing candidate, missing
    provenance or ground_truth_used != false raises, so training never silently falls back.
    """
    import candidate_to_graph as C
    ref_dir = ctx.P["reference_dir"]
    if not ref_dir:
        raise RuntimeError("reference_dir is not set; labels are required for training")
    stems = sorted(p.stem for p in Path(ref_dir).glob("*.graphml"))
    if not stems:
        raise RuntimeError("no reference GraphML found; labels are required for training")
    files = C.require_candidates(ctx.P.get("candidate_dir"), stems)
    prov = C.collect_provenance(ctx.P["candidate_dir"], stems)
    graph_root = ctx.out / "candidate_graphs"
    conversion = C.convert_candidates(files, graph_root)
    ctx.P["train_graph_dir"] = str(graph_root)
    ctx.build_vocab(graph_root, stems)
    recs, errors = prepare_records(ctx, graph_root, ref_dir, stems, True)
    if not recs or errors:
        raise RuntimeError(f"{len(errors)} drawing(s) could not be prepared from candidates: {errors[:5]}")
    save_pkl(recs, ctx.ck / "dev_records.pkl")
    ctx.dev = recs
    unmapped = sorted({c for r in recs for c in r["unmapped_classes"]})
    save_json({"n_stems": len(stems), "n_prepared": len(recs), "errors": errors,
               "classes_vocab": ctx.vocab, "unmapped_graph_classes": unmapped,
               "source": "candidates (model predictions, ground_truth_used=false)",
               "candidate_dir": ctx.P["candidate_dir"], "train_graph_dir": str(graph_root),
               "reference_dir": ref_dir, "conversion": conversion,
               "provenance": prov},
              ctx.out / "evaluation" / "prepare_report.json")
    if errors:
        log.warning("%d drawings skipped; see evaluation/prepare_report.json", len(errors))
    return {"n_prepared": len(recs), "n_errors": len(errors), "unmapped_classes": unmapped}


def stage_audit(ctx):
    recs = ctx.dev_records()
    ev = ctx.cfg["evaluation"]
    rec_v4 = pool([r["v4_eval"] for r in recs])
    rec_v4_node = pool_node(recs)
    recorded = ev["v4_recorded"]
    tol = ev["reproduction_tolerance"]
    repro = [
        ("equipment_link_f1", recorded["equipment_link_f1"], rec_v4["equipment_link"]["f1"]),
        ("equipment_link_precision", recorded["equipment_link_precision"], rec_v4["equipment_link"]["precision"]),
        ("equipment_link_recall", recorded["equipment_link_recall"], rec_v4["equipment_link"]["recall"]),
        ("reachability_f1", recorded["reachability_f1"], rec_v4["reachability"]["f1"]),
        ("original_edge_f1", recorded["original_edge_f1"], None),
    ]
    rows = []
    candidate_mode = bool(ctx.P.get("train_graph_dir"))
    for name, rv, mv in repro:
        if candidate_mode:
            status = ("NOT_APPLICABLE: training graphs are candidates; V4 reproduction is checked by "
                      "verified_eval.py on the V4 export")
            diff = None
        elif mv is None:
            status = "NOT_REIMPLEMENTED (original metric code not in project files)"
            diff = None
        else:
            diff = mv - rv
            status = "REPRODUCED" if abs(diff) <= tol else "MISMATCH"
        rows.append({"metric": name, "recorded_v4": rv, "reproduced_v5_evaluator": mv,
                     "difference": diff, "status": status})
    save_csv(rows, ctx.out / "evaluation" / "audit_v4_reproduction.csv")

    recall_rows = []
    for r in recs:
        recall_rows.append({"stem": r["stem"], "ref_links": r["ref_link_count"],
                            "ref_links_in_candidates": r["ref_link_in_cand"],
                            "candidate_recall": (r["ref_link_in_cand"] / r["ref_link_count"]) if r["ref_link_count"] else None,
                            "candidate_pairs": len(r["pair_ids"]), "v4_links": len(r["v4_links"]),
                            "node_match_rate": r["match_rate"], "node_match_tol_px": r["match_tol_px"],
                            "dup_ids_renamed": r["graph_info"]["duplicate_ids_renamed"],
                            "dropped_nonfinite_nodes": r["graph_info"]["dropped_nonfinite"],
                            "self_loops_v4": r["v4_self_loops"]})
    save_csv(recall_rows, ctx.out / "evaluation" / "candidate_recall.csv")
    total_ref = sum(r["ref_link_count"] for r in recs)
    total_in = sum(r["ref_link_in_cand"] for r in recs)
    ceiling_recall = total_in / total_ref if total_ref else float("nan")
    # Upper bound on equipment-link F1 if every candidate were predicted correctly (precision 1.0).
    f1_bound = 2 * ceiling_recall / (1 + ceiling_recall) if total_ref else float("nan")

    unmapped = sorted({c for r in recs for c in r["unmapped_classes"]})
    ref_unmapped = sorted({c for r in recs for c in r.get("ref_unmapped_classes", [])})
    audit = {
        "n_drawings": len(recs),
        "development_data_note": "OPEN100 is development/training data, not an unseen end-to-end test set.",
        "schema_top_keys_example": recs[0]["graph_info"]["top_keys"],
        "schema_node_keys_example": recs[0]["graph_info"]["node_keys"],
        "unmapped_graph_classes": unmapped, "unmapped_reference_classes": ref_unmapped,
        "candidate_recall_pooled": ceiling_recall, "equipment_f1_upper_bound_from_candidates": f1_bound,
        "v4_metrics_reproduced_pooled": rec_v4, "v4_node_metrics_pooled": rec_v4_node,
        "coordinate_node_match_rate_pooled": float(np.mean([r["match_rate"] for r in recs])),
        "duplicate_ids_renamed_total": sum(r["graph_info"]["duplicate_ids_renamed"] for r in recs),
        "self_loops_v4_total": sum(r["v4_self_loops"] for r in recs),
        "v4_isolated_equipment": rec_v4["isolated_equipment"],
        "note_candidate_bottleneck": ("Candidate recall below the 0.70 target caps achievable F1: "
                                      "fix candidate generation before tuning the learned model.")
        if ceiling_recall < 0.7 else "Candidate recall is not the bottleneck at the 0.70 level.",
    }
    save_json(audit, ctx.out / "evaluation" / "audit.json")
    ctx.state.data.setdefault("audit", {})
    ctx.state.save()
    rmin = ctx.cfg["candidates"].get("recall_min")
    if rmin is not None and ceiling_recall == ceiling_recall and ceiling_recall < rmin:
        raise RuntimeError(f"candidate recall {ceiling_recall:.4f} is below candidates.recall_min {rmin}; "
                           f"XGBoost/GNN training blocked. Improve candidate generation first "
                           f"(see evaluation/audit.json).")
    return {"candidate_recall": ceiling_recall, "equipment_f1_upper_bound": f1_bound,
            "reproduction": [r["status"] for r in rows]}


def calibrate_scores(recs, scores, frac):
    """Isotonic calibration fitted ONLY on validation drawings (the last inner_val_frac of drawings).

    The held-out drawings are never used to fit it; ECE is reported on them before and after.
    Returns (calibrated scores for every drawing, info)."""
    import calibration as CAL
    n = len(recs)
    n_val = int(round(n * frac)) if n >= 4 else 0
    if n_val == 0 or n_val >= n:
        return scores, {"calibration": "skipped: no separate validation split"}
    val, held = list(range(n - n_val, n)), list(range(0, n - n_val))
    sv = np.concatenate([np.asarray(scores[i], float) for i in val])
    yv = np.concatenate([np.asarray(recs[i]["y"], float) for i in val])
    try:
        iso = CAL.fit_isotonic(sv, yv)
    except ValueError as e:
        return scores, {"calibration": f"skipped: {e}"}
    cal = [iso.predict(np.asarray(s, float)) if len(s) else np.asarray(s, float) for s in scores]
    sh = np.clip(np.concatenate([np.asarray(scores[i], float) for i in held]), 0, 1)
    ch = np.concatenate([cal[i] for i in held])
    yh = np.concatenate([np.asarray(recs[i]["y"], float) for i in held])
    ece_before, _ = CAL.expected_calibration_error(sh, yh) if len(yh) else (float("nan"), [])
    ece_after, _ = CAL.expected_calibration_error(ch, yh) if len(yh) else (float("nan"), [])
    return cal, {"calibration": "isotonic fitted on validation drawings only",
                 "n_validation_drawings": n_val, "n_heldout_drawings": len(held),
                 "ece_heldout_before": float(ece_before), "ece_heldout_after": float(ece_after)}


def choose_candidate_params(results, recall_min):
    """Pick the candidate setting with the highest pooled recall (fewer pairs on ties).

    Returns (best, blocked, reasons). Training is blocked when the best recall is below recall_min."""
    usable = [r for r in results if r["recall"] == r["recall"]]
    if not usable:
        return None, True, ["no reference links could be measured"]
    best = max(usable, key=lambda r: (round(r["recall"], 6), -r["pairs"]))
    blocked = recall_min is not None and best["recall"] < recall_min
    reasons = []
    if blocked:
        reasons.append(f"best pooled candidate recall {best['recall']:.4f} is below {recall_min}")
        reasons.append(f"{best['missed']} reference equipment links are not among candidate pairs")
        reasons.append("the search grid did not reach the target; candidate generation itself needs improvement "
                       "(junction detection, missing equipment nodes or unmapped classes)")
    return best, blocked, reasons


def stage_candidate_search(ctx):
    """Improve candidate generation first (grid over neighbour count and radius), re-measure recall, and
    block training only if the best setting is still below candidates.recall_min. Reasons are recorded."""
    cfg = ctx.cfg
    graph_root = Path(ctx.P["train_graph_dir"])
    stems = sorted(p.name for p in graph_root.iterdir() if (p / "graph" / "graph.json").exists())
    grid = [{"radius_mult": ctx.radius_mult, "knn": ctx.knn}] + list(cfg["candidates"].get("search_grid") or [])
    results = []
    for g in grid:
        ctx.radius_mult, ctx.knn = float(g["radius_mult"]), int(g["knn"])
        recs, errors = prepare_records(ctx, graph_root, ctx.P["reference_dir"], stems, True)
        if errors:
            raise RuntimeError(f"candidate search: {len(errors)} drawing(s) failed: {errors[:3]}")
        tot = sum(r["ref_link_count"] for r in recs)
        hit = sum(r["ref_link_in_cand"] for r in recs)
        results.append({"radius_mult": ctx.radius_mult, "knn": ctx.knn,
                        "recall": (hit / tot) if tot else float("nan"), "missed": tot - hit,
                        "pairs": sum(len(r["pair_ids"]) for r in recs), "_recs": recs})
    best, blocked, reasons = choose_candidate_params(results, cfg["candidates"].get("recall_min"))
    ctx.radius_mult, ctx.knn = best["radius_mult"], best["knn"]
    recs = best["_recs"]
    save_pkl(recs, ctx.ck / "dev_records.pkl")
    ctx.dev = recs
    table = [{k: v for k, v in r.items() if k != "_recs"} for r in results]
    save_json({"grid": table, "chosen": {k: v for k, v in best.items() if k != "_recs"},
               "recall_min": cfg["candidates"].get("recall_min"), "training_blocked": blocked, "reasons": reasons,
               "note": "Recall is measured against reference links (development). Training is not run when blocked."},
              ctx.out / "evaluation" / "candidate_search.json")
    if blocked:
        raise RuntimeError("training blocked by candidate recall: " + "; ".join(reasons) +
                           " (see evaluation/candidate_search.json)")
    return {"candidate_recall": best["recall"], "radius_mult": best["radius_mult"], "knn": best["knn"]}


def stage_select(ctx):
    recs = ctx.dev_records()
    cfg = ctx.cfg
    seed = cfg["models"]["seed"]
    trials, best_by_family, scores_store = [], {}, {}
    caps = cfg["threshold"]["max_degree_per_class"] or {}
    optimizer = "cpsat" if (cfg["optimization"]["use_cpsat"] and ortools_available()) else "greedy"
    t0 = time.time()
    budget = cfg["runtime"]["time_budget_min"] * 60

    def oof_tab(params):
        out = [None] * len(recs)
        backend = None
        for tr, te in kfold_indices(len(recs), cfg["models"]["n_folds"], seed):
            Xtr = np.vstack([recs[i]["X"] for i in tr])
            ytr = np.concatenate([recs[i]["y"] for i in tr])
            m = fit_tabular(Xtr, ytr, params, seed)
            backend = m.backend
            for i, s in zip(te, predict_tab(m, [recs[i] for i in te])):
                out[i] = s
        return out, backend

    def oof_gnn(arch, lr):
        out = [None] * len(recs)
        infos = []
        for tr, te in kfold_indices(len(recs), cfg["models"]["n_folds"], seed):
            art, info = train_gnn([recs[i] for i in tr], arch, lr, cfg, seed)
            infos.append(info)
            for i, s in zip(te, predict_gnn(art, [recs[i] for i in te])):
                out[i] = s
        return out, infos

    def record(name, family, params, scores, backend, extra=None):
        scores, cal_info = calibrate_scores(recs, scores, cfg["models"]["inner_val_frac"])
        best, rows = search_threshold(recs, scores, cfg, caps, optimizer)
        row = {"model": name, "family": family, "backend": backend, "params": json.dumps(params, default=str),
               "calibration": json.dumps(cal_info, default=str),
               **{k: best[k] for k in best}, "optimizer": optimizer}
        trials.append(row)
        if family not in best_by_family or row["eq_f1"] > best_by_family[family]["eq_f1"]:
            best_by_family[family] = {**row, "scores": scores}
        scores_store[name] = scores
        for r in rows:
            trials.append({"model": name + " (threshold sweep)", "family": family, "backend": backend,
                           "params": json.dumps(params, default=str), **r, "optimizer": optimizer})
        log.info("%s: best threshold %.2f equipment F1 %.4f", name, best["threshold"], best["eq_f1"])
        return row

    for idx, params in enumerate(cfg["models"]["xgb_grid"]):
        if time.time() - t0 > budget:
            log.warning("time budget reached; XGBoost grid stopped at %d", idx)
            break
        scores, backend = oof_tab(params)
        record(f"xgb_{idx}", "xgboost", params, scores, backend)

    if gnn_available():
        for arch in cfg["models"]["gnn"]["architectures"]:
            for lr in cfg["models"]["gnn"]["lr_grid"]:
                if time.time() - t0 > budget:
                    log.warning("time budget reached; GNN search stopped")
                    break
                scores, infos = oof_gnn(arch, lr)
                record(f"gnn_{arch}_lr{lr}", "gnn", {"arch": arch, "lr": lr}, scores,
                      "torch_geometric", extra=infos)
        gnn_status = "run"
    else:
        gnn_status = "NOT RUN: torch and/or torch_geometric not importable in this session"
        log.warning("GNN skipped: %s", gnn_status)

    if "xgboost" in best_by_family and "gnn" in best_by_family:
        xs = best_by_family["xgboost"]["scores"]
        gs = best_by_family["gnn"]["scores"]
        for w in cfg["models"]["fusion_weights"]:
            fused = [w * g + (1 - w) * x if len(x) else x for x, g in zip(xs, gs)]
            record(f"fusion_w{w}", "fusion", {"gnn_weight": w}, fused, "fusion")

    best_overall = max(best_by_family.values(), key=lambda r: (round(r["eq_f1"], 6), r["family"] == "xgboost"))
    chosen = {k: v for k, v in best_overall.items() if k != "scores"}
    chosen["optimizer"] = optimizer
    chosen["gnn_status"] = gnn_status
    chosen["selection_basis"] = "pooled equipment-link F1 on out-of-fold development predictions only"
    chosen["ortools_available"] = ortools_available()
    save_pkl({"chosen": chosen, "scores": best_overall["scores"],
               "families": {k: v["scores"] for k, v in best_by_family.items()}},
              ctx.ck / "oof_chosen.pkl")
    save_csv(trials, ctx.out / "evaluation" / "validation_metrics.csv")
    save_json({"chosen": chosen, "gnn_status": gnn_status, "optimizer": optimizer},
              ctx.out / "evaluation" / "selection.json")
    return {"chosen": chosen["model"], "eq_f1_oof": chosen["eq_f1"], "threshold": chosen["threshold"],
            "gnn_status": gnn_status}


def stage_final_fit(ctx):
    recs = ctx.dev_records()
    cfg = ctx.cfg
    sel = load_pkl(ctx.ck / "oof_chosen.pkl")["chosen"]
    seed = cfg["models"]["seed"]
    artifacts = {}
    if sel["family"] in ("xgboost", "fusion"):
        params = json.loads(sel["params"]) if sel["family"] == "xgboost" else None
        if params is None:
            # fusion: the XGBoost member is the best XGBoost row in validation_metrics
            rows = [r for r in load_csv_rows(ctx.out / "evaluation" / "validation_metrics.csv")
                    if r["family"] == "xgboost" and "sweep" not in r["model"]]
            best = max(rows, key=lambda r: float(r["eq_f1"]))
            params = json.loads(best["params"])
        X = np.vstack([r["X"] for r in recs])
        y = np.concatenate([r["y"] for r in recs])
        tab = fit_tabular(X, y, params, seed)
        save_pkl(tab, ctx.out / "models" / "best_edge_classifier.pkl")
        artifacts["tab"] = tab.backend
    if sel["family"] in ("gnn", "fusion") and gnn_available():
        if sel["family"] == "gnn":
            p = json.loads(sel["params"])
            arch, lr = p["arch"], p["lr"]
        else:
            rows = [r for r in load_csv_rows(ctx.out / "evaluation" / "validation_metrics.csv")
                    if r["family"] == "gnn" and "sweep" not in r["model"]]
            best = max(rows, key=lambda r: float(r["eq_f1"]))
            p = json.loads(best["params"])
            arch, lr = p["arch"], p["lr"]
        art, info = train_gnn(recs, arch, lr, cfg, seed)
        import torch
        torch.save(art, ctx.out / "models" / "best_graph_model.pt")
        artifacts["gnn"] = info
    save_json({"chosen": sel, "artifacts": artifacts, "trained_on": [r["stem"] for r in recs]},
              ctx.out / "models" / "model_card.json")
    return {"artifacts": artifacts}


def load_csv_rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def chosen_scores_dev(ctx):
    saved = load_pkl(ctx.ck / "oof_chosen.pkl")
    return saved["chosen"], saved["scores"]


def export_graph(ctx, rec, accepted, uncertain, source_name, extra_meta):
    """Digital-twin graph: nodes keep null for unknown properties; links carry status and provenance."""
    v4 = rec["v4_links"]
    eq_set = set(rec["eq_ids"])
    unc_set = {(a, b) for a, b, _ in uncertain}
    acc_set = set(accepted)
    nodes = []
    for n in rec["nodes"]:
        nodes.append({"id": n["id"], "class": n["cls"], "coordinates": {"x": n["x"], "y": n["y"]},
                      "size": {"w": None if not math.isfinite(n["w"]) else n["w"],
                               "h": None if not math.isfinite(n["h"]) else n["h"]},
                      "detection_confidence": None if math.isnan(n["conf"]) else n["conf"],
                      "is_equipment": n["id"] in eq_set,
                      "equipment_tag": None, "ports": None, "pipe_geometry": None, "pipe_size": None,
                      "material": None, "pressure": None, "flow_direction": None,
                      "source_model": source_name})
    eq_links = []
    for a, b in sorted(acc_set):
        eq_links.append({"source": a, "target": b, "status": "connected", "confidence": None,
                         "provenance": {"v4_link": tuple(sorted((a, b))) in v4, "selector": source_name}})
    score_of = {p: s for p, s in zip(rec["pair_ids"], rec.get("_scores", []))}
    for a, b, s in uncertain:
        eq_links.append({"source": a, "target": b, "status": "uncertain_connection_requires_review",
                         "confidence": float(s), "provenance": {"v4_link": tuple(sorted((a, b))) in v4,
                                                                "selector": source_name}})
    for link in eq_links:
        if link["status"] == "connected":
            link["confidence"] = float(score_of.get((link["source"], link["target"]), float("nan"))) \
                if (link["source"], link["target"]) in score_of else None
    isolated = [e for e in rec["eq_ids"] if e not in {x for l in eq_links if l["status"] == "connected"
                                                       for x in (l["source"], l["target"])}]
    warnings = []
    if isolated:
        warnings.append({"type": "isolated_equipment", "ids": isolated})
    if rec["v4_self_loops"]:
        warnings.append({"type": "self_loops_in_source_graph", "count": rec["v4_self_loops"]})
    return {"drawing": rec["stem"], "nodes": nodes, "equipment_links": eq_links,
            "validation_warnings": warnings,
            "provenance": {"source_model": source_name, **extra_meta}}


def write_graph_outputs(ctx, stem, graph, rec):
    gdir = ctx.out / "graphs"
    save_json(graph, gdir / "graph_json" / f"{stem}.json")
    G = nx.Graph()
    for n in graph["nodes"]:
        G.add_node(n["id"], cls=n["class"], x=n["coordinates"]["x"], y=n["coordinates"]["y"])
    for l in graph["equipment_links"]:
        G.add_edge(l["source"], l["target"], status=l["status"],
                   confidence=-1.0 if l["confidence"] is None else float(l["confidence"]))
    nx.write_graphml(G, gdir / "graphml" / f"{stem}.graphml")
    save_csv([{"id": n["id"], "class": n["class"], "x": n["coordinates"]["x"], "y": n["coordinates"]["y"],
               "is_equipment": n["is_equipment"]} for n in graph["nodes"]],
             gdir / "nodes_csv" / f"{stem}.csv")
    save_csv([{"source": l["source"], "target": l["target"], "status": l["status"], "confidence": l["confidence"]}
              for l in graph["equipment_links"]], gdir / "edges_csv" / f"{stem}.csv")
    if cv2 is not None and ctx.P.get("image_dir"):
        img_path = None
        for ext in (".png", ".jpg", ".tif"):
            p = Path(ctx.P["image_dir"]) / f"{stem}{ext}"
            if p.exists():
                img_path = p
                break
        if img_path is not None:
            img = cv2.imread(str(img_path))
            pos = {n["id"]: (int(n["coordinates"]["x"]), int(n["coordinates"]["y"])) for n in graph["nodes"]}
            for l in graph["equipment_links"]:
                if l["source"] in pos and l["target"] in pos:
                    color = (0, 200, 0) if l["status"] == "connected" else (0, 140, 255)
                    cv2.line(img, pos[l["source"]], pos[l["target"]], color, 2)
            cv2.imwrite(str(ctx.out / "visualizations" / f"{stem}_final_overlay.png"), img)


def stage_dev_export(ctx):
    recs = ctx.dev_records()
    chosen, scores = chosen_scores_dev(ctx)
    t = chosen["threshold"]
    floor = ctx.cfg["threshold"]["uncertain_floor"]
    caps = ctx.cfg["threshold"]["max_degree_per_class"] or {}
    pooled, per = evaluate_scores(recs, scores, t, floor, caps, chosen["optimizer"])
    pooled["node"] = pool_node(recs)
    rows = []
    for rec, s, p in zip(recs, scores, per):
        rec["_scores"] = s.tolist()
        rows.append({"stem": rec["stem"], "v4_eq_f1": rec["v4_eval"]["link"]["f1"],
                     "v5_oof_eq_f1": p["eval"]["link"]["f1"], "v4_reach_f1": rec["v4_eval"]["reach"]["f1"],
                     "v5_oof_reach_f1": p["eval"]["reach"]["f1"], "v5_accepted": len(p["accepted"]),
                     "v5_uncertain": len(p["uncertain"]), "v5_isolated": p["eval"]["isolated"]})
    save_csv(rows, ctx.out / "evaluation" / "per_drawing_v4_vs_v5_oof.csv")
    consistency = abs(pooled["equipment_link"]["f1"] - chosen["eq_f1"]) < 1e-9
    save_json({"pooled_oof": pooled, "threshold": t, "optimizer": chosen["optimizer"],
               "consistency_with_selection_search": consistency,
               "v4_pooled": pool([r["v4_eval"] for r in recs]), "v4_node": pool_node(recs),
               "basis": "out-of-fold predictions of drawings the model did not train on"},
              ctx.out / "evaluation" / "dev_oof_metrics.json")
    if not consistency:
        raise RuntimeError("dev export does not reproduce the selection search result; refusing to report")
    for rec, p in zip(recs, per):
        graph = export_graph(ctx, rec, p["accepted"], p["uncertain"], f"V5 {chosen['model']} OOF",
                             {"threshold": t, "optimizer": chosen["optimizer"],
                              "selection_basis": "out-of-fold development predictions"})
        write_graph_outputs(ctx, rec["stem"], graph, rec)
    return {"pooled_oof_eq_f1": pooled["equipment_link"]["f1"],
            "v4_eq_f1": pool([r["v4_eval"] for r in recs])["equipment_link"]["f1"]}


def stage_external(ctx):
    cfg = ctx.cfg
    ext_dir = ctx.P.get("external_graph_dir")
    ext_status = {"status": "NOT RUN", "reason": ""}
    if not ext_dir or not Path(ext_dir).exists():
        ext_status["reason"] = ("paths.external_graph_dir is not set or missing. External graphs must be produced "
                                "by running the upstream chain (YOLO, U-Net, CNN, VGG16, PaddleOCR, V3B, V4) on "
                                "independent external drawings. Command in external.run_upstream_cmd.")
        save_json(ext_status, ctx.out / "external_tests" / "external_status.json")
        return {"external_status": "NOT RUN", "reason": ext_status["reason"]}

    sel = load_pkl(ctx.ck / "oof_chosen.pkl")["chosen"]
    model_files = [ctx.out / "models" / "best_edge_classifier.pkl", ctx.out / "models" / "best_graph_model.pt"]
    freeze = {"config_sha256": sha256_file(ctx.config_path),
              "code_sha256": sha256_file(Path(__file__).resolve()),
              "selection_sha256": sha256_obj(sel),
              "model_sha256": {str(p): sha256_file(p) for p in model_files if p.exists()},
              "chosen_model": sel["model"], "threshold": sel["threshold"], "optimizer": sel["optimizer"]}
    freeze_path = ctx.out / "external_tests" / "freeze.json"
    if freeze_path.exists():
        # The freeze is a gate: once external inference has been run, the config, code, selection and
        # models must not change. A changed freeze means the external result would not be a frozen result.
        previous = load_json(freeze_path)
        changed = [k for k in ("config_sha256", "code_sha256", "selection_sha256", "model_sha256")
                   if previous.get(k) != freeze[k]]
        if changed:
            raise RuntimeError(f"freeze mismatch on {changed}: config, code, selection or models changed after "
                               f"the frozen external run. Delete external_tests/freeze.json only if the change "
                               f"is intentional and the external test is redone.")
    save_json(freeze, freeze_path)

    dev_stems = list_stems(ctx.P["dev_graph_dir"])
    ext_stems = list_stems(ext_dir)
    overlap = sorted(set(dev_stems) & set(ext_stems))
    indep = {"dev_stems": len(dev_stems), "external_stems": len(ext_stems), "stem_overlap": overlap}
    img_overlap = []
    if ctx.P.get("external_image_dir") and ctx.P.get("image_dir"):
        dev_h = {sha256_file(p): p.name for p in Path(ctx.P["image_dir"]).glob("*") if p.is_file()}
        for p in Path(ctx.P["external_image_dir"]).glob("*"):
            if p.is_file() and sha256_file(p) in dev_h:
                img_overlap.append({"external": p.name, "dev": dev_h[sha256_file(p)]})
    indep["image_hash_overlap"] = img_overlap
    save_json(indep, ctx.out / "external_tests" / "independence.json")
    if cfg["external"]["require_independence"] and (overlap or img_overlap):
        raise RuntimeError(f"external set is not independent of development data: {overlap[:5]} {img_overlap[:5]}")

    # Inference: features come from the external V4 graph only (no reference used here)
    tab = load_pkl(ctx.out / "models" / "best_edge_classifier.pkl") if (ctx.out / "models" / "best_edge_classifier.pkl").exists() else None
    art = None
    if (ctx.out / "models" / "best_graph_model.pt").exists():
        import torch
        art = torch.load(ctx.out / "models" / "best_graph_model.pt", weights_only=False)
    recs, errors = prepare_records(ctx, ext_dir, None, ext_stems, False)
    if not recs:
        raise RuntimeError("no external drawing could be prepared")
    fam = sel["family"]
    if fam == "xgboost":
        scores = predict_tab(tab, recs)
    elif fam == "gnn":
        scores = predict_gnn(art, recs)
    else:
        w = json.loads(sel["params"])["gnn_weight"]
        scores = [w * g + (1 - w) * x if len(x) else x
                  for x, g in zip(predict_tab(tab, recs), predict_gnn(art, recs))]

    caps = ctx.cfg["threshold"]["max_degree_per_class"] or {}
    floor = ctx.cfg["threshold"]["uncertain_floor"]
    # 1) Inference: links are chosen from scores only. No reference file is opened here.
    inference = {}
    for rec, s in zip(recs, scores):
        acc, unc = select_links(rec, s, sel["threshold"], floor, caps, sel["optimizer"])
        inference[rec["stem"]] = {"accepted": acc, "uncertain": unc}
        rec["_scores"] = list(map(float, s))
        graph = export_graph(ctx, rec, acc, unc, f"V5 {sel['model']} (external, inference only)",
                             {"threshold": sel["threshold"], "optimizer": sel["optimizer"],
                              "ground_truth_used": False})
        write_graph_outputs(ctx, rec["stem"], graph, rec)
        graph_out = ctx.out / "external_tests" / "graphs"
        save_json(graph, graph_out / f"{rec['stem']}.json")

    result = {"status": "RUN", "n_drawings": len(recs), "errors": errors, "independence": indep,
              "freeze": freeze, "annotations_available": False, "pooled_external": None}
    # 2) Evaluation only if independent annotations exist. Labels are read after inference is complete.
    ext_refs = ctx.P.get("external_reference_dir")
    if ext_refs and Path(ext_refs).exists():
        lab_recs, ext_errors = prepare_records(ctx, ext_dir, ext_refs, [r["stem"] for r in recs], True)
        result["errors"] += ext_errors
        result["annotations_available"] = True
        lab_recs = [r for r in lab_recs]
        per_rec = []
        for lr in lab_recs:
            acc = inference[lr["stem"]]["accepted"]
            per_rec.append(eval_links(lr, acc))
        pooled = pool(per_rec)
        pooled["node"] = pool_node(lab_recs)
        result["pooled_external"] = pooled
        save_json(pooled, ctx.out / "external_tests" / "external_metrics.json")
        save_csv([{"metric": k, **v} for k, v in pooled.items() if isinstance(v, dict) and "f1" in v],
                 ctx.out / "evaluation" / "external_metrics.csv")
    else:
        result["pooled_external"] = "NOT MEASURED: no independent external annotations provided"
    save_json(result, ctx.out / "external_tests" / "external_status.json")
    return {"external_status": result["status"], "n_drawings": len(recs),
            "annotations_available": result["annotations_available"]}


def verified_section(ctx):
    """Verified metrics (node, reachability, full-graph edge) on the V4 development exports.
    Equipment connectivity is PENDING: its definition is in eval_v4.py, which is not available."""
    import verified_eval as VE
    import v4_adapter as A
    root, ref = ctx.P.get("dev_graph_dir"), ctx.P.get("reference_dir")
    if not root or not ref:
        return ["## Verified metrics", "NOT MEASURED: V4 export or reference directory not found."], None
    per = {}
    for stem, gdir in A.discover_v4_drawings(root).items():
        per[stem] = VE.evaluate_drawing(A.load_v4_drawing(gdir), A.reference_path(ref, stem))
    if not per:
        return ["## Verified metrics", "NOT MEASURED: no V4 exports found."], None
    pooled = VE.pool_report(list(per.values()))
    out = ["## Verified metrics (builder evaluator; V4 pooled values reproduced)",
           "| Metric | TP | FP | FN | Precision | Recall | F1 | Status |", "|---|---:|---:|---:|---:|---:|---:|---|"]
    for key, label in (("node", "Node detection"), ("reachability", "Reachability (matched equipment)"),
                       ("edge_full_orig", "Full-graph edge (hydraulic end-to-end)")):
        m = pooled[key]
        out.append(f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {m['precision']:.4f} | {m['recall']:.4f} | "
                   f"{m['f1']:.4f} | reproduced vs V4 |")
    v5dir = ctx.out / "graphs" / "graph_json"
    if v5dir.exists() and any(v5dir.glob("*.json")):
        import unified_eval as U
        stems = sorted(p.stem for p in v5dir.glob("*.json"))
        _, pooled5 = U.evaluate_v5_export(v5dir, ref, stems)
        for key, label in (("node", "V5 node detection (same node set as V4)"),
                           ("reachability", "V5 reachability (OOF selection)"),
                           ("edge_full_orig", "V5 full-graph edge (OOF selection)")):
            m = pooled5[key]
            out.append(f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {m['precision']:.4f} | "
                       f"{m['recall']:.4f} | {m['f1']:.4f} | same evaluator as V4 |")
    out.append("| Equipment connectivity | NOT MEASURED | | | | | | PENDING: eval_v4.py not available |")
    out.append("")
    out.append(f"Drawings: {len(per)} development (exposure {next(iter(per.values()))['exposure']}).")
    return out, pooled


def stage_report(ctx):
    ev = load_json(ctx.out / "evaluation" / "dev_oof_metrics.json") if (ctx.out / "evaluation" / "dev_oof_metrics.json").exists() else None
    aud = load_json(ctx.out / "evaluation" / "audit.json") if (ctx.out / "evaluation" / "audit.json").exists() else None
    sel = load_json(ctx.out / "evaluation" / "selection.json") if (ctx.out / "evaluation" / "selection.json").exists() else None
    ext = load_json(ctx.out / "external_tests" / "external_status.json") if (ctx.out / "external_tests" / "external_status.json").exists() else None
    tg = ctx.cfg["targets"]

    def line(name, val, target, op=">="):
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return f"| {name} | NOT MEASURED | {op} {target} | NOT MET |"
        ok = val >= target if op == ">=" else val > target if op == ">" else val <= target
        return f"| {name} | {val:.4f} | {op} {target} | {'MET' if ok else 'NOT MET'} |"

    dev_rows, ext_rows = [], []
    verified_lines, verified_pooled = verified_section(ctx)
    if ev:
        dev_rows = [line("PROVISIONAL Equipment link F1 (OOF, V5 definition, not verified)", ev["pooled_oof"]["equipment_link"]["f1"], tg["equipment_link_f1"]),
                    line("PROVISIONAL Equipment link precision (OOF)", ev["pooled_oof"]["equipment_link"]["precision"], tg["equipment_link_precision"]),
                    line("PROVISIONAL Equipment link recall (OOF)", ev["pooled_oof"]["equipment_link"]["recall"], tg["equipment_link_recall"]),
                    line("Reachability F1 (OOF)", ev["pooled_oof"]["reachability"]["f1"], tg["reachability_f1"]),
                    line("Node F1 (V4 nodes, verified evaluator; V5 does not change nodes)",
                         verified_pooled["node"]["f1"] if verified_pooled else None, tg["node_f1"])]
    if isinstance(ext, dict) and isinstance(ext.get("pooled_external"), dict):
        pe = ext["pooled_external"]
        ext_rows = [line("External equipment link F1", pe["equipment_link"]["f1"], tg["equipment_link_f1"]),
                    line("External reachability F1", pe["reachability"]["f1"], tg["reachability_f1"]),
                    line("External node F1", pe["node"]["f1"], tg["node_f1"])]
    else:
        ext_rows = ["| External metrics | NOT MEASURED | >= 0.70 | NOT MET |"]
    lines = ["# TAKWEEN Graph Builder V5: Final Report", "", *verified_lines, "",
             "Generated by takween_graph_v5.py from measured values only. Items not measured are marked NOT MEASURED.",
             "", "## Acceptance (development, out-of-fold)", "| Metric | Value | Requirement | Status |",
             "|---|---:|---:|---|"] + dev_rows + ["", "## Acceptance (external, independent)",
             "| Metric | Value | Requirement | Status |", "|---|---:|---:|---|"] + ext_rows
    if aud:
        lines += ["", "## Candidate-recall ceiling", f"- Candidate recall (pooled): {aud['candidate_recall_pooled']:.4f}",
                  f"- Equipment-F1 upper bound from candidates: {aud['equipment_f1_upper_bound_from_candidates']:.4f}",
                  f"- {aud['note_candidate_bottleneck']}"]
    if sel:
        lines += ["", "## Selection", f"- Chosen: {sel['chosen']['model']} (threshold {sel['chosen']['threshold']}, "
                  f"optimizer {sel['optimizer']})", f"- GNN status: {sel['gnn_status']}"]
    repro_path = ctx.out / "evaluation" / "audit_v4_reproduction.csv"
    if repro_path.exists():
        lines += ["", "## V4 metric reproduction (gate before any V5 claim)", "| Metric | Recorded V4 | Reproduced | Status |",
                  "|---|---:|---:|---|"]
        for r in load_csv_rows(repro_path):
            rep = r["reproduced_v5_evaluator"]
            lines.append(f"| {r['metric']} | {r['recorded_v4']} | {rep if rep else 'n/a'} | {r['status']} |")
    lines += ["", "## Not implemented in this release (not measured, not claimed)",
              "- Skeleton extraction, direction-aware pipe tracing, A* pathfinding, gap repair and tile-boundary reconciliation.",
              "  This release learns over V4 candidates plus geometric candidates; it does not re-trace pipes.",
              "- Optuna search: the grid in config.yaml is used instead.",
              "- Calibration module (calibration.py) exists and is tested, but is not applied in these stages.",
              "- Training curves, confidence heatmaps and before/after plots are not generated (torch not run here).",
              "- Multi-Task Learning.",
              "- Equipment connectivity (verified): PENDING until eval_v4.py is available.",
              "- Re-training or fine-tuning of YOLO, U-Net, CNN or VGG16: not performed by this script.",
              "", "## Notes",
              "- OPEN100 is development/training data. Results on it are not unseen end-to-end results.",
              "- External metrics exist only when an independent annotated external set was run through the full chain.",
              "- Equipment-level metrics are a new definition (see Graph_Builder_v4_Ablation.md); the original edge F1 is reported unchanged in the V4 export and is not re-implemented here.",
              "- Node detection is taken from the V4 graph (V3B/YOLO-derived). This V5 release does not change node detection."]
    (ctx.out / "FINAL_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return {"report": str(ctx.out / "FINAL_REPORT.md")}


def stage_preflight(ctx):
    """Blocking checks: V4 freeze and schema, V4 config, reference readability. Optional inputs are recorded."""
    import preflight as PF
    P = ctx.P
    frozen = None
    if P.get("dev_graph_dir"):
        cand = Path(P["dev_graph_dir"]) / "frozen_config.json"
        frozen = cand if cand.exists() else None
    rep = PF.run(P.get("dev_graph_dir"), P.get("reference_dir"),
                 ctx.cfg["paths"].get("candidate_dir"),
                 {k: ctx.cfg["paths"].get(f"weight_{k}") for k in ("yolo", "unet", "vgg16")},
                 ctx.cfg["paths"].get("cnn_crossing_checkpoint"), frozen,
                 ctx.cfg["paths"].get("exposure_csv"),
                 ctx.out / "evaluation" / "preflight.json")
    if rep["blocking_failures"]:
        raise RuntimeError(f"preflight: {rep['blocking_failures']} blocking failure(s); see evaluation/preflight.json")
    return {"preflight": rep["summary"]}


STAGES = [("preflight", stage_preflight), ("prepare", stage_prepare), ("candidate_search", stage_candidate_search),
          ("audit", stage_audit), ("select", stage_select),
          ("final_fit", stage_final_fit), ("dev_export", stage_dev_export), ("external", stage_external),
          ("report", stage_report)]


def setup_logging(out):
    (out / "logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(out / "logs" / "run.log", encoding="utf-8"),
                                  logging.StreamHandler(sys.stdout)], force=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--fresh", action="store_true", help="ignore saved stage status and rerun all stages")
    args = ap.parse_args(argv)
    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    ctx = Ctx(cfg, args.config)
    setup_logging(ctx.out)
    np.random.seed(cfg["models"]["seed"])
    if args.fresh:
        ctx.state.data = {"stages": {}, "errors": []}
        ctx.state.save()
    log.info("output: %s", ctx.out)
    return run_stages(STAGES, ctx)


def run_stages(stages, ctx):
    """Run stages in order; skip completed ones; stop at the first failure (later stages never run)."""
    for name, fn in stages:
        if ctx.state.done(name):
            log.info("stage %s: already done, skipping", name)
            continue
        t0 = time.time()
        log.info("stage %s: start", name)
        try:
            info = fn(ctx) or {}
            ctx.state.mark(name, "done", seconds=round(time.time() - t0, 1), **info)
            log.info("stage %s: done %s", name, info)
        except Exception as e:
            tb = traceback.format_exc()
            log.error("stage %s FAILED: %s", name, tb)
            ctx.state.mark(name, "FAILED", error=f"{type(e).__name__}: {e}")
            ctx.state.error(name, tb)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
