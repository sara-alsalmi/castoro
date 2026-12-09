"""Development selection of the U-Net/VGG16 junction fusion on OPEN100. DEVELOPMENT ONLY.

Reads <stem>.features.npz (written by takween_pipeline.py) and the GraphML crossing nodes (labels).
Compares: U-Net only (weight 1), VGG16 only (weight None), and fusion over a weight grid. The threshold
is chosen by pooled point F1. Writes chosen_fusion.json, which the assemble stage then uses.

The choice is made on OPEN100, which the models were trained on, so it is in-sample. It must be
re-checked on the independent test set before any claim.

Usage: python run_dev_comparison.py --features-dir candidates/ --references OPEN100/ --out candidates/
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fusion_compare as F  # noqa: E402
import candidate_reconstruction as CR  # noqa: E402

WEIGHT_GRID = [0.0, 0.25, 0.5, 0.75, 1.0]
THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7]


def crossing_labels(graphml):
    import networkx as nx
    g = nx.read_graphml(graphml)
    out = []
    for _, a in g.nodes(data=True):
        if a.get("label") == "crossing":
            out.append((float(a["xmin"] + a["xmax"]) / 2.0, float(a["ymin"] + a["ymax"]) / 2.0, "crossing"))
    return out


def variant_scores(feats, weight):
    """Fused crossing probability at every U-Net point, for one variant."""
    pts = feats["points"]
    vgg = feats["point_vgg"] if bool(feats["vgg16_used"]) else None
    cross = feats["crossing"]
    out = []
    for j, row in enumerate(pts):
        x, y = float(row[0]), float(row[1])
        iy, ix = int(round(y)), int(round(x))
        u = float(cross[iy, ix]) if (0 <= iy < cross.shape[0] and 0 <= ix < cross.shape[1]) else None
        v = None
        if vgg is not None:
            val = float(vgg[j][CR_CROSSING])
            v = None if math.isnan(val) else val
        p, _src = CR.fused_value(u, v, weight)
        out.append((x, y, "crossing", p))
    return out


CR_CROSSING = 3  # vgg16_class_mapping.json: "crossing": 3


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--features-dir", required=True)
    ap.add_argument("--references", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    fdir, rdir, out = Path(a.features_dir), Path(a.references), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stems = sorted(p.name[: -len(".features.npz")] for p in fdir.glob("*.features.npz"))
    if not stems:
        raise SystemExit("no features found; run the predict stage first")
    variants = {"unet_only": 1.0, "vgg16_only": None}
    for w in WEIGHT_GRID:
        variants[f"fusion_w{w}"] = w
    table = []
    for name, w in variants.items():
        for t in THRESHOLDS:
            tp = fp = fn = 0
            for stem in stems:
                feats = np.load(fdir / f"{stem}.features.npz")
                scored = variant_scores(feats, w)
                pred = [(x, y, c) for x, y, c, p in scored if p is not None and p >= t]
                m = F.point_f1(pred, crossing_labels(rdir / f"{stem}.graphml"))
                tp += m["tp"]; fp += m["fp"]; fn += m["fn"]
            pr = tp / max(1, tp + fp)
            rc = tp / max(1, tp + fn)
            table.append({"variant": name, "weight": w, "threshold": t, "tp": tp, "fp": fp, "fn": fn,
                          "precision": pr, "recall": rc, "f1": 2 * pr * rc / max(1e-12, pr + rc)})
    best = max(table, key=lambda r: r["f1"])
    chosen = {"weight": best["weight"], "threshold": best["threshold"], "variant": best["variant"],
              "f1": best["f1"], "selection_scope": "OPEN100 development selection, in-sample: not an evaluation",
              "n_drawings": len(stems), "table": table}
    (out / "chosen_fusion.json").write_text(json.dumps(chosen, indent=2), encoding="utf-8")
    print("chosen fusion:", {k: chosen[k] for k in ("variant", "weight", "threshold", "f1")})


if __name__ == "__main__":
    main()
