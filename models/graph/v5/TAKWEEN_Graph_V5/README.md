# TAKWEEN Graph Builder V5

Status: **partially verified**. Read the table before relying on any output.

## Verified in this environment (offline, real project data)

| Component | What was checked | Result |
|---|---|---|
| `verified_eval.py` (node, reachability, full-graph edge) | Pooled over the 11 V4 development exports, compared with the recorded V4 numbers | Node 1754/1081/2394, reachability 418/75/656, full-graph edge 5/435/2240: **all match exactly** |
| `graph/` (Graph Builder Stage 03, from the uploaded notebooks) | Its 15 unit tests | pass |
| `v4_adapter.py`, `v4_config.py` | Freeze hash and schema of the 11 V4 exports; restored V4 config vs `frozen_config.json` | pass |
| GraphML reference loader (`takween_graph_v5.py`) | Loads the PID2Graph OPEN100 references | pass |
| Native V4 adapter (`takween_graph_v5.py`) | Runs the V5 stage sequence on the real V4 exports | pass (fallback model, no GNN) |
| `generate_candidate.py` | Post-processing and schema on constructed input | pass (no real models run) |
| `preflight.py` | Blocking and non-blocking checks on the real data | 23 OK, 0 blocking, 16 MISSING (listed with locations) |
| `integration/` (V3B model chain) | Its own offline tests | pass (models not run) |
| `calibration.py`, `cnn_crossing.py`, `fixes_castoro_report.py` | Unit tests | pass |

Run the tests: `python -m unittest tests.test_contracts`, `python -m unittest discover -s graph/tests -t .`, and in `integration/`: `python -m unittest test_fuse test_quality test_pipeline`.

## Not verified or not run

- **Equipment connectivity** (the 140/43/164 V4 metric): its definition is in `eval_v4.py`, which is not in the project files. It is reported as PENDING. No substitute definition is used for a verified claim.
- **V4 builder reproduction**: the uploaded builder config uses earlier V3B values (`port_tol_px` 10, `port_approach_cos` 0.5). The V4 export used 15 and 0.3. `v4_config.py` restores the V4 values. The V4 graphs cannot be regenerated from the uploaded code until the V4 builder source is available.
- **Model weights and candidates**: YOLO and U-Net weights are in the project repository, but this environment cannot run them. `generate_candidate.py` produces `candidate.json` only when weights are attached, and the notebook records it as skipped otherwise.
- **CNN junction/crossing checkpoint**: not in any upload. The interface in `cnn_crossing.py` returns unknown (`None`), never a fabricated probability.
- **GNN (GraphSAGE, GATv2)**: torch is not available here. The stage is recorded as NOT RUN.
- **XGBoost**: not installed here; the sklearn fallback was used in the test run.
- **OR-Tools CP-SAT**: not installed; greedy selection was used.
- **External end-to-end test**: needs an independent annotated set and its graphs through the full chain. Recorded as NOT RUN.
- **Reconstruction layer** (`takween_reconstruction.py`): tested on one drawing with oracle boxes (F1 0.06). It is not wired into candidate generation.

## Files

- `takween_graph_v5.py`: pipeline stages (preflight, prepare, audit, select, final_fit, dev_export, external, report). Resumable.
- `verified_eval.py`, `v4_adapter.py`, `v4_config.py`: verified metric, V4 adapter and restored config.
- `graph/`: Graph Builder Stage 03 package (from the uploaded notebooks).
- `generate_candidate.py`, `integration/`: candidate.json generation from the V3B chain. Takes no reference argument.
- `cnn_crossing.py`: CNN interface, no checkpoint attached.
- `preflight.py`: preflight checks; writes `evaluation/preflight.json`.
- `calibration.py`: isotonic calibration on out-of-fold scores (tested, not wired).
- `fixes_castoro_report.py`: fix for the Castoro report key collision.
- `tools/repro_eval.py`, `tools/verify_v4_pipeline.py`: reproduction scripts.
- `config.yaml`: settings. Unverified values are marked UNVERIFIED.
- `TAKWEEN_Graph_V5_Final.ipynb`: Kaggle Run-All notebook.

## Kaggle run

1. Attach the V5 package (folder containing `takween_graph_v5.py`), the V4 export (`graph_final`) and the PID2Graph OPEN100 folder.
2. Run All. Weights are looked up in the attached inputs, then in the public repository.
3. Read `FINAL_REPORT.md`. Verified values are marked as reproduced. Provisional values are labelled PROVISIONAL. Anything not measured says NOT MEASURED.

Re-running resumes from the last finished stage. `--fresh` reruns everything.

## Update: weights, fusion and independence (2026-12-08)

- `weights_manifest.py`: locates YOLO, U-Net and VGG16 and checks them against the recorded SHA-256 values. All three verified from the uploaded bundle.
- `independence.py`: which drawings each model saw. **On OPEN100 no drawing is unseen by all three models** (the deployed U-Net was trained on all 12; VGG16 saw 8 of them and tested on 1; YOLO held out 3, 8 and 10). A U-Net vs VGG16 vs fusion comparison is therefore **not possible on OPEN100** without contamination. It needs an independent external set.
- `fusion_compare.py`: U-Net point heatmap, VGG16 crop probability, weighted fusion, one-to-one point F1, variant selection on out-of-fold data, and an external-independence check that refuses overlaps.
- `candidate_reconstruction.py`: converts `takween_reconstruction.reconstruct()` output into candidate lines and points. Tested on a synthetic drawing only.
- No result for the three variants has been measured. No variant has been chosen. The 70% targets are not met or claimed.
- CNN: not trained, as instructed. Not trained because the current models have not been shown to be insufficient.
