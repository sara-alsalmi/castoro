"""End-to-end check of the integration, from an image file to the unified JSON.

The two heavy models are replaced by stand-ins that return known boxes and masks, so the
test runs anywhere in a second. Everything else is the real code path: tiling, the offset
arithmetic, OCR/NLP, the pump rule, de-duplication, the mapping back to the uploaded
image's pixels, and the output document.

    python test_pipeline.py
"""
import json, os, sys, tempfile
import cv2, numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import takween_fuse as F
import takween_pipeline as P

OUT = tempfile.mkdtemp(prefix="takween_test_")


def make_sheet(path, w=2600, h=1700):
    """A drawing with a pump-like symbol on a pipe run, and an instrument bubble."""
    img = np.full((h, w), 255, np.uint8)
    cv2.rectangle(img, (900, 700), (1000, 800), 0, 3)        # the pump body
    cv2.line(img, (700, 750), (900, 750), 0, 4)              # suction
    cv2.line(img, (1000, 750), (1200, 750), 0, 4)            # discharge
    cv2.circle(img, (1500, 500), 35, 0, 3)                   # an instrument bubble
    for x in range(100, 2500, 260):                          # some clutter
        cv2.line(img, (x, 1200), (x + 180, 1200), 0, 2)
    cv2.imwrite(path, img)
    return img


