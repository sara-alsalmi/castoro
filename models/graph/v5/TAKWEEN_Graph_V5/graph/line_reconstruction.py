"""Line reconstruction: masks (or a segment fallback) -> skeleton polylines -> cleanup -> gap repair.

Solid and non-solid networks are reconstructed separately and never merged with each other.
Gap repairs are applied automatically only when direction and visual evidence are both strong;
every other candidate is returned as a proposal for engineer review.

Overlapping duplicate pixels are removed by skeletonization of the union mask, so they are not
merged separately. Without a mask, the segment fallback rasterises the saved segments first.
"""
from __future__ import annotations

import cv2
import numpy as np
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize

from .schema import NON_SOLID, SOLID, dense_points, near_box, polyline_length, unit


def rasterize_segments(doc, kind, size, thickness):
    """Fallback when no mask exists: draw the saved segments of one line type."""
    w, h = size
    canvas = np.zeros((h, w), np.uint8)
    for seg in doc.get("lines", []):
        if seg["type"] != kind:
            continue
        p1 = tuple(int(round(v)) for v in seg["p1"])
        p2 = tuple(int(round(v)) for v in seg["p2"])
        cv2.line(canvas, p1, p2, 1, thickness)
    return canvas > 0


def skeleton_to_polylines(skel, epsilon):
    """Trace a 1-pixel skeleton into simplified polylines, visiting each pixel edge once."""
    ys, xs = np.nonzero(skel)
    pix = set(zip(ys.tolist(), xs.tolist()))
    if not pix:
        return []
    adj = {}
    for y, x in pix:
        nb = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                q = (y + dy, x + dx)
                if q not in pix:
                    continue
                # Drop a diagonal step when an orthogonal route exists (avoids shortcuts at corners).
                if dy and dx and ((y + dy, x) in pix or (y, x + dx) in pix):
                    continue
                nb.append(q)
        adj[(y, x)] = nb
    used = set()

    def walk(a, b):
        path = [a, b]
        used.add((a, b))
        used.add((b, a))
        prev, cur = a, b
        while len(adj[cur]) == 2:
            n0, n1 = adj[cur]
            nxt = n1 if n0 == prev else n0
            if (cur, nxt) in used:
                break
            used.add((cur, nxt))
            used.add((nxt, cur))
            path.append(nxt)
            prev, cur = cur, nxt
        return path

    paths = []
    for p in sorted(adj, key=lambda q: (len(adj[q]) == 2, q)):
        for q in adj[p]:
            if (p, q) not in used:
                paths.append(walk(p, q))
    lines = []
    for path in paths:
        arr = np.array([[x, y] for y, x in path], np.float32).reshape(-1, 1, 2)
        simp = cv2.approxPolyDP(arr, epsilon, False).reshape(-1, 2)
        if len(simp) >= 2:
            lines.append(simp.astype(float).tolist())
    return lines


def reconstruct_lines(doc, mask, cfg):
    """Return (segments, provenance). Segments: dict(type, points, origin, repaired, confidence)."""
    size = tuple(doc["size"])
    segments, provenance = [], {}
    for kind, code, min_px in ((SOLID, 1, cfg.solid_min_pixels), (NON_SOLID, 2, cfg.nonsolid_min_pixels)):
        if mask is not None:
            region = mask == code
            origin = "mask"
        else:
            region = rasterize_segments(doc, kind, size, cfg.segment_fallback_thickness)
            origin = "segment_fallback"
        provenance[kind] = origin
        if region.any():
            n, labels, stats, _ = cv2.connectedComponentsWithStats(region.astype(np.uint8), connectivity=8)
            keep = np.zeros(n, bool)
            keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_px
            region = keep[labels]
            skel = skeletonize(region)
        else:
            skel = np.zeros(region.shape, bool)
        for pts in skeleton_to_polylines(skel, cfg.simplify_epsilon):
            segments.append({"type": kind, "points": pts, "origin": origin, "repaired": False, "confidence": 1.0})
    return segments, provenance


def endpoint_list(segs, kind):
    return [(i, e) for i, s in enumerate(segs) if s["type"] == kind for e in (0, 1)]


