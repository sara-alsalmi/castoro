"""
TAKWEEN model integration: one P&ID sheet in, one unified JSON out.

    python takween_pipeline.py --image drawing.png --out out/ \\
        --yolo weights/yolo_final_all9.pt --unet weights/structure_unet_v3_all12.pt

Everything runs on the drawing itself. No ground truth is read at any point, so the
same command works on a sheet the project has never seen.

What runs, in order
-------------------
1. tiling          the sheet is resized to the scale the models were trained at and cut
                   into overlapping tiles. We cut them, so every tile's offset is known
                   exactly and all coordinates unify by construction - nothing is matched
                   or guessed later.
2. M1  YOLO        symbols per tile.
3. M2  U-Net v3    lines (solid / non-solid), connection points (connector / crossing)
                   and symbol regions per tile, stitched back into sheet rasters.
4. M5  OCR         text with boxes. PaddleOCR if it is installed, otherwise an OCR json
                   from an earlier run can be supplied with --ocr-json.
5. M6  NLP         each text is classified (equipment tag, instrument tag, line number,
                   specification) and parsed into area / code / number / equipment type.
6. VGG16           OPTIONAL and observational by default: it records a second opinion on
                   each crop and never changes a label. --vgg16-decides turns it into a
                   decider, and only for the classes named with --vgg16-classes.
7. pump correction the adopted rule: an OCR pump tag settles it, otherwise degree and
                   size, with anything uncertain flagged for the engineer.
8. de-duplication  tiles overlap, so the same symbol is detected several times. Boxes are
                   merged class-wise by IoU in sheet space, points by proximity, line
                   segments by overlap.
9. output          ONE <stem>.takween.json for the whole sheet, in the Graph Builder sheet
                   schema, plus a review list and a run manifest.

Coordinates
-----------
Internally everything works at model scale. Every coordinate in the output is mapped back
to the ORIGINAL image pixels, so the JSON lines up with the file that was uploaded.
"""
import argparse, collections, glob, json, os, re, sys, time
import cv2, numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import takween_fuse as F
import integration_quality as Q

MODEL_SHEET = (7000, 4500)      # the scale the U-Net and the tiles were built at
TILE, STRIDE = 1500, 1100       # our own tiling: overlap 400 px
YOLO_TILE, YOLO_STRIDE = 2000, 1500   # FIX: YOLO's training tile size
import torch as _torch
DEVICE = "mps" if _torch.backends.mps.is_available() else "cpu"
T0 = time.time()


def log(msg):
    print(f"[{(time.time() - T0) / 60:5.1f} min] {msg}", flush=True)


# ------------------------------------------------------------------- tiling
def plan_tiles(w, h, tile=TILE, stride=STRIDE):
    xs = list(range(0, max(1, w - tile + 1), stride)) or [0]
    ys = list(range(0, max(1, h - tile + 1), stride)) or [0]
    if xs[-1] + tile < w:
        xs.append(max(0, w - tile))
    if ys[-1] + tile < h:
        ys.append(max(0, h - tile))
    return [(x, y) for y in ys for x in xs]


