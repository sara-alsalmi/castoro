# Verified schemas and status (from the project repository)

Sources inspected: `Aleenw/capstone-project` (main and branches OCR, feat/u-net, line-detection, m1-yolo-v5, vgg16-model),
`graph/graph_final.zip` (V4 export), `OCR` branch `takween_ocr_full.zip` (contains `pid2graph-open100-complete.zip`).

## Ground truth: PID2Graph OPEN100
- Path: `takween_ocr/pid2graph-open100-complete.zip` -> `PID2Graph/Complete/PID2Graph OPEN100/{0..11}.graphml` and `{0..11}.png`
- Format: GraphML, undirected. Node attributes: `label`, `xmin`, `xmax`, `ymin`, `ymax` (bounding box). Edge attribute: `edge_label` (all `solid`).
- Node labels: general, instrumentation, arrow, valve, background, tank, inlet/outlet, connector, crossing, pump.
- Drawing 0 has 433 edges and 437 nodes. Totals over 12 drawings: connector 2408, crossing 734, arrow 451, instrumentation 350, general 234, valve 257, inlet/outlet 96, tank 35, pump 16, background 48.
- Stems 1..11 match the V4 reference counts exactly (per class, drawing 1: arrow 59, connector 157, crossing 59, general 14, inlet/outlet 6, instrumentation 9, pump 3, valve 9). V4 excluded `background`.

## V4 graph (graph_final.zip, per drawing `<stem>/graph/graph.json`)
- Top-level keys: format, nodes, edges, semantic_edges, sheet, size, status, ground_truth_used_for_build, input_pipeline, config, stats, validation_errors, review, gap_repairs, gap_proposals, flow_evidence, isolated_equipment.
- `nodes`: `id` (EQ-, PT-, JN-, ...), `kind` (equipment, ...), `symbol_class` (V4 names such as valve, general), `x`, `y`, `box` [x1,y1,x2,y2] (some nodes have only x,y), `score`, `vgg16_label`, `needs_review`, `reasons`, `tags`.
- `edges`: `source`, `target`, `key` (PE-...), `kind` (equipment_port, ...), `network` (solid), `polyline`, `origin`, `repaired`, `confidence`, `flow_direction`.
- `semantic_edges`: `source`, `target` (equipment ids), `network`, `path` (list of PE-/SG- segment ids). This is the V4 equipment-level output.
- `ground_truth_used_for_build`: false in every drawing.

## V4 evaluation (`evaluation_pooled.csv`, `evaluation_development.json`)
- Pooled over stems 1..11: `equip_edge_e2e` tp 140, fp 43, fn 164, F1 0.5749; `reachability` tp 418, fp 75, fn 656, F1 0.5335; `node` F1 0.5024; `edge_full_orig` F1 0.0037.
- `equipment_level` lists `fp_pairs`, `fn_pairs` by equipment ids (ref pairs use GT ids such as `general94`, `valve26`).

## Reproduction status (NOT reproduced)
- My evaluator on the V4 outputs and GT: tp 108, fp 52, fn 312 (F1 0.372) with pass-through = connector + crossing.
- Reference pair total differs: 420 here, 304 implied by V4 (tp+fn).
- Drawing 1: V4 reports 13 ref pairs and 5 predicted pairs. My rule gives 10 and 4.
- The V4 reference rule for arrows (flow markers on pipes) is unknown. Pass-through with arrows gives 1077 ref pairs; excluded gives 258. V4 ref pairs include paths through arrow nodes (for example general94 -> connector305 -> arrow69 -> valve26).
- Conclusion: the exact V4 metric code (`eval_v4.py`, and the matching graph-builder source) is needed. It is not in this repository.

## Reconstruction layer measured on real OPEN100 drawing 1 (no U-Net mask, no CNN probability, oracle GT boxes for debugging only)
- Chain runs: 185 s on a 2288x1528 image. Skeleton: 3765 nodes (2181 endpoints, 1584 junctions), 351 loops, from ink-based binarisation without U-Net masks.
- Full chain: tp 6, fp 185, fn 4, F1 0.060. Without gap repair: tp 3, fp 35, fn 7, F1 0.125.
- These numbers are not usable. The reconstruction needs the U-Net pipe mask and the CNN junction/crossing probability before it can be judged. Oracle boxes are not allowed at inference.