def main():
    sample = {"rec_texts": ["PU-101"], "rec_scores": [0.95],
              "rec_polys": [np.array([[10, 20], [40, 20], [40, 35], [10, 35]])]}
    assert P.parse_ocr_result(sample) == [{"text": "PU-101", "box": [10., 20., 40., 35.], "confidence": 0.95}]
    assert P.parse_ocr_result({"rec_texts": [], "rec_scores": [], "rec_polys": []}) == []
    print("PaddleOCR 3.x result parser checks passed")
    sheet = os.path.join(OUT, "drawing42.png")
    make_sheet(sheet)

    # ---- the two heavy models, replaced ----
    # the pump sits at 900..1000 x 700..800 in ORIGINAL pixels; at model scale it is
    # multiplied by `scale`, and the fakes answer in model-scale sheet coordinates.
    state = {}

    def fake_yolo(weights, model_img, offsets, conf, imgsz):
        F.set_classes(F.DEFAULT_NAMES, "fake yolo")
        sc = model_img.shape[1] / 2600.0
        state["scale"] = sc
        box = [900 * sc, 700 * sc, 1000 * sc, 800 * sc]
        bub = [1465 * sc, 465 * sc, 1535 * sc, 535 * sc]
        out = []
        # the same two symbols seen from three overlapping tiles, as really happens
        for k in range(3):
            out.append(dict(box=[v + k * 0.5 for v in box], cls=F.CLASS_ID["instrumentation"],
                            conf=0.80 - 0.01 * k, tile=k))
            out.append(dict(box=[v + k * 0.5 for v in bub], cls=F.CLASS_ID["instrumentation"],
                            conf=0.90 - 0.01 * k, tile=k))
        return out

    def fake_unet(weights, model_img, offsets):
        h, w = model_img.shape[:2]
        sc = state["scale"]
        lines = np.zeros((h, w), np.uint8)
        symbols = np.zeros((h, w), np.uint8)
        cv2.line(lines, (int(700 * sc), int(750 * sc)), (int(898 * sc), int(750 * sc)), 1, 8)
        cv2.line(lines, (int(1002 * sc), int(750 * sc)), (int(1200 * sc), int(750 * sc)), 1, 8)
        cv2.rectangle(symbols, (int(900 * sc), int(700 * sc)), (int(1000 * sc), int(800 * sc)), 255, -1)
        cv2.rectangle(symbols, (int(1465 * sc), int(465 * sc)), (int(1535 * sc), int(535 * sc)), 255, -1)
        pts = [(int(900 * sc), int(750 * sc), 0, 0.95), (int(1000 * sc), int(750 * sc), 0, 0.93)]
        return lines, symbols, pts

    P.run_yolo, P.run_unet = fake_yolo, fake_unet

    # ---- an OCR file in the shape the project already produces ----
    ocr_dir = os.path.join(OUT, "ocr")
    os.makedirs(ocr_dir, exist_ok=True)
    json.dump([
        {"text": "ACC-PU-151", "box": [890, 830, 1010, 855], "confidence": 1.0},
        {"text": "PT 14086", "box": [1460, 560, 1540, 585], "confidence": 0.99},
        {"text": "150 barg", "box": [300, 300, 380, 320], "confidence": 0.95},
        {"text": "6-CW-1203", "box": [500, 1180, 620, 1200], "confidence": 0.97},
    ], open(os.path.join(ocr_dir, "drawing42.json"), "w"))

    # ---- M6 on its own ----
    assert P.classify_text("ACC-PU-151")[0] == "equipment_tag"
    assert P.classify_text("ACC-PU-151")[1]["equipment_type"] == "pump"
    assert P.classify_text("PT 14086")[0] == "instrument_tag"
    assert P.classify_text("150 barg")[0] == "specification"
    assert P.classify_text("6-CW-1203")[0] == "line_number"
    assert P.classify_text("hello")[0] == "other"
    print("NLP ok: equipment tag, instrument tag, specification, line number, other")

    # ---- tiling covers the sheet and the offsets are exact ----
    offs = P.plan_tiles(7000, 4500)
    assert all(x + P.TILE <= 7000 and y + P.TILE <= 4500 for x, y in offs), offs
    covered = np.zeros((4500, 7000), bool)
    for x, y in offs:
        covered[y:y + P.TILE, x:x + P.TILE] = True
    assert covered.all(), "the tiling must cover every pixel of the sheet"
    print(f"tiling ok: {len(offs)} tiles cover the sheet with no gap")

    # ---- the whole run ----
    sys.argv = ["takween_pipeline.py", "--image", sheet, "--out", OUT,
                "--yolo", sheet, "--unet", sheet, "--ocr-json", ocr_dir]
    P.main()

    doc = json.load(open(os.path.join(OUT, "drawing42.takween.json")))
    assert doc["coords"] == "original image pixels"
    assert doc["size"] == [2600, 1700], doc["size"]
    assert doc["pipeline"]["ground_truth_used"] is False
    assert doc["pipeline"]["vgg16"] == "off"

    # de-duplication: three sightings of two symbols must collapse to two
    assert len(doc["symbols"]) == 2, [s["box"] for s in doc["symbols"]]
    assert all(s.get("needs_review") is not None for s in doc["symbols"])
    print(f"dedupe ok: 6 overlapping detections -> {len(doc['symbols'])} symbols")

    # the pump tag must land on the pump body, not on the bubble 500 px away
    pumps = [s for s in doc["symbols"] if s["class"] == "pump"]
    assert len(pumps) == 1, doc["symbols"]
    px1, py1, px2, py2 = pumps[0]["box"]
    assert 880 < px1 < 920 and 690 < py1 < 710, pumps[0]["box"]
    assert pumps[0]["class_source"] == "pump_fix:ocr_tag", pumps[0]
    assert pumps[0]["class_yolo"] == "instrumentation"
    bubble = [s for s in doc["symbols"] if s["class"] != "pump"][0]
    assert bubble["class"] == "instrumentation", bubble
    print(f"pump ok: {pumps[0]['pump_fix_reason']}; the bubble stayed instrumentation")

    # coordinates came back to the uploaded image's own pixels
    for s in doc["symbols"]:
        assert 0 <= s["box"][0] <= 2600 and 0 <= s["box"][1] <= 1700, s["box"]
    for l in doc["lines"]:
        assert 0 <= l["p1"][0] <= 2600 and 0 <= l["p1"][1] <= 1700, l
    print(f"coordinates ok: {len(doc['lines'])} segments and {len(doc['points'])} points "
          f"inside the original frame")

    # text carries the NLP result through
    cats = {t["category"] for t in doc["text"]}
    assert {"equipment_tag", "instrument_tag", "specification", "line_number"} <= cats, cats
    assert any(t["parsed"].get("equipment_type") == "pump" for t in doc["text"])
    print(f"text ok: {len(doc['text'])} items, categories {sorted(cats)}")

    # the review file exists and is a subset of the symbols
    review = json.load(open(os.path.join(OUT, "drawing42.review.json")))
    assert all(r in doc["symbols"] for r in review)
    print(f"review ok: {len(review)} symbols set aside for the engineer")

    # the Graph Builder contract still holds
    for k in ("sheet", "image", "size", "model", "coords", "point_thresholds",
              "lines", "points", "symbols"):
        assert k in doc, k
    print("schema ok: the unified document still matches the Graph Builder sheet shape")

    print("\nALL PIPELINE CHECKS PASSED")
    print("output:", OUT)


if __name__ == "__main__":
    main()
