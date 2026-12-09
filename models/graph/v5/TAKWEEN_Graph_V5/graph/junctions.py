"""Junction, elbow and crossing reconstruction.

- A connector with three or more arms (or two arms plus a through-pipe) becomes a junction node.
- A connector with exactly two end-arms is an elbow: no node, the two pieces stay joined.
- A crossing splits the pipes that pass through it. Pipes are NOT joined across a crossing here;
  the topology layer only continues a path straight through it.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from .line_reconstruction import endpoint_xy
from .schema import CONNECTOR, CROSSING, NON_SOLID, SOLID, nearest_on_polyline


def _endpoint_dist(seg, xy):
    pts = np.asarray(seg["points"], float)
    return float(min(np.linalg.norm(xy - pts[0]), np.linalg.norm(xy - pts[-1])))


def _nearby(segs, xy, radius):
    out = []
    for i, s in enumerate(segs):
        d = nearest_on_polyline(xy, s["points"])[0]
        if d <= radius:
            out.append(i)
    return out


def _dedupe(points):
    out = []
    for p in points:
        if not out or np.linalg.norm(np.asarray(p, float) - np.asarray(out[-1], float)) > 1e-6:
            out.append([float(p[0]), float(p[1])])
    return out


def split_at(segs, i, xy):
    """Split segment i at the point xy, which lies in its interior. Returns True if a split happened."""
    s = segs[i]
    _, k, _, _ = nearest_on_polyline(xy, s["points"])
    pts = s["points"]
    first = _dedupe(pts[: k + 1] + [xy.tolist()])
    second = _dedupe([xy.tolist()] + pts[k + 1:])
    if len(first) < 2 or len(second) < 2:
        return False
    segs[i] = dict(s, points=first)
    segs.append(dict(s, points=second))
    return True


def _count_by_type(segs, indices):
    counts = {SOLID: 0, NON_SOLID: 0}
    for i in indices:
        counts[segs[i]["type"]] += 1
    return counts


def reconstruct_junctions(segs, points, cfg):
    """Return (segments, nodes, review). Nodes: dict(kind, xy, ...), kind in {junction, crossing}."""
    nodes, review = [], []
    connectors = sorted((p for p in points if p["class"] == CONNECTOR), key=lambda p: -p.get("score", 0.0))
    for p in connectors:
        xy = np.asarray(p["xy"], float)
        arms = _nearby(segs, xy, cfg.junction_snap_px)
        through = [i for i in arms if _endpoint_dist(segs[i], xy) > cfg.junction_snap_px]
        n = len(arms)
        score = float(p.get("score", 0.0))
        if n >= 3 or (n >= 2 and through):
            for i in through:
                split_at(segs, i, xy)
            needs = n >= 4 or score < cfg.junction_min_score
            reason = "four_arm_connector" if n >= 4 else ("low_score" if score < cfg.junction_min_score else "supported")
            nodes.append(dict(kind="junction", xy=xy.tolist(), arms=n, score=score,
                              needs_review=bool(needs), reason=reason))
        elif n == 2:
            review.append(dict(kind="elbow_connector", xy=xy.tolist(), needs_review=False))
        else:
            review.append(dict(kind="unsupported_connector", xy=xy.tolist(), arms=n, needs_review=True))

    crossings = sorted((p for p in points if p["class"] == CROSSING), key=lambda p: -p.get("score", 0.0))
    for p in crossings:
        xy = np.asarray(p["xy"], float)
        for i in _nearby(segs, xy, cfg.crossing_clearance_px):
            if _endpoint_dist(segs[i], xy) > cfg.crossing_clearance_px:
                split_at(segs, i, xy)
        arms = _nearby(segs, xy, cfg.crossing_clearance_px)
        counts = _count_by_type(segs, arms)
        total = sum(counts.values())
        if total == 0:
            review.append(dict(kind="unsupported_crossing", xy=xy.tolist(), needs_review=True))
            continue
        # One pass-through pipe gives 2 arms; two crossing pipes give 4. Odd counts mean ambiguity.
        odd = any(c in (1, 3) for c in counts.values())
        nodes.append(dict(kind="crossing", xy=xy.tolist(), arms_solid=counts[SOLID],
                          arms_nonsolid=counts[NON_SOLID], score=float(p.get("score", 0.0)),
                          needs_review=bool(odd), reason="odd_arm_count" if odd else "supported"))
    return segs, nodes, review


def assign_endpoints(segs, nodes, cfg):
    """Map (segment, end) -> index into nodes for endpoints that sit on a junction or crossing."""
    if not nodes:
        return {}
    tree = cKDTree(np.array([n["xy"] for n in nodes], float))
    radius = max(cfg.junction_snap_px, cfg.crossing_clearance_px)
    out = {}
    for i in range(len(segs)):
        for e in (0, 1):
            d, j = tree.query(endpoint_xy(segs, i, e))
            if d <= radius:
                out[(i, e)] = int(j)
    return out
