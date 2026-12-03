"""Splits, stratified tile sampling and the on-the-fly-mask Dataset for the structure U-Net.

- Split by DIAGRAM: val = val_fraction of the diagrams of EACH training subset (seed);
  the test subset (OPEN100) is listed in splits.json but never sampled for training.
- Tile cap: equal share per training subset, <= max_tiles_per_diagram per diagram.
- Masks are rendered in __getitem__ from cached tile geometry (nothing written per tile),
  AFTER the geometric transform: the same scale + crop is applied to the GraphML
  coordinates and the masks are drawn directly at crop size (line width scaled, point
  peaks exactly 1.0). The image is warped bilinearly. Photometric aug on image only.
"""
from __future__ import annotations

import json
import logging
import random
from collections import Counter
from pathlib import Path

import albumentations as A
import cv2
import numpy as np
import torch
from torch.utils.data import Dataset

from graphml import Node, parse_graphml, read_image
from masks import MaskConfig, TileGeometry, render_masks, tile_geometry

log = logging.getLogger("dataset")
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)
Item = tuple[str, str]  # (subset, graphml path as posix str)


def _num_key(s: str) -> tuple[int, str]:
    return (int(s), s) if s.isdigit() else (1 << 30, s)


def list_tiles(root: Path, subset: str) -> dict[str, list[Path]]:
    """diagram_id -> sorted GraphML tile paths that have a matching PNG."""
    out: dict[str, list[Path]] = {}
    base = root / "Patched" / subset
    for d in sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: _num_key(p.name)):
        tiles = [g for g in sorted(d.glob("*.graphml"), key=lambda p: _num_key(p.stem))
                 if g.with_suffix(".png").exists()]
        if tiles:
            out[d.name] = tiles
    return out


def make_splits(root: Path, train_subsets: list[str], test_subset: str,
                val_fraction: float, seed: int) -> dict:
    """By-diagram split: val = val_fraction of each training subset's diagrams."""
    splits: dict = {"seed": seed, "val_fraction": val_fraction, "subsets": {}}
    for subset in train_subsets:
        diags = sorted(list_tiles(root, subset), key=_num_key)
        rng = random.Random(f"{seed}:{subset}")
        n_val = max(1, round(val_fraction * len(diags)))
        val = sorted(rng.sample(diags, n_val), key=_num_key)
        train = [d for d in diags if d not in set(val)]
        splits["subsets"][subset] = {"role": "trainval", "train": train, "val": val}
        log.info("split %-20s diagrams=%d train=%d val=%d", subset, len(diags), len(train), len(val))
    test_dir = root / "Patched" / test_subset
    test = sorted(list_tiles(root, test_subset), key=_num_key) if test_dir.exists() else []
    splits["subsets"][test_subset] = {"role": "test", "test": test}
    return splits


