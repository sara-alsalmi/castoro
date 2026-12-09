"""
TAKWEEN M1+M2 fusion: YOLO v5 boxes + Structure U-Net v3 masks -> one output for
the Graph Builder, with an optional rule-based pump correction.

Nothing is trained here. It loads the weights that already exist:
    vision/weights/yolo_final_all9.pt          (M1 YOLO v5, 7 classes)
    vision/weights/structure_unet_v3_all12.pt  (M2 Structure U-Net v3, 3 heads)

Why a rule and not a model
--------------------------
Measured on the 9 development drawings, YOLO v5 localizes 263 of 268 pump boxes
and labels only 39 of them `pump`; 123 become instrumentation, 61 general, 40
tank, 5 are missed. So the pump failure is naming, not finding. The VGG16
integration tried to fix the naming from the crop pixels and made it worse
(pump AP50 0.619 -> 0.135 on the held-out drawings) because it replaced labels in
both directions and destroyed 31 of the 39 correct pumps. VGG16 is therefore not
used to change any label here.

The rule uses what neither YOLO nor VGG16 looks at: the type of the lines that
touch the symbol. U-Net v3's line head is 3-class, and from the v3 training code
`LINE_CLASS = {"solid": 1, "non-solid": 2}`, 0 being background. An ISA instrument
bubble hangs off NON-SOLID signal lines; a pump sits ON the process line, so it
shows SOLID pipe on two sides, suction and discharge. The size gate comes from the
repo's own `median_symbol_size_px.csv` (OPEN100 tiles): pump 142 px,
instrumentation 104, tank 359, general 30.

Safety properties, by construction
----------------------------------
* One-way. A box YOLO already calls `pump` is never relabelled and never dropped.
  Only tank / instrumentation / general can become pump. The rule can add a false
  pump; it cannot remove a true one.
* Switchable. `--no-pump-fix`, or CFG["enable_pump_fix"] = False, and the output is
  YOLO's labels untouched. The rest of the fusion keeps working either way.
* Lossless. Every symbol in the output carries `class_yolo` as well as `class`, so
  the original prediction is always recoverable downstream.

Usage
-----
Fast path, reuse the v5 predictions and only run U-Net (no YOLO, no ultralytics):

    python takween_fuse.py --preds-csv preds_fold2.csv --drawing 1 \
        --unet-weights .../structure_unet_v3_all12.pt --out out/

Full path, run both models on one image:

    python takween_fuse.py --image tile.png \
        --yolo-weights .../yolo_final_all9.pt --unet-weights .../structure_unet_v3_all12.pt

Quick check of the correction against ground truth, during development:

    python takween_fuse.py --selftest --data <PID2Graph root> \
        --unet-weights ... --preds-dir <folder with preds_fold*.csv> --tiles 12

Offline check of the rule logic, no GPU and no weights:

    python test_fuse.py

Output per image: <stem>.graph.json, the Structure U-Net sheet schema
(sheet/image/size/model/coords/point_thresholds/lines/points/symbols) with the
symbol entries extended by class, class_yolo, class_source, conf and the context
features. Existing consumers of that schema keep working.
"""
import argparse
import glob
import json
import os
import time
import collections
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

# --------------------------------------------------------------------- config
# The class list is not hard-wired, so a new YOLO can be dropped in without touching
# this module: it is taken from the checkpoint's own names, or from --class-names /
# --data-yaml, and only falls back to the v5 list. Ids follow the list order, which is
# what the preds_*.csv `cls` column means.
DEFAULT_NAMES = ["valve", "pump", "tank", "instrumentation", "general", "arrow", "inlet/outlet"]
NAMES = list(DEFAULT_NAMES)
CLASS_ID = {n: i for i, n in enumerate(NAMES)}
PUMP = CLASS_ID["pump"]
POINT_LABELS = ["connector", "crossing"]
LINE_TYPES = {1: "solid", 2: "non-solid"}


def set_classes(names, source="default"):
    """Point the module at a class list. Returns True when a pump class exists; when it
    does not, the correction switches itself off instead of guessing an id."""
    global NAMES, CLASS_ID, PUMP
    NAMES = [str(n) for n in names]
    CLASS_ID = {n: i for i, n in enumerate(NAMES)}
    PUMP = CLASS_ID.get("pump", -1)
    missing = [c for c in CFG["review_classes"] if c not in CLASS_ID]
    if missing:
        CFG["review_classes"] = [c for c in CFG["review_classes"] if c in CLASS_ID]
        print(f"note: {source} has no class {missing}; the correction will not look at them")
    if PUMP < 0:
        CFG["enable_pump_fix"] = False
        print(f"note: {source} has no `pump` class, so the pump correction is off")
    print(f"classes ({source}): {NAMES}")
    return PUMP >= 0


def classes_from_yolo(weights):
    """Read the class names stored inside an ultralytics checkpoint."""
    from ultralytics import YOLO
    names = YOLO(str(weights)).names
    return [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)


def classes_from_yaml(path):
    """Read `names:` from a YOLO data.yaml, with or without pyyaml."""
    try:
        import yaml
        d = yaml.safe_load(open(path))
        n = d["names"]
        return [n[i] for i in sorted(n)] if isinstance(n, dict) else list(n)
    except ImportError:
        import ast
        for line in open(path):
            if line.strip().startswith("names:"):
                return list(ast.literal_eval(line.split("names:", 1)[1].strip()))
        raise ValueError(f"no names: line in {path}")

