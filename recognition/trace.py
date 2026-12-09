"""Pipe tracing: U-Net line mask + YOLO symbols -> a PID2Graph-style graph.

Why: Graph Builder V5 predicts which equipment pairs are linked (k nearest neighbours + a learned
classifier). It does not follow the drawn lines, so a link that is not among the neighbours can never be
found (candidate recall 0.59 on OPEN100/7 in V5's own report), and its output has no pipe geometry. The
U-Net line head is strong (line F1 0.945, v3 README), so here the pipes are followed pixel by pixel.

Output nodes use the PID2Graph labels, so the same converter turns both this graph and a reference
GraphML into graph.json:
  symbols   label = YOLO class (valve, pump, tank, general, instrumentation, inlet/outlet, arrow)
  connector where a pipe meets a symbol outline (degree 2: symbol + pipe)
  crossing  a line-line meeting: corner (degree 2), tee (3), cross (4); also an open line end (1)
Every coordinate is in ORIGINAL image pixels. Each edge carries `conf`: the mean U-Net line probability
along its pixels (a model output, not a calibrated probability).
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import cv2
import networkx as nx
import numpy as np
from skimage.morphology import skeletonize

log = logging.getLogger("recognition.trace")

# all distances in MODEL pixels (the sheet scaled to ~7000 px wide)
SYMBOL_PAD = 3          # a box is grown by this before lines are cut at it
ATTACH_PX = 28          # a line end this close to a (grown) box belongs to the symbol (~13 px at sheet scale)
SPUR_PX = 18            # an open stub shorter than this is noise
GAP_SOLID_PX = 45       # a line gap bridged when both ends face each other (crossing drawn with a gap)
GAP_SIGNAL_PX = 70      # dashed signal lines have longer gaps
T_SNAP_PX = 18          # an open end this close to another line, facing it, is a tee
SIMPLIFY_PX = 2.5       # polyline simplification tolerance
MIN_SEGMENT_PX = 4

NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


@dataclass
class Seg:
    a: int                         # node id at path[0]
    b: int                         # node id at path[-1]
    path: np.ndarray               # (n, 2) x, y model pixels
    kind: str                      # solid | non-solid
    conf: float


@dataclass
class TraceResult:
    graph: nx.Graph
    stats: dict = field(default_factory=dict)


def _box_gap(box, x, y) -> float:
    return math.hypot(max(box[0] - x, 0.0, x - box[2]), max(box[1] - y, 0.0, y - box[3]))


def _boxes_gap(a, b) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def _skeleton(mask: np.ndarray) -> np.ndarray:
    m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    return skeletonize(m > 0)


def _neighbours(sk: np.ndarray) -> np.ndarray:
    k = np.ones((3, 3), np.float32)
    k[1, 1] = 0
    return cv2.filter2D(sk.astype(np.float32), -1, k, borderType=cv2.BORDER_CONSTANT).astype(np.int32) * sk


def _order(pixels: np.ndarray, start_hint=None) -> np.ndarray:
    """Order the pixels of one 1-px-wide path (rows y, x) from one end to the other."""
    pts = {(int(y), int(x)) for y, x in pixels}
    if len(pts) == 1:
        return np.array([[pixels[0][1], pixels[0][0]]])

    def nbrs(p):
        return [(p[0] + dy, p[1] + dx) for dy, dx in NB if (p[0] + dy, p[1] + dx) in pts]

    ends = [p for p in pts if len(nbrs(p)) == 1]
    start = ends[0] if ends else next(iter(pts))
    if start_hint is not None and ends:
        start = min(ends, key=lambda p: (p[0] - start_hint[0]) ** 2 + (p[1] - start_hint[1]) ** 2)
    out, seen, cur = [start], {start}, start
    while True:
        nxt = [q for q in nbrs(cur) if q not in seen]
        if not nxt:
            break
        # prefer 4-neighbours so a diagonal shortcut does not skip a pixel
        nxt.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
        cur = nxt[0]
        seen.add(cur)
        out.append(cur)
    return np.array([[x, y] for y, x in out], dtype=np.float32)


class Tracer:
    def __init__(self, label: np.ndarray, prob: np.ndarray, symbols: list[dict], scale: tuple[float, float],
                 area: list[float] | None = None):
        self.sx, self.sy = scale
        if area is not None:                   # frame, grid ticks and title block are not pipes
            keep = np.zeros(label.shape, bool)
            x0, y0, x1, y1 = (int(round(v * f)) for v, f in zip(area, (self.sx, self.sy, self.sx, self.sy)))
            keep[max(y0, 0):y1, max(x0, 0):x1] = True
            label = np.where(keep, label, 0)
        self.label, self.prob = label, prob
        self.symbols = symbols
        self.boxes = [[s["box"][0] * self.sx, s["box"][1] * self.sy, s["box"][2] * self.sx, s["box"][3] * self.sy]
                      for s in symbols]
        self.nodes: dict[int, dict] = {}      # id -> {xy, kind: end|junction, symbol: idx|None}
        self.segs: list[Seg] = []
        self.stats: dict = {}

    # -------------------------------------------------------------- skeleton graph
    def build(self) -> None:
        mask = self.label > 0
        h, w = mask.shape
        for b in self.boxes:              # lines stop at symbol outlines
            x0, y0 = max(0, int(b[0] - SYMBOL_PAD)), max(0, int(b[1] - SYMBOL_PAD))
            x1, y1 = min(w, int(math.ceil(b[2] + SYMBOL_PAD))), min(h, int(math.ceil(b[3] + SYMBOL_PAD)))
            mask[y0:y1, x0:x1] = False
        sk = _skeleton(mask)
        deg = _neighbours(sk)
        node_px = sk & (deg != 2)
        path_px = sk & (deg == 2)
        n_nodes, node_lab = cv2.connectedComponents(node_px.astype(np.uint8), connectivity=8)
        for i in range(1, n_nodes):
            self.nodes[i] = {"xy": None, "kind": None, "symbol": None, "px": []}
        ys, xs = np.nonzero(node_px)
        for y, x in zip(ys, xs):
            self.nodes[int(node_lab[y, x])]["px"].append((x, y))
        for i, n in self.nodes.items():
            px = np.array(n["px"], np.float32)
            n["xy"] = px.mean(axis=0)
            n["kind"] = "end" if len(px) == 1 and deg[int(px[0][1]), int(px[0][0])] == 1 else "junction"
        n_paths, path_lab = cv2.connectedComponents(path_px.astype(np.uint8), connectivity=8)
        ys, xs = np.nonzero(path_lab)
        order = np.argsort(path_lab[ys, xs], kind="stable")
        labs = path_lab[ys, xs][order]
        ys, xs = ys[order], xs[order]
        cuts = np.nonzero(np.diff(labs))[0] + 1
        for comp_y, comp_x in zip(np.split(ys, cuts), np.split(xs, cuts)):
            self._add_path(np.stack([comp_y, comp_x], 1), node_lab, h, w)
        self.stats["skeleton_px"] = int(sk.sum())
        self.stats["raw_segments"] = len(self.segs)

    def _touching_node(self, y: int, x: int, node_lab, h, w) -> int | None:
        for dy, dx in NB:
            yy, xx = y + dy, x + dx
            if 0 <= yy < h and 0 <= xx < w and node_lab[yy, xx]:
                return int(node_lab[yy, xx])
        return None

    def _add_path(self, pix: np.ndarray, node_lab, h, w) -> None:
        path = _order(pix)
        a = self._touching_node(int(path[0][1]), int(path[0][0]), node_lab, h, w)
        b = self._touching_node(int(path[-1][1]), int(path[-1][0]), node_lab, h, w)
        if a is None or b is None:       # a closed loop with no node: drawn rectangles, letters
            return
        path = np.vstack([self.nodes[a]["xy"], path, self.nodes[b]["xy"]])
        ix, iy = path[:, 0].astype(int), path[:, 1].astype(int)
        lab = self.label[iy, ix]
        kind = "non-solid" if (lab == 2).sum() > (lab == 1).sum() else "solid"
        self.segs.append(Seg(a, b, path, kind, float(self.prob[iy, ix].mean())))

    # -------------------------------------------------------------- clean-up
    def _degree(self) -> dict[int, int]:
        d: dict[int, int] = {}
        for s in self.segs:
            d[s.a] = d.get(s.a, 0) + 1
            d[s.b] = d.get(s.b, 0) + 1
        return d

    def attach_symbols(self) -> None:
        n = 0
        for i, node in self.nodes.items():
            x, y = node["xy"]
            best = None
            for k, b in enumerate(self.boxes):
                g = _box_gap(b, x, y)
                if g <= ATTACH_PX + SYMBOL_PAD and (best is None or g < best[0]):
                    best = (g, k)
            if best is not None and (node["kind"] == "end" or best[0] <= SYMBOL_PAD + 2):
                node["symbol"] = best[1]
                n += 1
        self.stats["ends_on_symbols"] = n

    def prune_spurs(self) -> None:
        removed, changed = 0, True
        while changed:
            changed = False
            deg = self._degree()
            keep = []
            for s in self.segs:
                length = float(np.linalg.norm(np.diff(s.path, axis=0), axis=1).sum())
                free = [e for e in (s.a, s.b) if deg.get(e, 0) == 1 and self.nodes[e]["symbol"] is None]
                other = s.b if s.a in free else s.a
                if free and length < SPUR_PX and (deg.get(other, 0) >= 3 or len(free) == 2):
                    removed += 1
                    changed = True
                    continue
                keep.append(s)
            self.segs = keep
        self.stats["spurs_removed"] = removed

    def _end_dir(self, nid: int) -> tuple[np.ndarray, str] | None:
        segs = [s for s in self.segs if nid in (s.a, s.b)]
        if len(segs) != 1:
            return None
        s = segs[0]
        p = s.path if s.a == nid else s.path[::-1]
        far = p[min(len(p) - 1, 12)]
        v = p[0] - far
        n = float(np.linalg.norm(v))
        return (v / n if n > 1e-6 else None), s.kind

    def bridge_gaps(self) -> None:
        """Join two open ends that face each other across a gap (a line drawn broken where it crosses another)."""
        deg = self._degree()
        ends = [i for i, d in deg.items() if d == 1 and self.nodes[i]["symbol"] is None]
        info = {i: self._end_dir(i) for i in ends}
        used, n = set(), 0
        pairs = []
        for i in ends:
            if not info[i] or info[i][0] is None:
                continue
            for j in ends:
                if j <= i or not info[j] or info[j][0] is None:
                    continue
                di, ki = info[i]
                dj, kj = info[j]
                v = self.nodes[j]["xy"] - self.nodes[i]["xy"]
                dist = float(np.linalg.norm(v))
                lim = GAP_SIGNAL_PX if ki == kj == "non-solid" else GAP_SOLID_PX
                if dist < 1 or dist > lim or ki != kj:
                    continue
                u = v / dist
                if float(np.dot(di, u)) > 0.95 and float(np.dot(dj, -u)) > 0.95:
                    pairs.append((dist, i, j, ki))
        for dist, i, j, kind in sorted(pairs):
            if i in used or j in used:
                continue
            used |= {i, j}
            path = np.vstack([self.nodes[i]["xy"], self.nodes[j]["xy"]])
            self.segs.append(Seg(i, j, path, kind, 0.0))
            n += 1
        self.stats["gaps_bridged"] = n

    def snap_tees(self) -> None:
        """An open end that stops just short of another line, facing it, is a tee."""
        deg = self._degree()
        ends = [i for i, d in deg.items() if d == 1 and self.nodes[i]["symbol"] is None]
        n, next_id = 0, max(self.nodes) + 1 if self.nodes else 1
        for i in ends:
            d = self._end_dir(i)
            if not d or d[0] is None:
                continue
            p, best = self.nodes[i]["xy"], None
            for k, s in enumerate(self.segs):
                if i in (s.a, s.b):
                    continue
                q = s.path
                dif = q - p
                dist = np.linalg.norm(dif, axis=1)
                m = int(dist.argmin())
                if dist[m] > T_SNAP_PX or m < 2 or m > len(q) - 3:
                    continue
                if float(np.dot(d[0], dif[m] / max(dist[m], 1e-6))) < 0.7:
                    continue
                if best is None or dist[m] < best[0]:
                    best = (float(dist[m]), k, m)
            if best is None:
                continue
            _, k, m = best
            s = self.segs[k]
            jid = next_id
            next_id += 1
            self.nodes[jid] = {"xy": s.path[m].copy(), "kind": "junction", "symbol": None, "px": []}
            self.segs[k] = Seg(s.a, jid, s.path[:m + 1], s.kind, s.conf)
            self.segs.append(Seg(jid, s.b, s.path[m:], s.kind, s.conf))
            self.segs.append(Seg(i, jid, np.vstack([p, s.path[m]]), d[1], 0.0))
            n += 1
        self.stats["tees_snapped"] = n

    # -------------------------------------------------------------- export
    def to_graph(self) -> nx.Graph:
        g = nx.Graph()
        sx, sy = self.sx, self.sy
        for k, s in enumerate(self.symbols):
            x0, y0, x1, y1 = s["box"]
            g.add_node(f"s{k}", label=s["class"], xmin=x0, ymin=y0, xmax=x1, ymax=y1, score=s["score"],
                       needs_review=bool(s.get("needs_review")))

        def point(nid_str, xy, label, score=None):
            x, y = float(xy[0]) / sx, float(xy[1]) / sy
            g.add_node(nid_str, label=label, xmin=x - 2, ymin=y - 2, xmax=x + 2, ymax=y + 2,
                       **({"score": score} if score is not None else {}))

        def node_ref(nid: int) -> str:
            n = self.nodes[nid]
            if n["symbol"] is not None:
                cid = f"c{nid}"
                if cid not in g:
                    point(cid, n["xy"], "connector")
                    g.add_edge(cid, f"s{n['symbol']}", edge_label="solid", conf=1.0)
                return cid
            pid = f"j{nid}"
            if pid not in g:
                point(pid, n["xy"], "crossing")
            return pid

        n_bend = 0
        for k, s in enumerate(self.segs):
            if len(s.path) < 2:
                continue
            a, b = node_ref(s.a), node_ref(s.b)
            if a == b:
                continue
            poly = cv2.approxPolyDP(s.path.reshape(-1, 1, 2).astype(np.float32), SIMPLIFY_PX, False).reshape(-1, 2)
            chain = [a]
            for v, xy in enumerate(poly[1:-1]):
                bid = f"b{k}_{v}"
                point(bid, xy, "crossing")
                chain.append(bid)
                n_bend += 1
            chain.append(b)
            for u, v in zip(chain, chain[1:]):
                if u != v and not g.has_edge(u, v):
                    g.add_edge(u, v, edge_label=s.kind, conf=round(s.conf, 3))
        # a flow arrow drawn touching a symbol (no visible pipe between them) is joined to it
        n_touch = 0
        for i, a in enumerate(self.symbols):
            if a["class"] != "arrow":
                continue
            for k, b in enumerate(self.symbols):
                if k == i or b["class"] == "arrow":
                    continue
                if _boxes_gap(self.boxes[i], self.boxes[k]) <= 2 * SYMBOL_PAD and not g.has_edge(f"s{i}", f"s{k}"):
                    g.add_edge(f"s{i}", f"s{k}", edge_label="solid", conf=0.5)
                    n_touch += 1
        self.stats["arrows_touching"] = n_touch
        # a control valve's actuator bubble drawn touching the valve (OPEN100 references link 67 of 75 such pairs)
        n_act = 0
        inst = [k for k, b in enumerate(self.symbols) if b["class"] == "instrumentation"]
        for i, a in enumerate(self.symbols):
            if a["class"] != "valve" or not inst:
                continue
            k = min(inst, key=lambda k: _boxes_gap(self.boxes[i], self.boxes[k]))
            bubble = self.boxes[k][3] - self.boxes[k][1]      # detector boxes are tighter than drawn outlines
            if _boxes_gap(self.boxes[i], self.boxes[k]) <= max(2 * SYMBOL_PAD, 0.2 * bubble) and not g.has_edge(f"s{i}", f"s{k}"):
                g.add_edge(f"s{i}", f"s{k}", edge_label="non-solid", conf=0.5)
                n_act += 1
        self.stats["actuators_touching"] = n_act
        # a connector whose symbol got no pipe is dropped; an isolated point too
        g.remove_nodes_from([n for n in list(g) if g.degree(n) == 0 and g.nodes[n]["label"] in ("crossing", "connector")])
        self.stats["bends"] = n_bend
        self.stats["segments"] = len(self.segs)
        return g


def trace(label: np.ndarray, prob: np.ndarray, symbols: list[dict], scale: tuple[float, float],
          area: list[float] | None = None) -> TraceResult:
    t = Tracer(label, prob, symbols, scale, area)
    t.build()
    t.attach_symbols()
    t.prune_spurs()
    t.bridge_gaps()
    t.snap_tees()
    t.prune_spurs()
    g = t.to_graph()
    t.stats.update(nodes=g.number_of_nodes(), edges=g.number_of_edges())
    log.info("trace: %s", t.stats)
    return TraceResult(g, t.stats)
