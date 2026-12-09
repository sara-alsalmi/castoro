# models: the final version of each team model

Copied unchanged from [Aleenw/capstone-project](https://github.com/Aleenw/capstone-project) at commit
`cad7f96d2daa15bbab4da2e2e73b43c5d9b95d7e`, **same folder paths as there**. That repository keeps every experiment;
this folder keeps only the final version of each model, its notebook and its results, so this repository alone shows
what the site runs and why. The code that runs them on the site is in [`../recognition/`](../recognition/).

Left out: zip archives, large overlay images, earlier model versions, model cards, and the trained files
(`*.pt`, `*.pkl`). The two weights the site uses are downloaded with `recognition/weights/fetch_weights.py`
(SHA-256 checked).

| Stage | Final version | Notebook | Results |
|---|---|---|---|
| Symbols (M1) | YOLO26m v5, `yolo_final_all9.pt` | `vision/notebooks/M1_YOLO26m_RealFT_CV9_Holdout3.ipynb` | `vision/results/m1_cv9_holdout3/` |
| Lines and points (M2/M3) | Structure U-Net v3, `structure_unet_v3_all12.pt` | `vision/structure_unet/experiments/exp3_v3/unet_v3.ipynb` | `vision/structure_unet/experiments/exp3_v3/results/` |
| Text (M5) | OCR v7, PaddleOCR 3.7 | `ocr/ver7-ocr.ipynb` | not measured in v7 (PID2Graph has no text labels) |
| Graph (M4) | Graph Builder V5 (Majed): full package, integration, scripts, tests | `graph/v5/TAKWEEN_Graph_V5/TAKWEEN_Graph_V5_Final.ipynb` | `graph/v5/RESULTS.md`, `graph/v5/TAKWEEN_Graph_V5/evaluation/` |

Headline numbers as the team reported them (their files, their metrics):

- **YOLO v5**: 3-fold CV by drawing on 9 development drawings, out-of-fold mAP50 0.779, F1 0.779
  (`cv_results_overall.csv`); final model on all 9, held-out drawings 3, 8, 10: mAP50 0.911, F1 0.907
  (`final_test_overall.csv`).
- **U-Net v3**: 4-fold CV on the 12 OPEN100 drawings: line tolerance-F1 0.945, point F1 0.819, symbol recall 0.973
  (`results_overall.csv`); the weights used (`all12`) are then trained on all 12 drawings.
- **Graph V5**: development out-of-fold, equipment link F1 0.703 (P 0.837, R 0.605), reachability 0.671 (classifier
  links) / 0.770 (graph edges), node F1 0.872 (`graph/v5/RESULTS.md`). It scores equipment-to-equipment links and
  leaves arrows out.

What the whole pipeline scores in this repository: [../recognition/RESULTS.md](../recognition/RESULTS.md).