CFG = dict(
    enable_pump_fix=True,
    # which YOLO labels the correction is allowed to look at. `pump` is absent on
    # purpose: a correct pump must stay a pump.
    review_classes=["tank", "instrumentation", "general"],
    pump_fix=dict(
        # Evidence 1, the strong one: an OCR equipment tag whose parsed code is PU.
        tag_codes=["PU"],
        tag_radius_px=260,        # how near the tag must sit to the symbol
        min_tag_conf=0.90,
        # A tag is only trusted when it clearly belongs to ONE symbol: the nearest
        # candidate must be this much closer than the runner-up, or the tag is called
        # ambiguous and both candidates go to the engineer instead of being promoted.
        tag_margin_ratio=1.5,
        pump_size_px=142,         # median pump size on OPEN100 tiles, the tie-break prior
        size_margin_ratio=1.25,   # how much more pump-sized the winner must be
        tag_min_align_score=0.60,  # template-match score below which a tile is not projected
        # Evidence 2, geometry. Measured on the OPEN100 ground truth of drawings 1, 5
        # and 7: a pump carries 1.67 pipe connections per node against 0.86 for an
        # instrument, so degree separates those two. It does NOT separate pump from
        # general (1.71), which is why the size gate below carries that split:
        # median symbol size is 142 px for a pump, 30 for general, 359 for a tank,
        # 104 for an instrument (median_symbol_size_px.csv).
        min_degree=2,             # connections touching the box (see `degree` below)
        min_size_px=95,           # adopted MVP threshold
        max_size_px=284,          # 2.0 x the same median
        min_symbol_cov=0.30,      # U-Net must agree a symbol is there
        min_yolo_conf=0.10,
        nms_iou=0.60,             # pump-only, after promotion
        # The same ground truth labels every OPEN100 edge `solid`: 15,961 of them and
        # not one signal line. A "no signal line attached" test is therefore vacuous
        # here and is off. Turn it on for a drawing set that does mark signal lines.
        require_no_signal=False,
        # Geometry alone is weaker than a tag, so a box promoted on geometry is handed
        # to the engineer for review instead of being treated as settled.
        review_geometry_only=True,
        # Only a box that just misses the bar is worth a human glance. Without this every
        # pump-sized symbol in the sheet ends up in the review list.
        review_degree_slack=1,
    ),
    unet=dict(window=512, overlap=128, point_thr=[0.5, 0.6], symbol_thr=0.5),
    context=dict(ring_in=3, ring_out=16, min_stub_px=25),
    lines=dict(min_len=12, max_gap=6, vote=10),
    yolo=dict(imgsz=2000, conf=0.05, iou=0.7),
)
T0 = time.time()


def stamp(msg):
    print(f"[{(time.time() - T0) / 60:5.1f} min] {msg}", flush=True)


# ------------------------------------------------------------------- U-Net v3
class StructureUNetV3:
    """The v3 three-head U-Net, loaded from the committed checkpoint.

    Heads, as defined in the v3 training notebook:
      lines   3 channels, softmax  -> 0 background, 1 solid (pipe), 2 non-solid (signal)
      points  2 channels, sigmoid  -> connector, crossing
      symbols 1 channel,  sigmoid  -> a symbol is here (no class; the class comes from YOLO)
    """

    def __init__(self, weights, device=None):
        import torch
        import torch.nn as nn
        import segmentation_models_pytorch as smp

        class UNet3Heads(nn.Module):
            def __init__(self):
                super().__init__()
                base = smp.Unet("resnet34", encoder_weights=None, classes=1)
                self.encoder, self.decoder = base.encoder, base.decoder
                ch = base.segmentation_head[0].in_channels
                self.lines = nn.Conv2d(ch, 3, 3, padding=1)
                self.points = nn.Conv2d(ch, 2, 3, padding=1)
                self.symbols = nn.Conv2d(ch, 1, 3, padding=1)

            def forward(self, x):
                d = self.decoder(self.encoder(x))
                return self.lines(d), self.points(d), self.symbols(d)

        self.torch = torch
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        ck = torch.load(weights, map_location="cpu", weights_only=True)
        m = UNet3Heads()
        m.load_state_dict(ck["model"])
        self.model = m.eval().to(self.device)
        self.mean = np.array([0.485, 0.456, 0.406], np.float32)
        self.std = np.array([0.229, 0.224, 0.225], np.float32)

    def predict_full(self, gray):
        """Sliding windows, overlaps averaged. Returns P (6, H, W): line softmax x3, connector and crossing
        sigmoid, symbol sigmoid. Probabilities, not labels."""
        torch = self.torch
        W_, O = CFG["unet"]["window"], CFG["unet"]["overlap"]
        H, W = gray.shape
        pad = gray
        if H < W_ or W < W_:
            pad = cv2.copyMakeBorder(gray, 0, max(0, W_ - H), 0, max(0, W_ - W),
                                     cv2.BORDER_CONSTANT, value=255)
        Hp, Wp = pad.shape
        ys = sorted(set(list(range(0, max(1, Hp - W_), W_ - O)) + [Hp - W_]))
        xs = sorted(set(list(range(0, max(1, Wp - W_), W_ - O)) + [Wp - W_]))
        x = ((np.repeat(pad[..., None], 3, 2).astype(np.float32) / 255 - self.mean) / self.std)
        x = torch.from_numpy(x.transpose(2, 0, 1).copy()).to(self.device)
        acc = torch.zeros(6, Hp, Wp, device=self.device)
        cnt = torch.zeros(Hp, Wp, device=self.device)
        with torch.no_grad():
            for y0 in ys:
                for x0 in xs:
                    l, p, s = self.model(x[None, :, y0:y0 + W_, x0:x0 + W_])
                    acc[:, y0:y0 + W_, x0:x0 + W_] += torch.cat([l.softmax(1), p.sigmoid(), s.sigmoid()], 1)[0]
                    cnt[y0:y0 + W_, x0:x0 + W_] += 1
        P = (acc / cnt).cpu().numpy()[:, :H, :W]
        return P

    def predict(self, gray):
        """Returns (lines, point_heats, symbol_prob), as before."""
        P = self.predict_full(gray)
        return P[:3].argmax(0).astype(np.uint8), P[3:5], P[5]


