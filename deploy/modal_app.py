"""Castoro on Modal: the agent API (Súndoq, uploads, SQLite) and the recognition models.

  api           the agent server (agent/server.py) behind one HTTPS address. CPU only, one container, so the
                SQLite database and the upload files on the "castoro-data" volume have a single writer.
  read_drawing  the recognition pipeline (YOLO, U-Net, tracing, OCR) for one uploaded drawing. GPU when
                CASTORO_GPU names one (default T4), CPU otherwise. Scales to zero between uploads.

The Claude key comes from the Modal secret "castoro-anthropic" (ANTHROPIC_API_KEY), set by the owner in the Modal
dashboard. It is never in this repository or in an image: agent/.env files are excluded from every upload below.

Deploy (from the repository root):
  .venv\\Scripts\\python.exe -m modal deploy deploy/modal_app.py
Settings read at deploy time (environment of the deploying shell):
  CASTORO_GPU              GPU type for the models ("T4", "L4", ...); empty = CPU
  CASTORO_ALLOWED_ORIGINS  site addresses allowed to call the API (comma-separated, fnmatch patterns)
"""
from __future__ import annotations

import json
import os
import pathlib

import modal

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = "/root/castoro"                       # code inside the containers (agent REPO = this folder)
GPU = os.environ.get("CASTORO_GPU", "T4").strip() or None
ORIGINS = os.environ.get("CASTORO_ALLOWED_ORIGINS", "http://localhost:5173")
WEIGHTS = ("yolo_final_all9.pt", "structure_unet_v3_all12.pt")

app = modal.App("castoro")
data = modal.Volume.from_name("castoro-data", create_if_missing=True)


def _skip(p: pathlib.Path) -> bool:
    """Never upload secrets, local environments, caches, tests or evaluation data."""
    parts = set(pathlib.PurePath(p).parts)
    name = pathlib.PurePath(p).name
    return (name.startswith(".env") or bool(parts & {"__pycache__", ".venv", "tests", "eval", "weights"})
            or name.endswith((".pt", ".pyc", ".zip", ".log")))


def _reqs(path: pathlib.Path, drop: tuple[str, ...] = ()) -> list[str]:
    out: list[str] = []
    if not path.is_file():          # inside a Modal container: the images are already built, the files are not there
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and not line.startswith(drop):
            out.append(line)
    return out


# ----------------------------------------------------------------------------- images
api_image = (
    modal.Image.debian_slim(python_version="3.11")
    .uv_pip_install(*_reqs(REPO / "agent" / "requirements.txt", drop=("pytest",)))
    .env({"PYTHONPATH": ROOT, "PYTHONIOENCODING": "utf-8"})
    .add_local_dir(REPO / "agent", f"{ROOT}/agent", ignore=_skip)
    .add_local_file(REPO / "simulation" / "data" / "asme_sizes.json", f"{ROOT}/simulation/data/asme_sizes.json")
    .add_local_file(REPO / "simulation" / "data" / "assumptions.yaml", f"{ROOT}/simulation/data/assumptions.yaml")
    .add_local_dir(REPO / "simulation" / "schema", f"{ROOT}/simulation/schema", ignore=_skip)
    .add_local_dir(REPO / "simulation" / "demo", f"{ROOT}/simulation/demo", ignore=_skip)
    .add_local_dir(REPO / "simulation" / "convert", f"{ROOT}/simulation/convert", ignore=_skip)   # graph validator (review, changes)
)


def _fetch_ocr_models() -> None:
    """Download the PaddleOCR models into the image once, so a reading does not wait for them."""
    from paddleocr import PaddleOCR
    PaddleOCR(text_detection_model_name="PP-OCRv5_server_det", text_recognition_model_name="en_PP-OCRv5_mobile_rec",
              use_textline_orientation=True, use_doc_orientation_classify=False, use_doc_unwarping=False,
              device="cpu")


models_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0", "libgomp1")
    .uv_pip_install(*_reqs(REPO / "recognition" / "requirements.txt"))
    .run_function(_fetch_ocr_models)
    .env({"PYTHONPATH": ROOT, "PYTHONIOENCODING": "utf-8"})
    .add_local_dir(REPO / "recognition", f"{ROOT}/recognition", ignore=_skip)
    .add_local_dir(REPO / "simulation" / "convert", f"{ROOT}/simulation/convert", ignore=_skip)
    .add_local_file(REPO / "simulation" / "data" / "assumptions.yaml", f"{ROOT}/simulation/data/assumptions.yaml")
    .add_local_file(REPO / "simulation" / "data" / "asme_sizes.json", f"{ROOT}/simulation/data/asme_sizes.json")
    .add_local_file(REPO / "recognition" / "weights" / WEIGHTS[0], f"{ROOT}/recognition/weights/{WEIGHTS[0]}")
    .add_local_file(REPO / "recognition" / "weights" / WEIGHTS[1], f"{ROOT}/recognition/weights/{WEIGHTS[1]}")
)


