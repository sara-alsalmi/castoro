"""Offline inference for the structure U-Net: sliding window over a tile/sheet -> JSON.

    from infer_unet import predict_tile
    result = predict_tile("tile.png", "best.pt")

CLI:
    python infer_unet.py --weights best.pt --out preds/ img1.png img2.png ...
Requires model.py and export.py next to this file.
"""
from __future__ import annotations

import argparse
import json
import logging
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import torch

from export import to_json
from model import StructureUNet

log = logging.getLogger("infer_unet")
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


@lru_cache(maxsize=2)
def load_model(weights_path: str, device: str = "cpu") -> tuple[StructureUNet, dict]:
    ck = torch.load(weights_path, map_location=device, weights_only=False)
    mc = ck["config"]["model"]
    model = StructureUNet(mc["encoder"], None, tuple(mc["decoder_channels"]))
    model.load_state_dict(ck["model"])
    return model.to(device).eval(), ck["config"]


def _starts(size: int, window: int, stride: int) -> list[int]:
    if size <= window:
        return [0]
    s = list(range(0, size - window, stride))
    return s + [size - window]


@torch.no_grad()
def predict_probs(model: StructureUNet, gray: np.ndarray, window: int = 512, overlap: int = 64,
                  device: str = "cpu", batch_size: int = 4) -> dict[str, np.ndarray]:
    """Average softmax/sigmoid maps over overlapping windows. gray: HxW uint8."""
    h0, w0 = gray.shape
    h, w = max(h0, window), max(w0, window)
    img = np.full((h, w), 255, np.uint8)
    img[:h0, :w0] = gray
    x = (np.repeat(img[..., None], 3, 2).astype(np.float32) / 255.0 - MEAN) / STD
    x = torch.from_numpy(x.transpose(2, 0, 1).copy())
    acc = {"lines": np.zeros((3, h, w), np.float32), "points": np.zeros((h, w), np.float32),
           "symbols": np.zeros((h, w), np.float32)}
    cnt = np.zeros((h, w), np.float32)
    stride = window - overlap
    coords = [(y, xx) for y in _starts(h, window, stride) for xx in _starts(w, window, stride)]
    for i in range(0, len(coords), batch_size):
        cs = coords[i:i + batch_size]
        batch = torch.stack([x[:, y:y + window, xx:xx + window] for y, xx in cs]).to(device)
        with torch.autocast(device_type="cuda", enabled=str(device).startswith("cuda")):
            out = model(batch)
        lines = torch.softmax(out["lines"].float(), 1).cpu().numpy()
        pts = torch.sigmoid(out["points"].float())[:, 0].cpu().numpy()
        sym = torch.sigmoid(out["symbols"].float())[:, 0].cpu().numpy()
        for j, (y, xx) in enumerate(cs):
            acc["lines"][:, y:y + window, xx:xx + window] += lines[j]
            acc["points"][y:y + window, xx:xx + window] += pts[j]
            acc["symbols"][y:y + window, xx:xx + window] += sym[j]
            cnt[y:y + window, xx:xx + window] += 1
    return {"lines": (acc["lines"] / cnt)[:, :h0, :w0], "points": (acc["points"] / cnt)[:h0, :w0],
            "symbols": (acc["symbols"] / cnt)[:h0, :w0]}


def read_gray(path: str | Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise IOError(f"cannot read {path}")
    return img


def predict_tile(image_path: str | Path, weights_path: str | Path, device: str | None = None,
                 point_threshold: float | None = None, symbol_threshold: float | None = None) -> dict:
    """Predict one tile/sheet and return the export JSON dict."""
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    model, cfg = load_model(str(weights_path), device)
    ev = cfg.get("eval", {})
    probs = predict_probs(model, read_gray(image_path), ev.get("window", 512), ev.get("overlap", 64), device)
    return to_json(probs, point_threshold if point_threshold is not None else ev.get("point_threshold", 0.5),
                   symbol_threshold if symbol_threshold is not None else ev.get("symbol_threshold", 0.5))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--weights", required=True)
    ap.add_argument("--out", type=Path, default=Path("preds"))
    ap.add_argument("images", nargs="+")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    for p in args.images:
        res = predict_tile(p, args.weights)
        dst = args.out / (Path(p).stem + ".json")
        dst.write_text(json.dumps(res))
        log.info("%s: %d lines, %d points, %d symbols -> %s", p, len(res["lines"]), len(res["points"]),
                 len(res["symbols"]), dst)


if __name__ == "__main__":
    main()