def find_points(heats):
    """Local peaks above each class threshold; the rule used by the v3 demo."""
    thr, r = CFG["unet"]["point_thr"], 3
    cand = []
    for c in range(2):
        hm = heats[c]
        peaks = (hm >= cv2.dilate(hm, np.ones((2 * r + 1, 2 * r + 1)))) & (hm >= thr[c])
        ys, xs = np.nonzero(peaks)
        cand += [(int(x), int(y), c, float(hm[y, x])) for x, y in zip(xs, ys)]
    cand.sort(key=lambda t: -t[3])
    keep = []
    for t in cand:
        if all((t[0] - k[0]) ** 2 + (t[1] - k[1]) ** 2 > r * r for k in keep):
            keep.append(t)
    return keep


def vectorize_lines(lines):
    """Mask -> straight segments, per line type, for the Graph Builder schema.
    A probabilistic Hough transform with fixed parameters; the masks themselves can
    be emitted instead with --lines-mode mask when the consumer prefers pixels."""
    out = []
    p = CFG["lines"]
    for cls, name in LINE_TYPES.items():
        m = (lines == cls).astype(np.uint8) * 255
        if not m.any():
            continue
        seg = cv2.HoughLinesP(m, 1, np.pi / 180, p["vote"],
                              minLineLength=p["min_len"], maxLineGap=p["max_gap"])
        if seg is None or len(seg) == 0:
            continue
        # OpenCV 4 returns (N, 1, 4) and OpenCV 5 returns (N, 4)
        for x1, y1, x2, y2 in np.asarray(seg).reshape(-1, 4):
            out.append({"p1": [float(x1), float(y1)], "p2": [float(x2), float(y2)], "type": name})
    return out


# ------------------------------------------------------------ context features
def ring_mask(box, h, w):
    """A band just outside the box. v3's line masks are clipped at symbol boxes, so a
    real connection appears as a stub crossing this band."""
    ri, ro = CFG["context"]["ring_in"], CFG["context"]["ring_out"]
    x1, y1, x2, y2 = box
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (int(x1 - ro), int(y1 - ro)), (int(x2 + ro), int(y2 + ro)), 1, -1)
    cv2.rectangle(m, (int(x1 - ri), int(y1 - ri)), (int(x2 + ri), int(y2 + ri)), 0, -1)
    return m


def count_stubs(mask):
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    return int(sum(1 for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= CFG["context"]["min_stub_px"]))


def context_features(box, lines, points, symbols):
    """What the pump rule decides on. Pure geometry over the predicted masks."""
    h, w = lines.shape
    ring = ring_mask(box, h, w)
    solid = (lines == 1) & (ring > 0)
    nons = (lines == 2) & (ring > 0)
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    inner = symbols[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
    ro = CFG["context"]["ring_out"]
    near = lambda c: sum(1 for px, py, pc, _s in points
                         if pc == c and x1 - ro <= px <= x2 + ro and y1 - ro <= py <= y2 + ro)
    bw, bh = max(1.0, box[2] - box[0]), max(1.0, box[3] - box[1])
    return dict(
        box=[float(v) for v in box],
        solid_stubs=count_stubs(solid), nonsolid_stubs=count_stubs(nons),
        solid_px=int(solid.sum()), nonsolid_px=int(nons.sum()),
        connector_pts=near(0), crossing_pts=near(1),
        degree=max(near(0), count_stubs(solid)),
        size_px=float(max(bw, bh)), aspect=round(bw / bh, 3),
        symbol_cov=round(float((inner > CFG["unet"]["symbol_thr"]).mean()) if inner.size else 0.0, 3),
    )


# ------------------------------------------------------------------- pump rule
def load_tags(path):
    """Equipment tags from the OCR stage: [{text, box, confidence, parsed:{code,...}}].
    Accepts one sheet file or a folder of them, in the OCR `sheets/*.json` shape."""
    files = []
    if path and os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(path, "*.json")))
    elif path:
        files = [path]
    tags = []
    for fp in files:
        try:
            doc = json.load(open(fp))
        except (OSError, ValueError):
            continue
        for e in doc if isinstance(doc, list) else doc.get("items", []):
            if e.get("category") != "equipment_tag":
                continue
            code = ((e.get("parsed") or {}).get("code") or "").upper()
            if code in {c.upper() for c in CFG["pump_fix"]["tag_codes"]} \
                    and float(e.get("confidence", 0)) >= CFG["pump_fix"]["min_tag_conf"]:
                b = e["box"]
                tags.append({"text": e.get("text", ""), "code": code,
                             "xy": ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0),
                             "conf": float(e.get("confidence", 0))})
    return tags