def endpoint_xy(segs, i, e):
    pts = segs[i]["points"]
    return np.asarray(pts[0] if e == 0 else pts[-1], float)


def endpoint_degrees(segs, kind, tol=2.0):
    """Return (ids, degree_per_id, positions). Degree counts endpoints of the same type within tol."""
    ids = endpoint_list(segs, kind)
    if not ids:
        return ids, np.zeros(0, int), np.zeros((0, 2))
    pos = np.array([endpoint_xy(segs, i, e) for i, e in ids])
    groups = cKDTree(pos).query_ball_point(pos, tol)
    return ids, np.array([len(g) for g in groups]), pos


def outward(seg, end, k=3):
    """Unit vector pointing from the segment interior out through the given end."""
    pts = np.asarray(seg["points"], float)
    if end == 0:
        return unit(pts[0] - pts[min(k, len(pts) - 1)])
    return unit(pts[-1] - pts[max(len(pts) - 1 - k, 0)])


def prune_spurs(segs, cfg, boxes=()):
    """Remove short dead-end stubs that hang off a branch. Stubs touching equipment are kept."""
    remove = set()
    for kind in (SOLID, NON_SOLID):
        ids, deg, pos = endpoint_degrees(segs, kind)
        deg_of = {k: int(v) for k, v in zip(ids, deg)}
        for i, s in enumerate(segs):
            if s["type"] != kind or polyline_length(s["points"]) >= cfg.spur_length_px:
                continue
            d0, d1 = deg_of[(i, 0)], deg_of[(i, 1)]
            if not ((d0 == 1 and d1 >= 3) or (d1 == 1 and d0 >= 3)):
                continue
            free_end = 0 if d0 == 1 else 1
            if near_box(endpoint_xy(segs, i, free_end), boxes, cfg.port_tol_px):
                continue
            remove.add(i)
    removed = [segs[i] for i in sorted(remove)]
    kept = [s for i, s in enumerate(segs) if i not in remove]
    return kept, removed


def merge_collinear(segs, cfg):
    """Join two same-type pieces that meet at a point where exactly two ends coincide and turn < angle."""
    cos_t = np.cos(np.radians(cfg.collinear_angle_deg))
    merges = 0
    while True:
        found = None
        for kind in (SOLID, NON_SOLID):
            ids, _, pos = endpoint_degrees(segs, kind)
            if len(ids) < 2:
                continue
            nb = cKDTree(pos).query_ball_point(pos, 2.0)
            for k, (i, e) in enumerate(ids):
                if len(nb[k]) != 2:
                    continue
                j = next(q for q in nb[k] if q != k)
                i2, e2 = ids[j]
                if i2 == i or len(nb[j]) != 2:
                    continue
                if float(outward(segs[i], e) @ (-outward(segs[i2], e2))) < cos_t:
                    continue
                found = (i, e, i2, e2)
                break
            if found:
                break
        if found is None:
            break
        i, e, i2, e2 = found
        pa = list(segs[i]["points"])
        pb = list(segs[i2]["points"])
        if e == 0:
            pa = pa[::-1]  # shared node now at the end of pa
        if e2 == 1:
            pb = pb[::-1]  # shared node now at the start of pb
        segs[i] = dict(segs[i], points=pa + pb[1:])
        del segs[i2]
        merges += 1
    return segs, merges


def make_evidence(image_rgb, cfg):
    """Return support(p, q): fraction of the bridge p->q that lies on dark image pixels, or None."""
    if image_rgb is None:
        return None
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    dark = (gray < cfg.dark_threshold).astype(np.uint8)
    dark = cv2.dilate(dark, np.ones((cfg.ink_window, cfg.ink_window), np.uint8)) > 0
    h, w = dark.shape

    def support(p, q):
        p = np.asarray(p, float)
        q = np.asarray(q, float)
        n = max(4, int(np.linalg.norm(q - p)) + 1)
        t = np.linspace(0.0, 1.0, n)
        xy = p[None] + t[:, None] * (q - p)[None]
        x = np.round(xy[:, 0]).astype(int)
        y = np.round(xy[:, 1]).astype(int)
        ok = (x >= 0) & (y >= 0) & (x < w) & (y < h)
        hits = np.zeros(n, bool)
        hits[ok] = dark[y[ok], x[ok]]
        return float(hits.mean())

    return support