# ----------------------------------------------------------------------------- models
@app.function(image=models_image, gpu=GPU, cpu=4.0 if GPU else 8.0, memory=16384, timeout=45 * 60,
              scaledown_window=300, max_containers=2)
def read_drawing(file_name: str, image: bytes, stage: str, cache: dict[str, bytes]) -> dict:
    """stage "models": symbols, lines and pipes (no text). stage "text": OCR on top of the cached model output.
    Returns every output file (name -> bytes) and the device used."""
    import logging
    import tempfile
    import time

    from recognition import vision
    from recognition.run import recognize

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("ppocr", "paddlex", "paddle", "httpx", "urllib3", "ultralytics"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        src = pathlib.Path(tmp) / "in" / pathlib.PurePath(file_name).name
        out = pathlib.Path(tmp) / "out"
        src.parent.mkdir()
        out.mkdir()
        src.write_bytes(image)
        for name, blob in cache.items():
            (out / pathlib.PurePath(name).name).write_bytes(blob)
        recognize(src, out, sheet_id=src.stem, from_cache=stage == "text", with_text=stage == "text")
        files = {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}
    return {"files": files, "device": vision.default_device(), "seconds": round(time.time() - t0, 1)}


def _remote_runner(out_root: pathlib.Path):
    """A ModelRunner (see agent/store/recognition.py) that reads the drawing in read_drawing."""
    import logging

    from agent.store.uploads import ModelsNotConnected  # noqa: F401  (same error type as the local runner)
    log = logging.getLogger("agent.store.recognition")

    def _call(path: pathlib.Path, stage: str) -> dict:
        if path.suffix.lower() == ".pdf":
            raise RuntimeError("PDF drawings are not supported by the recognition step yet; upload a PNG or JPEG")
        uid = path.stem
        out = pathlib.Path(out_root) / uid
        out.mkdir(parents=True, exist_ok=True)
        cache = ({p.name: p.read_bytes() for p in out.iterdir() if p.name.startswith(f"{uid}.vision.")}
                 if stage == "text" else {})
        log.info("recognition (%s) started for %s", stage, uid)
        res = read_drawing.remote(path.name, path.read_bytes(), stage, cache)
        for name, blob in res["files"].items():
            (out / name).write_bytes(blob)
        graph = json.loads((out / f"{uid}.graph.json").read_text(encoding="utf-8"))
        log.info("recognition (%s) finished for %s on %s in %s s: %d nodes, %d edges", stage, uid, res["device"],
                 res["seconds"], len(graph["nodes"]), len(graph["edges"]))
        return graph

    def run(path: pathlib.Path) -> dict:
        return _call(path, "models")

    def add_text(path: pathlib.Path) -> dict:
        return _call(path, "text")

    run.add_text = add_text  # type: ignore[attr-defined]
    return run


# ----------------------------------------------------------------------------- agent API
@app.function(image=api_image, volumes={"/data": data}, secrets=[modal.Secret.from_name("castoro-anthropic")],
              env={"CASTORO_ALLOWED_ORIGINS": ORIGINS, "CASTORO_CHAT_PER_HOUR": "40",
                   "CASTORO_UPLOADS_PER_HOUR": "6", "CASTORO_TRUST_PROXY": "1"},
              cpu=1.0, memory=2048, max_containers=1, scaledown_window=15 * 60, timeout=24 * 3600)
@modal.concurrent(max_inputs=50)
@modal.web_server(8000, startup_timeout=120)
def api() -> None:
    import logging
    import threading
    import time

    import agent.store.recognition as local_recognition
    from agent.server import AgentService, make_server
    from agent.settings import load_settings

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore", "anthropic"):            # these could log request details: keep quiet
        logging.getLogger(noisy).setLevel(logging.WARNING)
    local_recognition.make_runner = lambda out_root, repo=None: _remote_runner(out_root)
    service = AgentService(pathlib.Path("/data/agent"), load_settings(), offline=False)
    srv = make_server(service, host="0.0.0.0", port=8000)
    threading.Thread(target=srv.serve_forever, name="agent-http", daemon=True).start()

    def _commit() -> None:                                       # keep the volume current between restarts
        while True:
            time.sleep(30)
            try:
                data.commit()
            except Exception:                                    # noqa: BLE001
                logging.getLogger("castoro").warning("volume commit failed", exc_info=True)

    threading.Thread(target=_commit, name="volume-commit", daemon=True).start()
    print(f"Castoro API ready - {service.mode}", flush=True)
