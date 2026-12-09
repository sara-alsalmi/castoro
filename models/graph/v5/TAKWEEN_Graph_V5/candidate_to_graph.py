"""Candidate gates and the converter from <stem>.candidate.json to the graph.json that takween_graph_v5 reads.

Rules enforced here:
- training graphs come ONLY from candidates generated from model predictions (no ground truth);
- every reference drawing must have a candidate and a provenance file with ground_truth_used = false;
- there is no fallback to V4 graphs: a missing candidate raises.
Symbol and point properties (tags, ports, pipe geometry, text) are kept; nothing is replaced by null.
Lines that do not reach a node are counted in the conversion report, not dropped silently.
"""
from __future__ import annotations

import json
import math
from pathlib import Path


def candidate_files(candidate_dir):
    d = Path(candidate_dir)
    if not d.is_dir():
        return {}
    return {p.name[: -len(".candidate.json")]: p for p in sorted(d.glob("*.candidate.json"))}


def require_candidates(candidate_dir, stems):
    if not candidate_dir:
        raise RuntimeError("candidate_dir is not set. Training needs candidates generated from model weights; "
                           "the V4 fallback is disabled.")
    have = candidate_files(candidate_dir)
    if not have:
        raise RuntimeError(f"no *.candidate.json found in {candidate_dir}; training blocked")
    missing = [s for s in stems if s not in have]
    if missing:
        raise RuntimeError(f"{len(missing)} drawing(s) have no candidate: {missing[:10]}; training blocked")
    return {s: have[s] for s in stems}


def collect_provenance(candidate_dir, stems):
    prov, bad = {}, []
    for s in stems:
        p = Path(candidate_dir) / f"{s}.provenance.json"
        if not p.exists():
            bad.append((s, "missing provenance"))
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("ground_truth_used") is not False:
            bad.append((s, "ground_truth_used is not false"))
            continue
        prov[s] = doc
    if bad:
        raise RuntimeError(f"provenance check failed: {bad[:10]}; training blocked")
    return prov


def _center(box):
    x1, y1, x2, y2 = (float(v) for v in box)
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0, abs(x2 - x1), abs(y2 - y1)


def _nearest(points, x, y, tol):
    best, bd = None, tol
    for nid, (px, py) in points:
        d = math.hypot(px - x, py - y)
        if d <= bd:
            best, bd = nid, d
    return best


import os
INLINE = os.environ.get("TAKWEEN_INLINE", "0") == "1"
CONNECTOR_TO_SYMBOL = os.environ.get("TAKWEEN_C2S", "0") == "1"
T_JUNCTIONS = os.environ.get("TAKWEEN_TJ", "1") == "1"


def _box_gap(box, x, y):
    x1, y1, x2, y2 = box
    return math.hypot(max(x1 - x, 0.0, x - x2), max(y1 - y, 0.0, y - y2))


def _touching_symbol(syms, x, y):
    """Id of the symbol whose margin-expanded box contains (x, y), closest first; None if none does."""
    best, bd = None, float("inf")
    for sid, box, m in syms:
        g = _box_gap(box, x, y)
        if g <= m and g < bd:
            best, bd = sid, g
    return best