def repair_gaps(segs, node_points, evidence, cfg):
    """Bridge dangling same-type endpoints.

    Returns (segments, applied_repairs, proposals). A bridge is applied only when it is the unique
    candidate for both ends, the direction is strictly aligned, visual ink support is high, and no
    other same-type pipe runs alongside it. Everything else is a proposal.
    """
    node_tree = cKDTree(np.asarray(node_points, float).reshape(-1, 2)) if len(node_points) else None
    applied, proposals = [], []
    for kind in (SOLID, NON_SOLID):
        ids, deg, pos = endpoint_degrees(segs, kind)
        if len(ids) < 2:
            continue
        dangling = deg == 1
        if node_tree is not None:
            dangling &= node_tree.query(pos)[0] > cfg.junction_snap_px
        dense, owner = [], []
        for i, s in enumerate(segs):
            if s["type"] == kind:
                d = dense_points(s["points"], 1.0)
                dense.append(d)
                owner.append(np.full(len(d), i))
        dtree = cKDTree(np.vstack(dense))
        owner = np.concatenate(owner)
        pairs = [(a, b) for a, b in cKDTree(pos).query_pairs(cfg.gap_max_px)
                 if dangling[a] and dangling[b] and ids[a][0] != ids[b][0]]
        cands = []
        for a, b in pairs:
            ia, ea = ids[a]
            ib, eb = ids[b]
            pa, pb = pos[a], pos[b]
            d = pb - pa
            dist = float(np.linalg.norm(d))
            if dist < 1e-6:
                continue
            u = d / dist
            ca = float(outward(segs[ia], ea) @ u)
            cb = float(outward(segs[ib], eb) @ (-u))
            cos = min(ca, cb)
            if cos < cfg.gap_direction_cos_min:
                continue
            ts = np.linspace(0.0, 1.0, max(3, int(dist)) + 1)[:, None]
            samples = pa + ts * d
            if node_tree is not None and node_tree.query(samples)[0].min() <= cfg.junction_snap_px:
                continue
            near = dtree.query_ball_point((pa + pb) / 2, cfg.parallel_clearance_px)
            if any(owner[q] not in (ia, ib) for q in near):
                continue  # another same-type pipe runs alongside: do not bridge
            ink = evidence(pa, pb) if evidence is not None else None
            score = None if ink is None else ink * cos
            cands.append(dict(a=a, b=b, ia=ia, ea=ea, ib=ib, eb=eb, pa=pa, pb=pb,
                              dist=dist, cos=cos, ink=ink, score=score))
        by_end = {}
        for c in cands:
            by_end.setdefault(c["a"], []).append(c)
            by_end.setdefault(c["b"], []).append(c)
        bridges = []
        for c in cands:
            ambiguous = len(by_end[c["a"]]) > 1 or len(by_end[c["b"]]) > 1
            if c["ink"] is None:
                reason = "no_visual_evidence"
            elif c["ink"] < cfg.gap_ink_min:
                reason = "weak_visual_support"
            elif c["cos"] < cfg.gap_direction_cos_auto:
                reason = "direction_not_strict"
            elif ambiguous:
                reason = "ambiguous_candidate"
            elif c["score"] < cfg.gap_auto_score:
                reason = "score_below_threshold"
            else:
                reason = None
            record = dict(kind=kind, from_segment=int(c["ia"]), to_segment=int(c["ib"]),
                          gap_px=round(c["dist"], 2), direction_cos=round(c["cos"], 3),
                          visual_support=None if c["ink"] is None else round(c["ink"], 3),
                          start=c["pa"].tolist(), end=c["pb"].tolist())
            if reason is None:
                bridges.append(dict(type=kind, points=[c["pa"].tolist(), c["pb"].tolist()],
                                    origin="gap_repair", repaired=True, confidence=float(c["score"])))
                applied.append(dict(record, status="applied"))
            else:
                proposals.append(dict(record, status="proposal", reason=reason))
        segs.extend(bridges)
    return segs, applied, proposals
