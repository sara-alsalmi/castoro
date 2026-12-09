# Graph Builder V5: fixed version

V5 from the Drive bundle (`TAKWEEN_Kaggle_upload`), fixed and run locally on all 12 OPEN100 drawings.
Results and every change are in [RESULTS.md](RESULTS.md). Main result (development data, out-of-fold):
equipment link F1 **0.703** (target 0.70), precision 0.837, node F1 0.872.

## Layout
- `TAKWEEN_Graph_V5/`: the V5 package with the fixes applied, plus this run's report (`FINAL_REPORT.md`),
  evaluation files and trained link models (`models/`, incl. `link_calibrator.json`).
- `scripts/`: the steps added around V5.
  - `assemble_unet.py`: candidates from the U-Net's own lines and points (skips Graph Reconstruction).
  - `symbol_rules.py`, `text_rules.py`, `frame_rules.py`: tank merge / low-confidence tank-pump, OCR bubble join
    and line numbers, drawing-frame filter.
  - `patch_box_matching.py`: box-IoU node matching in `takween_graph_v5.match_nodes` (already applied here).
  - `calibrate_links.py`: isotonic calibration of link confidences (leave-one-drawing-out check).
  - `quick_eval.py`, `yolo_scale_test.py`: scoring used to measure each change.
  - `ocr_child.py`, `make_local_notebook.py`: running the Kaggle notebook on macOS.
- `results/yolo_scale_test.json`: YOLO symbol F1 at three tile/imgsz settings.

## Order
1. `integration/takween_pipeline.py` per drawing (YOLO now uses 2000 px tiles at imgsz 1024, its training scale).
2. `symbol_rules.py` → `text_rules.py` → `frame_rules.py` → `assemble_unet.py` → candidates.
3. `takween_graph_v5.py --config <config>` (needs `OMP_NUM_THREADS=1` on macOS).
4. `calibrate_links.py <V5 output dir>`.

Weights are not included (see `vision/weights/` and the Drive bundle). All 12 OPEN100 drawings were seen in
training by at least one model, so these are development scores, not results on new drawings.
