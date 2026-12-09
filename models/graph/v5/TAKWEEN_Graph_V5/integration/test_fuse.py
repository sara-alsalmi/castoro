"""Offline check of the fusion logic: no GPU, no weights, no data.

Builds synthetic U-Net masks with known geometry and asserts the parts that would
silently corrupt a real run: stub counting, every branch of the pump rule, the
one-way guarantee, pump NMS, the toggle, and the Graph Builder schema.

    python test_fuse.py
"""
import json

import cv2
import numpy as np

import takween_fuse as F

H = W = 500
SOLID, NONSOLID = 1, 2


def make_masks(boxes_with_lines):
    """boxes_with_lines: list of (box, [(side, line_class), ...]).
    Draws a line of that class running outward from each named side of the box,
    the way v3 renders them: clipped at the symbol boundary."""
    lines = np.zeros((H, W), np.uint8)
    symbols = np.zeros((H, W), np.float32)
    for box, stubs in boxes_with_lines:
        x1, y1, x2, y2 = [int(v) for v in box]
        symbols[y1:y2, x1:x2] = 1.0
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        for side, cls in stubs:
            p = {"left": ((x1, cy), (x1 - 80, cy)), "right": ((x2, cy), (x2 + 80, cy)),
                 "top": ((cx, y1), (cx, y1 - 80)), "bottom": ((cx, y2), (cx, y2 + 80))}[side]
            cv2.line(lines, p[0], p[1], cls, 8)
    return lines, symbols


def det(box, cls_name, conf=0.9):
    return {"box": list(map(float, box)), "cls": F.CLASS_ID[cls_name], "conf": conf}