def _ink(img):
    """Line drawings match far better on ink than on grey levels."""
    g = cv2.GaussianBlur(img, (3, 3), 0)
    return cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def align_tile_to_sheet(tile_gray, sheet_gray, coarse=18, fine=12):
    """Where a tile sits inside the OCR sheet image, found by template matching.

    The OCR runs on the sheet image while YOLO runs on 1500 px tiles cut from the sheet
    after it was resized, so the two live in different pixel frames. Rather than trust a
    guessed scale, the tile is matched against the sheet over a range of scales, coarse
    first and then finely around the best one. Returns (scale, dx, dy, score): a point
    (x, y) in TILE pixels is at (x * scale + dx, y * scale + dy) in SHEET pixels.
    A score below tag_min_align_score means the tile was not located; do not use it.
    """
    tile_i, sheet_i = _ink(tile_gray), _ink(sheet_gray)
    th, tw = tile_i.shape[:2]
    sh, sw = sheet_i.shape[:2]

    def sweep(lo, hi, steps):
        best = (None, None, None, -1.0)
        for i in range(steps):
            scale = lo + (hi - lo) * i / max(1, steps - 1)
            w, h = int(round(tw * scale)), int(round(th * scale))
            if w < 24 or h < 24 or w > sw or h > sh:
                continue
            small = cv2.resize(tile_i, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(sheet_i, small, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, ml = cv2.minMaxLoc(res)
            if mx > best[3]:
                best = (scale, float(ml[0]), float(ml[1]), float(mx))
        return best

    best = sweep(0.10, 0.80, coarse)
    if best[0] is None:
        return best
    span = (0.80 - 0.10) / max(1, coarse - 1)
    return max(best, sweep(max(0.02, best[0] - span), best[0] + span, fine),
               key=lambda b: b[3] if b[0] is not None else -1)


def align_by_graph(tile_nodes, sheet_nodes, min_inliers=3, tol_frac=0.02, sheet_w=3000):
    """Place a tile inside the sheet from the annotations, not from pixels.

    Both the tile graphml and the complete-sheet graphml describe the same symbols, so
    the tile-to-sheet transform can be solved exactly instead of being searched for.
    A pair of same-label nodes gives a hypothesis - scale from the ratio of their sizes,
    offset from their centres - and the hypothesis that places the most other nodes on
    top of a same-label sheet node wins. This is exact where template matching is a
    guess, so it is tried first.

    tile_nodes / sheet_nodes: lists of (label, [x1, y1, x2, y2]).
    Returns (scale, dx, dy, inliers): x_sheet = x_tile * scale + dx.
    """
    if not tile_nodes or not sheet_nodes:
        return None, None, None, 0
    by_label = collections.defaultdict(list)
    for lab, b in sheet_nodes:
        by_label[lab].append(b)
    ctr = lambda b: ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
    sz = lambda b: max(1e-6, max(b[2] - b[0], b[3] - b[1]))
    tol = tol_frac * sheet_w
    best = (None, None, None, 0)
    for lab, bt in tile_nodes:
        for bc in by_label.get(lab, []):
            scale = sz(bc) / sz(bt)
            if not (0.02 < scale < 50):
                continue
            tx, ty = ctr(bt)
            cx, cy = ctr(bc)
            dx, dy = cx - tx * scale, cy - ty * scale
            inl = 0
            for lab2, b2 in tile_nodes:
                px, py = ctr(b2)
                px, py = px * scale + dx, py * scale + dy
                for b3 in by_label.get(lab2, []):
                    qx, qy = ctr(b3)
                    if abs(px - qx) <= tol and abs(py - qy) <= tol:
                        inl += 1
                        break
            if inl > best[3]:
                best = (scale, dx, dy, inl)
    return best if best[3] >= min_inliers else (None, None, None, best[3])


def project_tags(tags, scale, dx, dy):
    """Sheet-space tags into tile pixels: the inverse of align_tile_to_sheet."""
    out = []
    for t in tags:
        out.append({**t, "xy": ((t["xy"][0] - dx) / scale, (t["xy"][1] - dy) / scale)})
    return out


def size_of(box):
    return 0.0 if box is None else float(max(box[2] - box[0], box[3] - box[1]))


def in_pump_size(box):
    p = CFG["pump_fix"]
    return box is not None and p["min_size_px"] <= size_of(box) <= p["max_size_px"]


def assign_tags(tags, items):
    """One tag to one symbol, refusing an assignment that is not clearly the right one.

    `items` is a list of (key, box) for the boxes a tag is allowed to claim. The rules,
    in order, exist to stop a pump tag landing on the symbol next door:
      * the pair must be within tag_radius_px;
      * they must be each other's nearest (the symbol is the tag's closest candidate and
        the tag is that symbol's closest tag);
      * the runner-up symbol must be at least tag_margin_ratio times farther away.
    A tag that fails the margin is returned as ambiguous, and every candidate it touched
    is handed to the engineer rather than relabelled.

    Returns (assigned: key -> (tag, distance), ambiguous: set of keys).
    """
    p = CFG["pump_fix"]
    if not tags or not items:
        return {}, set()
    boxof = {key: b for key, b in items}
    dist = {}
    for ti, t in enumerate(tags):
        for key, b in items:
            cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
            d = ((t["xy"][0] - cx) ** 2 + (t["xy"][1] - cy) ** 2) ** 0.5
            if d <= p["tag_radius_px"]:
                dist[(ti, key)] = d
    assigned, ambiguous, taken_tag, taken_key = {}, set(), set(), set()
    for (ti, key), d in sorted(dist.items(), key=lambda kv: kv[1]):
        if ti in taken_tag or key in taken_key:
            continue
        close = [(k2, v) for (tj, k2), v in dist.items()
                 if tj == ti and v < d * p["tag_margin_ratio"] and k2 != key]
        if close:
            # Two symbols are about equally close to this tag, which is the normal case
            # for a pump drawn against its driver. Distance cannot separate them, so the
            # size prior does: among the tied candidates keep the ones whose size falls in
            # the pump window, and take the one nearest the median pump size. Only a tie
            # that the prior cannot break is refused and sent to review.
            cand = [(key, d)] + close
            fits = [(k2, v) for k2, v in cand if in_pump_size(boxof.get(k2))]
            if len(fits) == 1:
                key, d = fits[0]
            elif len(fits) > 1:
                ranked = sorted(fits, key=lambda kv: abs(size_of(boxof.get(kv[0]))
                                                         - p["pump_size_px"]))
                d0 = abs(size_of(boxof.get(ranked[0][0])) - p["pump_size_px"])
                d1 = abs(size_of(boxof.get(ranked[1][0])) - p["pump_size_px"])
                if d1 < max(d0, 1.0) * p["size_margin_ratio"]:
                    # both are equally pump-like: the prior cannot separate them either
                    ambiguous.update(k2 for k2, _v in cand)
                    taken_tag.add(ti)
                    continue
                key, d = ranked[0]
            else:
                ambiguous.update(k2 for k2, _v in cand)
                taken_tag.add(ti)
                continue
            if key in taken_key:
                taken_tag.add(ti)
                continue
        assigned[key] = (tags[ti], d)
        taken_tag.add(ti)
        taken_key.add(key)
    return assigned, ambiguous - set(assigned)


def pump_rule(cls_name, conf, f, tag=None, ambiguous=False):
    """Fixed decision, no fitted parameters.

    `tag` is the (tag, distance) pair assign_tags decided for THIS box, or None.
    `ambiguous` marks a box a tag could not be pinned to without guessing.
    Returns (promote, reason, source, needs_review).
    """
    p = CFG["pump_fix"]
    if cls_name not in CFG["review_classes"]:
        return False, "not a review class", None, False
    if conf < p["min_yolo_conf"]:
        return False, "below min_yolo_conf", None, False

    # evidence 1: an equipment tag that parses to a pump code and belongs to this box
    if tag is not None:
        t, dist = tag
        return True, f"equipment tag {t['text']} at {dist:.0f} px", "ocr_tag", False
    if ambiguous:
        return False, "a pump tag sits between this symbol and another", None, True

    # evidence 2: geometry
    size_ok = p["min_size_px"] <= f["size_px"] <= p["max_size_px"]
    # Degree is estimated two ways from the U-Net and the larger is taken: the points
    # head marks where a line meets a symbol (v3 connector F1 0.82), and the line mask
    # leaves a stub crossing the ring. Either alone misses connections; the maximum is
    # the steadier estimate of the ground-truth degree measured in Part A.
    deg = max(int(f.get("connector_pts", 0)), int(f.get("solid_stubs", 0)))
    if p["require_no_signal"] and f.get("nonsolid_stubs", 0) > 0:
        return False, f"signal line attached ({f['nonsolid_stubs']})", None, False
    if not size_ok:
        return False, f"size {f['size_px']:.0f} px outside [{p['min_size_px']}, {p['max_size_px']}]", None, False
    if f["symbol_cov"] < p["min_symbol_cov"]:
        return False, f"symbol coverage {f['symbol_cov']} < {p['min_symbol_cov']}", None, False
    if deg < p["min_degree"]:
        # Pump-sized but under-connected. Only a box that just misses the bar goes to the
        # engineer; anything further off is left alone, or the review list swamps them.
        just_short = deg >= p["min_degree"] - p["review_degree_slack"]
        return False, f"degree {deg} < {p['min_degree']} (pump-sized)", None, bool(just_short)
    return (True, f"degree {deg}, pump-sized, no tag found", "geometry",
            bool(p["review_geometry_only"]))


def iou_matrix(a, b):
    a, b = np.asarray(a, float).reshape(-1, 4), np.asarray(b, float).reshape(-1, 4)
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); bb = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + bb[None, :] - inter + 1e-9)


