"""Build ocr_nlp/notebooks/02_ocr_nlp.ipynb (self-contained; Kaggle GPU or local CPU).

Usage:
    python scripts/build_ocr_notebook.py [--execute-smoke]
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import nbformat as nbf

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "ocr_nlp/src"
OUT = REPO / "ocr_nlp/notebooks/02_ocr_nlp.ipynb"
log = logging.getLogger("build_ocr_nb")

CONFIG_CELL = '''# ===== CONFIG =====
SMOKE_TEST = False          # True: sheet 0, 1 tile only (pipeline check)
RUN_NAME = "kaggle_v1"
DEVICE = "gpu:0"            # "gpu:0" on Kaggle (falls back to "cpu" if Paddle GPU is unavailable)
KAGGLE_DATASET_SLUG = "pid2graph-patched"
LOCAL_DATA_ROOT = "data/PID2Graph"
SHEETS = None               # None = all 12 Complete OPEN100 sheets, e.g. ["0", "5"]
UPSCALE = 2.0               # sheets are small; text is read at 2x
TILE, OVERLAP = 1500, 0.2
TAG_MAX_DIST, LINE_MAX_DIST = 40.0, 60.0   # px on the sheet
REVIEW_SHEETS = 3
PADDLE_GPU_INDEX = "https://www.paddlepaddle.org.cn/packages/stable/cu126/"'''

SETUP_CELL = '''import os, sys, json, shutil, logging, subprocess, importlib
from pathlib import Path

ON_KAGGLE = Path("/kaggle/input").exists()
REPO_ROOT = Path.cwd()
WORK = Path("/kaggle/working") if ON_KAGGLE else (REPO_ROOT / "outputs" / "kaggle_local_ocr")
WORK.mkdir(parents=True, exist_ok=True)
os.chdir(WORK)
Path("src").mkdir(exist_ok=True)
sys.path.insert(0, str(WORK / "src"))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True)

def pip(*a: str) -> int:
    return subprocess.call([sys.executable, "-m", "pip", "install", "-q", *a])

if ON_KAGGLE:
    gpu_ok = False
    if DEVICE.startswith("gpu"):
        pip("paddlepaddle-gpu==3.3.1", "-i", PADDLE_GPU_INDEX)
        try:
            import paddle
            gpu_ok = paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0
            (paddle.ones([4]) * 2).sum().item()
        except Exception as e:  # noqa: BLE001
            print("Paddle GPU not usable:", e)
            gpu_ok = False
    if not gpu_ok:
        print("Falling back to CPU paddlepaddle (slow: ~1 h per sheet).")
        pip("paddlepaddle==3.3.1")
        DEVICE = "cpu"
    pip("paddleocr==3.7.0")
else:
    DEVICE = None if DEVICE.startswith("gpu") else DEVICE   # local: CPU build
import paddleocr  # import before paddle: on Windows the reverse order breaks torch DLL loading via paddlex
import paddle
print("ON_KAGGLE:", ON_KAGGLE, "| paddle", paddle.__version__, "| paddleocr", paddleocr.__version__, "| device:", DEVICE)'''

DATA_CELL = '''def find_pid2graph_root(base: Path, max_depth: int = 5) -> Path | None:
    frontier = [base]
    for _ in range(max_depth):
        nxt = []
        for d in frontier:
            for c in (sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []):
                if c.name == "PID2Graph" and (c / "Complete").is_dir():
                    return c
                nxt.append(c)
        frontier = nxt
    return None

DATA_ROOT = find_pid2graph_root(Path("/kaggle/input")) if ON_KAGGLE else (REPO_ROOT / LOCAL_DATA_ROOT).resolve()
if DATA_ROOT is None:
    raise FileNotFoundError(f"PID2Graph/Complete not found under /kaggle/input - add the dataset '{KAGGLE_DATASET_SLUG}'.")
SHEET_DIR = DATA_ROOT / "Complete" / "PID2Graph OPEN100"
print(SHEET_DIR, "| sheets:", sorted(p.stem for p in SHEET_DIR.glob("*.png")))'''

RUN_CELL = '''from run_ocr_nlp import run
cfg = {"data": str(SHEET_DIR), "out_root": str(WORK / "outputs" / "ocr_nlp"), "run_name": RUN_NAME,
       "sheets": ["0"] if SMOKE_TEST else SHEETS, "max_tiles": 1 if SMOKE_TEST else 0,
       "device": DEVICE, "cpu_threads": os.cpu_count() or 4, "upscale": UPSCALE, "tile": TILE,
       "overlap": OVERLAP, "tag_max_dist": TAG_MAX_DIST, "line_max_dist": LINE_MAX_DIST,
       "review_sheets": 1 if SMOKE_TEST else REVIEW_SHEETS}
if SMOKE_TEST:
    cfg["run_name"] += "_smoke"
RUN_DIR = run(cfg)
summ = json.loads((RUN_DIR / "summary.json").read_text())
print(json.dumps({k: v for k, v in summ.items() if k != "per_sheet"}, indent=1))
for s, v in summ["per_sheet"].items():
    print(f"sheet {s:>2}: {v}")'''

EXAMPLES_CELL = '''items = [it for f in sorted((RUN_DIR / "sheets").glob("*.json")) for it in json.loads(f.read_text(encoding="utf-8"))]
for cat in ("instrument_tag", "line_number"):
    ex = [it for it in items if it["category"] == cat][:8]
    print(f"--- {cat}: {sum(it['category'] == cat for it in items)}")
    for it in ex:
        print(f"  {it['text']!r:34} parsed={it['parsed']} link={(it['link'] or {}).get('type')}")'''

PACKAGE_CELL = '''ZIP = WORK / "takween_ocr_results.zip"
shutil.copy(RUN_DIR / "takween_ocr_results.zip", ZIP)
print(f"{ZIP}  {ZIP.stat().st_size/1e6:.1f} MB")
print("Download it, unzip into outputs/ocr_nlp/<RUN_NAME>/ locally, fill review.csv, then run "
      "python ocr_nlp/src/run_ocr_nlp.py --run-name <RUN_NAME> to score (OCR is not re-run).")'''


def build() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.metadata.update({"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                        "language_info": {"name": "python"}})
    wf = lambda name: nbf.v4.new_code_cell(f"%%writefile src/{name}\n" + (SRC / name).read_text(encoding="utf-8"))
    nb.cells = [
        nbf.v4.new_markdown_cell("# TAKWEEN — OCR (PP-OCRv5, pretrained) + rule-based NLP + linking\n"
                                 "Complete OPEN100 sheets of PID2Graph (CC BY-SA 4.0). Self-contained: Run All."),
        nbf.v4.new_markdown_cell("## Setup"), nbf.v4.new_code_cell(CONFIG_CELL), nbf.v4.new_code_cell(SETUP_CELL),
        nbf.v4.new_markdown_cell("## Code"), wf("ocr.py"), wf("parse.py"), wf("link.py"), wf("score.py"),
        wf("run_ocr_nlp.py"),
        nbf.v4.new_markdown_cell("## Data"), nbf.v4.new_code_cell(DATA_CELL),
        nbf.v4.new_markdown_cell("## OCR · parsing · linking"), nbf.v4.new_code_cell(RUN_CELL),
        nbf.v4.new_code_cell(EXAMPLES_CELL),
        nbf.v4.new_markdown_cell("## Package results"), nbf.v4.new_code_cell(PACKAGE_CELL),
    ]
    return nb


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--execute-smoke", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    nb = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    nbf.write(nb, OUT)
    log.info("wrote %s (%d cells)", OUT, len(nb.cells))
    if args.execute_smoke:
        from nbclient import NotebookClient
        run_nb = nbf.read(OUT, as_version=4)
        c = next(c for c in run_nb.cells if c.cell_type == "code" and c.source.startswith("# ===== CONFIG"))
        c.source = c.source.replace("SMOKE_TEST = False", "SMOKE_TEST = True").replace('"kaggle_v1"', '"nb_local"')
        client = NotebookClient(run_nb, timeout=7200, kernel_name="python3", resources={"metadata": {"path": str(REPO)}})
        try:
            client.execute()
        finally:
            dst = REPO / "outputs/kaggle_local_ocr/02_ocr_nlp.executed.ipynb"
            dst.parent.mkdir(parents=True, exist_ok=True)
            nbf.write(run_nb, dst)
            errs = [o for c in run_nb.cells if c.cell_type == "code" for o in c.get("outputs", [])
                    if o.get("output_type") == "error"]
            log.info("executed -> %s | errors: %d", dst, len(errs))
            print(json.dumps([e.get("ename", "") + ": " + e.get("evalue", "") for e in errs]))


if __name__ == "__main__":
    main()
