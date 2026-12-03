# Task 01 — Structure U-Net + OCR/NLP

You are a senior ML engineer. Follow CLAUDE.md (project context and hard rules).
Deliver two components:
  (1) a multi-head U-Net (CNN) segmenting pipe/signal lines, connection points and
      symbol regions (no symbol class);
  (2) OCR + rule-based NLP on P&ID text with linking to symbols/pipes.
Symbol TYPE classification (YOLO) and ResNet/VGG16 classifiers are out of scope.

## 0. Workflow
- Laptop (Windows, no GPU): write and organize code, inspect data, CPU smoke tests,
  run OCR/NLP fully.
- Kaggle (GPU T4/P100, Internet ON): full U-Net training only.
- Work step by step. After each step, report briefly and wait for my OK before
  training or any download > 1 GB.

## 1. Environment
- Python 3.11 venv in the project root (PaddlePaddle/PaddleOCR may not support 3.13).
- CPU-only torch locally. Pin versions in requirements.txt.
- Main libs: torch, torchvision, segmentation-models-pytorch, albumentations,
  opencv-python, scikit-image, networkx, numpy, pandas, tqdm, remotezip,
  paddlepaddle, paddleocr, matplotlib.

## 2. Data (PID2Graph)
- URL: https://zenodo.org/records/14803338/files/PID2Graph.zip?download=1
  (9,303,633,645 bytes).
- Layout: Patched/<subset>/<diagram_id>/<patch>.png + <patch>.graphml (1500x1500);
          Complete/<subset>/<id>.png + <id>.graphml.
- Subsets: "PID2Graph Synthetic" (250 diagrams, 14,708 tiles → train/val),
  "PID2Graph OPEN100" (12 REAL diagrams, 1,629 tiles → TEST),
  "Dataset PID" (500 diagrams, optional).

### 2.1 Local sample (scripts/fetch_sample.py)
Do NOT download the full zip locally. Use `remotezip` to extract only:
- all of PID2Graph/Complete/PID2Graph OPEN100/   (12 sheets, OCR)
- 200 tiles (+ .graphml) from Patched/PID2Graph Synthetic, from ≥ 20 diagrams
- 50 tiles (+ .graphml) from Patched/PID2Graph OPEN100
into data/PID2Graph/ keeping the original folder structure. Idempotent.

### 2.2 Inspection (scripts/inspect_sample.py)
Print node-label and edge-label counts for 5 GraphML files, image sizes, and save
3 overlay images (boxes + edges over the image) to outputs/inspection/.
Stop and report before continuing.

## 3. Component 1 — Structure U-Net
Code in vision/structure_unet/src/, config in configs/default.yaml,
notebook vision/structure_unet/notebooks/01_structure_unet.ipynb.

### 3.1 Ground-truth masks (masks.py)
- Lines: each edge drawn as a straight polyline between the centers of its two node
  boxes, clipped at symbol boxes, border_node ends snapped to the tile border;
  thickness = per-subset median stroke width (config); 0 background, 1 solid, 2 non-solid.
- Points: Gaussian heatmap (sigma 3 px) at centers of connector and crossing nodes.
- Symbols: binary mask filling boxes of valve, instrumentation, general, tank, arrow,
  inlet/outlet, pump (exclude connector, crossing, border_node, background).
- Training: masks generated on the fly in Dataset.__getitem__ from cached GraphML
  (no per-tile files on Kaggle). PNG masks only locally for QA (2 overlays per subset).

### 3.2 Data split (dataset.py)
- Split by diagram: val = 10% of diagrams of EACH training subset (Synthetic,
  Dataset PID), seed 42; OPEN100 = test only.
- Tile cap (max_train_tiles) sampled stratified: 50/50 between training subsets,
  ≤ 20 tiles per diagram; log per-subset / per-diagram counts.
- Save splits.json. Random 512x512 crops, grayscale → 3 channels. Geometric
  augmentation applied identically to image and masks (nearest for lines/symbols,
  bilinear for the point heatmap).
- Augmentation (albumentations): small shift/scale, brightness/contrast, blur,
  JPEG noise.

### 3.3 Model and training (model.py, train.py)
- segmentation_models_pytorch U-Net, encoder resnet34 (ImageNet), shared
  encoder/decoder, three heads: lines (3-class), points (1-ch heatmap),
  symbols (1-ch binary).
- Loss: lines = Dice + class-weighted CE; points = focal (or BCE); symbols = Dice +
  BCE; weighted sum (weights in config).
- AdamW, cosine schedule with warmup, AMP on GPU. Early stopping on val mean
  line-IoU. Save last + best checkpoints every epoch; resume automatically.
- Training tiles capped by config (default 5,000). SMOKE_TEST flag: ~50 tiles,
  1 epoch, small crops — must run end-to-end on CPU.

