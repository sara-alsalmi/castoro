"""Train the structure U-Net (resumable; SMOKE_TEST runs end-to-end on CPU).

Usage:
    python vision/structure_unet/src/train.py --config vision/structure_unet/configs/default.yaml [--smoke]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import yaml
from torch.utils.data import DataLoader
from tqdm import tqdm

from config_utils import apply_smoke, deep_update
from dataset import PIDTiles, denormalize, make_splits, mask_configs, save_json, stratified_tiles
from metrics import LineSymbolMeter
from model import MultiTaskLoss, StructureUNet

log = logging.getLogger("train")


def peak_ram_gb() -> float:
    try:
        import psutil
        mi = psutil.Process().memory_info()
        return getattr(mi, "peak_wset", mi.rss) / 1e9
    except Exception:  # pragma: no cover
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6


def seed_all(seed: int) -> None:
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)


def lr_lambda(total_steps: int, warmup_steps: int):
    def f(step: int) -> float:
        if step < warmup_steps:
            return (step + 1) / max(1, warmup_steps)
        t = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.5 * (1 + math.cos(math.pi * min(1.0, t)))
    return f


def setup_logging(run_dir: Path) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(run_dir / "train.log")):
        h.setFormatter(fmt); root.addHandler(h)
    for noisy in ("httpx", "httpx2", "huggingface_hub", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@torch.no_grad()
def validate(model: torch.nn.Module, loader: DataLoader, crit: MultiTaskLoss,
             device: torch.device) -> dict:
    model.eval()
    meter, losses, n = LineSymbolMeter(tol=3.0), {}, 0
    for b in tqdm(loader, desc="val", leave=False):
        b = {k: v.to(device) for k, v in b.items()}
        out = model(b["image"])
        _, comp = crit(out, b)
        for k, v in comp.items():
            losses[k] = losses.get(k, 0.0) + v * len(b["image"])
        n += len(b["image"])
        pl = out["lines"].argmax(1).cpu().numpy()
        ps = (torch.sigmoid(out["symbols"][:, 0]) > 0.5).cpu().numpy()
        gl, gs = b["lines"].cpu().numpy(), b["symbols"][:, 0].cpu().numpy() > 0.5
        for i in range(len(pl)):
            meter.update(pl[i], gl[i], ps[i], gs[i])
    return {**{f"val_loss_{k}": v / max(n, 1) for k, v in losses.items()}, **meter.compute()}


@torch.no_grad()
def save_prediction_panel(model: torch.nn.Module, ds: PIDTiles, idx: int, device: torch.device,
                          path: Path) -> None:
    """image | GT overlay | prediction overlay for one sample."""
    model.eval()
    b = ds[idx]
    out = model(b["image"][None].to(device))
    img = denormalize(b["image"])

    def overlay(lines: np.ndarray, pts: np.ndarray, sym: np.ndarray) -> np.ndarray:
        o = cv2.addWeighted(img, 0.55, np.full_like(img, 255), 0.45, 0)
        o[sym > 0.5] = (0.6 * o[sym > 0.5] + 0.4 * np.array([255, 160, 0])).astype(np.uint8)
        o[lines == 1], o[lines == 2] = (0, 170, 0), (255, 0, 255)
        a = np.clip(pts, 0, 1)[..., None]
        return (o * (1 - a) + np.array([0, 0, 255]) * a).astype(np.uint8)

    gt = overlay(b["lines"].numpy(), b["points"][0].numpy(), b["symbols"][0].numpy())
    pr = overlay(out["lines"][0].argmax(0).cpu().numpy(), torch.sigmoid(out["points"][0, 0]).cpu().numpy(),
                 torch.sigmoid(out["symbols"][0, 0]).cpu().numpy())
    panel = np.concatenate([img, gt, pr], axis=1)
    for i, t in enumerate(("image", "ground truth", "prediction")):
        cv2.putText(panel, t, (10 + i * img.shape[1], 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), panel)


def train(cfg: dict) -> Path:
    """Train (auto-resuming from <run_dir>/last.pt). Returns the run directory."""
    run_dir = Path(cfg["train"]["out_root"]) / cfg["run_name"]
    setup_logging(run_dir)
    seed_all(cfg["seed"])
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")  # single GPU
    if device.type == "cuda":
        log.info("GPU: %s (%d visible, using cuda:0)", torch.cuda.get_device_name(0), torch.cuda.device_count())
    use_amp = bool(cfg["train"]["amp"]) and device.type == "cuda"
    log.info("run=%s device=%s amp=%s torch=%s", cfg["run_name"], device, use_amp, torch.__version__)
    (run_dir / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))

    d = cfg["data"]
    root = Path(d["root"])
    t_data = time.time()
    splits = make_splits(root, d["train_subsets"], d["test_subset"], d["val_fraction"], cfg["seed"])
    save_json(splits, run_dir / "splits.json")
    tr_items = stratified_tiles(root, splits, "train", d["max_train_tiles"], d["max_tiles_per_diagram"], cfg["seed"])
    va_items = stratified_tiles(root, splits, "val", d["max_val_tiles"], d["max_tiles_per_diagram"], cfg["seed"])
    save_json({"train": tr_items, "val": va_items}, run_dir / "tiles.json")
    mcfg = mask_configs(cfg["masks"], d["train_subsets"])
    log.info("line thickness px: %s", {s: c.line_thickness for s, c in mcfg.items()})
    crop = cfg["augment"]["crop"]
    tr_ds = PIDTiles(tr_items, mcfg, crop, train=True, aug=cfg["augment"], seed=cfg["seed"],
                     cache_graphml=d["cache_graphml"])
    va_ds = PIDTiles(va_items, mcfg, crop, train=False, aug=cfg["augment"], seed=cfg["seed"],
                     cache_graphml=d["cache_graphml"])
    tc = cfg["train"]
    nw = tc["num_workers"]
    g = torch.Generator(); g.manual_seed(cfg["seed"])
    tr_dl = DataLoader(tr_ds, tc["batch_size"], shuffle=True, num_workers=nw, generator=g,
                       pin_memory=device.type == "cuda", drop_last=len(tr_ds) > tc["batch_size"],
                       persistent_workers=nw > 0)
    va_dl = DataLoader(va_ds, tc["batch_size"], shuffle=False, num_workers=nw,
                       pin_memory=device.type == "cuda", persistent_workers=nw > 0)
    log.info("data ready: train=%d val=%d tiles (%.1fs)", len(tr_ds), len(va_ds), time.time() - t_data)

    mc = cfg["model"]
    model = StructureUNet(mc["encoder"], mc["encoder_weights"], tuple(mc["decoder_channels"]),
                          mc.get("symbol_bias")).to(device)
    lc = cfg["loss"]
    crit = MultiTaskLoss(lc["weights"], lc["line_class_weights"], lc["focal_alpha"], lc["focal_beta"]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=tc["lr"], weight_decay=tc["weight_decay"])
    steps_per_epoch = max(1, len(tr_dl))
    total_steps = tc["epochs"] * steps_per_epoch
    warmup_steps = int(min(tc["warmup_max_steps"], tc["warmup_frac"] * total_steps))
    log.info("steps/epoch=%d total=%d warmup=%d", steps_per_epoch, total_steps, warmup_steps)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda(total_steps, warmup_steps))
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    start_epoch, best, bad_epochs, history = 0, -1.0, 0, []
    last_ckpt = run_dir / "last.pt"
    if last_ckpt.exists():
        ck = torch.load(last_ckpt, map_location=device, weights_only=False)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"])
        sched.load_state_dict(ck["sched"]); scaler.load_state_dict(ck["scaler"])
        start_epoch, best, bad_epochs, history = ck["epoch"] + 1, ck["best"], ck["bad_epochs"], ck["history"]
        log.info("resumed from %s at epoch %d (best=%.4f)", last_ckpt, start_epoch, best)

    t_start = time.time()
    budget_s = float(tc.get("time_budget_h") or 0) * 3600
    for epoch in range(start_epoch, tc["epochs"]):
        model.train()
        t0 = time.time()
        sums, n, no_pts, no_sym = {}, 0, 0, 0
        if device.type == "cuda":
            torch.cuda.reset_peak_memory_stats(device)
        for step, b in enumerate(tqdm(tr_dl, desc=f"epoch {epoch}", leave=False, mininterval=30)):
            if epoch == start_epoch and step in (20, 100):  # early throughput + ETA
                rate = n / (time.time() - t0)
                log.info("epoch %d step %d/%d: %.1f crops/s, ETA epoch %.1f min, GPU mem %.2f GB", epoch, step,
                         steps_per_epoch, rate, (len(tr_ds) - n) / max(rate, 1e-6) / 60,
                         torch.cuda.max_memory_allocated(device) / 1e9 if device.type == "cuda" else 0.0)
            no_pts += int((b["points"].flatten(1).amax(1) < 0.9).sum())   # no heatmap positives
            no_sym += int((b["symbols"].flatten(1).sum(1) == 0).sum())
            b = {k: v.to(device, non_blocking=True) for k, v in b.items()}
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=use_amp):
                out = model(b["image"])
            loss, comp = crit(out, b)
            scaler.scale(loss).backward()
            scaler.step(opt); scaler.update(); sched.step()
            for k, v in comp.items():
                sums[k] = sums.get(k, 0.0) + v * len(b["image"])
            n += len(b["image"])
        t_train = time.time() - t0
        val = validate(model, va_dl, crit, device)
        rec = {"epoch": epoch, "lr": opt.param_groups[0]["lr"], "time_train_s": round(t_train, 1),
               "time_epoch_s": round(time.time() - t0, 1), "crops_per_s": round(n / max(t_train, 1e-6), 1),
               "peak_ram_gb": round(peak_ram_gb(), 2),
               "gpu_mem_gb": round(torch.cuda.max_memory_allocated(device) / 1e9, 2) if device.type == "cuda" else None,
               "crops_without_points": round(no_pts / max(n, 1), 3),
               "crops_without_symbols": round(no_sym / max(n, 1), 3),
               **{f"train_loss_{k}": v / max(n, 1) for k, v in sums.items()}, **val}
        history.append(rec)
        log.info("epoch %d: %s", epoch, json.dumps({k: (round(v, 4) if isinstance(v, float) else v)
                                                     for k, v in rec.items()}))
        # primary metric: mean tolerant (3 px) line F1; IoU logged as secondary
        score = val["mean_line_tolF1"] if val["mean_line_tolF1"] is not None else -1.0
        improved = score > best
        if improved:
            best, bad_epochs = score, 0
        else:
            bad_epochs += 1
        ck = {"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
              "scaler": scaler.state_dict(), "epoch": epoch, "best": best, "bad_epochs": bad_epochs,
              "history": history, "config": cfg}
        torch.save(ck, last_ckpt)
        if improved:
            torch.save({"model": model.state_dict(), "epoch": epoch, "score": best, "config": cfg},
                       run_dir / "best.pt")
        (run_dir / "history.json").write_text(json.dumps(history, indent=2))
        elapsed = time.time() - t_start
        if budget_s and elapsed + rec["time_epoch_s"] > budget_s:
            log.info("time budget %.1f h reached after epoch %d (%.2f h elapsed); stopping", budget_s / 3600,
                     epoch, elapsed / 3600)
            break
        if bad_epochs >= tc["early_stopping_patience"]:
            log.info("early stopping at epoch %d (best mean line tolF1 %.4f)", epoch, best)
            break

    best_ck = torch.load(run_dir / "best.pt", map_location=device, weights_only=False)
    model.load_state_dict(best_ck["model"])
    panel_ds = PIDTiles(va_items, mcfg, 512, train=False, aug=cfg["augment"], seed=cfg["seed"])
    # pick the val sample with the most GT line pixels for an informative panel
    idx = max(range(min(len(panel_ds), 10)), key=lambda i: int((panel_ds[i]["lines"] > 0).sum()))
    save_prediction_panel(model, panel_ds, idx, device, run_dir / "pred_panel.png")
    log.info("done. best mean line tolF1=%.4f | outputs in %s | peak RAM %.2f GB", best, run_dir, peak_ram_gb())
    return run_dir


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=Path("vision/structure_unet/configs/default.yaml"))
    ap.add_argument("--override", type=Path, help="yaml merged over --config (e.g. kaggle_t4.yaml)")
    ap.add_argument("--smoke", action="store_true", help="force SMOKE_TEST")
    args = ap.parse_args()
    cfg = yaml.safe_load(args.config.read_text())
    if args.override:
        cfg = deep_update(cfg, yaml.safe_load(args.override.read_text()))
    if args.smoke or cfg.get("smoke_test"):
        cfg = apply_smoke(cfg)
    train(cfg)


if __name__ == "__main__":
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    main()
