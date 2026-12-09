# Castoro

Castoro turns a P&ID drawing into a **digital twin** and lets an engineer review a proposed change on it with
**Súndoq** (سُندُق), a Management of Change (MOC) agent.

Upload a drawing → the models read it into a graph → the site shows it in 3D with a confidence for every part →
the engineer confirms the uncertain parts → Súndoq checks the change and approves or rejects it.

## Pipeline

```
P&ID image
  │
  ├─ 1. Symbols ........ YOLO26m v5           valves, pumps, tanks, instruments, arrows, inlets/outlets
  ├─ 2. Lines/points ... Structure U-Net v3   pipe mask, connector and crossing points
  ├─ 3. Rules .......... drawing area, fragments, low-confidence symbols marked for review
  ├─ 4. Pipe tracing ... skeleton of the pipe mask → pipe runs with their path
  ├─ 5. Graph .......... graph.json (simulation/schema/graph.schema.json)
  ├─ 6. Text ........... OCR v7 (PaddleOCR)
  ├─ 7. Meaning ........ NLP rules: ISA tags, line numbers (size, material, rating), equipment tags
  └─ 8. Attach ......... tags → symbols, line numbers → pipes
  │
  ▼
graph.json  (every value has a source and a confidence)
  │
  ├─ Digital twin ...... 3D plant + the drawing side by side (React, three.js)
  ├─ Review ............ parts read with low confidence, confirmed or fixed by the engineer
  └─ Súndoq ............ parse the change → confirm → ask for missing data → quick and deep checks
                         → approve / reject → new graph version + Markdown report
```

## Models

The final version of each team model, with its notebook and results, is in [`models/`](models/)
(copied from the team's experiments repo, same paths). Numbers as the team reported them:

| Stage | Model | Reported result |
|---|---|---|
| Symbols | YOLO26m v5 | held-out drawings 3, 8, 10: mAP50 0.911, F1 0.907 |
| Lines and points | Structure U-Net v3 | 4-fold CV: line tolerance-F1 0.945, point F1 0.819 |
| Text | OCR v7 (PaddleOCR 3.7) + NLP rules, changed here (see `recognition/README.md`) | one test drawing: 87 of 91 texts read exactly, all tags and line numbers ([details](recognition/eval/acw_pid_301/README.md)) |
| Graph | Graph Builder V5 | equipment link F1 0.703, node F1 0.872 |

The site uses YOLO v5 and U-Net v3, with its own pipe tracing (the twin needs the pipe path) and V5's rules.
Details: [`models/README.md`](models/README.md), [`recognition/README.md`](recognition/README.md).

**Note:** the U-Net was trained on all 12 OPEN100 drawings and YOLO on 9 of them, so OPEN100 is not a clean test.
New drawings are the real test.

## Súndoq (the agent)

- Changes: resize a line, close or open a valve, replace an item like for like.
- Asks for any value that is not on the drawing, given by the engineer or in a cited reference; never assumes it.
- Screening checks for single-phase liquid at steady state (velocity, pressure drop, pump and NPSH).
  Surge, two-phase flow and pipe stress are out of scope.
- Runs with Claude (`ANTHROPIC_API_KEY`) or offline with a rule-based parser.

## Repository

| Path | What |
|---|---|
| `recognition/` | Image → graph.json (models, rules, tracing, OCR, NLP) |
| `models/` | Team notebooks and results for each final model |
| `agent/` | Súndoq: orchestrator, checks, server, upload store, tests |
| `simulation/viewer/` | Site and digital twin (React, three.js, Vite) |
| `simulation/schema/`, `simulation/convert/` | Graph schema and the OPEN100 GraphML converter |
| `simulation/cad/`, `simulation/blender/`, `simulation/assets/` | 3D equipment assets |
| `docs/` | Agent design |

## Run (Windows, Python 3.11)

```
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -r agent/requirements.txt
uv venv recognition/.venv --python 3.11
uv pip install --python recognition/.venv/Scripts/python.exe -r recognition/requirements.txt
recognition/.venv/Scripts/python.exe recognition/weights/fetch_weights.py
npm --prefix simulation/viewer install

.venv/Scripts/python.exe -m agent.server --port 8765
npm --prefix simulation/viewer run dev        # http://localhost:5173
```

Tests: `.venv/Scripts/python.exe -m pytest -q` and `npx tsc --noEmit` in `simulation/viewer`.

Reading runs on CPU today (several minutes per drawing); a GPU server is the next step.

## Data

PID2Graph OPEN100 (CC BY-SA 4.0, Stürmer et al. 2025, DOI 10.5281/zenodo.14803338). Images go under
`data/PID2Graph/Complete/PID2Graph OPEN100/` (not committed). Weights are downloaded, never committed.
