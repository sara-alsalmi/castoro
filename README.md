# TAKWEEN — MOC agent and simulation viewer

Castor reviews a proposed change on a P&ID graph (Management of Change): it confirms the
change with the engineer, asks for the values the drawing does not hold, runs screening
checks, and records the decision. The viewer shows the sheet, the 3D plant and the chat.

## Layout
| Path | What |
|---|---|
| `agent/` | Castor: orchestrator, parser, checks, server, tests |
| `simulation/schema/` | Graph JSON schema |
| `simulation/convert/` | GraphML → graph JSON |
| `simulation/cad/`, `simulation/blender/`, `simulation/assets/` | 3D asset pipeline |
| `simulation/viewer/` | Viewer and site (React, three.js, Vite) |
| `docs/` | Agent design and status |

## Setup (Windows, Python 3.11)
```
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -r agent/requirements.txt
npm --prefix simulation/viewer install
```
The Claude mode reads `ANTHROPIC_API_KEY` (see `agent/.env.example`); without it the
agent runs offline with the rule-based parser.

## Run
```
.venv/Scripts/python.exe -m agent.server --port 8765
npm --prefix simulation/viewer run dev        # http://localhost:5173
```

## Tests
```
.venv/Scripts/python.exe -m pytest agent -q
cd simulation/viewer && npx tsc --noEmit
```

## Data
Sheet graphs come from PID2Graph OPEN100 (CC BY-SA 4.0, Stürmer et al. 2025,
DOI 10.5281/zenodo.14803338). The viewer expects the sheet images under
`data/PID2Graph/Complete/PID2Graph OPEN100/` (not committed). Model training (image →
graph) lives in a separate repo.
