# Running the Structure U-Net on Kaggle

Notebook: `vision/structure_unet/notebooks/01_structure_unet.ipynb` (self-contained, Run All).
Rebuild it after any change in `vision/structure_unet/src/` with
`python scripts/build_kaggle_notebook.py --execute-smoke` (also runs it locally on CPU).

## 1. Upload the data (once)
1. kaggle.com → **Datasets → New Dataset**.
2. Upload `C:\Users\sara2\Downloads\pid2graph-patched.zip` (9.99 GB). Title/slug:
   **pid2graph-patched**, visibility **Private**. Kaggle unzips it automatically
   (`/kaggle/input/pid2graph-patched/PID2Graph/...`). Wait until processing finishes.

## 2. Create the notebook
1. **Code → New Notebook → File → Import Notebook** → upload `01_structure_unet.ipynb`.
2. Right panel → **Add Input** → *Your Datasets* → `pid2graph-patched`.
3. **Settings → Accelerator: GPU T4 x2** (P100 works only if the installed torch still
   supports it; the setup cell stops with a clear message otherwise).
4. **Settings → Internet: On** (pip install of segmentation-models-pytorch /
   albumentations 2.x and the ImageNet encoder weights). Phone verification is required
   for Internet/GPU.

## 3. Smoke run (interactive, ~5–10 min)
1. In the CONFIG cell set `SMOKE_TEST = True`.
2. **Run All**. Check: setup prints the GPU name; Data cell lists the three subsets;
   Training logs `crops/s`, `GPU mem`, ETA; Evaluation shows two RESULTS tables;
   last cell prints the zip with `best.pt ... True`.
3. Note the `crops/s` of epoch 0 (planning: ≥ ~20 crops/s at 512, batch 16).

## 4. Full run (committed, background)
1. Set `SMOKE_TEST = False`, `EVAL_ONLY = False`, keep `RUN_NAME = "kaggle_t4_v1"`.
2. **Save Version → Save & Run All (Commit)**. You can close the browser.
3. Training stops by early stopping or after `time_budget_h = 7.5`, then evaluation,
   sheet demo and packaging run (~30 min). `last.pt`/`best.pt` are written every epoch.

### If a run is interrupted / to resume
Open the notebook → **Add Input → Notebook Output** → select the previous version of this
notebook → Run again (same `RUN_NAME`): the run dir is copied from `/kaggle/input` and
training resumes from `last.pt`.

### Evaluation only
Attach the previous version's output (as above), set `EVAL_ONLY = True` → Run All.

## 5. Download results
Open the committed version → **Output** tab → download
`takween_structure_results.zip` (best.pt, config.yaml, splits.json, tiles.json,
history.json, curves.png, train.log, eval_test/ + eval_val/ (metrics.json, RESULTS.md,
panels/, export/ per-tile JSON), sheet_demo/, qa_masks/, code/infer_unet.py + model.py +
export.py). `last.pt` is not in the zip (it stays in the version output for resuming).

---

# Running OCR + NLP on Kaggle (02_ocr_nlp.ipynb)

Locally PP-OCRv5 runs at ~100 s per 1500 px tile on CPU (oneDNN must be disabled with
paddle 3.3), i.e. ~1 h per sheet. On a Kaggle GPU it is expected to take minutes.

1. **Code → New Notebook → Import** `ocr_nlp/notebooks/02_ocr_nlp.ipynb`.
2. **Add Input** → `pid2graph-patched` (the Complete OPEN100 sheets are in it).
3. **Accelerator: GPU T4 x2**, **Internet: On** (installs paddlepaddle-gpu 3.3.1 +
   paddleocr 3.7.0 and downloads the PP-OCRv5 models). If Paddle GPU cannot be installed,
   the notebook falls back to CPU and says so (then it is slow).
4. Optional check: `SMOKE_TEST = True` → Run All (sheet 0, one tile).
5. `SMOKE_TEST = False` → **Save Version → Save & Run All (Commit)**.
   If Kaggle does not allow a second GPU session while the U-Net trains, start this one
   after the training version has finished.
6. Output tab → download `takween_ocr_results.zip`.
7. Locally: unzip into `outputs/ocr_nlp/kaggle_v1/`, fill `review.csv`
   (`ocr_correct`, `parse_correct` = 1/0), then
   `python ocr_nlp/src/run_ocr_nlp.py --run-name kaggle_v1` → `scores.json`
   (OCR is not re-run; the cached `ocr_raw/` is used).

---

# unet_kaggle.ipynb (simple notebook + hyperparameter search)

`vision/structure_unet/notebooks/unet_kaggle.ipynb` - one plain notebook; only the first
cell is edited (`MODE`, and `encoder`/`lr` after the search). Same Kaggle setup as above:
Import Notebook, **Add Input → pid2graph-patched**, **GPU T4 x2**, **Internet On**.

1. **Smoke** (interactive): `MODE = "smoke"` → Run All (~5 min). Check the
   `crops/s` in the epoch line and that the last cell lists `unet_smoke_results.zip`.
2. **Search** (commit): `MODE = "search"` → **Save Version → Save & Run All (Commit)**.
   6 trials (lr 1e-4/3e-4/1e-3 × resnet34/efficientnet-b3), 3 epochs × 2,000 crops each;
   the estimate is printed first (~1-1.5 h at ~20 crops/s). Download
   `unet_search_results.zip` (search_results.csv, best_params.json).
3. Put the best `encoder` and `lr` into CFG in cell 1.
4. **Train** (commit): `MODE = "train"` → Save & Run All (Commit). Up to 45 epochs ×
   10,000 crops (early stopping, patience 6), then the OPEN100 test (U-Net vs Hough,
   per-label symbol recall, 4 overlays). Download `unet_train_results.zip`
   (best.pt, splits.json, history.json, results.csv, curves.png, overlays/).
   Note: this notebook has no time budget/resume; at ~9 min/epoch, 45 epochs is ~7 h,
   so it fits a 12 h session only if throughput is close to the estimate - check the
   ETA in the first epoch lines of the search/smoke run.
