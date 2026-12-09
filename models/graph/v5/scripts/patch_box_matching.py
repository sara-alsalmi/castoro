"""Adds box-overlap node matching to takween_graph_v5.match_nodes (user-approved metric change, 2026-12-09).
Symbols with a box on both sides match at IoU >= 0.5 (the YOLO mAP50 rule); nodes without a box
(connector/crossing points) keep the V5 centre tolerance. One-to-one, greedy: best IoU first."""
import sys
from pathlib import Path
p = Path(sys.argv[1]) / "takween_graph_v5.py"
code = p.read_text()
old = '''def match_nodes(pred, ref, tol_frac, default_diag):
    """One-to-one greedy nearest matching by centre distance. Returns (pred_id -> ref_id, tolerance px)."""
    if not pred or not ref:
        return {}, 0.0
    tol = tol_frac * median_diag(ref, default_diag)
'''
new = '''def _has_box(n):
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
'''
if "MATCH_RULE" in code:
    print("already patched", p)
else:
    assert old in code, "match_nodes changed; not patched"
    p.write_text(code.replace(old, new))
    print("patched", p)
