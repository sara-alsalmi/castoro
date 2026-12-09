# Deploying Castoro

| Part | Where | What it holds |
|---|---|---|
| Site (3D viewer) | Vercel, `simulation/viewer` | static files only; `VITE_API_URL` = the API address (a URL, not a secret) |
| API (Súndoq, uploads) | Modal, function `api` | agent server, SQLite and uploaded files on the `castoro-data` volume |
| Models (YOLO, U-Net, OCR) | Modal, function `read_drawing` | GPU when one is set (default T4), CPU otherwise; scales to zero |

## Secrets

The Claude key lives only in the Modal secret `castoro-anthropic` (key `ANTHROPIC_API_KEY`), created by the owner in
the Modal dashboard. It is not in this repository, not in Vercel and not in the site. `agent/.env` files are never
uploaded to Modal (see `_skip` in `modal_app.py`).

## API (Modal)

From the repository root, after `modal setup`:

```powershell
$env:CASTORO_GPU = "T4"          # "" for CPU only
$env:CASTORO_ALLOWED_ORIGINS = "https://<site>.vercel.app,http://localhost:5173"
.venv\Scripts\python.exe -m modal deploy deploy/modal_app.py
```

The deploy prints the API address (`https://<workspace>--castoro-api.modal.run`). Check it with
`<address>/api/agent/health`: `"mode": "claude"` means the key was found.

Limits set on the API (see `agent/server.py`): 40 agent messages and 6 uploads per visitor per hour, drawings up to
25 MB, and only the allowed site origins may call it from a browser.

## Site (Vercel)

New project from the GitHub repository, Root Directory `simulation/viewer`, framework Vite, environment variable
`VITE_API_URL` = the API address. On Vercel the build ships no OPEN100 sheets (`scripts/sync-data.mjs`).
