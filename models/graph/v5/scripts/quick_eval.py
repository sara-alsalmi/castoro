"""Fast graph score using the V5 evaluator's own functions (no learned link classifier).

Scores a set of graphs against the PID2Graph OPEN100 GraphML references:
- node F1 (one-to-one centre matching, class must agree) and per-class F1;
- graph-only equipment link F1 and reachability F1 (links read straight off the graph edges).

Usage:
  python quick_eval.py --candidates <dir with *.candidate.json> --refs <OPEN100 dir> [--stems 1,2,...]
  python quick_eval.py --v4 <takween-v4-frozen dir> --refs <OPEN100 dir>
"""
import argparse
import json
import sys
from pathlib import Path

import yaml

PKG = Path(__file__).resolve().parent / "working" / "TAKWEEN_Graph_V5"


def _has_box(n):
    import math
    return math.isfinite(n["w"]) and math.isfinite(n["h"]) and n["w"] > 0 and n["h"] > 0


def _iou(p, r):
    ax1, ay1, ax2, ay2 = p["x"] - p["w"] / 2, p["y"] - p["h"] / 2, p["x"] + p["w"] / 2, p["y"] + p["h"] / 2
    bx1, by1, bx2, by2 = r["x"] - r["w"] / 2, r["y"] - r["h"] / 2, r["x"] + r["w"] / 2, r["y"] + r["h"] / 2
    iw, ih = max(0.0, min(ax2, bx2) - max(ax1, bx1)), max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    return inter / max(1e-9, p["w"] * p["h"] + r["w"] * r["h"] - inter)


def box_match(pred, ref, tol):
    """One-to-one greedy: box pairs by IoU >= 0.5 first, then box-less nodes by centre distance <= tol."""
    import math
    cand = []
    for i, p in enumerate(pred):
        for j, r in enumerate(ref):
            if _has_box(p) and _has_box(r):
                iou = _iou(p, r)
                if iou >= 0.5:
                    cand.append((0, -iou, i, j))
            elif not _has_box(p) or not _has_box(r):
                d = math.hypot(p["x"] - r["x"], p["y"] - r["y"])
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
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates")
    ap.add_argument("--v4")
    ap.add_argument("--refs", required=True)
    ap.add_argument("--pkg", default=str(PKG))
    ap.add_argument("--stems", default="1,2,3,4,5,6,7,8,9,10,11", help="V4 covers 1-11; use the same set to compare")
    ap.add_argument("--json-out")
    ap.add_argument("--box-match", action="store_true",
                    help="SUPPLEMENTARY: symbols with boxes on both sides match at IoU >= 0.5 (the YOLO mAP50 rule); "
                         "points keep the V5 centre tolerance. Not the V5 metric.")
    a = ap.parse_args()
    sys.path.insert(0, a.pkg)
    import takween_graph_v5 as T
    import candidate_to_graph as CG

    cfg = yaml.safe_load(open(Path(a.pkg) / "config.yaml"))
    S, C = cfg["schema"], T.ClassSets(cfg["classes"])
    tol_frac, ddiag = cfg["evaluation"]["match_tol_frac"], cfg["evaluation"]["default_diag_px"]
    stems = [s.strip() for s in a.stems.split(",") if s.strip()]

    per, node_tp = [], [0, 0, 0]
    per_cls = {}
    for stem in stems:
        if a.candidates:
            cand = json.loads((Path(a.candidates) / f"{stem}.candidate.json").read_text())
            g = CG.candidate_to_graph(cand)
            tmp = Path(a.candidates) / f".qe_{stem}.json"
            tmp.write_text(json.dumps(g))
            nodes, edges, _ = T.load_graph(tmp, S)
            tmp.unlink()
        else:
            nodes, edges, _ = T.load_graph(Path(a.v4) / stem / "graph" / "graph.json", S)
        ref_nodes, ref_edges, _ = T.load_graph(Path(a.refs) / f"{stem}.graphml", S)
        match, _tol = T.match_nodes(nodes, ref_nodes, tol_frac, ddiag)
        if a.box_match:
            match = box_match(nodes, ref_nodes, _tol)
        nm = T.node_metrics(nodes, ref_nodes, match)
        rec = {"match": match, "ref_links": T.equipment_links(ref_nodes, ref_edges, C),
               "ref_eq": {n["id"] for n in ref_nodes if C.is_eq(n["cls"])},
               "eq_ids": [n["id"] for n in nodes if C.is_eq(n["cls"])]}
        ev = T.eval_links(rec, T.equipment_links(nodes, edges, C))
        per.append(ev)
        for i, k in enumerate(("tp", "fp", "fn")):
            node_tp[i] += nm[k]
        for c, m in nm["per_class"].items():
            acc = per_cls.setdefault(c, [0, 0, 0])
            for i, k in enumerate(("tp", "fp", "fn")):
                acc[i] += m[k]
        print(f"{stem:>3}: node F1 {nm['f1']:.3f} | link F1 {ev['link']['f1']:.3f} | reach F1 {ev['reach']['f1']:.3f}"
              f" | nodes {len(nodes)} edges {len(edges)}")
    pooled = T.pool(per)
    node = T.f1_from(*node_tp)
    out = {"node": node, "equipment_link": pooled["equipment_link"], "reachability": pooled["reachability"],
           "per_class": {c: T.f1_from(*v) for c, v in sorted(per_cls.items())}}
    fmt = lambda m: f"F1 {m['f1']:.3f} (P {m['precision']:.3f} R {m['recall']:.3f}; {m['tp']}/{m['fp']}/{m['fn']})"
    print("POOLED node     ", fmt(node))
    print("POOLED eq link  ", fmt(pooled["equipment_link"]))
    print("POOLED reach    ", fmt(pooled["reachability"]))
    print("per class F1    ", {c: round(m["f1"], 3) for c, m in out["per_class"].items()})
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