## Model weights found in the repository
- `vision/weights/`: pid_yolo26m_best.pt (M1 YOLO26m), yolo_final_all9.pt, pid_yolo11m_best.pt, pid_yoloe11m_best.pt, pid_yolo26m_pid2graph_baseline.pt, structure_unet_best.pt (U-Net, ~98 MB). Real binaries, not LFS pointers.
- `vgg16-model` branch: `VGG16/best_vgg16.keras` (symbol classifier, Keras format), `VGG16/VGG16_final_results.zip`.
- `OCR` branch: `takween_ocr_full.zip` (OCR notebook and PID2Graph OPEN100 zip), `takween_ocr_results.zip`. The `ocr/` folder in main has `ocr_results.zip` and `results_ocrtV7.zip` (graph_attrs JSON, no V3B).

## Not found in the repository (needed)
1. The Graph Builder V4 source: `graph/graph_builder.py`, `eval_v4.py`, `evaluation.py`, `ports.py`, `line_reconstruction.py`, `junctions.py`, `topology.py`, `schema.py`, `validation.py`, `config.py`, `export.py`, `flow_direction.py`, `visualization.py`, `__init__.py`. These are the builder_files in `frozen_config.json`. Likely location: Kaggle notebook `notebook62a3797d1b` (the V4 run). Please upload them as a folder `graph/`.
2. The Castoro V3B integration code and its output `v3b/candidate.json` (the V4 `inputs` field says "castoro V3B saved predictions (v3b/candidate.json) + U-Net masks"). Please upload `v3b/candidate.json` and the integration script.
3. The CNN junction-vs-crossing classifier weights (not in the repo). Exact filename and location needed.
4. U-Net pipe masks for OPEN100 (generated by `structure_unet_best.pt`). These need GPU inference on Kaggle. I can write that inference step, but the run must happen in Kaggle.
5. The V4 reference and evaluation definitions are inferred. Exact code is needed to match them (item 1).

---

## Update: new uploads (2026-12-08)

Sources: `13ae4fec-3.zip` (Graph Builder Stage 03 source), `dae5dcf4-TAKWEEN_V3B_Graph.ipynb`, `e31be955-TAKWEEN_MultiDrawing_Graph.ipynb`, `8623317a-castoro.ipynb`, `02d04a66-integration.ipynb`, `8514a4fc-graph_final.zip` (V4 outputs).

### Builder source
- The `graph/` package embedded in the V3B and multi-drawing notebooks is identical to `13ae4fec-3.zip`, except `evaluation.py`. The notebook version is newer: it adds an instrumentation filter on predicted pairs and raises on empty references. The notebook version is saved as `graph_stage03/`.
- Its 15 unit tests pass (`python -m unittest discover -s graph/tests -t .`).
- `eval_v4.py` is still missing. `graph_final.zip` lists it in `frozen_config.json`.
- The builder config has `port_tol_px=10`, `port_approach_cos=0.5`. V4 used `15` and `0.3`. So this package does not regenerate the V4 graphs; it does evaluate them.

### Evaluator reproduction (drawings 1-11, development)
Run with `tools/repro_eval.py` on the V4 `graph.json` files. All 11 freeze hashes verify.

| Metric (pooled) | Recorded V4 | Uploaded evaluator |
|---|---|---|
| node TP/FP/FN | 1754/1081/2394 | 1754/1081/2394 (match) |
| reachability | 418/75/656 | 418/75/656 (match) |
| full-graph edge (`edge_full_orig`) | 5/435/2240 | 5/435/2240 (match) |
| equipment-level link (`equip_edge_e2e`) | 140/43/164 | not reproduced; defined in missing `eval_v4.py` |

### Notebook status
- Castoro notebook: 12 drawings inferred, all `unverified` (no exposure CSV). The freeze and evaluation cells ran. The report cell failed with `dict() got multiple values for keyword argument 'status'`. The cause is the report line `dict(stem=..., status=..., variant=name, **flatten(...))`, where the flattened graph also has a `status` key.
- No CNN junction/crossing weights appear in any upload.

### Integration status (added after the first update)
- `verified_eval.py`: the node, reachability and full-graph-edge metrics reproduce the V4 pooled values exactly.
- The V5 loaders now read GraphML references and the native V4 schema. Node kinds in V4 are: equipment, port, dangling_endpoint, crossing, junction, bend. The V5 learning graph uses equipment, junction and crossing nodes and the V4 solid semantic edges.
- Equipment connectivity remains PENDING (eval_v4.py missing).
- V5's own equipment-link numbers are PROVISIONAL. On the same data they give 0.381 for V4 against the recorded 0.575, so they are not a reproduction.