def stratified_tiles(root: Path, splits: dict, part: str, n_total: int,
                     per_diag_cap: int, seed: int) -> list[Item]:
    """Equal quota per training subset; round-robin over diagrams, <= per_diag_cap each."""
    subsets = [s for s, v in splits["subsets"].items() if v["role"] == "trainval"]
    quota = n_total // len(subsets)
    items: list[Item] = []
    for i, subset in enumerate(subsets):
        q = quota + (n_total - quota * len(subsets) if i == len(subsets) - 1 else 0)
        rng = random.Random(f"{seed}:{subset}:{part}")
        tiles = list_tiles(root, subset)
        diags = [d for d in splits["subsets"][subset][part] if d in tiles]
        rng.shuffle(diags)
        pools = {d: rng.sample(tiles[d], min(per_diag_cap, len(tiles[d]))) for d in diags}
        chosen: list[Item] = []
        while len(chosen) < q and any(pools.values()):
            for d in diags:
                if pools[d] and len(chosen) < q:
                    chosen.append((subset, pools[d].pop().as_posix()))
        if len(chosen) < q:
            log.warning("%s/%s: only %d tiles available for quota %d", subset, part, len(chosen), q)
        per_diag = Counter(Path(p).parent.name for _, p in chosen)
        c = sorted(per_diag.values()) or [0]
        log.info("%-5s %-20s tiles=%d diagrams=%d per-diagram min/median/max=%d/%d/%d",
                 part, subset, len(chosen), len(per_diag), c[0], c[len(c) // 2], c[-1])
        items += chosen
    return items


def save_json(obj: dict | list, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2))


class PIDTiles(Dataset):
    """Random (train) or deterministic (eval) crops with masks rendered on the fly."""

    def __init__(self, items: list[Item], mask_cfgs: dict[str, MaskConfig], crop: int,
                 train: bool, aug: dict | None = None, seed: int = 42, cache_graphml: bool = True):
        self.items, self.mask_cfgs, self.crop, self.train = items, mask_cfgs, crop, train
        self.aug = aug or {}
        self.seed = seed
        self.cache: dict[str, tuple[list[Node], TileGeometry]] | None = {} if cache_graphml else None
        self.photo = A.Compose([
            A.RandomBrightnessContrast(self.aug.get("brightness_contrast", 0.2),
                                       self.aug.get("brightness_contrast", 0.2), p=0.5),
            A.GaussianBlur(blur_limit=(3, 5), p=self.aug.get("blur_p", 0.2)),
            A.ImageCompression(quality_range=(40, 90), p=self.aug.get("jpeg_p", 0.3)),
        ]) if train else None

    def __len__(self) -> int:
        return len(self.items)

    def geometry(self, subset: str, path: str, shape: tuple[int, int]) -> tuple[list[Node], TileGeometry]:
        """(crop-focus nodes, GT geometry in tile coords), cached per tile."""
        if self.cache is not None and path in self.cache:
            return self.cache[path]
        nodes, edges = parse_graphml(path)
        focus = [n for n in nodes.values() if n.label not in ("border_node", "background")]
        val = (focus, tile_geometry(nodes, edges, shape, self.mask_cfgs[subset]))
        if self.cache is not None:
            self.cache[path] = val
        return val

    def _rng(self, idx: int) -> np.random.Generator:
        if self.train:  # torch's global RNG advances per call and is seeded per worker/epoch
            return np.random.default_rng(int(torch.randint(0, 2**62, (1,)).item()))
        return np.random.default_rng(self.seed * 100003 + idx)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        subset, path = self.items[idx]
        rng = self._rng(idx)
        gray = read_image(Path(path).with_suffix(".png"), cv2.IMREAD_GRAYSCALE)
        h, w = gray.shape
        nodes, geom = self.geometry(subset, path, (h, w))

        lo, hi = self.aug.get("scale", (1.0, 1.0)) if self.train else (1.0, 1.0)
        s = float(rng.uniform(lo, hi))
        win = self.crop / s  # source window size
        # content-aware: focus_p of crops centred on a GT node or a point on a GT edge
        if (nodes or geom.segments) and rng.random() < self.aug.get("focus_p", 0.7):
            if geom.segments and (not nodes or rng.random() < 0.5):
                p, q, _ = geom.segments[int(rng.integers(len(geom.segments)))]
                t = rng.random()
                cx, cy = (1 - t) * p[0] + t * q[0], (1 - t) * p[1] + t * q[1]
            else:
                cx, cy = nodes[int(rng.integers(len(nodes)))].center
            cx += rng.uniform(-win / 8, win / 8)
            cy += rng.uniform(-win / 8, win / 8)
        else:
            cx, cy = rng.uniform(win / 2, max(win / 2, w - win / 2)), rng.uniform(win / 2, max(win / 2, h - win / 2))
        cx = float(np.clip(cx, win / 2, max(win / 2, w - win / 2)))
        cy = float(np.clip(cy, win / 2, max(win / 2, h - win / 2)))
        x0, y0 = cx - win / 2, cy - win / 2
        M = np.array([[s, 0, -s * x0], [0, s, -s * y0]], np.float32)
        size = (self.crop, self.crop)
        img = cv2.warpAffine(gray, M, size, flags=cv2.INTER_LINEAR, borderValue=255)
        m = render_masks(geom, size, self.mask_cfgs[subset], scale=s, offset=(x0, y0))
        lines, symbols, points = m["lines"], m["symbols"], m["points"]

        img3 = np.repeat(img[..., None], 3, axis=2)
        if self.photo is not None:
            img3 = self.photo(image=img3)["image"]
        x = (img3.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
        return {
            "image": torch.from_numpy(x.transpose(2, 0, 1).copy()),
            "lines": torch.from_numpy(lines.astype(np.int64)),
            "points": torch.from_numpy(points[None]),
            "symbols": torch.from_numpy(symbols[None].astype(np.float32)),
        }


def mask_configs(cfg_masks: dict, subsets: list[str]) -> dict[str, MaskConfig]:
    return {s: MaskConfig.from_dict(cfg_masks, s) for s in subsets}


def denormalize(x: torch.Tensor) -> np.ndarray:
    """CHW normalised tensor -> HxWx3 uint8 (BGR == RGB here, grayscale input)."""
    a = x.detach().cpu().numpy().transpose(1, 2, 0) * IMAGENET_STD + IMAGENET_MEAN
    return np.clip(a * 255, 0, 255).astype(np.uint8)
