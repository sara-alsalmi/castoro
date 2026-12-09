"""Flow-direction evidence from arrow symbols.

Flow direction is NEVER asserted by this module. Each pipe gets a state:
  unknown | start_to_end | end_to_start | conflict
A non-unknown state is a candidate, always marked needs_review.

The arrow heuristic compares the centroid of dark pixels inside the arrow box with the box centre,
projected on the pipe tangent. This is unverified: the arrowhead geometry in the drawings has not
been validated, so the method is labelled 'centroid_heuristic_unverified' in every record.
"""
from __future__ import annotations

import numpy as np

from .schema import SOLID, nearest_on_polyline, unit


def attach_flow_evidence(arrows, pipes, gray, cfg):
    """pipes: list of dict(id, points, network). Returns {pipe_id: {state, evidence}}."""
    evidence = {}
    for a in arrows:
        x1, y1, x2, y2 = a["box"]
        c = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
        best = None
        for pipe in pipes:
            if pipe["network"] != SOLID:
                continue
            d, k, _, _ = nearest_on_polyline(c, pipe["points"])
            if d <= cfg.arrow_pipe_px and (best is None or d < best[0]):
                best = (d, pipe, k)
        if best is None:
            continue
        d, pipe, k = best
        pts = np.asarray(pipe["points"], float)
        tangent = unit(pts[k + 1] - pts[k])
        direction, magnitude = None, 0.0
        method = "no_image"
        if gray is not None:
            method = "centroid_heuristic_unverified"
            crop = gray[int(y1):int(np.ceil(y2)), int(x1):int(np.ceil(x2))] < cfg.dark_threshold
            ys, xs = np.nonzero(crop)
            if len(xs) >= 5:
                centroid = np.array([xs.mean() + int(x1), ys.mean() + int(y1)])
                proj = float((centroid - c) @ tangent)
                magnitude = abs(proj) / max(x2 - x1, y2 - y1, 1.0)
                if magnitude >= cfg.arrow_centroid_frac:
                    direction = "start_to_end" if proj > 0 else "end_to_start"
        evidence.setdefault(pipe["id"], []).append(dict(
            arrow_box=[float(v) for v in a["box"]], distance_px=round(d, 2),
            direction=direction, magnitude=round(magnitude, 3), method=method))

    flow = {}
    for pid, evs in evidence.items():
        dirs = {e["direction"] for e in evs if e["direction"]}
        if not dirs:
            state = "unknown"
        elif len(dirs) > 1:
            state = "conflict"
        else:
            state = next(iter(dirs))
        flow[pid] = dict(state=state, evidence=evs)
    return flow


def apply_flow(G, flow):
    """Write flow state onto geometric pipe edges. Direction is candidate-only."""
    for u, v, k, d in G.edges(keys=True, data=True):
        if k not in flow:
            continue
        f = flow[k]
        d["flow_direction"] = f["state"]
        d["flow_evidence"] = f["evidence"]
        if f["state"] == "start_to_end":
            d["flow_candidate_from"], d["flow_candidate_to"] = d["start_node"], d["end_node"]
            d["needs_review"] = True
        elif f["state"] == "end_to_start":
            d["flow_candidate_from"], d["flow_candidate_to"] = d["end_node"], d["start_node"]
            d["needs_review"] = True
        elif f["state"] == "conflict":
            d["needs_review"] = True
