"""Symbol clean-up rules, ground-truth free.

Source: Aleenw/capstone-project graph/v5/scripts (commit 1631f62, Graph Builder V5 fixes by Majed):
  * frame_rules.py   - the sheet frame (3 % of the shorter side) holds grid marks, not symbols;
  * symbol_rules.py  - a tank cut by tile borders arrives as several boxes: merge them;
                       tank/pump below 0.5 confidence become 'general' and are flagged for review.
Added here: the frame is found on the drawing itself (its long border lines), so a sheet whose
frame sits further in than 3 % (title block, notes column) is also handled.
"""
from __future__ import annotations

import numpy as np

LOW_CONF = 0.5


def _inter(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _area(a) -> float:
    return max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])


def merge_fragments(symbols: list[dict], cls: str = "tank", cover: float = 0.5) -> list[dict]:
    keep = [s for s in symbols if s["class"] != cls]
    merged: list[dict] = []
    for s in sorted((s for s in symbols if s["class"] == cls), key=lambda s: -s["score"]):
        for m in merged:
            if _inter(m["box"], s["box"]) >= cover * min(_area(m["box"]), _area(s["box"])):
                m["box"] = [min(m["box"][0], s["box"][0]), min(m["box"][1], s["box"][1]),
                            max(m["box"][2], s["box"][2]), max(m["box"][3], s["box"][3])]
                m["merged_fragments"] = m.get("merged_fragments", 1) + 1
                break
        else:
            merged.append(dict(s))
    return keep + merged


def low_confidence(symbols: list[dict], classes=("tank", "pump")) -> list[dict]:
    out = []
    for s in symbols:
        if s["class"] in classes and s["score"] < LOW_CONF:
            s = dict(s, class_before_rule=s["class"], class_source=f"rule:low_conf_{s['class']}", needs_review=True)
            s["class"] = "general"
        out.append(s)
    return out


BORDER_COVER = 0.9    # share of the sheet a border line covers; measured on OPEN100: borders 0.94-1.0, the longest
                      # pipe header (drawing 8, broken by its valves) 0.80


def drawing_area(line_label: np.ndarray, scale: tuple[float, float], size: tuple[int, int],
                 frac: float = 0.03) -> list[float]:
    """[x0, y0, x1, y1] (original pixels) of the part of the sheet that holds the process drawing.

    Default: the sheet minus a band of `frac` x the shorter side (V5 frame rule). A straight line in the U-Net mask
    that covers at least BORDER_COVER of the sheet height (width) inside its right (bottom) 40 % is the border of a
    title/notes column (block): the drawing ends there. The same
    test on the top and left 40 % finds the frame and a title band across the top. A pipe never covers that much: its valves break it.
    """
    w, h = size
    band = frac * min(w, h)
    x0, y0, x1, y1 = band, band, w - band, h - band
    sx, sy = scale
    m = line_label > 0
    mh, mw = m.shape
    col = m[int(0.1 * mh):int(0.9 * mh)].mean(axis=0)            # share of each column that is line
    start = int(0.6 * mw)
    hits = np.nonzero(col[start:] > BORDER_COVER)[0]
    if hits.size:
        x1 = min(x1, (start + hits[0]) / sx - 2)
    row = m[:, int(0.1 * mw):int(0.9 * mw)].mean(axis=1)
    start = int(0.6 * mh)
    hits = np.nonzero(row[start:] > BORDER_COVER)[0]
    if hits.size:
        y1 = min(y1, (start + hits[0]) / sy - 2)
    # the same on the top and left: the frame itself and a title band across the top (the last full line wins)
    hits = np.nonzero(row[:int(0.4 * mh)] > BORDER_COVER)[0]
    if hits.size:
        y0 = max(y0, (hits[-1] + 1) / sy + 2)
    hits = np.nonzero(col[:int(0.4 * mw)] > BORDER_COVER)[0]
    if hits.size:
        x0 = max(x0, (hits[-1] + 1) / sx + 2)
    return [float(x0), float(y0), float(x1), float(y1)]


def inside_area(box, area) -> bool:
    return box[0] >= area[0] and box[1] >= area[1] and box[2] <= area[2] and box[3] <= area[3]


MIN_SIDE_PX = 6          # a box thinner than this is a tile-edge sliver, not a symbol
CONTAIN_FRAC = 0.6       # a box this much inside a larger box of the same class is a fragment of it


def drop_fragments(symbols: list[dict]) -> list[dict]:
    """Drop slivers cut at YOLO tile edges and boxes that mostly lie inside a larger box of the same class."""
    def area(b):
        return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    out = [s for s in symbols if min(s["box"][2] - s["box"][0], s["box"][3] - s["box"][1]) >= MIN_SIDE_PX]
    keep = []
    for s in out:
        b = s["box"]
        frag = False
        for o in out:
            if o is s or o["class"] != s["class"] or area(o["box"]) <= area(b):
                continue
            c = o["box"]
            iw = min(b[2], c[2]) - max(b[0], c[0])
            ih = min(b[3], c[3]) - max(b[1], c[1])
            if iw > 0 and ih > 0 and iw * ih >= CONTAIN_FRAC * area(b):
                frag = True
                break
        if not frag:
            keep.append(s)
    return keep


def apply(symbols: list[dict], points: list[dict], area: list[float]) -> tuple[list[dict], list[dict], dict]:
    syms = [s for s in symbols if inside_area(s["box"], area)]
    pts = [p for p in points if area[0] <= p["xy"][0] <= area[2] and area[1] <= p["xy"][1] <= area[3]]
    report = {"area_px": [round(v, 1) for v in area], "symbols_outside": len(symbols) - len(syms),
              "points_outside": len(points) - len(pts)}
    n = len(syms)
    syms = drop_fragments(syms)
    report["fragments_dropped"] = n - len(syms)
    n = len(syms)
    syms = merge_fragments(syms)
    report["tank_fragments_merged"] = n - len(syms)
    syms = low_confidence(syms)
    report["low_conf_to_general"] = sum(1 for s in syms if s.get("class_source", "").startswith("rule:low_conf"))
    return syms, pts, report
