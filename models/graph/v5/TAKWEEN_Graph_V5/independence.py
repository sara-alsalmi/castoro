"""Drawing-level independence of each model, from the split files shipped with the models.

Sources (verified in the uploaded bundle, 2026-12-08):
  YOLO   yolo_final_all9.pt : trained on 9 OPEN100 drawings; held out = drawings 3, 8, 10
                              (M1 notebook: "fold 3 = drawings 3, 8, 10"; numbering assumed to be the
                              OPEN100 stem numbers, which matches the U-Net v3 fold rule).
  VGG16  best_vgg16.keras    : cnn_split_manifest.csv, OPEN100 drawings only:
                              train {1,2,5,6,7,9,10,11}, validation {0,3,8}, test {4}.
  U-Net  structure_unet_v3_all12.pt : final model trained on ALL 12 OPEN100 drawings.
                              Its 4 fold models (which would be out of fold) are not in the bundle.

A drawing can be used for a model comparison only if NO compared model saw it. This module
computes that set. It must be empty until an independent external set is attached.
"""
from __future__ import annotations

OPEN100 = set(range(12))

SEEN = {
    "yolo": OPEN100 - {3, 8, 10},
    "vgg16": {1, 2, 5, 6, 7, 9, 10, 11} | {0, 3, 8},   # validation drawings were used for model selection
    "unet": OPEN100,                                    # all 12 in the deployed model
}


def unseen_by_all(models=("yolo", "vgg16", "unet"), universe=OPEN100):
    """Drawings the given models all never saw (training, validation or selection)."""
    seen = set().union(*(SEEN[m] for m in models))
    return sorted(set(universe) - seen)


def report():
    return {
        "open100_unseen_by_yolo_vgg16_unet": unseen_by_all(),
        "open100_unseen_by_yolo_vgg16": unseen_by_all(("yolo", "vgg16")),
        "per_model_seen": {m: sorted(v) for m, v in SEEN.items()},
        "comparison_status": ("NOT POSSIBLE on OPEN100: no drawing is unseen by all three models; "
                              "requires an independent external set" if not unseen_by_all() else "possible"),
        "assumptions": ["YOLO holdout numbering assumed to match OPEN100 stems",
                        "U-Net fold models not in bundle: out-of-fold U-Net predictions cannot be regenerated"],
    }