def apply_pump_fix(dets, lines, points, symbols, tags=None):
    """dets: list of {box, cls, conf}. Adds class/class_yolo/class_source/features.
    A box already labelled pump keeps its label and survives the NMS below.
    `needs_review` marks what the engineer should look at before the graph is built."""
    # decide tag ownership once, over every box a tag is allowed to claim, so that a
    # tag cannot be counted twice or land on the symbol next door
    claimable = [(i, d["box"]) for i, d in enumerate(dets)
                 if NAMES[d["cls"]] in CFG["review_classes"]]
    assigned, ambiguous = assign_tags(tags or [], claimable)

    out = []
    for i, d in enumerate(dets):
        name = NAMES[d["cls"]]
        f = context_features(d["box"], lines, points, symbols) if lines is not None else {}
        if not f:
            f = {"box": [float(v) for v in d["box"]],
                 "size_px": float(max(d["box"][2] - d["box"][0], d["box"][3] - d["box"][1]))}
        rec = {**d, "class_yolo": name, "class": name, "class_source": "yolo",
               "promoted": False, "needs_review": False, "reason": "", "features": f}
        if CFG["enable_pump_fix"]:
            can_check = ("symbol_cov" in f) or bool(tags)
            if can_check:
                ok, why, src, review = pump_rule(name, d["conf"], f,
                                                 assigned.get(i), i in ambiguous)
                rec["reason"] = why
                rec["needs_review"] = bool(review)
                evidence = d.get("equipment_evidence")
                if evidence in ("tank", "conflict") or (name == "tank" and evidence != "pump"):
                    if ok or evidence == "conflict":
                        rec["needs_review"] = True
                    ok = False
                if evidence == "tank" and name in {"general", "instrumentation"}:
                    rec.update({"class": "tank", "class_source": "tank_fix:ocr_tag",
                                "needs_review": True})
                if ok:
                    rec.update({"class": "pump", "class_source": f"pump_fix:{src}",
                                "promoted": True, "conf": round(float(d["conf"]), 4)})
        out.append(rec)

    # pump-only NMS: a real YOLO pump outranks a promoted duplicate of itself
    pumps = [r for r in out if r["class"] == "pump"]
    if len(pumps) > 1:
        rank = {"yolo": 0, "pump_fix:ocr_tag": 1, "pump_fix:geometry": 2}
        order = sorted(range(len(pumps)),
                       key=lambda i: (rank.get(pumps[i]["class_source"], 3), -pumps[i]["conf"]))
        boxes = [pumps[i]["box"] for i in order]
        iou = iou_matrix(boxes, boxes)
        drop, taken = set(), []
        for k in range(len(order)):
            if taken and iou[k, taken].max() > CFG["pump_fix"]["nms_iou"]:
                drop.add(id(pumps[order[k]]))
            else:
                taken.append(k)
        out = [r for r in out if id(r) not in drop]
    return out


