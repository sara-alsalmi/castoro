# M1 YOLO version 5: YOLO26m real-data fine-tuning (`yolo_final_all9.pt`)

Fifth M1 detector, after YOLO11m, YOLO26m and YOLOE on `symbols`, and the YOLO26m PID2Graph baseline.
It fine-tunes the baseline (`pid_yolo26m_pid2graph_baseline.pt`) on real OPEN100 drawings with synthetic replay,
using the method of Structure U-Net v3 (drawing-level cross-validation, fixed recipe), plus a held-out test.

- Weights: `vision/weights/yolo_final_all9.pt`, SHA-256 `0560f9d52620354659aaca0d32a86d361260dc952387aeb6b58878eed3a5309d`
- Notebook: `vision/notebooks/M1_YOLO26m_RealFT_CV9_Holdout3.ipynb` (Kaggle `notebook4852dd41d7`, version 4, T4 GPU, 2.3 h)
- Classes (IDs unchanged): valve, pump, tank, instrumentation, general, arrow, inlet/outlet

## Split

| Part | OPEN100 drawings | Use |
|---|---|---|
| Development | 0, 1, 2, 4, 5, 6, 7, 9, 11 | 3-fold CV by drawing: validation [4,7,9], [0,5,6], [1,2,11] |
| Final holdout | 3, 8, 10 | one test of the frozen final model |

The holdout is one complete U-Net v3 fold, picked by a fixed seeded rule (`random.Random("42:holdout_fold").randrange(4)`).
Synthetic data use the baseline split (PID2Graph Synthetic + Dataset PID training tiles).

## Recipe (fixed before any result)

Start from the baseline weights for every run; 10 epochs; `last.pt`; AdamW lr0 2e-4, cosine, warmup 0.5 epoch,
weight decay 5e-4; imgsz 1024, batch 8, seed 42; baseline augmentation with mosaic on in all epochs (`close_mosaic=0`).
Each epoch: 2,400 images = 50 % real development tiles, 25 % PID2Graph Synthetic, 25 % Dataset PID (measured: real 0.498).
Weak classes for 2x oversampling: baseline AP50 < 0.5 on the training drawings of each run (general, inlet/outlet, pump,
tank in every run; general is in ~94 % of tiles, so the boost has little effect). No validation-based selection,
no early stopping, no search, no threshold tuning. Metrics: Ultralytics 8.4.227 matching and AP (checked: identical).

## Results (OPEN100 tiles, 2000 px)

**Cross-validation, 9 development drawings, out-of-fold:**

| Model | mAP50 | mAP50-95 | P | R | F1 |
|---|---|---|---|---|---|
| Baseline | 0.423 | 0.262 | 0.455 | 0.452 | 0.450 |
| Version 5 (CV) | **0.779** | **0.596** | **0.757** | **0.808** | **0.779** |

Better on all 9 drawings (Wilcoxon p = 0.0039). AP50 per class, baseline to CV: valve 0.93 to 0.95, pump 0.00 to 0.17,
tank 0.02 to 0.64, instrumentation 0.92 to 0.97, general 0.43 to 0.75, arrow 0.67 to 0.97, inlet/outlet 0.00 to 0.99.

**Final test, drawings 3, 8, 10 (reported separately):**

| Model | mAP50 | mAP50-95 | F1 |
|---|---|---|---|
| Baseline | 0.480 | 0.298 | 0.493 |
| `yolo_final_all9.pt` | **0.911** | **0.737** | **0.907** |

## Limits

- Pump stays weak in CV (AP50 0.17): pumps occur in only drawings 1, 5, 7 (about 16 unique pumps in all OPEN100) and look different
  in each; they are confused with instrumentation. In the final test all 39 pump boxes are in drawing 3.
- The final test has 3 drawings only. It is independent of training and of this notebook's settings, but not of earlier
  decisions: aggregate baseline results on all 12 OPEN100 drawings were seen before and influenced which classes were targeted.
- Evaluated on 2000 px tiles, not full pages; full-page sliced inference is still to be defined.
- Leakage: SHA-256 found no copy of any held-out image; a 512 px pixel check of all 7,321 dHash-flagged pairs found no duplicate
  (max F1 0.74); the 15 ambiguous pairs were reviewed by eye and show different content (sparse edge tiles).

## Files

CV tables (`cv_*`), final test (`final_test_*`), per-run composition and training curves (`fold*_`, `final_all9_*`),
predictions (`preds_*`), leakage checks (`leakage_*`, `leakage_review/`), split (`folds.json`), config and checks (`*.json`).
