# TAKWEEN Graph V5: local run and fixes (2026-12-08/09)

## LATEST (2026-12-09): YOLO at its training scale -> `fix3/`
YOLO was trained on 2000 px tiles at imgsz 1024 but the V5 pipeline ran it on 1500 px tiles at imgsz 2016
(symbols ~2.6x larger than trained). Fixed in `fix2/TAKWEEN_Graph_V5/integration/takween_pipeline.py`
(own YOLO tiles 2000/1500, imgsz 1024, MPS). No retraining.

YOLO symbols alone (`fix2/yolo_scale_test.py`, IoU 0.5, class-aware):
| Setting | F1 all 12 | F1 held-out 3, 8, 10 | Tank | Pump |
|---|---|---|---|---|
| 1500 px tiles, imgsz 2016 (shipped) | 0.759 | 0.782 | 0.229 | 0.364 |
| **2000 px tiles, imgsz 1024 (training scale)** | **0.896** | **0.889** | **0.565** | **0.552** |
| 2000 px tiles, imgsz 2016 | 0.845 | 0.843 | 0.409 | 0.577 |

Full V5 pipeline on `fix3/candidates_final` (report: `fix3/pkg/TAKWEEN_Graph_V5/FINAL_REPORT.md`):
| Metric (development, out-of-fold) | Value | Target | |
|---|---|---|---|
| Equipment link F1 (classifier) | **0.703** | 0.70 | MET |
| Equipment link precision | **0.837** | 0.80 | MET |
| Equipment link recall | 0.605 | 0.70 | not met |
| Reachability F1 (classifier links) | 0.671 | 0.70 | not met |
| Reachability F1 (graph edges) | **0.770** | 0.70 | met |
| Node F1 (V5 nodes) | **0.872** | 0.70 | met (the report's acceptance row still shows V4's 0.502) |

Graph edges only, drawings 3, 8, 10 (YOLO never trained on them; U-Net did):
node 0.856, equipment link 0.766, reachability 0.818 (previous fix: 0.837 / 0.603 / 0.700).

### Link confidence calibration (2026-12-09)
`fix3/calibrate_links.py` applies the project's `calibration.py` (isotonic) to the link scores. Checked
leave-one-drawing-out: each drawing is calibrated by a fit on the other 11.
| | Error before | Error after (ECE) |
|---|---|---|
| All 5,351 candidate pairs | 0.028 | **0.007** |
| The 388 links the graphs show | 0.108 | **0.092** |
Links the model scored "1.0" (57 % of shown links) were right 89 % of the time; after calibration they read
~0.87 and are right ~91 %. Small bins in the 0.3-0.8 range stay noisy (5-50 links each).
Link decisions are unchanged; each link keeps `model_score` (raw) and `confidence` (calibrated).
Graphs rewritten in `fix3/pkg/TAKWEEN_Graph_V5/graphs/` (backup: `fix3/graphs_uncalibrated_backup/`);
calibrator for new drawings: `fix3/pkg/TAKWEEN_Graph_V5/models/link_calibrator.json`;
report: `.../evaluation/calibration_report.json`. Symbol and point confidences are not calibrated.



All scores: OPEN100 development drawings, pooled. **Every model has seen these drawings**, so the numbers
show what changed, not how the system does on new drawings. An independent external set is still needed.

## Final: full V5 pipeline (box matching, link classifier trained, out-of-fold)
From `fix2/TAKWEEN_Graph_V5/FINAL_REPORT.md` and `boxeval/TAKWEEN_Graph_V5/FINAL_REPORT.md`.

| | V5 as shipped | **V5 fixed** |
|---|---|---|
| Node F1 | 0.381 | **0.838** |
| Equipment link F1 (classifier) | 0.403 | **0.554** |
| Equipment link precision / recall | 0.419 / 0.388 | **0.668 / 0.473** |
| Equipment link F1 (graph edges only) | 0.182 | **0.535** |
| Reachability F1 (graph edges only) | 0.426 | **0.718** |
| Reachability F1 (classifier links) | 0.392 | 0.502 |
| Candidate recall (gate ≥ 0.70) | 0.731 | 0.736 |
| Chosen model | XGBoost | XGBoost + GraphSAGE fusion (0.75) |

V4 under the same scorer (graph edges, box matching, drawings 1–11): node 0.486, link 0.481, reach 0.444.
V4's recorded values (link 0.575, reach 0.534) use eval_v4.py, which is not in the project, so they are
not directly comparable. The V5 acceptance targets (≥ 0.70) are **not met**.

Note: for reachability the graph's own edges (0.718) beat the classifier's chosen links (0.502).

## Progress by fix (quick scorer, graph edges only, box matching, drawings 1–11)
| Step | Node F1 | Link F1 | Reach F1 |
|---|---|---|---|
| V5 as shipped | 0.326 | 0.154 | 0.417 |
| 1–2: U-Net points/lines + box-touch attachment | 0.779 | 0.499 | 0.684 |
| 5: ignore drawing frame | 0.827 | 0.519 | 0.684 |
| 6: T-junction snapping | 0.827 | 0.525 | 0.711 |

## What was changed (all GT-free; the original package in Downloads/TAKWEEN_Kaggle_upload is untouched)
1. `fix/assemble_unet.py`: candidates use the U-Net's own lines and points; the Graph Reconstruction
   layer (crossings dropped to 1 in 8 drawings, lines cut into 4 px pieces) is skipped.
2. `candidate_to_graph.py`: line ends attach to a symbol when they touch its box (not only its centre);
   bends are hidden helper vertices that are contracted away.
3. `fix/symbol_rules.py`: tank fragments across tiles merged; tank/pump below 0.5 confidence without a tag
   become `general`, flagged for review.
4. `fix/text_rules.py`: bubble text joined ('PT' + '1007A'); line numbers and drawing references
   recognised. Instrument tags 32 → 182, line numbers 0 → 150 (no text ground truth; not scored).
5. `fix2/frame_rules.py`: the sheet frame (3 % of the shorter side) is ignored. 194 false general/valve
   symbols were frame marks; no real symbol is within 60 px of the edge.
6. `fix2/.../candidate_to_graph.py`: T-junctions: a pipe end on the middle of another pipe joins it.
7. **Metric change (approved 2026-12-09)**: `takween_graph_v5.match_nodes` matches symbols by box IoU ≥ 0.5;
   points keep the 5.7 px centre tolerance (`fix/patch_box_matching.py`). With the shipped centre-only rule
   no graph can pass the 0.70 candidate-recall gate (cap 0.65).

Tried and dropped: splitting pipes at inline symbols (link F1 down), larger attachment margins (precision
down), connector-to-symbol edges (no change).

## Local run notes (macOS)
- PaddleOCR runs in its own process (`ocr_child.py`): PaddlePaddle and TensorFlow cannot share one.
- The stage pipeline needs `OMP_NUM_THREADS=1`: PyTorch and XGBoost load two OpenMP copies that deadlock.
- Missing on a fresh venv vs Kaggle: scikit-image.

## What limits the scores now
- ~600 false symbols remain; false endpoints cause most wrong links.
- Tanks (F1 0.48) cause most missed links. The next gain needs a better tank detector (model work).

## Files
- `quick_eval.py`: fast scorer on the V5 evaluator's own functions.
- `fix2/candidates_final/`: final fixed candidates. `working/candidates/`: as-shipped candidates.
