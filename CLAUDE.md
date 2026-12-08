# TAKWEEN — MOC agent (Castor) + simulation viewer and site

## Scope of this repo
- agent/: Castor, the Management of Change agent. Custom orchestrator (no LangGraph):
  parse the change, confirm, ask for missing data on cards, run quick then deep checks,
  approve or reject, save the approved graph version and a Markdown report.
- simulation/: graph schema and converters, CAD/Blender assets, and the viewer + site
  (simulation/viewer, React + three.js, Vite).
- Out of scope here: model training (structure U-Net, OCR/NLP, symbol classifiers).
  Those live in another repo; their output (graph with confidence) is integrated later.

## Run
- Agent server: `.venv/Scripts/python.exe -m agent.server --port 8765`
- Viewer: launch config "takween-viewer" (port 5173).
- Tests: `.venv/Scripts/python.exe -m pytest agent -q`; viewer types: `npx tsc --noEmit`
  in simulation/viewer.
- Python 3.11 venv.

## Data
- Graphs: simulation/convert/graphml_to_graph.py turns PID2Graph OPEN100 GraphML into
  the schema in simulation/schema/graph.schema.json.
- The viewer's scripts/sync-data.mjs reads sheet images from
  data/PID2Graph/Complete/PID2Graph OPEN100/*.png: keep that folder locally.
- PID2Graph: CC BY-SA 4.0, DOI 10.5281/zenodo.14803338.

## Hard rules
- Never open, read or print agent/.env or any environment variable. The API key comes
  from ANTHROPIC_API_KEY; never write a key to a file, a log, a test or a commit.
  Check the key only through GET /api/agent/health ("mode" must be "claude").
- A value that is not on the drawing, not given by the engineer and not in a cited
  reference is asked for, never assumed.
- Never invent a number, a metric, a citation, a URL or an Arabic term source.
  If it cannot be verified, say so and mark it.
- Ask before adding a dependency, installing or downloading anything, or using a paid API.
- Delete files only after confirmation.
- Never commit data/, outputs/, *.pt, *.zip. Keep paths ASCII-only.

## Code style
- Code, comments and commits in English; replies to the user in Saudi Arabic.
- Type hints, logging, small functions; outputs under outputs/<component>/<run_name>/.
