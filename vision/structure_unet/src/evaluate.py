"""Evaluate the structure U-Net (sliding window) vs. a classical line baseline.

Test (default): OPEN100 tiles. Val (--split val): tiles of the val diagrams from
splits.json (Synthetic + Dataset PID) — the only place non-solid lines are scored.

Outputs in <run_dir>/eval_<split>/: metrics.json, RESULTS.md, panels/, export/ (JSON per tile).

Usage:
    python vision/structure_unet/src/evaluate.py --run outputs/structure_unet/default [--split test|val]
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch
import yaml
from tqdm import tqdm

from dataset import list_tiles
from export import detect_peaks, to_json
from graphml import parse_graphml, read_image, write_png
from infer_unet import load_model, predict_probs
from masks import MaskConfig, make_masks, tile_geometry
from metrics import LineSymbolMeter

log = logging.getLogger("evaluate")


def baseline_lines(gray: np.ndarray, kernel_len: int, hough_threshold: int, min_line_length: int,
                   max_line_gap: int, thickness: int) -> np.ndarray:
    """Otsu (inverted) -> opening with long H and V kernels -> probabilistic Hough -> drawn mask (class 1)."""
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    h = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_len, 1)))
    v = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, kernel_len)))
    segs = cv2.HoughLinesP(cv2.bitwise_or(h, v), 1, np.pi / 180, hough_threshold,
                           minLineLength=min_line_length, maxLineGap=max_line_gap)
    out = np.zeros_like(gray, np.uint8)
    for x1, y1, x2, y2 in ([] if segs is None else segs[:, 0]):
        cv2.line(out, (int(x1), int(y1)), (int(x2), int(y2)), 1, thickness)
    return out


def match_points(pred: list[dict], gt: np.ndarray, tol: float) -> tuple[int, int, int]:
    """Greedy score-ordered matching within tol px -> (tp, n_pred, n_gt)."""
    used = np.zeros(len(gt), bool)
    tp = 0
    for p in pred:  # already sorted by score
        if not len(gt):
            break
        d = np.hypot(gt[:, 0] - p["xy"][0], gt[:, 1] - p["xy"][1])
        d[used] = np.inf
        j = int(np.argmin(d))
        if d[j] <= tol:
            used[j] = True
            tp += 1
    return tp, len(pred), len(gt)


def prf(tp: float, n_pred: float, n_gt: float) -> dict[str, float | None]:
    p = tp / n_pred if n_pred else None
    r = tp / n_gt if n_gt else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and p + r > 0 else (0.0 if r is not None else None)
    return {"precision": p, "recall": r, "f1": f}


def panel(img: np.ndarray, gt: dict, pred_lines: np.ndarray, pred_pts: np.ndarray,
          pred_sym: np.ndarray, width: int = 600) -> np.ndarray:
    def ov(lines: np.ndarray, pts: np.ndarray, sym: np.ndarray) -> np.ndarray:
        o = cv2.addWeighted(img, 0.55, np.full_like(img, 255), 0.45, 0)
        s = sym > 0.5
        o[s] = (0.6 * o[s] + 0.4 * np.array([255, 160, 0])).astype(np.uint8)
        o[lines == 1], o[lines == 2] = (0, 170, 0), (255, 0, 255)
        a = np.clip(pts, 0, 1)[..., None]
        return (o * (1 - a) + np.array([0, 0, 255]) * a).astype(np.uint8)
    tiles = [img, ov(gt["lines"], gt["points"] / 255.0, gt["symbols"]), ov(pred_lines, pred_pts, pred_sym)]
    sc = width / img.shape[1]
    tiles = [cv2.resize(t, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) for t in tiles]
    out = np.concatenate(tiles, 1)
    for i, t in enumerate(("image", "ground truth", "U-Net")):
        cv2.putText(out, t, (8 + i * tiles[0].shape[1], 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    return out


def fmt(v: float | None) -> str:
    return "–" if v is None else f"{v:.3f}"


def evaluate(run: Path, split: str = "test", max_tiles: int = 0, data_root: Path | None = None) -> dict:
    """Evaluate <run>/best.pt on test (OPEN100) or val tiles; writes <run>/eval_<split>/."""
    args = argparse.Namespace(run=Path(run), split=split, max_tiles=max_tiles)
    cfg = yaml.safe_load((args.run / "config.yaml").read_text())
    ev, d = cfg["eval"], cfg["data"]
    root = Path(data_root or d["root"])
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    model, _ = load_model(str(args.run / "best.pt"), device)
    out_dir = args.run / f"eval_{args.split}"
    splits = json.loads((args.run / "splits.json").read_text())

    items: list[tuple[str, Path]] = []
    if args.split == "test":
        items = [(d["test_subset"], p) for v in list_tiles(root, d["test_subset"]).values() for p in v]
    else:
        for s in d["train_subsets"]:
            tiles = list_tiles(root, s)
            items += [(s, p) for dg in splits["subsets"][s]["val"] if dg in tiles for p in tiles[dg]]
    if args.max_tiles:
        items = items[:args.max_tiles]
    log.info("evaluating %d %s tiles on %s", len(items), args.split, device)

    unet_cls, unet_any, base_any = LineSymbolMeter(ev["line_tol_px"]), LineSymbolMeter(ev["line_tol_px"]), \
        LineSymbolMeter(ev["line_tol_px"])
    pts = np.zeros(3)
    box_hit, box_n = defaultdict(int), defaultdict(int)
    rng = np.random.default_rng(cfg["seed"])
    panel_idx = set(rng.choice(len(items), min(ev["n_panels"], len(items)), replace=False).tolist())
    t0 = time.time()
    for i, (subset, gp) in enumerate(tqdm(items, desc="eval")):
        mcfg = MaskConfig.from_dict(cfg["masks"], subset)
        gray = read_image(gp.with_suffix(".png"), cv2.IMREAD_GRAYSCALE)
        nodes, edges = parse_graphml(gp)
        gt = make_masks(nodes, edges, gray.shape, mcfg)
        geom = tile_geometry(nodes, edges, gray.shape, mcfg)
        probs = predict_probs(model, gray, ev["window"], ev["overlap"], device)
        pl = probs["lines"].argmax(0).astype(np.uint8)
        ps = (probs["symbols"] >= ev["symbol_threshold"]).astype(np.uint8)
        unet_cls.update(pl, gt["lines"], ps, gt["symbols"])
        unet_any.update((pl > 0).astype(np.uint8), (gt["lines"] > 0).astype(np.uint8), ps, gt["symbols"])
        b = ev["baseline"]
        bl = baseline_lines(gray, b["kernel_len"], b["hough_threshold"], b["min_line_length"],
                            b["max_line_gap"], mcfg.line_thickness)
        base_any.update(bl, (gt["lines"] > 0).astype(np.uint8), np.zeros_like(ps), gt["symbols"])
        peaks = detect_peaks(probs["points"], ev["point_threshold"])
        pts += match_points(peaks, geom.points, ev["point_match_px"])
        for box, lab in zip(geom.boxes, geom.box_labels):
            x1, y1, x2, y2 = (int(round(v)) for v in box)
            region = ps[max(0, y1):y2 + 1, max(0, x1):x2 + 1]
            box_n[lab] += 1
            box_hit[lab] += int(region.size > 0 and region.mean() >= ev["box_cover"])
        res = to_json(probs, ev["point_threshold"], ev["symbol_threshold"])
        dst = out_dir / "export" / f"{subset.replace(' ', '_')}_{gp.parent.name}_{gp.stem}.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(res))
        if i in panel_idx:
            img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            write_png(out_dir / "panels" / f"{dst.stem}.png", panel(img, gt, pl, probs["points"], ps))

    mc, ma, mb = unet_cls.compute(), unet_any.compute(), base_any.compute()
    recall_per_label = {k: {"recall": box_hit[k] / box_n[k], "n_gt": box_n[k]} for k in sorted(box_n)}
    metrics = {
        "split": args.split, "tiles": len(items), "weights": str(args.run / "best.pt"),
        "seconds": round(time.time() - t0, 1),
        "unet": {"lines_any": {k: ma[k] for k in ("tolF1_solid", "tolP_solid", "tolR_solid", "iou_solid")},
                 "lines_per_class": {k: v for k, v in mc.items() if k.startswith(("tol", "iou_s", "iou_n", "mean"))},
                 "points": {**prf(*pts), "tp": int(pts[0]), "n_pred": int(pts[1]), "n_gt": int(pts[2])},
                 "symbols": {"iou": mc["iou_symbols"],
                             "box_recall": sum(box_hit.values()) / max(sum(box_n.values()), 1),
                             "box_recall_per_label": recall_per_label}},
        "baseline_hough": {"lines_any": {k: mb[k] for k in ("tolF1_solid", "tolP_solid", "tolR_solid", "iou_solid")}},
        "notes": ["lines_any = class-agnostic line mask (the baseline cannot separate solid/non-solid)",
                  "tolerant F1: pixel within 3 px of the other mask; IoU secondary",
                  "OPEN100 annotates text leader lines as solid edges",
                  f"thresholds fixed a priori: point {ev['point_threshold']}, symbol {ev['symbol_threshold']}"],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    la, lb = metrics["unet"]["lines_any"], metrics["baseline_hough"]["lines_any"]
    md = [f"# Structure U-Net — {args.split} ({len(items)} tiles)", "",
          "| Lines (any class) | tol-F1 (3 px) | tol-P | tol-R | IoU |", "|---|---|---|---|---|",
          f"| U-Net | {fmt(la['tolF1_solid'])} | {fmt(la['tolP_solid'])} | {fmt(la['tolR_solid'])} | {fmt(la['iou_solid'])} |",
          f"| Baseline (Otsu+morph+Hough) | {fmt(lb['tolF1_solid'])} | {fmt(lb['tolP_solid'])} | {fmt(lb['tolR_solid'])} | {fmt(lb['iou_solid'])} |",
          "", "| U-Net per class | tol-F1 | IoU |", "|---|---|---|",
          f"| solid | {fmt(mc['tolF1_solid'])} | {fmt(mc['iou_solid'])} |",
          f"| non-solid | {fmt(mc['tolF1_non-solid'])} | {fmt(mc['iou_non-solid'])} |", "",
          "| Points (5 px) | P | R | F1 |", "|---|---|---|---|",
          f"| U-Net | {fmt(metrics['unet']['points']['precision'])} | {fmt(metrics['unet']['points']['recall'])} | {fmt(metrics['unet']['points']['f1'])} |",
          "", f"Symbols: IoU {fmt(mc['iou_symbols'])}, box recall {fmt(metrics['unet']['symbols']['box_recall'])}", "",
          "| Symbol label | GT boxes | box recall |", "|---|---|---|",
          *[f"| {k} | {v['n_gt']} | {fmt(v['recall'])} |" for k, v in recall_per_label.items()], "",
          *[f"- {n}" for n in metrics["notes"]]]
    (out_dir / "RESULTS.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    log.info("\n%s", "\n".join(md))
    return metrics


def sheet_scale(data_root: Path, test_subset: str, sheet: str, width: int, height: int,
                tile: int = 1500) -> float | None:
    """Estimated factor between a Complete sheet and its tiles, from <diag>_xy_shifts.npy.
    Assumes shifts are (x, y) — unverified open item (README)."""
    f = data_root / "Patched" / test_subset / sheet / f"{sheet}_xy_shifts.npy"
    if not f.exists():
        return None
    sh = np.array([v for _, v in np.load(f, allow_pickle=True)], float)
    return float(np.mean([(sh[:, 0].max() + tile) / width, (sh[:, 1].max() + tile) / height]))


def sheet_demo(run: Path, n_sheets: int = 2, data_root: Path | None = None) -> list[Path]:
    """Full-sheet inference demo on Complete OPEN100: upscale to tile scale -> sliding-window
    predict (tile -> stitch) -> JSON in sheet coordinates + image|prediction panel. No metrics."""
    run = Path(run)
    cfg = yaml.safe_load((run / "config.yaml").read_text())
    ev, d = cfg["eval"], cfg["data"]
    root = Path(data_root or d["root"])
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    model, _ = load_model(str(run / "best.pt"), device)
    sheets = sorted((root / "Complete" / d["test_subset"]).glob("*.png"), key=lambda p: int(p.stem))[:n_sheets]
    out_dir = run / "sheet_demo"
    outs = []
    for sp in sheets:
        gray = read_image(sp, cv2.IMREAD_GRAYSCALE)
        h, w = gray.shape
        sc = sheet_scale(root, d["test_subset"], sp.stem, w, h) or 1.0
        big = cv2.resize(gray, (round(w * sc), round(h * sc)), interpolation=cv2.INTER_CUBIC)
        probs = predict_probs(model, big, ev["window"], ev["overlap"], device)
        res = to_json(probs, ev["point_threshold"], ev["symbol_threshold"])
        for ln in res["lines"]:
            ln["p1"] = [round(v / sc, 1) for v in ln["p1"]]
            ln["p2"] = [round(v / sc, 1) for v in ln["p2"]]
        for pt in res["points"]:
            pt["xy"] = [round(v / sc, 1) for v in pt["xy"]]
        for sb in res["symbols"]:
            sb["box"] = [round(v / sc, 1) for v in sb["box"]]
        res["meta"] = {"sheet": sp.name, "scale_to_tile_space": round(sc, 3), "note": "demo, no GT scoring"}
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"sheet_{sp.stem}.json").write_text(json.dumps(res))
        pl = cv2.resize(probs["lines"].argmax(0).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
        ps = cv2.resize(probs["symbols"], (w, h)) >= ev["symbol_threshold"]
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        o = cv2.addWeighted(img, 0.55, np.full_like(img, 255), 0.45, 0)
        o[ps] = (0.6 * o[ps] + 0.4 * np.array([255, 160, 0])).astype(np.uint8)
        o[pl == 1], o[pl == 2] = (0, 170, 0), (255, 0, 255)
        for pt in res["points"]:
            cv2.circle(o, (int(pt["xy"][0]), int(pt["xy"][1])), 3, (0, 0, 255), -1)
        dst = out_dir / f"sheet_{sp.stem}.png"
        write_png(dst, np.concatenate([img, o], 1))
        log.info("sheet %s: scale %.2f, %d lines, %d points, %d symbols -> %s", sp.name, sc,
                 len(res["lines"]), len(res["points"]), len(res["symbols"]), dst)
        outs.append(dst)
    return outs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", type=Path, required=True, help="run dir with best.pt, config.yaml, splits.json")
    ap.add_argument("--split", choices=["test", "val"], default="test")
    ap.add_argument("--max-tiles", type=int, default=0, help="0 = all available")
    ap.add_argument("--sheet-demo", type=int, default=0, help="also run the full-sheet demo on N sheets")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    evaluate(a.run, a.split, a.max_tiles)
    if a.sheet_demo:
        sheet_demo(a.run, a.sheet_demo)


if __name__ == "__main__":
    main()
