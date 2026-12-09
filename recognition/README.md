# recognition: from a P&ID image to graph.json

This folder turns a drawing (PNG/JPEG) into the graph the site and the Súndoq agent use
(`simulation/schema/graph.schema.json`). Every value it writes says where it came from (`source`) and how sure it is
(`confidence`), so the engineer can check it in Review mode.

The trained models come from the team's experiments repository
([Aleenw/capstone-project](https://github.com/Aleenw/capstone-project), commit `cad7f96`). Only the final versions
are used here; their notebooks, results and code are in [`../models/`](../models/) (same paths as the team repo).
No model is trained in this repository.

## Pipeline

| # | Stage | File | What it does |
|---|---|---|---|
| 1 | Symbols | `vision.py` | YOLO26m **v5** (`yolo_final_all9.pt`): 7 classes (valve, pump, tank, instrumentation, general, arrow, inlet/outlet); 2000 px tiles, stride 1500, imgsz 1024, conf 0.25 |
| 2 | Lines and points | `vision.py` | Structure U-Net **v3** (`structure_unet_v3_all12.pt`, ResNet-34, 3 heads): line mask (solid / non-solid), connector and crossing points; sheet at 7000x4500, 512 px windows |
| 3 | Rules | `rules.py` | drawing area (frame, grid, title block out), tile-edge fragments dropped, tank fragments merged, low-confidence tank/pump -> general + review (rules from Graph Builder V5) |
| 4 | Pipe tracing | `trace.py` | skeleton of the line mask cut at symbol boxes -> pipe runs with geometry; open ends bridged across gaps, tees snapped, an arrow or actuator bubble that touches a symbol joined to it |
| 5 | Graph | `to_graph.py` | the same converter as the reference graphs (`simulation/convert/graphml_to_graph.py`) builds graph.json; sources become `model`, each pipe gets a confidence from the line probability |
| 6 | Text | `ocr.py` | PaddleOCR 3.7 with the **OCR v7** settings (PP-OCRv5 server det + English mobile rec, x2, 1500 px tiles, 0/90/270 degrees, bubble re-read) |
| 7 | Meaning | `nlp.py` | v7 rules (ISA-5.1 tags, line numbers, equipment tags, values with SI units) plus: DN/material/PN line specs, off-page references, drawing numbers, strainers |
| 8 | Attach | `text_link.py` | tags -> symbols, line numbers and specs -> pipes, valve states -> valves; source `ocr` + OCR confidence; values are kept as candidates only |

### Changes from the team's OCR v7 and NLP rules

The models are unchanged; these changes are in how text is read and understood here. PID2Graph has no text labels; the only measurement is one test drawing:
[eval/acw_pid_301](eval/acw_pid_301/README.md) (recall 0.956 on 91 placed texts, all tags and line numbers read).

| Part | Team v7 | Here | Why |
|---|---|---|---|
| OCR speed | sheet x2, read at 0/90/270 degrees | same for large sheets; a sheet up to 3000 px is read at x1 and 0 degrees only (`FAST` in `ocr.py`) | 4.5 to 20 min on CPU (45+ min before); vertical text on such sheets can be missed |
| Stuck tags | one box per OCR line | two tags read as one ("XV-211A P-201A") are split into two | each tag reaches its own symbol |
| Line numbers | size only | size, material and pressure rating (`6"-ACW-301102-PVC-PN10` -> 6 in, PVC, PN10) | the agent needs the material (steel references are not used for PVC) |
| Extra rules | ISA-5.1 tags, line numbers, equipment tags, values | plus DN/material/PN specs, off-page references, drawing numbers, strainers | text found on real sheets |
| Review | OCR confidence kept | every value is a candidate with source `ocr` and its confidence, confirmed in Review | the engineer checks before the agent uses it |

`run.py` runs all of it: `recognition/.venv/Scripts/python.exe -m recognition.run <image> --out outputs/recognition/<run>`
writes `<stem>.graph.json` and `<stem>.text.json` (every text, its category, parsed fields and link).

### Why our own pipe tracing (and not Graph Builder V5's link classifier)

V5 proposes equipment pairs from nearest neighbours and classifies them (XGBoost + GATv2). It has no pipe geometry,
and on its own evaluation files 9 of the 22 true links of drawing 7 are never proposed (candidate recall 0.59;
drawing 6: 0.41, `models/graph/v5/TAKWEEN_Graph_V5/evaluation/candidate_recall.csv`). The site needs the pipe path
(the 3D twin draws it, the agent measures lengths and finds lines), so this folder traces pipes on the U-Net mask and
keeps V5's rules (frame, fragments, low confidence).

## On the site

An upload that is not one of the 12 OPEN100 reference sheets is read by these models on the agent server
(`agent/store/recognition.py`, a separate process with this folder's venv). The upload shows "Reading the drawing",
then opens as a predicted graph: Review mode lists what to check, the agent works on it like on any sheet.
CPU only: about 5 minutes for the models and a few more for OCR on a 3000 px sheet.

## Results

Not yet written for the whole pipeline. Caveat: the U-Net was trained on all 12 OPEN100 drawings and
YOLO on 9 of them, so OPEN100 scores measure the graph building on drawings the models have seen.

## Setup

```
uv venv recognition/.venv --python 3.11
uv pip install --python recognition/.venv/Scripts/python.exe -r recognition/requirements.txt
recognition/.venv/Scripts/python.exe recognition/weights/fetch_weights.py      # 2 files, SHA-256 checked
```
PaddleOCR downloads its two models (PP-OCRv5_server_det, en_PP-OCRv5_mobile_rec) to `~/.paddlex` on first use.

Tests: `.venv/Scripts/python.exe -m pytest recognition/tests -q` (text rules and linking);
evaluation: `recognition/.venv/Scripts/python.exe -m recognition.evaluate outputs/recognition/<run>`.
