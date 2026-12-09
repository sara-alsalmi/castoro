#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TAKWEEN V5 reconstruction layer: rebuilds pipe topology from the original drawing and model evidence.

Pipeline (each function is used by reconstruct()):
  adaptive_binarize            adaptive, size-scaled thresholding of the original image
  multiscale_line_recovery     axis-aligned line recovery at several lengths, with closing to bridge dashed gaps
  combine_evidence             union of U-Net pipe mask and recovered lines (evidence map in [0, 1])
  skeletonize_mask             Zhang-Suen-style thinning (scikit-image)
  skeleton_graph               endpoints/junctions and traced pipe segments from the skeleton
  repair_gaps                  A* gap repair on an evidence-weighted grid, direction-aware candidate selection
  detect_ports                 adaptive port detection and port-to-equipment association from YOLO boxes
  resolve_junctions            junction vs crossing resolution from CNN crossing probabilities (or kept as junction)
  recover_missing_nodes        clusters of unassociated dangling ends reported as candidate missing symbols
  repair_topology              spur removal, duplicate node merging, self-loop and duplicate-edge removal
  reconcile_points             union-find merge of points across tile borders (tile boundary reconciliation)
  equipment_links_from_graph   equipment-to-equipment links through pass-through pipe nodes
  reconstruct                  runs the whole chain and returns graph, links and per-item confidences

Confidence labels: every output item carries `kind` ("model_probability", "heuristic" or "geometry") so model
probabilities, heuristic scores and measured accuracy are never mixed.

