# TAKWEEN — P&ID → Graph → Simulation-ready 3D Digital Twin (capstone)

## My scope
- vision/structure_unet: multi-head U-Net (lines solid/non-solid, connection points,
  symbol regions — no symbol class).
- ocr_nlp: pretrained PaddleOCR (PP-OCRv5) + rule-based NLP (ISA-5.1 tags, line numbers)
  + linking text to symbols/pipes.
- Out of scope: YOLO symbol classification, ResNet/VGG16 classifiers (teammates).

## Compute
- Laptop: Windows, NO GPU → code, data inspection, CPU smoke tests, full OCR.
- Kaggle (GPU T4/P100): full U-Net training only. Kaggle notebooks must be
  self-contained and runnable with Run All.
- Python 3.11 venv (PaddleOCR may not support 3.13).

## Data: PID2Graph (CC BY-SA 4.0, DOI 10.5281/zenodo.14803338)
- URL: https://zenodo.org/records/14803338/files/PID2Graph.zip?download=1 (9,303,633,645 B)
- Full zip is local at C:\Users\sara2\Downloads\PID2Graph.zip: read members with
  `zipfile`, never extract it fully (remotezip only as fallback). Local sample in data/.
- Kaggle: private dataset "pid2graph-patched" (built by scripts/make_kaggle_upload.py).
- Subsets: "Dataset PID" (500 synth), "PID2Graph Synthetic" (250 synth),
  "PID2Graph OPEN100" (12 REAL). Patched tiles: Synthetic 2000x2000,
  OPEN100 1500x1500 (see outputs/inspection/dataset_stats.json for Dataset PID).
  Per-diagram <diag>_xy_shifts.npy = tile offsets on an upscaled sheet (order/scale
  unverified — open item).
- Training subsets: Synthetic + Dataset PID (default). OPEN100 = test only.
- GraphML: undirected; node attrs label,xmin,ymin,xmax,ymax; labels valve,
  instrumentation, general, tank, arrow, inlet/outlet, pump, connector, crossing,
  border_node (tile-cut point of an edge, tiles only), background (full sheets only;
  ignore); edge_label ∈ {solid, non-solid}.
- Masks: symbols = valve, instrumentation, general, tank, arrow, inlet/outlet, pump;
  points = connector, crossing (not border_node); edges clipped at symbol boxes.
- No text labels, no physical values. OPEN100 has no dashed lines.
- Synthetic text is random characters → OCR/NLP is run/evaluated on OPEN100 only.

## Hard rules
- Split by DIAGRAM, never by tile. OPEN100 = TEST ONLY (no training/tuning/thresholds).
- Val = 10% of diagrams from EACH training subset (Synthetic, Dataset PID), seed 42.
  Reproducible seeds.
- Training masks are generated on the fly from GraphML (no per-tile files on Kaggle);
  GT line width = per-subset median stroke width (configs/default.yaml).
- Never invent metrics. Ask before downloading > 1 GB or installing system software.
- Keep paths ASCII-only (OpenCV on Windows fails on non-ASCII paths).

## Code style
- Professional, minimal notebooks: short markdown headers only, one CONFIG cell,
  logic in src/ functions with type hints, tqdm + logging, no print spam.
- Outputs under outputs/<component>/<run_name>/. Never commit data/, outputs/, *.pt, *.zip.

## Layout
takween/{CLAUDE.md, requirements.txt, schemas/, vision/structure_unet/{notebooks,src,configs},
ocr_nlp/{notebooks,src}, graph/, sim/, tools/, scripts/, docs/tasks/, data/, outputs/}