def _attach_lines(cand, nodes, tol_px, sym_margin_frac=float(os.environ.get("TAKWEEN_MFRAC", "0.15")), sym_margin_min=6.0):
    """FIX: line ends attach to a symbol when they touch its box (pipes end at the symbol outline, not its
    centre), else to the nearest point within tol_px. Ends that touch neither (bends, unlabelled tees) become
    hidden helper vertices, merged when within tol_px of each other. Helper vertices are then contracted:
    every pair of real nodes joined through helpers only gets one edge. Helpers never become graph nodes."""
    syms = [(n["id"], (n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2),
             max(sym_margin_min, sym_margin_frac * math.hypot(n["w"], n["h"])))
            for n in nodes if n["id"].startswith("S")]
    pts = [(n["id"], (n["x"], n["y"])) for n in nodes if n["id"].startswith("P")]
    helpers = []  # helper id -> (x, y)

    def end_node(x, y):
        best = _touching_symbol(syms, x, y)
        if best is not None:
            return best
        p = _nearest(pts, x, y, tol_px)
        if p is not None:
            return p
        for k, (hx, hy) in enumerate(helpers):
            if math.hypot(hx - x, hy - y) <= tol_px:
                return f"H{k}"
        helpers.append((x, y))
        return f"H{len(helpers) - 1}"

    def inline_symbols(p1, p2, ends):
        """Symbols the segment runs through (inline valves etc.), ordered along the segment."""
        (x1, y1), (x2, y2) = p1, p2
        L = math.hypot(x2 - x1, y2 - y1)
        if L < 1e-6:
            return []
        hits = []
        n = max(2, int(L / 3))
        for sid, box, m in syms:
            if sid in ends:
                continue
            for k in range(1, n):
                t = k / n
                if _box_gap(box, x1 + t * (x2 - x1), y1 + t * (y2 - y1)) <= 0.0:
                    hits.append((t, sid))
                    break
        return [sid for _, sid in sorted(hits)]

    adj = {}
    attached = unattached = 0
    seg_ends = []  # (p1, p2, u, v) for T-junction snapping
    for line in cand.get("lines", []):
        u, v = end_node(*line["p1"]), end_node(*line["p2"])
        seg_ends.append((line["p1"], line["p2"], u, v))
        chain = [u] + (inline_symbols(line["p1"], line["p2"], {u, v}) if INLINE else []) + [v]
        if u == v and len(chain) <= 2:
            unattached += 1
            continue
        # a line counts as attached when it touches a real node; helper-only pieces (bends) still join paths
        if any(not c.startswith("H") for c in chain):
            attached += 1
        else:
            unattached += 1
        for a, b in zip(chain, chain[1:]):
            if a != b:
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
    # FIX: T-junctions. A pipe end that lands on the middle of another pipe (not on its end, not on a
    # symbol or point) joins that pipe: the other pipe is split there, so the end connects to both its ends.
    if T_JUNCTIONS:
        free = {}
        for p1, p2, u, v in seg_ends:
            for node, (x, y) in ((u, p1), (v, p2)):
                if node.startswith("H"):
                    free.setdefault(node, (float(x), float(y)))
        for h, (x, y) in free.items():
            for (x1, y1), (x2, y2), u, v in seg_ends:
                if h in (u, v):
                    continue
                # exact prefilter: a hit needs the foot point (on the segment) within tol_px of (x, y)
                if x < min(x1, x2) - tol_px or x > max(x1, x2) + tol_px or \
                        y < min(y1, y2) - tol_px or y > max(y1, y2) + tol_px:
                    continue
                dx, dy = x2 - x1, y2 - y1
                L2 = dx * dx + dy * dy
                if L2 < 1e-9:
                    continue
                t = ((x - x1) * dx + (y - y1) * dy) / L2
                if t <= 0.0 or t >= 1.0:
                    continue
                if math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) <= tol_px:
                    for w in (u, v):
                        if w != h:
                            adj.setdefault(h, set()).add(w)
                            adj.setdefault(w, set()).add(h)
    # FIX: a U-Net connector point marks where a pipe meets a symbol; join it to the symbol whose box it
    # touches (same margin rule as line ends). Without this, pipes stop one step short of their equipment.
    pclass = {n["id"]: n["class"] for n in nodes}
    if CONNECTOR_TO_SYMBOL:
        for pid, (px, py) in pts:
            if pclass.get(pid) != "connector":
                continue
            best = _touching_symbol(syms, px, py)
            if best is not None:
                adj.setdefault(pid, set()).add(best)
                adj.setdefault(best, set()).add(pid)
    edges, seen = [], set()

    def add(u, v):
        key = tuple(sorted((u, v)))
        if u != v and key not in seen:
            seen.add(key)
            edges.append({"source": u, "target": v, "source_of_line": "unet_lines_contracted"})

    for u, nb in adj.items():
        if u.startswith("H"):
            continue
        for v in nb:
            if not v.startswith("H"):
                add(u, v)
    done = set()
    for h in adj:
        if not h.startswith("H") or h in done:
            continue
        comp, stack, real = {h}, [h], set()
        while stack:
            x = stack.pop()
            for y in adj[x]:
                if y.startswith("H"):
                    if y not in comp:
                        comp.add(y)
                        stack.append(y)
                else:
                    real.add(y)
        done |= comp
        real = sorted(real)
        for i in range(len(real)):
            for j in range(i + 1, len(real)):
                add(real[i], real[j])
    return edges, attached, unattached


def candidate_to_graph(cand, tol_px=float(os.environ.get("TAKWEEN_TOL", "12"))):
    nodes = []
    for i, s in enumerate(cand.get("symbols", [])):
        x, y, w, h = _center(s["box"])
        node = {"id": f"S{i}", "class": s["class"], "x": x, "y": y, "w": w, "h": h,
                "source": s.get("source", "yolo"),
                "properties": {k: v for k, v in s.items() if k not in ("box", "class", "source")}}
        if s.get("score") is not None:
            node["confidence"] = float(s["score"])
        nodes.append(node)
    for i, p in enumerate(cand.get("points", [])):
        x, y = float(p["xy"][0]), float(p["xy"][1])
        nodes.append({"id": f"P{i}", "class": p["class"], "x": x, "y": y, "w": 0.0, "h": 0.0,
                      "source": p.get("source", "reconstruction+fusion" if "fusion" in p else "unet"),
                      "properties": {k: v for k, v in p.items() if k not in ("xy", "class", "source")}})
    edges, attached, unattached = _attach_lines(cand, nodes, tol_px)
    stats = {"n_symbols": len(cand.get("symbols", [])), "n_points": len(cand.get("points", [])),
             "n_lines": len(cand.get("lines", [])), "lines_attached": attached,
             "lines_unattached": unattached, "n_edges": len(edges), "tol_px": tol_px}
    return {"nodes": nodes, "edges": edges, "text": cand.get("text", []), "conversion": stats}


def convert_candidates(files, out_root, tol_px=12.0):
    """Write out_root/<stem>/graph/graph.json for each candidate. Returns per-stem conversion stats."""
    stats = {}
    for stem, path in files.items():
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        graph = candidate_to_graph(doc, tol_px)
        target = Path(out_root) / stem / "graph"
        target.mkdir(parents=True, exist_ok=True)
        (target / "graph.json").write_text(json.dumps(graph, indent=1), encoding="utf-8")
        stats[stem] = graph["conversion"]
    return stats