### 3.4 Evaluation (evaluate.py) — OPEN100, sliding window 512, overlap 64
- Lines: tolerant F1 (match within 3 px) = primary; per-class IoU secondary.
  Non-solid on val only. Note: OPEN100 marks text leader lines as solid edges.
- Points: peak detection + NMS, precision/recall/F1 with 5 px matching.
- Symbols: IoU and box recall (% GT boxes with ≥ 50% area covered), overall and
  per symbol label (inlet/outlet is absent from training).
- Baseline for lines: Otsu + morphological opening with long H/V kernels +
  probabilistic Hough, same metrics. Comparison table U-Net vs baseline.
- 6 qualitative panels: image | GT | prediction.

### 3.5 Export (export.py, infer_unet.py)
- Skeletonize predicted lines (skimage) → segments with endpoints/type; points →
  coordinates + scores; symbols → connected components → boxes.
- One JSON per tile:
  {"lines":[{"p1":[x,y],"p2":[x,y],"type":"solid"}],
   "points":[{"xy":[x,y],"score":s}],
   "symbols":[{"box":[x1,y1,x2,y2],"score":s}]}
- infer_unet.py: predict_tile(image_path, weights_path) for offline reuse.

### 3.6 Kaggle notebook
- 01_structure_unet.ipynb must be self-contained for Kaggle (inline the src code),
  runnable with Run All.
- On Kaggle: download the full zip to /kaggle/temp (check disk space), stream with
  progress, verify size, extract only Patched/PID2Graph Synthetic,
  Patched/PID2Graph OPEN100 (+ optional Dataset PID flag), delete the zip.
- Sections: Setup · Data · Masks · Dataset · Model · Training · Evaluation ·
  Export · Package results.
- Last cell: zip outputs/<run_name>/ (best.pt, config, splits.json, metrics.json,
  RESULTS.md, curves, QA overlays, panels, per-tile JSON, infer_unet.py) into
  /kaggle/working/takween_structure_results.zip; print size. Exclude raw data and
  generated training masks.

## 4. Component 2 — OCR + NLP (runs locally, CPU)
Code in ocr_nlp/src/, notebook ocr_nlp/notebooks/02_ocr_nlp.ipynb.

### 4.1 OCR (ocr.py)
- Pretrained PaddleOCR (PP-OCRv5) only — no training or fine-tuning.
- Detect installed major version and use matching API
  (3.x: PaddleOCR(use_textline_orientation=True).predict(img);
   2.x: PaddleOCR(use_angle_cls=True, lang="en").ocr(img, cls=True)).
- Run on the 12 OPEN100 Complete sheets. Many line numbers are VERTICAL: run on the
  image and on the image rotated 90°, map boxes back, merge duplicates
  (IoU > 0.5, keep higher confidence). Tile sheets (1500 px, 20% overlap) if needed.

### 4.2 Rule-based NLP (parse.py)
- Instrument tags (TE 4089A, TCV 1402, PSV 1404, FIC-203) →
  {letters, number, suffix, variable, function}; ISA-5.1 first letters
  (T temperature, P pressure, F flow, L level, A analysis) and succeeding letters
  (E element, T transmitter, I indicator, C controller, V valve, SV safety valve).
- Line numbers (SIZE-MSS-140076-SPEC-HC-X, 6"-CW-1001-A1) →
  {size_in (null if placeholder "SIZE"), size_m, service, number, spec}.
- Everything else → "other".

### 4.3 Linking (link.py)
- Tags → nearest symbol node (valve/instrumentation/general/tank/inlet-outlet) by
  center distance with a max threshold; line numbers → nearest edge (pipe).
- Unmatched text stays unlinked.

### 4.4 Outputs and evaluation (score.py)
- Per sheet: JSON (text, box, confidence, rotation, category, parsed, link) and an
  overlay PNG (text boxes + link lines).
- review.csv (sheet, text, prediction, correct=blank) for my manual check of 3 sheets;
  scoring reads it back → OCR precision and parsing accuracy.
- Summary: texts per sheet, category counts, % parsed, % linked.
- Zip all outputs to outputs/ocr_nlp/<run_name>/takween_ocr_results.zip.

## 5. Order of work
1. venv + requirements → 2. fetch_sample.py → 3. inspect_sample.py (STOP, report)
→ 4. masks + QA overlays (STOP, show me) → 5. dataset/model/train with SMOKE_TEST
on CPU → 6. evaluate + export on local OPEN100 sample → 7. OCR + NLP fully local
→ 8. build self-contained Kaggle notebook + instructions for me.

## 6. Deliverables
- Organized code per CLAUDE.md layout, requirements.txt, README.md (purpose, how to
  run locally and on Kaggle, outputs, metric definitions).
- outputs/inspection/, QA overlays, smoke-test logs, OCR/NLP results.
- Kaggle-ready 01_structure_unet.ipynb.
- Never invent metrics; report only what was run.