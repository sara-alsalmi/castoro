"""Config helpers shared by train.py and the Kaggle notebook."""
from __future__ import annotations

import copy


def deep_update(base: dict, over: dict | None) -> dict:
    """Recursively merge `over` into a copy of `base`."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_update(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def apply_smoke(cfg: dict) -> dict:
    """SMOKE_TEST: few tiles, 1 epoch, small crops, no workers (runs on CPU)."""
    cfg = copy.deepcopy(cfg)
    s = cfg["smoke"]
    cfg["smoke_test"] = True
    cfg["run_name"] = cfg["run_name"] + "_smoke"
    cfg["data"]["max_train_tiles"], cfg["data"]["max_val_tiles"] = s["tiles"], s["val_tiles"]
    cfg["augment"]["crop"] = s["crop"]
    cfg["train"].update(epochs=s["epochs"], batch_size=s["batch_size"], num_workers=s["num_workers"])
    return cfg