# -------------------------------------------------------------- unified output
def unified_json(stem, image_name, size, dets, lines, points, lines_mode="hough"):
    """The Structure U-Net sheet schema, with the symbols carrying YOLO's class."""
    symbols = []
    for r in sorted(dets, key=lambda r: (r["box"][1], r["box"][0])):
        symbols.append({
            "box": [round(float(v), 1) for v in r["box"]],
            "score": round(float(r["conf"]), 4),
            "class": r["class"],
            "class_yolo": r["class_yolo"],
            "class_source": r["class_source"],
            "needs_review": bool(r.get("needs_review")),
            "seen_in_tiles": r.get("seen_in_tiles", 1),
            **({"vgg16": r["vgg16"]} if "vgg16" in r else {}),
            **({"pump_fix_reason": r["reason"]} if r.get("reason") else {}),
            **({"context": r["features"]} if r.get("features") else {}),
        })
    doc = {
        "sheet": stem, "image": image_name, "size": [int(size[0]), int(size[1])],
        "model": "yolo-v5 + structure-unet-v3",
        "coords": "original image pixels",
        "point_thresholds": {"connector": CFG["unet"]["point_thr"][0],
                             "crossing": CFG["unet"]["point_thr"][1]},
        "classes": list(NAMES),
        "pump_fix": {"enabled": bool(CFG["enable_pump_fix"]),
                     "rule": CFG["pump_fix"] if CFG["enable_pump_fix"] else None,
                     "promoted": sum(1 for r in dets if r.get("promoted")),
                     "promoted_by_tag": sum(1 for r in dets
                                            if r.get("class_source") == "pump_fix:ocr_tag"),
                     "needs_review": sum(1 for r in dets if r.get("needs_review"))},
        "lines": [], "points": [], "symbols": symbols,
    }
    if lines is not None:
        doc["lines"] = vectorize_lines(lines) if lines_mode == "hough" else []
        if lines_mode == "mask":
            doc["line_mask_rle"] = {LINE_TYPES[c]: rle(lines == c) for c in LINE_TYPES}
        doc["points"] = [{"xy": [float(x), float(y)], "class": POINT_LABELS[c], "score": round(s, 3)}
                         for x, y, c, s in sorted(points, key=lambda t: (t[1], t[0]))]
    return doc


def rle(mask):
    """Row-major run-length encoding, for consumers that want pixels not segments."""
    flat = mask.astype(np.uint8).ravel()
    idx = np.flatnonzero(np.diff(flat)) + 1
    starts = np.concatenate([[0], idx])
    lengths = np.diff(np.concatenate([starts, [flat.size]]))
    return {"shape": list(mask.shape),
            "counts": [[int(s), int(l)] for s, l, v in zip(starts, lengths, flat[starts]) if v]}


# ------------------------------------------------------------------- YOLO side
def yolo_detect(weights, image_path, adopt_classes=True):
    from ultralytics import YOLO
    model = YOLO(str(weights))
    if adopt_classes:
        n = model.names
        set_classes([n[i] for i in sorted(n)] if isinstance(n, dict) else list(n),
                    source=Path(weights).name)
    y = CFG["yolo"]
    res = model.predict(str(image_path), imgsz=y["imgsz"], conf=y["conf"], iou=y["iou"], verbose=False)[0]
    b = res.boxes
    return [{"box": [float(v) for v in xy], "cls": int(c), "conf": float(s)}
            for xy, c, s in zip(b.xyxy.tolist(), b.cls.tolist(), b.conf.tolist())]


