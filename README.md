# TAKWEEN — P&ID → Graph → Simulation-ready 3D Digital Twin

Structure U-Net (lines / connection points / symbol regions) and OCR + rule-based NLP
on PID2Graph (CC BY-SA 4.0, Stürmer et al. 2025, DOI 10.5281/zenodo.14803338).
Full documentation (how to run locally and on Kaggle, outputs, metric definitions)
will be completed with the remaining steps.

## Local setup (Windows, CPU, Python 3.11)
```
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 torchvision==0.29.2
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
```

## Data scripts
| Script | Purpose |
|---|---|
| `scripts/fetch_sample.py` | Local sample from the full zip (`--zip`, or `--remote` via remotezip) |
| `scripts/inspect_sample.py` | Label counts, image sizes, GT overlays → `outputs/inspection/` |
| `scripts/dataset_stats.py` | Full-dataset stats + line class weights (train subsets only) |
| `scripts/make_kaggle_upload.py` | Builds `pid2graph-patched.zip` for the private Kaggle dataset |
| `vision/structure_unet/src/masks.py` | GT masks + QA overlays |

## Structure U-Net
```
python vision/structure_unet/src/train.py --smoke                 # CPU end-to-end check
python vision/structure_unet/src/train.py                         # full run (Kaggle GPU)
python vision/structure_unet/src/evaluate.py --run outputs/structure_unet/<run> [--split val]
python vision/structure_unet/src/infer_unet.py --weights best.pt --out preds/ tile.png
```
- GT masks are rendered on the fly after the geometric augmentation (GraphML coordinates
  transformed, line width scaled, heatmap peaks exactly 1.0).
- Early stopping / best.pt: val mean line tolerant F1 (3 px).

### Metric definitions
- **Line tolerant F1 (primary)**: precision = predicted line pixels within 3 px of a GT
  line pixel; recall = GT line pixels within 3 px of a predicted line pixel. Per class
  (solid / non-solid) and class-agnostic ("any"). IoU reported as secondary.
- **Points**: local maxima (7x7 NMS) above a fixed threshold (0.5); greedy score-ordered
  matching to connector/crossing centres within 5 px → P / R / F1.
- **Symbols**: pixel IoU of the binary map; box recall = share of GT symbol boxes with
  ≥ 50 % of their area predicted as symbol, overall and per label.
- **Baseline (lines)**: Otsu → opening with 40 px horizontal/vertical kernels →
  probabilistic Hough, drawn at the subset GT width; scored class-agnostically.
- Thresholds are fixed a priori; nothing is tuned on OPEN100.

## OCR + NLP (ocr_nlp/)
```
python ocr_nlp/src/run_ocr_nlp.py --run-name v1 [--sheets 0 1] [--device gpu:0]
python scripts/build_ocr_notebook.py            # -> ocr_nlp/notebooks/02_ocr_nlp.ipynb (Kaggle)
```
- PP-OCRv5 (pretrained) on Complete OPEN100 sheets: 2x upscale, 1500 px tiles (20 % overlap),
  passes at 0°/90°/270°, boxes mapped back, duplicates merged (IoU > 0.5 or ≥ 80 % contained).
- Two-line bubble tags ("TCV" over "1408") are merged before parsing.
- Rules: ISA-5.1 tags and line numbers (`parse.py`); linking to Complete-sheet GraphML symbols
  (tags) and edges (line numbers) with distance thresholds (`link.py`).
- CPU note: with paddle 3.3 oneDNN must be disabled (PP-OCRv5 fails otherwise) → ~100 s per
  1500 px tile on a laptop CPU; the full run is done on a Kaggle GPU (docs/kaggle_instructions.md).
- review.csv: fill `ocr_correct` / `parse_correct` (1/0) for 3 sheets; re-running scores it.

## Data license
- PID2Graph: CC BY-SA 4.0 (Stürmer et al. 2025, DOI 10.5281/zenodo.14803338).
  Derived artefacts that redistribute the data must keep the same license.
- The "Dataset PID" images originate from **Digitize-PID** (research use only).

## Dataset limitations
- OPEN100 annotates text leader lines (label → pipe pointers) as `solid` edges, so
  some GT "pipe" pixels on the real test set are not pipes.
- `inlet/outlet` symbols occur only in OPEN100 (test), never in training; symbol box
  recall is therefore reported per label.
- Synthetic text is random characters; OCR/NLP is evaluated on OPEN100 only.

## Open items
- **Tile offsets (`<diag>_xy_shifts.npy`)**: offsets refer to an upscaled version of
  the Complete sheet (e.g. max offset (5500, 3000) for a 2604x1744 sheet); the (x, y)
  order and scale factor are not yet verified. Not needed for tile-level training;
  required before stitching tile predictions back onto Complete sheets.
- **inlet/outlet** symbols occur only in OPEN100 (test), never in the training subsets.