def main():
    # ---- geometry: a pump on the process line, an instrument on a signal line ----
    pump_box = (150, 150, 250, 250)            # 100 px, inside the 71-284 px gate
    # 90 px, but hangs off a signal line. Kept clear of the pump's pipes, which run
    # 80 px out from x=250 at y=200, so the two symbols share no stub.
    instr_box = (380, 320, 470, 410)
    lines, symbols = make_masks([
        (pump_box, [("left", SOLID), ("right", SOLID)]),
        (instr_box, [("top", NONSOLID)]),
    ])
    points = [(250, 200, 0, 0.9), (150, 200, 0, 0.9)]   # two connectors on the pump

    f_pump = F.context_features(pump_box, lines, points, symbols)
    f_instr = F.context_features(instr_box, lines, points, symbols)
    assert f_pump["solid_stubs"] == 2, f_pump
    assert f_pump["nonsolid_stubs"] == 0, f_pump
    assert f_instr["nonsolid_stubs"] == 1, f_instr
    assert f_instr["solid_stubs"] == 0, f_instr
    assert f_pump["connector_pts"] == 2, f_pump
    assert f_pump["symbol_cov"] > 0.9 and f_instr["symbol_cov"] > 0.9
    print(f"features ok: pump solid={f_pump['solid_stubs']} nonsolid={f_pump['nonsolid_stubs']}, "
          f"instrument solid={f_instr['solid_stubs']} nonsolid={f_instr['nonsolid_stubs']}")

    # ---- every branch of the rule ----
    # geometry: degree 2 and pump-sized -> promoted, but handed over for review
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, f_pump)
    assert ok and src == "geometry" and rev, (ok, why, src, rev)
    # an instrument: one connection only
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, f_instr)
    assert not ok, why
    # a YOLO pump is never touched
    ok, why, src, rev = F.pump_rule("pump", 0.9, f_pump)
    assert not ok and "review class" in why, why
    ok, why, src, rev = F.pump_rule("instrumentation", 0.01, f_pump)
    assert not ok and "conf" in why, why
    # size carries the split from general and tank, which degree cannot
    ok, why, src, rev = F.pump_rule("general", 0.9, {**f_pump, "size_px": 30.0})
    assert not ok and "size" in why, why
    ok, why, src, rev = F.pump_rule("tank", 0.9, {**f_pump, "size_px": 359.0})
    assert not ok and "size" in why, why
    # pump-sized but under-connected: not promoted, but flagged for a human
    ok, why, src, rev = F.pump_rule("general", 0.9,
                                    {**f_pump, "connector_pts": 1, "solid_stubs": 1})
    assert not ok and rev and "degree" in why, (why, rev)
    # one source alone is enough: points missing but the pipe stubs are there
    ok, why, src, rev = F.pump_rule("general", 0.9,
                                    {**f_pump, "connector_pts": 0, "solid_stubs": 2})
    assert ok and src == "geometry", (ok, why)
    ok, why, src, rev = F.pump_rule("general", 0.9, {**f_pump, "symbol_cov": 0.05})
    assert not ok and "coverage" in why, why
    # the signal-line test is off, because OPEN100 ground truth marks no signal lines
    assert F.CFG["pump_fix"]["require_no_signal"] is False
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, {**f_pump, "nonsolid_stubs": 1})
    assert ok, "with require_no_signal off a signal stub must not block the rule"
    F.CFG["pump_fix"]["require_no_signal"] = True
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, {**f_pump, "nonsolid_stubs": 1})
    assert not ok and "signal" in why, why
    F.CFG["pump_fix"]["require_no_signal"] = False
    print("rule ok: every branch behaves as specified")

    # ---- an OCR equipment tag settles it, and overrides weak geometry ----
    tag = ({"text": "ACC-PU-151", "code": "PU", "xy": (425, 300), "conf": 1.0}, 65.0)
    weak = {**f_instr, "connector_pts": 0, "solid_stubs": 0}
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, weak, tag)
    assert ok and src == "ocr_tag" and not rev, (ok, why, src, rev)
    assert "ACC-PU-151" in why, why
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, weak, None)
    assert not ok, "with no tag assigned the weak box must not be promoted"
    ok, why, src, rev = F.pump_rule("instrumentation", 0.9, weak, None, ambiguous=True)
    assert not ok and rev and "between" in why, (why, rev)
    print("tag ok: an assigned tag decides, an ambiguous one goes to review")

    # ---- the assignment itself: one tag, one symbol, no stealing a neighbour ----
    near_tag = [{"text": "ACC-PU-151", "code": "PU", "xy": (100.0, 100.0), "conf": 1.0}]
    a, amb = F.assign_tags(near_tag, [("A", (60, 60, 140, 140)), ("B", (600, 600, 680, 680))])
    assert set(a) == {"A"} and not amb, (a, amb)
    # two symbols equally close AND equally pump-like: the tag must not pick one
    a, amb = F.assign_tags(near_tag, [("A", (0, 60, 80, 140)), ("B", (120, 60, 200, 140))])
    assert not a and amb == {"A", "B"}, (a, amb)
    # equally close, but only one is pump-sized: the size prior settles it, which is the
    # normal case of a pump drawn against a small neighbour
    a, amb = F.assign_tags(near_tag, [("A", (10, 30, 150, 170)), ("B", (120, 85, 150, 115))])
    assert set(a) == {"A"} and not amb, (a, amb)
    # one tag cannot claim two symbols, and a far symbol is never claimed
    two = [{"text": "P-1", "code": "PU", "xy": (100.0, 100.0), "conf": 1.0},
           {"text": "P-2", "code": "PU", "xy": (900.0, 900.0), "conf": 1.0}]
    a, amb = F.assign_tags(two, [("A", (60, 60, 140, 140)), ("B", (860, 860, 940, 940)),
                                 ("C", (2000, 2000, 2080, 2080))])
    assert set(a) == {"A", "B"} and "C" not in a, (a, amb)
    assert a["A"][0]["text"] == "P-1" and a["B"][0]["text"] == "P-2", a
    print("assignment ok: one tag one symbol, ties refused, far symbols untouched")

    # ---- end to end: the ambiguous pair is flagged, not relabelled ----
    F.CFG["enable_pump_fix"] = True
    d1 = det((0, 60, 80, 140), "instrumentation")
    d2 = det((120, 60, 200, 140), "instrumentation")
    rec = F.apply_pump_fix([d1, d2], None, [], None, near_tag)
    assert all(r["class"] == "instrumentation" for r in rec), rec
    assert all(r["needs_review"] for r in rec), rec
    print("end to end ok: a tag between two symbols relabels neither and flags both")

    # ---- the correction promotes the mislabelled pump, leaves the instrument ----
    F.CFG["enable_pump_fix"] = True
    rec = F.apply_pump_fix([det(pump_box, "instrumentation"), det(instr_box, "instrumentation")],
                           lines, points, symbols)
    by_box = {tuple(r["box"]): r for r in rec}
    p = by_box[tuple(map(float, pump_box))]
    i = by_box[tuple(map(float, instr_box))]
    assert p["class"] == "pump" and p["class_source"] == "pump_fix:geometry" and p["promoted"], p
    assert p["needs_review"] is True, "a geometry-only promotion must be flagged for review"
    assert p["class_yolo"] == "instrumentation", p
    assert i["class"] == "instrumentation" and not i["promoted"], i
    print("promotion ok: the pump-shaped instrument became pump, the real instrument did not")

    # ---- one-way: a YOLO pump is never relabelled, even with no context at all ----
    empty_lines = np.zeros((H, W), np.uint8)
    rec = F.apply_pump_fix([det(pump_box, "pump")], empty_lines, [], symbols)
    assert rec[0]["class"] == "pump" and rec[0]["class_source"] == "yolo", rec
    assert len(rec) == 1
    print("one-way ok: a YOLO pump with no lines around it stays a pump")

    # ---- NMS: the YOLO pump wins over a promoted duplicate of itself ----
    dup = (155, 155, 255, 255)
    lines2, symbols2 = make_masks([(dup, [("left", SOLID), ("right", SOLID)]),
                                   (pump_box, [("left", SOLID), ("right", SOLID)])])
    rec = F.apply_pump_fix([det(pump_box, "pump", 0.95), det(dup, "general", 0.80)],
                           lines2, [], symbols2)
    pumps = [r for r in rec if r["class"] == "pump"]
    assert len(pumps) == 1, rec
    assert pumps[0]["class_source"] == "yolo", pumps
    print("nms ok: the real pump survived and the promoted duplicate was dropped")

    # ---- a promoted box far from any pump is kept; NMS only removes overlaps ----
    far = (60, 380, 160, 480)
    lines3, symbols3 = make_masks([(pump_box, [("left", SOLID), ("right", SOLID)]),
                                   (far, [("left", SOLID), ("right", SOLID)])])
    rec = F.apply_pump_fix([det(pump_box, "pump", 0.95), det(far, "general", 0.80)],
                           lines3, [], symbols3)
    assert sum(1 for r in rec if r["class"] == "pump") == 2, rec
    print("nms ok: two pumps that do not overlap are both kept")

    # ---- the toggle ----
    F.CFG["enable_pump_fix"] = False
    rec = F.apply_pump_fix([det(pump_box, "instrumentation")], lines, points, symbols)
    assert rec[0]["class"] == "instrumentation" and not rec[0]["promoted"], rec
    assert rec[0]["class_yolo"] == "instrumentation"
    print("toggle ok: with the correction off the labels are YOLO's own")
    F.CFG["enable_pump_fix"] = True

    # ---- locating a tile inside the OCR sheet, so tags land in the right frame ----
    rng = np.random.RandomState(0)
    sheet = np.full((900, 1300), 255, np.uint8)
    for _ in range(60):
        x, y = rng.randint(0, 1200), rng.randint(0, 800)
        cv2.rectangle(sheet, (x, y), (x + rng.randint(10, 60), y + rng.randint(10, 60)), 0, 2)
        cv2.line(sheet, (x, y), (x + rng.randint(-80, 80), y + rng.randint(-80, 80)), 0, 2)
    tile_img = cv2.resize(sheet[250:650, 320:720], (1500, 1500), interpolation=cv2.INTER_CUBIC)
    sc, dx, dy, score = F.align_tile_to_sheet(tile_img, sheet)
    assert score >= F.CFG["pump_fix"]["tag_min_align_score"], score
    assert abs(dx - 320) < 10 and abs(dy - 250) < 10, (dx, dy)
    moved = F.project_tags([{"text": "X-PU-1", "code": "PU", "xy": (520.0, 450.0), "conf": 1.0}],
                           sc, dx, dy)[0]["xy"]
    want = ((520 - 320) * 1500 / 400, (450 - 250) * 1500 / 400)
    err = ((moved[0] - want[0]) ** 2 + (moved[1] - want[1]) ** 2) ** 0.5
    assert err < 120, (moved, want, err)
    unrelated = np.full((900, 1300), 255, np.uint8)
    cv2.circle(unrelated, (400, 400), 200, 0, 3)
    _s, _x, _y, bad = F.align_tile_to_sheet(
        cv2.resize(unrelated[100:500, 100:500], (1500, 1500)), sheet)
    assert bad < F.CFG["pump_fix"]["tag_min_align_score"], bad
    print(f"alignment ok: tile located to {err:.0f} px, an unrelated tile scores {bad:.2f} and is refused")

    # ---- the Graph Builder document ----
    rec = F.apply_pump_fix([det(pump_box, "instrumentation"), det(instr_box, "instrumentation")],
                           lines, points, symbols)
    doc = F.unified_json("t0", "t0.png", (W, H), rec, lines, points)
    for k in ("sheet", "image", "size", "model", "coords", "point_thresholds",
              "lines", "points", "symbols", "pump_fix"):
        assert k in doc, k
    assert doc["size"] == [W, H]
    assert doc["pump_fix"]["enabled"] is True and doc["pump_fix"]["promoted"] == 1
    assert "needs_review" in doc["pump_fix"] and "promoted_by_tag" in doc["pump_fix"]
    s = doc["symbols"][0]
    for k in ("box", "score", "class", "class_yolo", "class_source", "needs_review"):
        assert k in s, (k, s)
    assert {l["type"] for l in doc["lines"]} <= {"solid", "non-solid"}
    assert doc["lines"], "the solid and signal lines should vectorize to segments"
    assert {p["class"] for p in doc["points"]} <= {"connector", "crossing"}
    json.dumps(doc)      # must be serialisable
    print(f"schema ok: {len(doc['symbols'])} symbols, {len(doc['lines'])} segments, "
          f"{len(doc['points'])} points, promoted {doc['pump_fix']['promoted']}")

    # ---- the mask encoding, for consumers that want pixels ----
    doc2 = F.unified_json("t0", "t0.png", (W, H), rec, lines, points, lines_mode="mask")
    r = doc2["line_mask_rle"]["solid"]
    back = np.zeros(H * W, np.uint8)
    for s0, l0 in r["counts"]:
        back[s0:s0 + l0] = 1
    assert np.array_equal(back.reshape(H, W).astype(bool), (lines == 1)), "rle must round-trip"
    print("rle ok: the solid mask round-trips exactly")

    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
