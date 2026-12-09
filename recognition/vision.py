"""M1 YOLO v5 and M2 Structure U-Net v3 on one sheet.

Source: Aleenw/capstone-project, graph/v5/TAKWEEN_Graph_V5/integration (takween_pipeline.py and
takween_fuse.py, commit 1631f62, Graph Builder V5 fixes). Kept as there:
  * the sheet is scaled to the size the U-Net tiles were built at (7000 x 4500);
  * YOLO runs on its own 2000 px tiles at imgsz 1024, its training scale (the V5 fix that raised
    symbol F1 from 0.759 to 0.896 on OPEN100, as recorded in graph/v5/RESULTS.md);
  * the U-Net runs on 1500 px tiles (stride 1100) with 512 px windows; overlaps keep the stronger
    evidence (max), so thin lines do not fade at the seams.
Symbols and points are returned in ORIGINAL image pixels. The masks stay at MODEL scale: lines are
1-3 px wide in the original image, and shrinking the mask back would break them (tracing needs them whole).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("recognition.vision")

MODEL_SHEET = (7000, 4500)            # (w, h) the U-Net tiles were built at
UNET_TILE, UNET_STRIDE = 1500, 1100
UNET_WINDOW, UNET_OVERLAP = 512, 128
YOLO_TILE, YOLO_STRIDE = 2000, 1500
YOLO_IMGSZ, YOLO_CONF = 1024, 0.25
POINT_THR = (0.5, 0.6)                # connector, crossing (v2 thresholds, kept by v3)
LINE_TYPES = {1: "solid", 2: "non-solid"}
POINT_TYPES = {0: "connector", 1: "crossing"}


@dataclass
class VisionResult:
    size: tuple[int, int]                       # original (w, h)
    symbols: list[dict]                          # {class, box, score} in original pixels
    points: list[dict]                           # {class, xy, score}
    line_label: np.ndarray                       # MODEL scale (mh, mw) uint8: 0 none, 1 solid, 2 non-solid
    line_prob: np.ndarray                        # MODEL scale float32: P(solid) + P(non-solid)
    symbol_prob: np.ndarray                      # MODEL scale float32
    scale: tuple[float, float] = (1.0, 1.0)      # (sx, sy): model pixels per original pixel
    timings: dict = field(default_factory=dict)
    yolo_names: list[str] = field(default_factory=list)


def plan_tiles(w: int, h: int, tile: int, stride: int) -> list[tuple[int, int]]:
    xs = list(range(0, max(1, w - tile + 1), stride)) or [0]
    ys = list(range(0, max(1, h - tile + 1), stride)) or [0]
    if xs[-1] + tile < w:
        xs.append(max(0, w - tile))
    if ys[-1] + tile < h:
        ys.append(max(0, h - tile))
    return [(x, y) for y in ys for x in xs]


class StructureUNetV3:
    """The v3 three-head U-Net (resnet34 encoder): lines (3, softmax), points (2, sigmoid), symbols (1, sigmoid)."""

    def __init__(self, weights: Path, device: str = "cpu"):
        import segmentation_models_pytorch as smp
        import torch
        import torch.nn as nn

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
        self.device = torch.device(device)
        ck = torch.load(str(weights), map_location="cpu", weights_only=True)
        m = UNet3Heads()
        m.load_state_dict(ck["model"])
        self.model = m.eval().to(self.device)
        self.mean = np.array([0.485, 0.456, 0.406], np.float32)
        self.std = np.array([0.229, 0.224, 0.225], np.float32)

    def predict_full(self, gray: np.ndarray) -> np.ndarray:
        """(6, H, W): line softmax x3, connector, crossing, symbol. Overlapping windows are averaged."""
        torch = self.torch
        win, ov = UNET_WINDOW, UNET_OVERLAP
        h, w = gray.shape
        pad = gray
        if h < win or w < win:
            pad = cv2.copyMakeBorder(gray, 0, max(0, win - h), 0, max(0, win - w), cv2.BORDER_CONSTANT, value=255)
        hp, wp = pad.shape
        ys = sorted(set(list(range(0, max(1, hp - win), win - ov)) + [hp - win]))
        xs = sorted(set(list(range(0, max(1, wp - win), win - ov)) + [wp - win]))
        x = (np.repeat(pad[..., None], 3, 2).astype(np.float32) / 255 - self.mean) / self.std
        x = torch.from_numpy(x.transpose(2, 0, 1).copy()).to(self.device)
        acc = torch.zeros(6, hp, wp, device=self.device)
        cnt = torch.zeros(hp, wp, device=self.device)
        with torch.no_grad():
            for y0 in ys:
                for x0 in xs:
                    l, p, s = self.model(x[None, :, y0:y0 + win, x0:x0 + win])
                    acc[:, y0:y0 + win, x0:x0 + win] += torch.cat([l.softmax(1), p.sigmoid(), s.sigmoid()], 1)[0]
                    cnt[y0:y0 + win, x0:x0 + win] += 1
        return (acc / cnt).cpu().numpy()[:, :h, :w]


def find_points(heats: np.ndarray, r: int = 3) -> list[tuple[int, int, int, float]]:
    """Local peaks of the two point heat maps above their class threshold."""
    cand = []
    for c in range(2):
        hm = heats[c]
        peaks = (hm >= cv2.dilate(hm, np.ones((2 * r + 1, 2 * r + 1)))) & (hm >= POINT_THR[c])
        ys, xs = np.nonzero(peaks)
        cand += [(int(x), int(y), c, float(hm[y, x])) for x, y in zip(xs, ys)]
    cand.sort(key=lambda t: -t[3])
    keep: list[tuple[int, int, int, float]] = []
    for t in cand:
        if all((t[0] - k[0]) ** 2 + (t[1] - k[1]) ** 2 > r * r for k in keep):
            keep.append(t)
    return keep


def _dedupe_points(points, r: int = 8):
    keep = []
    for p in sorted(points, key=lambda t: -t[3]):
        if all((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 > r * r for q in keep):
            keep.append(p)
    return keep


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _dedupe_boxes(dets: list[dict], iou_thr: float = 0.55) -> list[dict]:
    """Tiles overlap: keep the most confident box of each same-class overlapping group."""
    out = []
    for cls in sorted({d["class"] for d in dets}):
        kept: list[dict] = []
        for d in sorted((d for d in dets if d["class"] == cls), key=lambda d: -d["score"]):
            dup = next((k for k in kept if _iou(d["box"], k["box"]) > iou_thr), None)
            if dup is None:
                kept.append(dict(d, seen_in_tiles=1))
            else:
                dup["seen_in_tiles"] += 1
        out += kept
    return sorted(out, key=lambda d: (d["box"][1], d["box"][0]))


def run_yolo(weights: Path, model_img: np.ndarray, device: str) -> tuple[list[dict], list[str]]:
    from ultralytics import YOLO

    model = YOLO(str(weights))
    names = [model.names[i] for i in sorted(model.names)] if isinstance(model.names, dict) else list(model.names)
    h, w = model_img.shape[:2]
    dets = []
    for x0, y0 in plan_tiles(w, h, YOLO_TILE, YOLO_STRIDE):
        crop = cv2.cvtColor(model_img[y0:y0 + YOLO_TILE, x0:x0 + YOLO_TILE], cv2.COLOR_GRAY2BGR)
        res = model.predict(crop, imgsz=YOLO_IMGSZ, conf=YOLO_CONF, verbose=False, device=device)[0]
        for xy, c, sc in zip(res.boxes.xyxy.tolist(), res.boxes.cls.tolist(), res.boxes.conf.tolist()):
            dets.append({"class": names[int(c)], "score": float(sc),
                         "box": [xy[0] + x0, xy[1] + y0, xy[2] + x0, xy[3] + y0]})
    return _dedupe_boxes(dets), names


def run_unet(weights: Path, model_img: np.ndarray, device: str):
    net = StructureUNetV3(weights, device)
    h, w = model_img.shape[:2]
    label = np.zeros((h, w), np.uint8)
    line_prob = np.zeros((h, w), np.float32)
    sym = np.zeros((h, w), np.float32)
    points = []
    for x0, y0 in plan_tiles(w, h, UNET_TILE, UNET_STRIDE):
        P = net.predict_full(model_img[y0:y0 + UNET_TILE, x0:x0 + UNET_TILE])
        ch, cw = P.shape[1:]
        sl = label[y0:y0 + ch, x0:x0 + cw]
        np.maximum(sl, P[:3].argmax(0).astype(np.uint8), out=sl)
        lp = line_prob[y0:y0 + ch, x0:x0 + cw]
        np.maximum(lp, P[1] + P[2], out=lp)
        sp = sym[y0:y0 + ch, x0:x0 + cw]
        np.maximum(sp, P[5], out=sp)
        points += [(px + x0, py + y0, c, sc) for px, py, c, sc in find_points(P[3:5])]
    return label, line_prob, sym, _dedupe_points(points)


def read_gray(path: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"cannot read image {path}")
    return img


def default_device() -> str:
    """CASTORO_DEVICE if set, else the GPU when torch sees one, else the CPU."""
    import os
    if os.environ.get("CASTORO_DEVICE"):
        return os.environ["CASTORO_DEVICE"]
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def run_vision(image: Path, yolo_w: Path, unet_w: Path, device: str | None = None) -> VisionResult:
    device = device or default_device()
    orig = read_gray(image)
    oh, ow = orig.shape
    s = min(MODEL_SHEET[0] / ow, MODEL_SHEET[1] / oh)
    mw, mh = int(round(ow * s)), int(round(oh * s))
    model_img = cv2.resize(orig, (mw, mh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    sx, sy = mw / ow, mh / oh
    t = {}
    t0 = time.time()
    dets, names = run_yolo(yolo_w, model_img, device)
    t["yolo_s"] = round(time.time() - t0, 1)
    t0 = time.time()
    label, line_prob, sym, pts = run_unet(unet_w, model_img, device)
    t["unet_s"] = round(time.time() - t0, 1)
    log.info("vision %s: %dx%d -> x%.3f, %d symbols, %d points (%s)", image.name, ow, oh, s, len(dets), len(pts), t)

    symbols = [dict(d, box=[d["box"][0] / sx, d["box"][1] / sy, d["box"][2] / sx, d["box"][3] / sy]) for d in dets]
    points = [{"class": POINT_TYPES[c], "xy": [x / sx, y / sy], "score": sc} for x, y, c, sc in pts]
    return VisionResult(size=(ow, oh), symbols=symbols, points=points, line_label=label, line_prob=line_prob,
                        symbol_prob=sym, scale=(sx, sy), timings=t, yolo_names=names)


def save(v: VisionResult, out_dir: Path, stem: str) -> Path:
    """Cache the raw model output so later stages can be re-run without the models."""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{stem}.vision.npz"
    np.savez_compressed(p, line_label=v.line_label, line_prob=v.line_prob.astype(np.float16),
                        symbol_prob=v.symbol_prob.astype(np.float16))
    import json
    (out_dir / f"{stem}.vision.json").write_text(json.dumps(
        {"size": v.size, "scale": v.scale, "symbols": v.symbols, "points": v.points, "timings": v.timings,
         "yolo_names": v.yolo_names}))
    return p


def load(out_dir: Path, stem: str) -> VisionResult:
    import json
    d = json.loads((out_dir / f"{stem}.vision.json").read_text())
    z = np.load(out_dir / f"{stem}.vision.npz")
    return VisionResult(size=tuple(d["size"]), symbols=d["symbols"], points=d["points"],
                        line_label=z["line_label"], line_prob=z["line_prob"].astype(np.float32),
                        symbol_prob=z["symbol_prob"].astype(np.float32), scale=tuple(d["scale"]), timings=d["timings"],
                        yolo_names=d["yolo_names"])
