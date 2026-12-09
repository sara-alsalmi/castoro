"""Equipment eligibility, OCR tag reuse and explicit port matching on equipment boundaries.

Eligibility (corrected logic):
- Only whitelisted equipment classes become equipment nodes.
- Arrows become flow evidence, never equipment.
- Background and any class vetoed by a confident VGG16 non-equipment label are excluded.
- Low-score symbols are excluded and reported.
- Duplicates (same class, IoU >= threshold) keep the highest score; overlapping different classes are kept and flagged.

Port matching:
- A free segment endpoint is matched to equipment only if it lies within port_tol of the box
  boundary and its outward direction points into the box.
- Non-solid endpoints connect only to instrumentation; solid endpoints connect to all other equipment.
- Ambiguous matches are reported, not forced. Unmatched equipment stays unconnected.
"""
from __future__ import annotations

import math

import numpy as np

from .line_reconstruction import outward
from .schema import ARROW, BACKGROUND, EQUIPMENT_CLASSES, NON_SOLID, SIGNAL_EQUIPMENT, iou, unit

SIDES = ("left", "right", "top", "bottom")


def _vgg(sym):
    v = sym.get("vgg16") or {}
    label = v.get("label", v.get("class"))
    conf = float(v.get("confidence", 0.0) or 0.0)
    if "margin" in v:
        margin = float(v["margin"])
    elif v.get("probabilities"):
        top = sorted(v["probabilities"].values(), reverse=True)
        margin = float(top[0] - top[1]) if len(top) > 1 else conf
    else:
        margin = 0.0
    return label, conf, margin


def eligible_equipment(doc, cfg):
    """Return (equipment, arrows, review) from the raw symbol list."""
    equipment, arrows, review = [], [], []
    for i, s in enumerate(doc["symbols"]):
        cls = s["class"]
        score = float(s.get("score", 0.0))
        if cls == ARROW:
            if score >= cfg.arrow_min_score:
                arrows.append(dict(symbol_index=i, box=[float(v) for v in s["box"]], score=score))
            else:
                review.append(dict(kind="low_score_arrow", symbol_index=i, score=score, needs_review=True))
            continue
        if cls == BACKGROUND or cls not in EQUIPMENT_CLASSES:
            continue
        if score < cfg.equipment_min_score:
            review.append(dict(kind="low_score_equipment", symbol_index=i, symbol_class=cls,
                               score=score, needs_review=True))
            continue
        label, conf, margin = _vgg(s)
        if label in (ARROW, BACKGROUND) and conf >= cfg.vgg_veto_conf and margin >= cfg.vgg_veto_margin:
            review.append(dict(kind="vgg16_veto_non_equipment", symbol_index=i, symbol_class=cls,
                               vgg16_label=label, needs_review=True))
            continue
        rec = {
            "symbol_index": i,
            "box": [float(v) for v in s["box"]],
            "score": score,
            "vgg16_label": label,
            "vgg16_confidence": conf,
            "needs_review": bool(s.get("needs_review", False)),
            "reasons": [],
            "tags": [],
        }
        rec["class"] = cls
        equipment.append(rec)
    equipment = _suppress_duplicates(equipment, cfg, review)
    return equipment, arrows, review


def _suppress_duplicates(equipment, cfg, review):
    kept = []
    for e in sorted(equipment, key=lambda e: -e["score"]):
        duplicate_of = None
        for k in kept:
            if iou(k["box"], e["box"]) >= cfg.duplicate_iou:
                if k["class"] == e["class"]:
                    duplicate_of = k
                    break
                for rec in (k, e):
                    rec["needs_review"] = True
                    if "overlapping_classes" not in rec["reasons"]:
                        rec["reasons"].append("overlapping_classes")
        if duplicate_of is not None:
            review.append(dict(kind="duplicate_equipment", symbol_index=e["symbol_index"],
                               kept_symbol_index=duplicate_of["symbol_index"], needs_review=False))
            continue
        kept.append(e)
    return kept


