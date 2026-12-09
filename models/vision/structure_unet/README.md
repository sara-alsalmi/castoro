# Structure U-Net

A U-Net (resnet34 encoder) that reads the structure of a P&ID. It has three outputs:
- **lines**: solid (pipe) and non-solid (signal);
- **points**: connector (where a line attaches to a symbol) and crossing (a line junction: corner, T or +);
- **symbols**: where symbols are (their type comes from YOLO).

These outputs are the input for building the graph.

## Folder layout
```
experiments/
├── exp1_v1/   unet_v1.ipynb + results/
├── exp2_v2/   unet_v2.ipynb + results/   (results/sheets/ = JSON for the Graph Builder)
└── exp3_v3/   unet_v3.ipynb + results/   (real-data fine-tune, 4-fold cross-validation)
```
Weights, in `vision/weights/`:
- v1: `structure_unet_best.pt`
- v2: `structure_unet_v2_best.pt`
- v3: `structure_unet_v3_all12.pt`, fine-tuned on all 12 OPEN100 drawings (for use, not for scoring)

## Data
- [PID2Graph](https://zenodo.org/records/14803338) (CC BY-SA 4.0).
- Train / val: Synthetic (225 / 25 diagrams) and Dataset PID (450 / 50 diagrams).
- Test: OPEN100, 12 real drawings. v1 and v2 never train on them. v3 fine-tunes on them with cross-validation by drawing,
  so each drawing is still scored by a model that never saw it.
- The split is by diagram, and all experiments use the same `splits.json`.

## Results on OPEN100
| Method | Line F1 | Point F1 | Connector F1 | Crossing F1 | Symbol recall |
|---|---|---|---|---|---|
| Hough baseline | 0.676 | – | – | – | – |
| v1 | 0.830 | 0.551 | – | – | 0.808 |
| v2 | 0.827 | 0.652 | 0.669 | 0.502 | 0.889 |
| **v3** | **0.945** | **0.819** | **0.820** | **0.776** | **0.973** |

Line F1 uses a 3 px tolerance and point F1 a 5 px tolerance. v3 numbers come from the 4 folds: every drawing is scored
by the fold model that did not see it.

## What changed in v2
- The points output is split into two classes, connector (line-to-symbol) and crossing (line junction).
- Scan-like augmentation narrows the gap between synthetic and real drawings.
- The model is selected on lines and points together, and the point thresholds are tuned on validation.
- v2 exports the 12 full sheets for the Graph Builder.

## What changed in v3
- Starts from the v2 weights and fine-tunes on real OPEN100 drawings with **4-fold cross-validation by drawing**:
  9 drawings for fine-tuning and 3 for testing in each fold.
- Half of the training crops replay the synthetic data so the model does not forget it. Tiles with tanks or inlet/outlet
  are sampled twice as often.
- Nothing is tuned on OPEN100: 10 epochs, fixed in advance, and the point thresholds from v2.
- v3 is better than v2 on all 12 drawings for every metric (paired Wilcoxon test, p = 0.0005).

| Symbol | v2 recall | v3 recall |
|---|---|---|
| tank | 0.226 | 0.891 |
| inlet/outlet | 0.219 | 0.995 |
| general | 0.867 | 0.930 |
| arrow | 0.962 | 0.975 |
| pump | 0.987 | 0.977 |
| valve, instrumentation | ≥ 0.99 | ≥ 0.99 |

## Limitations
- The 12 OPEN100 drawings are likely from one plant. v3 shows that the model generalizes to new drawings from that
  source, not to other plants.
- Drawings 1 and 6 are the weakest for v3 (line F1 0.82 and 0.83, crossing F1 0.61 and 0.63).
- v2 (synthetic only) has crossing F1 0.50: in Synthetic 93% of crossings are corners (2 lines), while in OPEN100
  42% are T-junctions (3 lines). Real drawings close most of this gap.

## How to run (Kaggle)
1. Import the notebook and add the `pid2graph-patched` dataset.
2. Turn on GPU T4 and Internet.
3. Set `MODE` to `"smoke"` for a quick check or `"train"` for the full run.
4. v3 also needs a private dataset with the v2 weights (`unet_v2_best.pt`).