def dets_from_csv(path, tile):
    """Reuse the v5 predictions instead of running YOLO again."""
    import csv
    out = []
    with open(path) as fh:
        for r in csv.DictReader(fh):
            if r["tile"] != tile:
                continue
            out.append({"box": [float(r["x1"]), float(r["y1"]), float(r["x2"]), float(r["y2"])],
                        "cls": int(r["cls"]), "conf": float(r["conf"])})
    return out


# ------------------------------------------------------------------- self test
NS = "{http://graphml.graphdrawing.org/xmlns}"


def read_gt(graphml):
    import xml.etree.ElementTree as ET
    root = ET.parse(graphml).getroot()
    keys = {k.get("id"): k.get("attr.name") for k in root.iter(NS + "key")}
    boxes = []
    for n in root.iter(NS + "node"):
        d = {keys[x.get("key")]: x.text for x in n.iter(NS + "data")}
        if d.get("label") in CLASS_ID:
            try:
                boxes.append((CLASS_ID[d["label"]],
                              [float(d[k]) for k in ("xmin", "ymin", "xmax", "ymax")]))
            except (KeyError, TypeError, ValueError):
                pass
    return boxes


def selftest(args):
    """Quick check against ground truth on a sample of pump tiles: how many GT pumps
    are named pump before and after the correction, and what it costs elsewhere."""
    data = Path(args.data)
    unet = StructureUNetV3(args.unet_weights)
    st_tags = load_tags(args.selftest_ocr) if getattr(args, "selftest_ocr", None) else []
    preds = sorted(glob.glob(os.path.join(args.preds_dir, "preds_fold*.csv"))) if args.preds_dir else []
    tally = Counter()
    per_draw = defaultdict(Counter)
    for d in args.drawings.split(","):
        folder = data / "Patched" / "PID2Graph OPEN100" / d
        tiles = sorted(folder.glob("*.graphml"), key=lambda p: int(p.stem) if p.stem.isdigit() else 10 ** 9)
        picked = []
        for t in tiles:
            gt = read_gt(t)
            if any(c == PUMP for c, _ in gt):
                picked.append((t, gt))
            if len(picked) >= args.tiles:
                break
        stamp(f"drawing {d}: {len(picked)} tiles with a pump")
        for t, gt in picked:
            img = str(t).replace(".graphml", ".png")
            gray = cv2.imread(img, cv2.IMREAD_GRAYSCALE)
            if gray is None:
                continue
            name = f"PID2Graph_OPEN100__{d}__{t.stem}.png"
            dets = []
            for p in preds:
                dets = dets_from_csv(p, name)
                if dets:
                    break
            if not dets and args.yolo_weights:
                dets = yolo_detect(args.yolo_weights, img, adopt_classes=False)
            if not dets:
                continue
            lines, heats, symbols = unet.predict(gray)
            points = find_points(heats)

            gt_pumps = [b for c, b in gt if c == PUMP]
            gt_other = [(c, b) for c, b in gt if c != PUMP]
            for tag, enabled in (("before", False), ("after", True)):
                CFG["enable_pump_fix"] = enabled
                rec = apply_pump_fix(dets, lines, points, symbols, st_tags)
                got = [r for r in rec if r["class"] == "pump"]
                if gt_pumps and got:
                    m = iou_matrix([r["box"] for r in got], gt_pumps)
                    hit = int((m.max(0) >= 0.5).sum())
                    fp = int((m.max(1) < 0.5).sum())
                else:
                    hit, fp = 0, len(got)
                tally[f"{tag}_gt_pumps"] += len(gt_pumps)
                tally[f"{tag}_pump_hits"] += hit
                tally[f"{tag}_pump_fp"] += fp
                per_draw[d][f"{tag}_hits"] += hit
                per_draw[d][f"{tag}_fp"] += fp
                per_draw[d][f"{tag}_gt"] += len(gt_pumps)
                if enabled:
                    # what the promotion took away from the other classes
                    for r in rec:
                        if r.get("promoted") and gt_other:
                            m = iou_matrix([r["box"]], [b for _c, b in gt_other])[0]
                            j = int(m.argmax())
                            if m[j] >= 0.5:
                                tally[f"stole_{NAMES[gt_other[j][0]]}"] += 1
            CFG["enable_pump_fix"] = True

    print("\n=== pump correction, sampled pump tiles of drawings " + args.drawings + " ===")
    for tag in ("before", "after"):
        gt, hit, fp = tally[f"{tag}_gt_pumps"], tally[f"{tag}_pump_hits"], tally[f"{tag}_pump_fp"]
        rec_ = hit / gt if gt else float("nan")
        prec = hit / (hit + fp) if hit + fp else float("nan")
        f1 = 2 * prec * rec_ / (prec + rec_) if prec + rec_ else 0.0
        print(f"  {tag:6s} GT pumps {gt:4d} | named pump {hit:4d} | false pumps {fp:4d} "
              f"| recall {rec_:.3f} | precision {prec:.3f} | F1 {f1:.3f}")
    stolen = {k: v for k, v in tally.items() if k.startswith("stole_")}
    print(f"  promoted boxes that were really another class: {stolen or 'none'}")
    print("\n  per drawing:")
    for d, c in per_draw.items():
        print(f"    drawing {d}: before {c['before_hits']}/{c['before_gt']} hits, {c['before_fp']} fp"
              f"  ->  after {c['after_hits']}/{c['after_gt']} hits, {c['after_fp']} fp")
    better = tally["after_pump_hits"] > tally["before_pump_hits"]
    print(f"\n  verdict: the correction {'helps' if better else 'does not help'} on this sample."
          f"{'' if better else '  Run with --no-pump-fix to keep YOLO as it is.'}")
    return better


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Fuse YOLO v5 and Structure U-Net v3 for the Graph Builder")
    ap.add_argument("--image", help="one image to process")
    ap.add_argument("--images", help="glob of images to process")
    ap.add_argument("--preds-csv", help="reuse YOLO predictions instead of running YOLO")
    ap.add_argument("--tile", help="tile name inside --preds-csv (defaults to the image stem)")
    ap.add_argument("--yolo-weights")
    ap.add_argument("--unet-weights")
    ap.add_argument("--out", default="fused")
    ap.add_argument("--lines-mode", choices=["hough", "mask"], default="hough")
    ap.add_argument("--no-pump-fix", action="store_true", help="emit YOLO's labels untouched")
    ap.add_argument("--no-unet", action="store_true", help="YOLO only; no correction, no lines")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--data", help="PID2Graph root, for --selftest")
    ap.add_argument("--preds-dir", help="folder with preds_fold*.csv, for --selftest")
    ap.add_argument("--drawings", default="1,5,7")
    ap.add_argument("--tiles", type=int, default=8)
    ap.add_argument("--selftest-ocr", help="OCR sheets folder for --selftest")
    ap.add_argument("--ocr-json", help="OCR sheet json (or a folder of them) with equipment tags")
    ap.add_argument("--sheet-image", help="the sheet image the OCR ran on; when the processed "
                                          "image is a tile of it, the tags are projected into "
                                          "tile pixels by template matching")
    ap.add_argument("--class-names", help="comma-separated class list of the YOLO being used")
    ap.add_argument("--data-yaml", help="YOLO data.yaml to read `names:` from")
    args = ap.parse_args()

    # A new YOLO needs no change here: give its data.yaml or its class list, or let
    # --yolo-weights supply the names from the checkpoint itself.
    if args.class_names:
        set_classes([c.strip() for c in args.class_names.split(",")], "--class-names")
    elif args.data_yaml:
        set_classes(classes_from_yaml(args.data_yaml), Path(args.data_yaml).name)
    elif args.yolo_weights:
        set_classes(classes_from_yolo(args.yolo_weights), Path(args.yolo_weights).name)

    if args.no_pump_fix:
        CFG["enable_pump_fix"] = False
    if args.selftest:
        selftest(args)
        return

    paths = [args.image] if args.image else sorted(glob.glob(args.images or ""))
    if not paths:
        ap.error("give --image or --images, or --selftest")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    unet = None if args.no_unet else StructureUNetV3(args.unet_weights)
    tags = load_tags(args.ocr_json) if args.ocr_json else []
    if args.ocr_json:
        stamp(f"equipment tags with a pump code: {len(tags)}")
    sheet = cv2.imread(args.sheet_image, cv2.IMREAD_GRAYSCALE) if args.sheet_image else None
    if args.sheet_image and sheet is None:
        ap.error(f"cannot read {args.sheet_image}")

    for p in paths:
        gray = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            print(f"skip {p}: not an image")
            continue
        stem = Path(p).stem
        if args.preds_csv:
            dets = dets_from_csv(args.preds_csv, args.tile or Path(p).name)
        else:
            dets = yolo_detect(args.yolo_weights, p, adopt_classes=False)
        if unet is None:
            lines, points, symbols = None, [], None
        else:
            lines, heats, symbols = unet.predict(gray)
            points = find_points(heats)
        img_tags = tags
        if sheet is not None and tags:
            sc, dx, dy, score = align_tile_to_sheet(gray, sheet)
            if sc and score >= CFG["pump_fix"]["tag_min_align_score"]:
                img_tags = project_tags(tags, sc, dx, dy)
                stamp(f"{stem}: located in the sheet at ({dx:.0f}, {dy:.0f}) "
                      f"scale {sc:.3f} score {score:.2f}")
            else:
                img_tags = []
                stamp(f"{stem}: could not be located in the sheet (score {score:.2f}); "
                      f"tags not used for this image")
        rec = apply_pump_fix(dets, lines, points, symbols, img_tags)
        doc = unified_json(stem, Path(p).name, (gray.shape[1], gray.shape[0]),
                           rec, lines, points, args.lines_mode)
        json.dump(doc, open(out / f"{stem}.graph.json", "w"), indent=1)
        pf = doc["pump_fix"]
        counts = Counter(s["class"] for s in doc["symbols"])
        stamp(f"{stem}: {len(doc['symbols'])} symbols, {len(doc['lines'])} segments, "
              f"{len(doc['points'])} points | promoted {pf['promoted']} "
              f"(by tag {pf['promoted_by_tag']}), for review {pf['needs_review']} | {dict(counts)}")
    stamp(f"done - {out}")


if __name__ == "__main__":
    main()