def attach_tags(equipment, doc, cfg):
    """Reuse OCR equipment tags: attach a tag only to one unambiguous nearby equipment box."""
    unassigned = []
    for t in doc.get("text", []):
        parsed = t.get("parsed") or {}
        if parsed.get("equipment_type") is None and t.get("category") not in ("equipment_tag", "instrument_tag"):
            continue
        if float(t.get("confidence", 1.0)) < 0.9:
            continue
        x1, y1, x2, y2 = t["box"]
        c = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
        label = t.get("text") or parsed.get("tag") or ""
        dists = []
        for k, e in enumerate(equipment):
            bx1, by1, bx2, by2 = e["box"]
            dx = max(bx1 - c[0], 0.0, c[0] - bx2)
            dy = max(by1 - c[1], 0.0, c[1] - by2)
            dists.append((math.hypot(dx, dy), k))
        dists.sort()
        if dists and dists[0][0] <= cfg.tag_max_px and (len(dists) == 1 or dists[1][0] - dists[0][0] >= cfg.tag_margin_px):
            equipment[dists[0][1]]["tags"].append(label)
        else:
            unassigned.append(label)
    return unassigned


def accepts(symbol_class, network):
    if network == NON_SOLID:
        return symbol_class in SIGNAL_EQUIPMENT
    return symbol_class not in SIGNAL_EQUIPMENT


def box_boundary_distance(p, box):
    """Distance from p to the box boundary (0 on the boundary, >0 outside, depth inside)."""
    x1, y1, x2, y2 = box
    p = np.asarray(p, float)
    if x1 < p[0] < x2 and y1 < p[1] < y2:
        return float(min(p[0] - x1, x2 - p[0], p[1] - y1, y2 - p[1]))
    return float(np.linalg.norm(p - np.clip(p, [x1, y1], [x2, y2])))


def boundary_point(p, box):
    """Return (port_xy, side, distance) for endpoint p against a box."""
    x1, y1, x2, y2 = box
    p = np.asarray(p, float)
    if x1 < p[0] < x2 and y1 < p[1] < y2:
        dists = [p[0] - x1, x2 - p[0], p[1] - y1, y2 - p[1]]
        s = int(np.argmin(dists))
        q = p.copy()
        if s == 0:
            q[0] = x1
        elif s == 1:
            q[0] = x2
        elif s == 2:
            q[1] = y1
        else:
            q[1] = y2
        return q, SIDES[s], 0.0
    q = np.clip(p, [x1, y1], [x2, y2])
    d = float(np.linalg.norm(p - q))
    dists = [abs(q[0] - x1), abs(q[0] - x2), abs(q[1] - y1), abs(q[1] - y2)]
    return q, SIDES[int(np.argmin(dists))], d


def _port_index(ports, k, q, side, network, merge_px):
    for idx, port in enumerate(ports):
        if (port["equipment"] == k and port["network"] == network
                and np.linalg.norm(np.asarray(port["xy"]) - q) <= merge_px):
            port["endpoint_count"] += 1
            return idx
    ports.append(dict(equipment=k, xy=[float(q[0]), float(q[1])], side=side,
                      network=network, endpoint_count=1))
    return len(ports) - 1


def match_ports(segs, free_ends, equipment, cfg):
    """Match free endpoints to equipment. Returns (ports, assignments, review)."""
    ports, assignments, review = [], {}, []
    if not equipment or not free_ends:
        return ports, assignments, review
    centers = [np.array([(e["box"][0] + e["box"][2]) / 2, (e["box"][1] + e["box"][3]) / 2]) for e in equipment]
    for i, end in free_ends:
        network = segs[i]["type"]
        p = np.asarray(segs[i]["points"][0 if end == 0 else -1], float)
        o = outward(segs[i], end)
        cands = []
        for k, eq in enumerate(equipment):
            if not accepts(eq["class"], network):
                continue
            q, side, d = boundary_point(p, eq["box"])
            if d > cfg.port_tol_px:
                continue
            inside = d == 0.0 and box_boundary_distance(p, eq["box"]) > 0.0
            approach = 1.0 if inside else float(o @ unit(centers[k] - p))
            if approach < cfg.port_approach_cos:
                continue
            cands.append((d, k, q, side))
        if not cands:
            continue
        cands.sort(key=lambda c: c[0])
        best = cands[0]
        rivals = [c for c in cands[1:] if c[1] != best[1] and c[0] - best[0] < cfg.port_ambiguity_margin_px]
        if rivals:
            review.append(dict(kind="ambiguous_port_match", segment=f"SG-{i:04d}", end=end,
                               candidates=[equipment[c[1]]["symbol_index"] for c in [best] + rivals],
                               needs_review=True))
            continue
        _, k, q, side = best
        assignments[(i, end)] = _port_index(ports, k, q, side, network, cfg.port_merge_px)
    return ports, assignments, review