def prepare(image_path):
    """Load the sheet, scale it to model scale, and remember how to get back."""
    orig = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if orig is None:
        raise SystemExit(f"cannot read {image_path}")
    oh, ow = orig.shape[:2]
    s = min(MODEL_SHEET[0] / ow, MODEL_SHEET[1] / oh)
    mw, mh = int(round(ow * s)), int(round(oh * s))
    model_img = cv2.resize(orig, (mw, mh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    log(f"sheet {ow}x{oh} -> model scale {mw}x{mh} (x{s:.3f})")
    return orig, model_img, s


def to_original(box, s):
    return [float(v) / s for v in box]


# ---------------------------------------------------------------- M1 + M2
def run_yolo(weights, model_img, offsets, conf, imgsz):
    from ultralytics import YOLO
    model = YOLO(str(weights))
    names = model.names
    F.set_classes([names[i] for i in sorted(names)] if isinstance(names, dict) else list(names),
                  os.path.basename(str(weights)))
    dets = []
    # FIX (2026-12-09): YOLO runs on its own tiles at its training scale (2000 px tiles, imgsz 1024; see
    # vision/results/m1_cv9_holdout3/config.json). The shared 1500 px tiles at imgsz 2016 fed symbols ~2.6x
    # larger than trained: symbol F1 0.759 -> 0.896 on OPEN100 (0.782 -> 0.889 on YOLO's held-out 3, 8, 10).
    offsets = plan_tiles(model_img.shape[1], model_img.shape[0], YOLO_TILE, YOLO_STRIDE)
    for k, (x0, y0) in enumerate(offsets):
        crop = model_img[y0:y0 + YOLO_TILE, x0:x0 + YOLO_TILE]
        if crop.ndim == 2:
            crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
        res = model.predict(crop, imgsz=imgsz, conf=conf, verbose=False, device=DEVICE)[0]
        b = res.boxes
        for xy, c, sc in zip(b.xyxy.tolist(), b.cls.tolist(), b.conf.tolist()):
            dets.append(dict(box=[xy[0] + x0, xy[1] + y0, xy[2] + x0, xy[3] + y0],
                             cls=int(c), conf=float(sc), tile=k))
        if (k + 1) % 5 == 0 or k == len(offsets) - 1:
            log(f"  M1 YOLO {k + 1}/{len(offsets)} tiles, {len(dets)} boxes so far")
    return dets


def run_unet(weights, model_img, offsets):
    """Stitch the U-Net heads into sheet-sized rasters. Overlaps take the stronger evidence (max),
    not an average, which keeps thin lines from fading at the seams.
    Returns the line label mask, the symbol mask, the stitched points, and the probability maps
    (model coordinates): line_prob (3, H, W), connector, crossing, symbol_prob (H, W)."""
    unet = F.StructureUNetV3(weights, device=DEVICE)
    h, w = model_img.shape[:2]
    lines = np.zeros((h, w), np.uint8)
    symbols = np.zeros((h, w), np.uint8)
    maps = {"line_prob": np.zeros((3, h, w), np.float32), "connector": np.zeros((h, w), np.float32),
            "crossing": np.zeros((h, w), np.float32), "symbol_prob": np.zeros((h, w), np.float32)}
    points = []
    for k, (x0, y0) in enumerate(offsets):
        crop = model_img[y0:y0 + TILE, x0:x0 + TILE]
        P = unet.predict_full(crop)
        ch, cw = P.shape[1:]
        y1, x1 = y0 + ch, x0 + cw
        l = P[:3].argmax(0).astype(np.uint8)
        sl = lines[y0:y1, x0:x1]
        np.maximum(sl, l, out=sl)
        ss = symbols[y0:y1, x0:x1]
        np.maximum(ss, (P[5] * 255).astype(np.uint8), out=ss)
        maps["line_prob"][:, y0:y1, x0:x1] = np.maximum(maps["line_prob"][:, y0:y1, x0:x1], P[:3])
        maps["connector"][y0:y1, x0:x1] = np.maximum(maps["connector"][y0:y1, x0:x1], P[3])
        maps["crossing"][y0:y1, x0:x1] = np.maximum(maps["crossing"][y0:y1, x0:x1], P[4])
        maps["symbol_prob"][y0:y1, x0:x1] = np.maximum(maps["symbol_prob"][y0:y1, x0:x1], P[5])
        for px, py, c, sc in F.find_points(P[3:5]):
            points.append((px + x0, py + y0, c, sc))
        if (k + 1) % 5 == 0 or k == len(offsets) - 1:
            log(f"  M2 U-Net {k + 1}/{len(offsets)} tiles")
    return lines, symbols, dedupe_points(points), maps


def dedupe_points(points, r=8):
    """One point per location after the tiles are stitched."""
    points = sorted(points, key=lambda t: -t[3])
    keep = []
    for p in points:
        if all((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 > r * r for q in keep):
            keep.append(p)
    return keep


# ------------------------------------------------------------- M5 OCR + M6 NLP
EQUIP_CODES = {
    "PU": "pump", "TK": "tank", "HX": "heat exchanger", "SX": "heat exchanger",
    "SG": "steam generator", "HTR": "heater", "AC": "accumulator", "FL": "filter",
    "AN": "ion exchanger", "VCT": "volume control tank", "XSS": "separator",
    "RX": "reactor", "VS": "vessel", "CMP": "compressor", "BLR": "boiler",
}
TAG_EQUIP = re.compile(r"^([A-Z]{2,5})[-\s]([A-Z]{2,4})[-\s](\d{2,4})([A-Z])?$")
TAG_INSTR = re.compile(r"^([A-Z]{2,4})[-\s]?(\d{3,6})([A-Z])?$")
LINE_NO = re.compile(r"^\d{1,3}[-\s][A-Z]{1,3}[-\s]?\d{2,5}")
SPEC = re.compile(r"^\d+(\.\d+)?\s?(bar|barg|kpa|mpa|psi|psig|degc|c|f|mm|in|\"|m3/h|kg/h)\b", re.I)


def classify_text(t):
    """M6: what kind of label is this, and what does it carry."""
    s = (t or "").strip().upper().replace("—", "-")
    m = TAG_EQUIP.match(s)
    if m:
        area, code, num, suffix = m.groups()
        return "equipment_tag", {"area": area, "code": code, "number": num,
                                 "suffix": suffix or "",
                                 "equipment_type": EQUIP_CODES.get(code, "unknown")}
    if SPEC.match(s):
        return "specification", {"value": s}
    if LINE_NO.match(s):
        return "line_number", {"value": s}
    m = TAG_INSTR.match(s)
    if m:
        letters, num, suffix = m.groups()
        if letters in {"PU", "TK", "VCT"}:
            return "equipment_tag", {"code": letters, "number": num, "suffix": suffix or "", "equipment_type": EQUIP_CODES[letters]}
        return "instrument_tag", {"function": letters, "number": num, "suffix": suffix or ""}
    return "other", {}


def parse_ocr_result(result):
    """Normalize PaddleOCR 3.x output in model-sheet pixel coordinates."""
    texts = result["rec_texts"]
    scores = result["rec_scores"]
    polys = result["rec_polys"]
    if not (len(texts) == len(scores) == len(polys)):
        raise ValueError("PaddleOCR returned mismatched text, score and polygon counts")
    items = []
    for txt, cf, poly in zip(texts, scores, polys):
        xy = np.asarray(poly, dtype=float).reshape(-1, 2)
        if not len(xy) or not np.isfinite(xy).all():
            raise ValueError("Invalid OCR polygon")
        items.append({"text": str(txt), "box": [float(xy[:, 0].min()),
                      float(xy[:, 1].min()), float(xy[:, 0].max()),
                      float(xy[:, 1].max())], "confidence": float(cf)})
    return items


def run_ocr(model_img, ocr_json, scale, scale_y=None):
    """M5. A supplied OCR json wins; otherwise PaddleOCR is run if it is installed."""
    items = []
    sy = scale if scale_y is None else scale_y
    if ocr_json:
        files = sorted(glob.glob(os.path.join(ocr_json, "*.json"))) if os.path.isdir(ocr_json) else [ocr_json]
        for fp in files:
            doc = json.load(open(fp))
            for e in (doc if isinstance(doc, list) else doc.get("items", [])):
                if "box" in e:
                    items.append({"text": e.get("text", ""),
                                  "box": Q.transform(e["box"], scale, sy),
                                  "confidence": float(e.get("confidence", 1.0))})
        log(f"  M5 OCR: {len(items)} text items read from {ocr_json}")
        return items
    # LOCAL MAC PATCH: PaddleOCR and TensorFlow cannot share a process on macOS; same call in a child process.
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as td:
        ip, op = os.path.join(td, "sheet.png"), os.path.join(td, "items.json")
        cv2.imwrite(ip, model_img)
        subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_child.py"), ip, op], check=True)
        items.extend(json.load(open(op)))
    log(f"  M5 OCR: {len(items)} text items found by PaddleOCR")
    return items


def apply_nlp(items):
    """M6 over every OCR item; returns the items enriched and the pump tags for the rule."""
    tags = []
    for e in items:
        cat, parsed = classify_text(e.get("text"))
        e["category"], e["parsed"] = cat, parsed
        if cat == "equipment_tag" and parsed.get("code", "").upper() in \
                {c.upper() for c in F.CFG["pump_fix"]["tag_codes"]} \
                and e.get("confidence", 1.0) >= F.CFG["pump_fix"]["min_tag_conf"]:
            b = e["box"]
            tags.append({"text": e["text"], "code": parsed["code"],
                         "xy": ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0),
                         "conf": float(e.get("confidence", 1.0))})
    counts = collections.Counter(e["category"] for e in items)
    log(f"  M6 NLP: {dict(counts)} | pump tags {len(tags)}")
    return items, tags


# ----------------------------------------------------------------- VGG16
VGG16_CLASSES = 10          # vgg16_class_mapping.json: arrow..valve
VGG16_CROSSING_INDEX = 3    # "crossing": 3 in vgg16_class_mapping.json
POINT_WINDOW_PX = 32        # UNVALIDATED: junction points have no symbol box in training; recorded in provenance


def run_vgg16(weights, model_img, dets, points, classes):
    """VGG16 full class probabilities. Symbols get the whole probability vector (no decision).
    U-Net points get a fixed POINT_WINDOW_PX window, returned as an (N, 10) array (NaN where no crop
    could be taken). Nothing here changes a label."""
    try:
        import tensorflow as tf
    except ImportError:
        raise RuntimeError("TensorFlow is required when VGG16 weights are supplied")
    from tensorflow.keras.applications.vgg16 import preprocess_input
    model = tf.keras.models.load_model(weights)
    rgb = cv2.cvtColor(model_img, cv2.COLOR_GRAY2RGB)
    h, w = model_img.shape[:2]
    crops, idx = [], []
    for i, d in enumerate(dets):
        x1, y1, x2, y2 = [int(round(v)) for v in d["box"]]
        pad = int(0.1 * max(x2 - x1, y2 - y1)) + 4
        c = rgb[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]
        if c.size == 0:
            continue
        crops.append(cv2.resize(c, (224, 224), interpolation=cv2.INTER_LINEAR))
        idx.append(i)
    if crops:
        probs = model.predict(preprocess_input(np.asarray(crops, np.float32)), verbose=0)
        for j, i in enumerate(idx):
            k = int(np.argmax(probs[j]))
            dets[i]["vgg16"] = {"probs": [round(float(v), 6) for v in probs[j]], "class_index": k,
                                "confidence": round(float(probs[j][k]), 4), "classes_it_may_decide": classes}
    half = POINT_WINDOW_PX // 2
    pcrops, pidx = [], []
    for j, (px, py, _c, _sc) in enumerate(points):
        x1, y1, x2, y2 = int(px - half), int(py - half), int(px + half), int(py + half)
        cc = rgb[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        if cc.size == 0:
            continue
        pcrops.append(cv2.resize(cc, (224, 224), interpolation=cv2.INTER_LINEAR))
        pidx.append(j)
    out = np.full((len(points), VGG16_CLASSES), np.nan, np.float32)
    if pcrops:
        out[pidx] = model.predict(preprocess_input(np.asarray(pcrops, np.float32)), verbose=0)
    log(f"  VGG16: probabilities for {len(idx)} symbols and {len(pidx)} U-Net points (no decision)")
    return out


# ------------------------------------------------------------- de-duplication
def dedupe_boxes(dets, iou_thr=0.55):
    """Tiles overlap, so the same symbol arrives several times. Keep the most confident
    of each overlapping group of the same class and remember how many agreed."""
    out = []
    for cls in sorted({d["cls"] for d in dets}):
        group = sorted([d for d in dets if d["cls"] == cls], key=lambda d: -d["conf"])
        kept = []
        for d in group:
            dup = None
            for k in kept:
                if F.iou_matrix([d["box"]], [k["box"]])[0, 0] > iou_thr:
                    dup = k
                    break
            if dup is None:
                d = dict(d)
                d["seen_in_tiles"] = 1
                kept.append(d)
            else:
                dup["seen_in_tiles"] += 1
        out += kept
    return sorted(out, key=lambda d: (d["box"][1], d["box"][0]))


def dedupe_segments(segs, tol=6):
    """Merge line segments that describe the same run of pipe."""
    seen, out = set(), []
    for s in segs:
        key = (s["type"], round(s["p1"][0] / tol), round(s["p1"][1] / tol),
               round(s["p2"][0] / tol), round(s["p2"][1] / tol))
        rkey = (s["type"], key[3], key[4], key[1], key[2])
        if key in seen or rkey in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


# ---------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="TAKWEEN model integration: sheet in, unified JSON out")
    ap.add_argument("--image", required=True, help="the P&ID to process")
    ap.add_argument("--out", default="takween_out")
    ap.add_argument("--yolo", required=True)
    ap.add_argument("--unet", required=True)
    ap.add_argument("--ocr-json", default=None, help="OCR output from an earlier run; "
                                                     "without it PaddleOCR runs if installed")
    ap.add_argument("--vgg16", default=None, help="optional .keras second opinion")
    ap.add_argument("--vgg16-decides", action="store_true",
                    help="let VGG16 change a label (off by default: it is not proven)")
    ap.add_argument("--vgg16-classes", default="", help="the only classes it may decide")
    ap.add_argument("--no-pump-fix", action="store_true")
    ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "chosen_config.json"))
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=1024)  # FIX: training imgsz
    a = ap.parse_args()

    with open(a.config) as fp:
        F.CFG["pump_fix"].update(json.load(fp))
    F.CFG["enable_pump_fix"] = not a.no_pump_fix
    if a.vgg16_decides:
        ap.error("VGG16 is observational only in this MVP")
    os.makedirs(a.out, exist_ok=True)
    for label, path in (("YOLO weights", a.yolo), ("U-Net weights", a.unet), ("image", a.image)):
        if not os.path.exists(path):
            raise SystemExit(f"{label} not found at {path}")

    orig, model_img, scale = prepare(a.image)
    sx, sy = model_img.shape[1]/orig.shape[1], model_img.shape[0]/orig.shape[0]
    offsets = plan_tiles(model_img.shape[1], model_img.shape[0])
    log(f"{len(offsets)} tiles of {TILE} px, stride {STRIDE}")

    dets = run_yolo(a.yolo, model_img, offsets, a.conf, a.imgsz)
    lines, symbols, points, maps = run_unet(a.unet, model_img, offsets)
    np.save(os.path.join(a.out, os.path.splitext(os.path.basename(a.image))[0]+".mask.npy"),cv2.resize(lines,(orig.shape[1],orig.shape[0]),interpolation=cv2.INTER_NEAREST))
    ocr_items = run_ocr(model_img, a.ocr_json, sx, sy)
    ocr_items, tags = apply_nlp(ocr_items)

    before = collections.Counter(F.NAMES[d["cls"]] for d in dets)
    dets = dedupe_boxes(dets)
    log(f"  de-duplication: {sum(before.values())} boxes from overlapping tiles -> {len(dets)}")

    point_vgg = None
    if a.vgg16:
        point_vgg = run_vgg16(a.vgg16, model_img, dets, points,
                              a.vgg16_classes.split(",") if a.vgg16_classes else [])

    sym_prob = symbols.astype(np.float32) / 255.0
    evidence = Q.tank_evidence(dets, ocr_items, F.NAMES)
    # Protect tank labels unless a uniquely owned pump tag supports the change.
    for i,d in enumerate(dets):
        d["equipment_evidence"] = evidence.get(i)
    rec = F.apply_pump_fix(dets, lines, points, sym_prob, tags)

    # VGG16 may only decide where it was explicitly allowed, and never over a pump
    if a.vgg16 and a.vgg16_decides and a.vgg16_classes:
        allowed = {c.strip() for c in a.vgg16_classes.split(",") if c.strip()} - {"pump"}
        changed = 0
        for r in rec:
            v = r.get("vgg16")
            if v and r["class"] in allowed and r["class_source"] == "yolo":
                r["needs_review"] = True
                changed += 1
        log(f"  VGG16 decided on {changed} symbols (all flagged for review)")

    doc = F.unified_json(os.path.splitext(os.path.basename(a.image))[0],
                         os.path.basename(a.image),
                         (orig.shape[1], orig.shape[0]), rec, lines, points)
    # everything back into the uploaded image's own pixels
    for s in doc["symbols"]:
        s["box"] = [round(v, 3) for v in Q.transform(s["box"], sx, sy, True)]
        if "context" in s and "box" in s["context"]:
            s["context"]["box"] = [round(v, 3) for v in Q.transform(s["context"]["box"], sx, sy, True)]
            s["context"]["coordinate_note"] = "box: original pixels; other geometry: model pixels"
    doc["lines"] = dedupe_segments([{**l,
                                     "p1": [round(l["p1"][0] / sx, 1), round(l["p1"][1] / sy, 1)],
                                     "p2": [round(l["p2"][0] / sx, 1), round(l["p2"][1] / sy, 1)]}
                                    for l in doc["lines"]])
    doc["points"] = [{**p, "xy": [round(p["xy"][0] / sx, 1), round(p["xy"][1] / sy, 1)]}
                     for p in doc["points"]]
    doc["text"] = [{"text": e["text"], "box": [round(v, 3) for v in Q.transform(e["box"], sx, sy, True)],
                    "confidence": round(float(e.get("confidence", 1.0)), 4),
                    "category": e["category"], "parsed": e["parsed"]} for e in ocr_items]
    doc["model"] = "yolo + structure-unet-v3 + ocr/nlp" + (" + vgg16" if a.vgg16 else "")
    doc["coords"] = "original image pixels"
    doc["pipeline"] = {"tiles": len(offsets), "tile_px": TILE, "stride_px": STRIDE,
                       "model_scale": round(scale, 5), "ground_truth_used": False,
                        "ocr_source": "saved_json" if a.ocr_json else "live_paddleocr",
                       "vgg16": ("decides" if (a.vgg16 and a.vgg16_decides) else
                                 "observational" if a.vgg16 else "off")}

    doc["raw_yolo_symbols"] = [{"class": F.NAMES[d["cls"]], "score": d["conf"],
                                "box": Q.transform(d["box"], sx, sy, True)} for d in dets]
    doc["pipeline"]["scale_xy"] = [sx, sy]
    # Features for fusion and Graph Reconstruction, in ORIGINAL pixels (same frame as the symbols)
    H0, W0 = orig.shape[:2]
    feat_name = os.path.splitext(os.path.basename(a.image))[0] + ".features.npz"
    pts_orig = np.array([[px / sx, py / sy, c, sc] for px, py, c, sc in points], np.float32).reshape(-1, 4)
    np.savez_compressed(
        os.path.join(a.out, feat_name),
        line_prob=np.stack([cv2.resize(maps["line_prob"][k], (W0, H0), interpolation=cv2.INTER_LINEAR)
                            for k in range(3)]),
        connector=cv2.resize(maps["connector"], (W0, H0), interpolation=cv2.INTER_LINEAR),
        crossing=cv2.resize(maps["crossing"], (W0, H0), interpolation=cv2.INTER_LINEAR),
        symbol_prob=cv2.resize(maps["symbol_prob"], (W0, H0), interpolation=cv2.INTER_LINEAR),
        points=pts_orig,
        point_vgg=(point_vgg if point_vgg is not None else np.full((len(points), VGG16_CLASSES), np.nan, np.float32)),
        vgg16_crossing_index=np.int32(VGG16_CROSSING_INDEX), point_window_px=np.int32(POINT_WINDOW_PX),
        vgg16_used=np.bool_(point_vgg is not None))
    doc["pipeline"]["features"] = feat_name
    doc["pipeline"]["vgg16_point_window_px"] = POINT_WINDOW_PX
    doc["pipeline"]["vgg16_point_window_status"] = "UNVALIDATED"
    errors = Q.validate_coordinates(doc)
    doc["coordinate_validation"] = {"passed": not errors, "errors": errors}
    stem = os.path.splitext(os.path.basename(a.image))[0]
    json.dump(doc, open(os.path.join(a.out, f"{stem}.takween.json"), "w"), indent=1)
    if errors:
        raise ValueError(f"Invalid output coordinates: {errors[:10]}")
    review = [s for s in doc["symbols"] if s.get("needs_review")]
    json.dump(review, open(os.path.join(a.out, f"{stem}.review.json"), "w"), indent=1)

    counts = collections.Counter(s["class"] for s in doc["symbols"])
    log("=" * 60)
    log(f"symbols {len(doc['symbols'])} | lines {len(doc['lines'])} | points {len(doc['points'])} "
        f"| text {len(doc['text'])}")
    log(f"classes: {dict(counts)}")
    log(f"pump: {counts.get('pump', 0)} "
        f"(by tag {doc['pump_fix']['promoted_by_tag']}, "
        f"promoted {doc['pump_fix']['promoted']}) | for review {len(review)}")
    log(f"written: {a.out}/{stem}.takween.json and {stem}.review.json")


if __name__ == "__main__":
    main()