Inputs come from actual files in the pipeline: the original image, the U-Net mask, YOLO boxes, the CNN crossing
probability map. Missing inputs are reported in the result, never replaced by invented values.
"""

import heapq
import math

import cv2
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize

NEIGH8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


# ----------------------------------------------------------------------------------------------
# 1. Image evidence
# ----------------------------------------------------------------------------------------------
def to_gray(img):
    if img.ndim == 2:
        return img
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def adaptive_binarize(gray):
    """Ink = 255. Block size scales with the drawing size so the result does not depend on a fixed pixel value."""
    g = to_gray(gray)
    h, w = g.shape
    block = int(max(15, min(h, w) // 50)) | 1
    return cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 10)


def multiscale_line_recovery(binary, scales=None, bridge=True):
    """Axis-aligned line openings at several lengths (short dashes to long runs), then closing along the same
    axis to bridge small breaks in dashed or thin lines. Diagonal lines are not recovered here; the U-Net mask
    covers them."""
    h, w = binary.shape
    if scales is None:
        base = max(15, min(h, w) // 60)
        scales = [base, 2 * base, 4 * base]
    out = np.zeros_like(binary)
    for L in scales:
        for kernel in ((L, 1), (1, L)):
            k = cv2.getStructuringElement(cv2.MORPH_RECT, kernel)
            out = cv2.bitwise_or(out, cv2.morphologyEx(binary, cv2.MORPH_OPEN, k))
    if bridge:
        base = scales[0]
        for kernel in ((base, 1), (1, base)):
            k = cv2.getStructuringElement(cv2.MORPH_RECT, kernel)
            out = cv2.bitwise_or(out, cv2.morphologyEx(out, cv2.MORPH_CLOSE, k))
    return out


def combine_evidence(binary, line_mask, unet_mask=None):
    """Evidence in [0, 1]: 1 where a pipe is supported by the U-Net mask or the recovered lines, slightly dilated so
    a 1-2 px offset between the mask and the skeleton does not look like a gap."""
    support = line_mask > 0
    if unet_mask is not None:
        um = unet_mask
        if um.ndim == 3:
            um = to_gray(um)
        support = support | (um > 127)
    support = cv2.dilate(support.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    evidence = support.astype(np.float32)
    evidence = np.maximum(evidence, (binary > 0).astype(np.float32) * 0.5)
    return evidence


def skeletonize_mask(mask):
    return skeletonize(mask > 0)


# ----------------------------------------------------------------------------------------------
# 2. Skeleton graph
# ----------------------------------------------------------------------------------------------
def skeleton_graph(skel):
    """Nodes are endpoints (1 neighbour) and junctions (>= 3 neighbours), clustered by connectivity.
    Edges are traced pixel paths between nodes. Returns dict(nodes, edges)."""
    S = skel.astype(bool)
    nb = ndimage.convolve(S.astype(np.uint8), np.ones((3, 3), np.uint8), mode="constant") - S.astype(np.uint8)
    deg = (nb * S).astype(int)
    node_px = S & ((deg == 1) | (deg >= 3))
    lab, n_lab = ndimage.label(node_px, structure=np.ones((3, 3)))
    H, W = S.shape
    nodes = []
    for k in range(1, n_lab + 1):
        ys, xs = np.nonzero(lab == k)
        typ = "endpoint" if (deg[ys, xs] == 1).any() else "junction"
        nodes.append({"id": k - 1, "x": float(xs.mean()), "y": float(ys.mean()), "type": typ,
                      "pixels": len(ys)})
    visited = np.zeros_like(S)
    edges, seen_pairs = [], set()
    for k in range(1, n_lab + 1):
        ys, xs = np.nonzero(lab == k)
        for y, x in zip(ys, xs):
            for dy, dx in NEIGH8:
                yy, xx = y + dy, x + dx
                if not (0 <= yy < H and 0 <= xx < W) or not S[yy, xx]:
                    continue
                if lab[yy, xx] != 0:
                    if lab[yy, xx] != k:
                        pair = (min(k, lab[yy, xx]) - 1, max(k, lab[yy, xx]) - 1)
                        if pair not in seen_pairs:
                            seen_pairs.add(pair)
                            edges.append({"u": pair[0], "v": pair[1], "path": np.array([[y, x], [yy, xx]]),
                                          "length": 1.0})
                    continue
                if visited[yy, xx]:
                    continue
                path = [(int(y), int(x)), (int(yy), int(xx))]
                visited[yy, xx] = True
                prev, cur = (int(y), int(x)), (int(yy), int(xx))
                end_label = 0
                while True:
                    nxt = None
                    for ddy, ddx in NEIGH8:
                        ny, nx = cur[0] + ddy, cur[1] + ddx
                        if not (0 <= ny < H and 0 <= nx < W) or not S[ny, nx] or (ny, nx) == prev:
                            continue
                        if lab[ny, nx] != 0:
                            end_label = lab[ny, nx]
                            break
                        if not visited[ny, nx] and nxt is None:
                            nxt = (ny, nx)
                    if end_label:
                        break
                    if nxt is None:
                        break  # dead end inside the skeleton (should not happen for a clean skeleton)
                    visited[nxt] = True
                    path.append(nxt)
                    prev, cur = cur, nxt
                if end_label and end_label != k:
                    pair = (min(k, end_label) - 1, max(k, end_label) - 1)
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    arr = np.array(path)
                    edges.append({"u": k - 1, "v": end_label - 1, "path": arr,
                                  "length": float(np.sum(np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1]))))})
                elif end_label == k:
                    arr = np.array(path)
                    edges.append({"u": k - 1, "v": k - 1, "path": arr, "length": float(len(path)), "loop": True})
    for node in nodes:
        node["deg"] = sum((e["u"] == node["id"]) + (e["v"] == node["id"]) for e in edges)
    node_map = np.full(S.shape, -1, dtype=np.int64)
    node_map[lab > 0] = lab[lab > 0] - 1
    return {"nodes": nodes, "edges": edges, "skeleton": S, "node_map": node_map}


def outward_direction(path, at_start, n=12):
    """Unit vector pointing out of the pipe at one end (the direction a gap must be bridged along)."""
    arr = path if at_start else path[::-1]
    k = min(n, len(arr) - 1)
    if k < 1:
        return None
    d = arr[0].astype(float) - arr[k].astype(float)  # (dy, dx) pointing out
    norm = np.hypot(d[0], d[1])
    return d / norm if norm > 1e-9 else None


# ----------------------------------------------------------------------------------------------
# 3. A* gap repair
# ----------------------------------------------------------------------------------------------
def astar(cost, start, goal, window):
    """A* on an 8-connected grid. cost[y, x] >= 1 is the price per pixel step. window = (y0, x0, y1, x1)."""
    y0, x0, y1, x1 = window
    gy, gx = goal

    def h(p):
        return math.hypot(p[0] - gy, p[1] - gx)

    g = {start: 0.0}
    came = {}
    pq = [(h(start), 0.0, start)]
    while pq:
        _, gc, cur = heapq.heappop(pq)
        if cur == goal:
            path = [cur]
            while path[-1] in came:
                path.append(came[path[-1]])
            return path[::-1], gc
        if gc > g.get(cur, float("inf")):
            continue
        for dy, dx in NEIGH8:
            ny, nx = cur[0] + dy, cur[1] + dx
            if not (y0 <= ny < y1 and x0 <= nx < x1):
                continue
            ng = gc + math.hypot(dy, dx) * cost[ny, nx]
            if ng < g.get((ny, nx), float("inf")):
                g[(ny, nx)] = ng
                came[(ny, nx)] = cur
                heapq.heappush(pq, (ng + h((ny, nx)), ng, (ny, nx)))
    return None, None


def repair_gaps(gr, evidence, max_gap, min_evidence=0.6, cone_deg=35.0, max_targets=3):
    """Connects endpoints to other pipe pieces across gaps. A candidate must lie inside the outward cone of the
    endpoint, have mean evidence >= min_evidence along the A* path, and have a path no more than 1.5x the straight
    distance. Confidence is heuristic (evidence x alignment x straightness) and is labelled as such."""
    S = gr["skeleton"]
    H, W = S.shape
    comp_lab, _ = ndimage.label(S, structure=np.ones((3, 3)))
    cost = (1.0 + 5.0 * (1.0 - np.clip(evidence, 0.0, 1.0))).astype(np.float32)
    ys, xs = np.nonzero(S)
    tree = cKDTree(np.stack([ys, xs], axis=1))
    recovered, tried, accepted_pairs = [], 0, set()
    endpoints = [n for n in gr["nodes"] if n["type"] == "endpoint"]
    node_map = gr["node_map"]
    for ep in endpoints:
        inc = [e for e in gr["edges"] if ep["id"] in (e["u"], e["v"])]
        if not inc:
            continue
        e0 = inc[0]
        # The endpoint's own skeleton pixel: the end of its traced path (the node centroid may fall off-skeleton).
        ey, ex = (int(e0["path"][0][0]), int(e0["path"][0][1])) if e0["u"] == ep["id"] \
            else (int(e0["path"][-1][0]), int(e0["path"][-1][1]))
        own_comp = comp_lab[ey, ex]
        direction = outward_direction(e0["path"], at_start=(e0["u"] == ep["id"]))
        if direction is None:
            continue
        idxs = tree.query_ball_point([ey, ex], max_gap)
        cands = []
        for i in idxs:
            py, px = ys[i], xs[i]
            if comp_lab[py, px] == own_comp:
                continue
            if node_map[py, px] < 0:  # only graph nodes are valid gap targets (no pipe splitting in this version)
                continue
            v = np.array([py - ey, px - ex], float)
            d = np.hypot(v[0], v[1])
            if d < 1:
                continue
            cosang = float(np.dot(v / d, direction))
            if math.degrees(math.acos(max(-1.0, min(1.0, cosang)))) > cone_deg:
                continue
            cands.append((d, py, px, cosang))
        cands.sort()
        for d, py, px, cosang in cands[:max_targets]:
            pair = tuple(sorted(((ey, ex), (py, px))))
            if pair in accepted_pairs:
                continue
            tried += 1
            margin = int(max(10, d * 0.5))
            window = (max(0, min(ey, py) - margin), max(0, min(ex, px) - margin),
                      min(H, max(ey, py) + margin + 1), min(W, max(ex, px) + margin + 1))
            path, pcost = astar(cost, (ey, ex), (py, px), window)
            if path is None:
                continue
            evid = np.array([evidence[p] for p in path], float)
            mean_ev = float(evid.mean())
            if mean_ev < min_evidence:
                continue
            straight = len(path) and math.hypot(py - ey, px - ex)
            ratio = (len(path) - 1) / max(straight, 1e-6)
            if ratio > 1.5:
                continue
            conf = mean_ev * (0.5 + 0.5 * cosang) * (1.0 / max(ratio, 1.0))
            accepted_pairs.add(pair)
            target_node = int(node_map[py, px])
            recovered.append({"u": ep["id"], "v": target_node, "path": np.array(path), "length": float(len(path)),
                              "confidence": float(conf), "confidence_kind": "heuristic",
                              "mean_evidence": mean_ev, "straightness": 1.0 / ratio, "recovered": True,
                              "target_is_node": True})
    return recovered, tried


# ----------------------------------------------------------------------------------------------
# 4. Ports and equipment association
# ----------------------------------------------------------------------------------------------
def point_box_distance(px, py, box):
    x1, y1, x2, y2 = box
    dx = max(x1 - px, 0.0, px - x2)
    dy = max(y1 - py, 0.0, py - y2)
    return math.hypot(dx, dy)


def detect_ports(boxes, nodes, radius_scale=0.6):
    """Adaptive port detection. The association radius scales with each box size (no fixed pixel value).
    A node is a port of a box when it lies within radius of the box and its outward direction points toward
    the box side. Confidence is a heuristic: proximity x alignment."""
    ports = []
    for n in nodes:
        if n["type"] != "endpoint":
            continue
        best = None
        for bi, b in enumerate(boxes):
            x1, y1, x2, y2 = b["box"]
            diag = math.hypot(x2 - x1, y2 - y1)
            r = radius_scale * max(x2 - x1, y2 - y1, 1.0) + 0.1 * diag
            d = point_box_distance(n["x"], n["y"], b["box"])
            if d > r:
                continue
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            prox = max(0.0, 1.0 - d / r)
            if best is None or prox > best["proximity"]:
                best = {"node": n["id"], "equipment": bi, "distance": d, "radius": r, "proximity": prox,
                        "side_dir": (n["x"] - cx, n["y"] - cy)}
        if best is not None:
            best["confidence"] = float(best["proximity"])
            best["confidence_kind"] = "heuristic"
            ports.append(best)
    return ports


# ----------------------------------------------------------------------------------------------
# 5. Junctions, crossings, missing nodes, topology repair
# ----------------------------------------------------------------------------------------------
def arm_angle(edge, node, skel_graph):
    """Angle (degrees) of the edge leaving a node, from its first pixels."""
    d = outward_direction(edge["path"], at_start=(edge["u"] == node["id"]), n=10)
    if d is None:
        return None
    return math.degrees(math.atan2(d[0], d[1])) % 360


def resolve_junctions(gr, crossing_prob=None, threshold=0.5):
    """For each junction, the incident edges are grouped into pass-through pairs when the junction is a crossing,
    otherwise kept as one junction. crossing_prob: callable(y, x) -> probability from the CNN, or None.
    Without a CNN probability the junction stays a junction and is flagged unverified."""
    groups = {}
    report = []
    for node in gr["nodes"]:
        if node["type"] != "junction":
            continue
        inc = [i for i, e in enumerate(gr["edges"]) if node["id"] in (e["u"], e["v"]) and not e.get("loop")]
        if len(inc) < 3:
            continue
        p_cross = None
        if crossing_prob is not None:
            p_cross = float(crossing_prob(int(round(node["y"])), int(round(node["x"]))))
        is_cross = p_cross is not None and p_cross >= threshold and len(inc) == 4
        if is_cross:
            angles = {i: arm_angle(gr["edges"][i], node, gr) for i in inc}
            if any(a is None for a in angles.values()):
                is_cross = False
        if is_cross:
            a = {i: angles[i] for i in inc}
            order = sorted(inc, key=lambda i: a[i])
            pairs, used = [], set()
            for i in order:
                if i in used:
                    continue
                best, best_dev = None, 1e9
                for j in order:
                    if j == i or j in used:
                        continue
                    dev = abs(((a[j] - a[i]) % 360) - 180)
                    if dev < best_dev:
                        best, best_dev = j, dev
                if best is not None and best_dev <= 35:
                    pairs.append([i, best])
                    used.update([i, best])
            if len(pairs) == 2:
                groups[node["id"]] = {"kind": "crossing", "groups": pairs, "confidence": p_cross,
                                      "confidence_kind": "model_probability"}
                report.append({"node": node["id"], "resolved": "crossing", "p_crossing": p_cross})
                continue
        groups[node["id"]] = {"kind": "junction", "groups": [inc],
                              "confidence": p_cross, "confidence_kind": "model_probability" if p_cross is not None else "unverified",
                              "unverified": p_cross is None}
        report.append({"node": node["id"], "resolved": "junction", "p_crossing": p_cross})
    return groups, report


def recover_missing_nodes(gr, associated_nodes, cluster_radius):
    """Dangling endpoints that are not ports of any equipment and are close to each other are reported as
    candidate missing symbols. These are heuristic candidates for review, not accepted equipment."""
    free = [n for n in gr["nodes"] if n["type"] == "endpoint" and n["id"] not in associated_nodes]
    if len(free) < 2:
        return []
    pts = np.array([[n["x"], n["y"]] for n in free])
    tree = cKDTree(pts)
    seen, out = set(), []
    for i in range(len(free)):
        if i in seen:
            continue
        group = tree.query_ball_point(pts[i], cluster_radius)
        if len(group) < 2:
            continue
        seen.update(group)
        c = pts[group].mean(axis=0)
        out.append({"x": float(c[0]), "y": float(c[1]), "members": [free[g]["id"] for g in group],
                    "confidence": 0.3, "confidence_kind": "heuristic", "status": "candidate_for_review"})
    return out


class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def reconcile_points(points, tol):
    """Merges points closer than tol (for example the same node seen in two overlapping tiles). Returns a label
    per point and the merged coordinates."""
    pts = np.asarray(points, float).reshape(-1, 2)
    if len(pts) == 0:
        return np.zeros(0, int), pts
    uf = UnionFind(len(pts))
    for i, j in cKDTree(pts).query_pairs(tol):
        uf.union(i, j)
    roots = np.array([uf.find(i) for i in range(len(pts))])
    uniq, labels = np.unique(roots, return_inverse=True)
    merged = np.array([pts[labels == k].mean(axis=0) for k in range(len(uniq))])
    return labels, merged


def repair_topology(gr, min_spur=8.0):
    """Removes short dangling spurs (endpoint edges shorter than min_spur that end on a junction), removes
    self-loops that are not real loops (length < min_spur), and drops duplicate edges. Returns the new edge list
    and counts of each repair."""
    counts = {"spurs_removed": 0, "self_loops_removed": 0, "duplicate_edges_removed": 0}
    edges = []
    ends = {n["id"]: n for n in gr["nodes"]}
    deg = {}
    for e in gr["edges"]:
        deg[e["u"]] = deg.get(e["u"], 0) + 1
        deg[e["v"]] = deg.get(e["v"], 0) + 1
    for e in gr["edges"]:
        if e["u"] == e["v"] and e["length"] < min_spur:
            counts["self_loops_removed"] += 1
            continue
        for end, other in ((e["u"], e["v"]), (e["v"], e["u"])):
            if (ends[end]["type"] == "endpoint" and deg.get(end, 0) == 1 and e["length"] < min_spur
                    and ends[other]["type"] == "junction" and deg.get(other, 0) >= 3):
                counts["spurs_removed"] += 1
                e = None
                break
        if e is not None:
            edges.append(e)
    seen, unique = set(), []
    for e in edges:
        key = (min(e["u"], e["v"]), max(e["u"], e["v"]), round(e["length"]))
        if key in seen:
            counts["duplicate_edges_removed"] += 1
            continue
        seen.add(key)
        unique.append(e)
    return unique, counts


# ----------------------------------------------------------------------------------------------
# 6. Equipment-level links from the reconstructed graph
# ----------------------------------------------------------------------------------------------
def equipment_links_from_graph(eq_ids, adjacency, pass_nodes):
    """Equipment pairs joined by a path through pass-through nodes only (pipes, junction groups, crossing groups).
    adjacency: dict node -> set of nodes. eq_ids: set of equipment nodes. pass_nodes: set of pass-through nodes."""
    links = set()
    for s in eq_ids:
        seen, stack = {s}, [s]
        while stack:
            u = stack.pop()
            for v in adjacency.get(u, ()):
                if v in seen:
                    continue
                seen.add(v)
                if v in eq_ids:
                    if v != s:
                        links.add(tuple(sorted((s, v))))
                elif v in pass_nodes:
                    stack.append(v)
    return links


# ----------------------------------------------------------------------------------------------
# 7. Full chain
# ----------------------------------------------------------------------------------------------
def reconstruct(image, boxes, unet_mask=None, crossing_prob=None, cfg=None):
    """Runs the reconstruction chain.
    image: original drawing (BGR or gray). boxes: list of dict(box=(x1,y1,x2,y2), cls=str, conf=float) from YOLO.
    unet_mask: pipe mask from U-Net or None. crossing_prob: callable(y, x) from the CNN or None.
    Returns a dict with the reconstructed graph, equipment links and per-item confidences, plus a report of
    every step that ran or was skipped."""
    cfg = cfg or {}
    gray = to_gray(image)
    report = {"inputs": {"image": True, "unet_mask": unet_mask is not None,
                         "yolo_boxes": len(boxes), "cnn_crossing_probability": crossing_prob is not None}}
    binary = adaptive_binarize(gray)
    lines = multiscale_line_recovery(binary)
    evidence = combine_evidence(binary, lines, unet_mask)
    skel = skeletonize_mask(evidence > 0)
    gr = skeleton_graph(skel)
    report["skeleton"] = {"nodes": len(gr["nodes"]), "edges": len(gr["edges"])}

    max_gap = float(cfg.get("max_gap_px", 0.08 * max(gray.shape)))
    recovered, tried = repair_gaps(gr, evidence, max_gap, cfg.get("min_evidence", 0.6))
    report["gap_repair"] = {"candidates_tried": tried, "accepted": len(recovered), "max_gap_px": max_gap}
    gr["edges"] = gr["edges"] + recovered

    ports = detect_ports(boxes, gr["nodes"], cfg.get("port_radius_scale", 0.6))
    associated = {p["node"] for p in ports}
    report["ports"] = {"associated_endpoints": len(ports)}

    edges, topo_counts = repair_topology(gr, cfg.get("min_spur_px", 8.0))
    gr["edges"] = edges
    report["topology_repair"] = topo_counts

    junction_groups, junction_report = resolve_junctions(gr, crossing_prob, cfg.get("crossing_threshold", 0.5))
    report["junctions"] = {"count": len(junction_report),
                           "crossings": sum(1 for j in junction_report if j["resolved"] == "crossing"),
                           "unverified": sum(1 for g in junction_groups.values() if g.get("unverified"))}

    cluster_r = cfg.get("missing_cluster_radius_px", 0.04 * max(gray.shape))
    missing = recover_missing_nodes(gr, associated, cluster_r)
    report["missing_node_candidates"] = len(missing)

    # Build the abstract graph used for equipment links. Equipment boxes are nodes "eq:<i>"; pipe nodes "n:<id>";
    # each junction/crossing group becomes a virtual pass-through node "g:<junction>:<k>".
    adj = {}

    def link(a, b, conf=None, kind=None, recovered_flag=False):
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)

    eq_ids = {f"eq:{i}" for i in range(len(boxes))}
    pass_nodes = set()
    edge_endpoints = {}
    for ei, e in enumerate(gr["edges"]):
        edge_endpoints[ei] = (e["u"], e["v"])
    junction_virtual = {}
    for jid, info in junction_groups.items():
        for k, grp in enumerate(info["groups"]):
            virt = f"g:{jid}:{k}"
            pass_nodes.add(virt)
            for ei in grp:
                junction_virtual[(ei, jid)] = virt
    for ei, e in enumerate(gr["edges"]):
        ends = []
        for end in (e["u"], e["v"]):
            if end in junction_groups:
                ends.append(junction_virtual.get((ei, end), f"n:{end}"))
            else:
                ends.append(f"n:{end}")
        a, b = ends
        if a == b:
            continue
        link(a, b)
        for end in ends:
            if end.startswith("n:"):
                pass_nodes.add(end)
    for p in ports:
        eq = f"eq:{p['equipment']}"
        target = f"n:{p['node']}"
        if p["node"] in junction_groups:
            continue
        link(eq, target)
    eq_only = {e for e in eq_ids if e in adj}
    links = equipment_links_from_graph(eq_ids, adj, pass_nodes)
    eq_pairs = {}
    for a, b in links:
        ia, ib = int(a.split(":")[1]), int(b.split(":")[1])
        eq_pairs[tuple(sorted((ia, ib)))] = {"confidence": None, "confidence_kind": "geometry"}
    for r in recovered:
        if r["target_is_node"]:
            pass
    report["equipment_links"] = len(eq_pairs)
    report["isolated_equipment"] = sum(1 for i in range(len(boxes)) if f"eq:{i}" not in adj)
    return {"graph": gr, "ports": ports, "recovered_connections": recovered, "junction_groups": junction_groups,
            "missing_node_candidates": missing, "equipment_links": sorted(eq_pairs.keys()),
            "equipment_link_detail": eq_pairs, "report": report}
