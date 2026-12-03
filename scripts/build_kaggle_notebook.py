"""Build vision/structure_unet/notebooks/01_structure_unet.ipynb (self-contained for Kaggle).

The src/ modules and configs are inlined as %%writefile cells, so the notebook runs with
"Run All" without this repository, and the notebook never drifts from src/.

Usage:
    python scripts/build_kaggle_notebook.py [--execute-smoke]
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import nbformat as nbf

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "vision/structure_unet/src"
CFG = REPO / "vision/structure_unet/configs"
OUT = REPO / "vision/structure_unet/notebooks/01_structure_unet.ipynb"
log = logging.getLogger("build_nb")

CONFIG_CELL = '''# ===== CONFIG =====
SMOKE_TEST = False            # True: ~50 tiles, 1 epoch, small crops (CPU-friendly check)
EVAL_ONLY = False             # True: skip training, evaluate + export an existing best.pt
DATA_SOURCE = "kaggle_dataset"  # "kaggle_dataset" (private dataset pid2graph-patched) | "zenodo"
RUN_NAME = "kaggle_t4_v1"
KAGGLE_DATASET_SLUG = "pid2graph-patched"
LOCAL_DATA_ROOT = "data/PID2Graph"   # used only when not running on Kaggle
N_SHEET_DEMO = 2              # full-sheet inference demo on Complete OPEN100
EVAL_MAX_TILES = 0            # 0 = all OPEN100 / val tiles

# Values from configs/kaggle_t4.yaml (edit here to override)
OVERRIDES = {
    "data": {"max_train_tiles": 10000, "max_tiles_per_diagram": 25, "max_val_tiles": 1000},
    "augment": {"crop": 512},
    "train": {"epochs": 45, "batch_size": 16, "num_workers": 4, "amp": True,
              "time_budget_h": 7.5, "early_stopping_patience": 6},
}'''

SETUP_CELL = '''import os, sys, json, shutil, logging, subprocess, importlib
from pathlib import Path

ON_KAGGLE = Path("/kaggle/input").exists()
REPO_ROOT = Path.cwd()
WORK = Path("/kaggle/working") if ON_KAGGLE else (REPO_ROOT / "outputs" / "kaggle_local")
WORK.mkdir(parents=True, exist_ok=True)
os.chdir(WORK)
for d in ("src", "configs"):
    Path(d).mkdir(exist_ok=True)
sys.path.insert(0, str(WORK / "src"))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True)
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

def _need(pkg: str, spec: str, min_major: int | None = None) -> None:
    try:
        m = importlib.import_module(pkg)
        if min_major is not None and int(m.__version__.split(".")[0]) < min_major:
            raise ImportError
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", spec])

_need("segmentation_models_pytorch", "segmentation-models-pytorch==0.6.0")
_need("albumentations", "albumentations==2.0.8", min_major=2)

import torch
if torch.cuda.is_available():
    try:  # P100 (sm_60) may be unsupported by recent torch builds on Kaggle
        (torch.ones(8, device="cuda:0") * 2).sum().item()
    except RuntimeError as e:
        raise RuntimeError(f"GPU {torch.cuda.get_device_name(0)} not usable with torch {torch.__version__}: {e}. "
                           "Select 'GPU T4 x2' in the notebook settings.") from e
    print("GPU:", torch.cuda.get_device_name(0), "| visible:", torch.cuda.device_count(), "| using cuda:0")
else:
    print("No GPU - CPU only (use SMOKE_TEST=True)")
print("ON_KAGGLE:", ON_KAGGLE, "| WORK:", WORK, "| torch", torch.__version__)'''

DATA_CELL = '''import zipfile, requests
from tqdm.auto import tqdm

ZENODO_URL = "https://zenodo.org/records/14803338/files/PID2Graph.zip?download=1"
ZENODO_SIZE = 9_303_633_645
KEEP = ("PID2Graph/Patched/PID2Graph Synthetic/", "PID2Graph/Patched/Dataset PID/",
        "PID2Graph/Patched/PID2Graph OPEN100/", "PID2Graph/Complete/PID2Graph OPEN100/")

def find_pid2graph_root(base: Path, max_depth: int = 5) -> Path | None:
    """First directory named PID2Graph that contains Patched/ (breadth-first, bounded depth)."""
    frontier = [base]
    for _ in range(max_depth):
        nxt = []
        for d in frontier:
            for c in sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []:
                if c.name == "PID2Graph" and (c / "Patched").is_dir():
                    return c
                nxt.append(c)
        frontier = nxt
    return None

def fetch_from_zenodo() -> Path:
    """Download the full zip (streamed, size-verified), extract only KEEP, delete the zip."""
    cands = [Path(p) for p in ("/kaggle/temp", "/tmp") if Path(p).exists() or p == "/kaggle/temp"]
    for p in cands:
        p.mkdir(parents=True, exist_ok=True)
    tmp = max(cands, key=lambda p: shutil.disk_usage(p).free)
    need = ZENODO_SIZE + 10.5e9  # zip + extracted subset
    free = shutil.disk_usage(tmp).free
    if free < need:
        raise RuntimeError(f"Not enough disk in {tmp}: {free/1e9:.1f} GB free, need ~{need/1e9:.1f} GB. "
                           "Use DATA_SOURCE='kaggle_dataset'.")
    zpath, out = tmp / "PID2Graph.zip", tmp / "data"
    if not (zpath.exists() and zpath.stat().st_size == ZENODO_SIZE):
        with requests.get(ZENODO_URL, stream=True, timeout=60) as r, open(zpath, "wb") as f:
            r.raise_for_status()
            for chunk in tqdm(r.iter_content(1 << 22), total=ZENODO_SIZE >> 22, unit="4MB", desc="download"):
                f.write(chunk)
    if zpath.stat().st_size != ZENODO_SIZE:
        raise RuntimeError(f"Size mismatch: {zpath.stat().st_size} != {ZENODO_SIZE}")
    with zipfile.ZipFile(zpath) as z:
        members = [m for m in z.namelist() if m.startswith(KEEP)]
        for m in tqdm(members, desc="extract", mininterval=10):
            z.extract(m, out)
    zpath.unlink()
    return out / "PID2Graph"

if not ON_KAGGLE:
    DATA_ROOT = (REPO_ROOT / LOCAL_DATA_ROOT).resolve()
elif DATA_SOURCE == "kaggle_dataset":
    DATA_ROOT = find_pid2graph_root(Path("/kaggle/input"))
    if DATA_ROOT is None:
        raise FileNotFoundError(
            f"PID2Graph/ (with Patched/) not found under /kaggle/input. Add your private dataset "
            f"'{KAGGLE_DATASET_SLUG}' via 'Add Input', or set DATA_SOURCE='zenodo'.")
elif DATA_SOURCE == "zenodo":
    DATA_ROOT = fetch_from_zenodo()
else:
    raise ValueError(f"unknown DATA_SOURCE {DATA_SOURCE!r}")
assert (DATA_ROOT / "Patched").is_dir(), DATA_ROOT
for sub in sorted((DATA_ROOT / "Patched").iterdir()):
    print(f"{sub.name:22s} diagrams={sum(1 for _ in sub.iterdir())}")
print("DATA_ROOT:", DATA_ROOT)'''

BUILD_CFG_CELL = '''import yaml
from config_utils import apply_smoke, deep_update

cfg = deep_update(yaml.safe_load(Path("configs/default.yaml").read_text()), OVERRIDES)
cfg["run_name"] = RUN_NAME
cfg["data"]["root"] = str(DATA_ROOT)
cfg["train"]["out_root"] = str(WORK / "outputs" / "structure_unet")
if SMOKE_TEST:
    cfg = apply_smoke(cfg)
    EVAL_MAX_TILES = EVAL_MAX_TILES or 6
    N_SHEET_DEMO = min(N_SHEET_DEMO, 1)
RUN_DIR = Path(cfg["train"]["out_root"]) / cfg["run_name"]
RUN_DIR.mkdir(parents=True, exist_ok=True)

# Resume / EVAL_ONLY across Kaggle sessions: copy a previous version's run dir from /kaggle/input
if ON_KAGGLE and not (RUN_DIR / "last.pt").exists() and not (RUN_DIR / "best.pt").exists():
    prev = sorted(Path("/kaggle/input").glob(f"**/outputs/structure_unet/{cfg['run_name']}/best.pt"))
    if prev:
        shutil.copytree(prev[0].parent, RUN_DIR, dirs_exist_ok=True)
        print("restored previous run from", prev[0].parent)
print(json.dumps({k: cfg[k] for k in ("run_name", "data", "train")}, indent=1)[:1500])'''

QA_CELL = '''import random
from masks import MaskConfig, make_masks, qa_overlay
from graphml import parse_graphml, read_image, write_png

rng = random.Random(cfg["seed"])
for subset in [*cfg["data"]["train_subsets"], cfg["data"]["test_subset"]]:
    tiles = sorted(p for p in (DATA_ROOT / "Patched" / subset).glob("*/*.graphml") if p.with_suffix(".png").exists())
    for gp in rng.sample(tiles, min(2, len(tiles))):
        nodes, edges = parse_graphml(gp)
        img = read_image(gp.with_suffix(".png"))
        m = make_masks(nodes, edges, img.shape[:2], MaskConfig.from_dict(cfg["masks"], subset))
        write_png(RUN_DIR / "qa_masks" / f"{subset.replace(' ', '_')}_{gp.parent.name}_{gp.stem}.png", qa_overlay(img, m))
print(sorted(p.name for p in (RUN_DIR / "qa_masks").glob("*.png")))'''

DATASET_CELL = '''import numpy as np
from dataset import PIDTiles, make_splits, mask_configs, stratified_tiles

d = cfg["data"]
_splits = make_splits(DATA_ROOT, d["train_subsets"], d["test_subset"], d["val_fraction"], cfg["seed"])
_items = stratified_tiles(DATA_ROOT, _splits, "train", min(d["max_train_tiles"], 200), d["max_tiles_per_diagram"], cfg["seed"])
_ds = PIDTiles(_items, mask_configs(cfg["masks"], d["train_subsets"]), cfg["augment"]["crop"], True, cfg["augment"])
_s = [_ds[i] for i in np.random.default_rng(0).choice(len(_ds), min(48, len(_ds)), replace=False)]
print("augmented crops: no points %.2f | no symbols %.2f | no lines %.2f" % (
    np.mean([float(b["points"].max()) < 0.9 for b in _s]), np.mean([float(b["symbols"].sum()) == 0 for b in _s]),
    np.mean([int((b["lines"] > 0).sum()) == 0 for b in _s])))'''

MODEL_CELL = '''from model import StructureUNet
_m = StructureUNet(cfg["model"]["encoder"], None, tuple(cfg["model"]["decoder_channels"]), cfg["model"]["symbol_bias"])
print(f"StructureUNet: {sum(p.numel() for p in _m.parameters())/1e6:.1f} M parameters")
del _m'''

TRAIN_CELL = '''from train import train
if EVAL_ONLY:
    assert (RUN_DIR / "best.pt").exists(), f"EVAL_ONLY needs {RUN_DIR/'best.pt'} (attach the previous version's output)"
    print("EVAL_ONLY: skipping training")
else:
    RUN_DIR = train(cfg)'''

CURVES_CELL = '''import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
hist = json.loads((RUN_DIR / "history.json").read_text()) if (RUN_DIR / "history.json").exists() else []
if hist:
    ep = [h["epoch"] for h in hist]
    fig, ax = plt.subplots(1, 3, figsize=(15, 4))
    for k in ("train_loss_total", "val_loss_total"):
        ax[0].plot(ep, [h[k] for h in hist], marker="o", label=k)
    for k in ("mean_line_tolF1", "mean_line_iou", "iou_symbols"):
        ax[1].plot(ep, [h[k] or 0 for h in hist], marker="o", label=k)
    ax[2].plot(ep, [h["crops_per_s"] for h in hist], marker="o", label="crops/s")
    for a in ax:
        a.legend(); a.set_xlabel("epoch"); a.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(RUN_DIR / "curves.png", dpi=110); plt.close(fig)
    print(json.dumps(hist[-1], indent=1)[:1200])'''

EVAL_CELL = '''from IPython.display import Markdown, display
from evaluate import evaluate
m_test = evaluate(RUN_DIR, "test", EVAL_MAX_TILES, DATA_ROOT)
m_val = evaluate(RUN_DIR, "val", EVAL_MAX_TILES, DATA_ROOT)
display(Markdown((RUN_DIR / "eval_test" / "RESULTS.md").read_text(encoding="utf-8")))
display(Markdown((RUN_DIR / "eval_val" / "RESULTS.md").read_text(encoding="utf-8")))'''

EXPORT_CELL = '''from evaluate import sheet_demo
demo = sheet_demo(RUN_DIR, N_SHEET_DEMO, DATA_ROOT)
code_dir = RUN_DIR / "code"
code_dir.mkdir(exist_ok=True)
for f in ("infer_unet.py", "model.py", "export.py"):
    shutil.copy(Path("src") / f, code_dir / f)
print("per-tile JSON:", len(list((RUN_DIR / "eval_test" / "export").glob("*.json"))), "| sheet demo:", [p.name for p in demo])'''

PACKAGE_CELL = '''ZIP = WORK / "takween_structure_results.zip"
EXCLUDE = {"last.pt"}             # optimizer state; kept in /kaggle/working for resume only
with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(RUN_DIR.rglob("*")):
        if p.is_file() and p.name not in EXCLUDE and not p.name.endswith(".part"):
            z.write(p, Path(RUN_DIR.name) / p.relative_to(RUN_DIR))
    z.write("configs/default.yaml", Path(RUN_DIR.name) / "configs/default.yaml")
with zipfile.ZipFile(ZIP) as z:
    names = z.namelist()
print(f"{ZIP}  {ZIP.stat().st_size/1e6:.1f} MB, {len(names)} files")
for key in ("best.pt", "config.yaml", "splits.json", "metrics.json", "RESULTS.md", "curves.png", "infer_unet.py"):
    print(f"  {key:14s}", any(n.endswith(key) for n in names))'''


def md(text: str):
    return nbf.v4.new_markdown_cell(text)


def code(text: str):
    return nbf.v4.new_code_cell(text)


def writefile(rel: str, path: Path):
    return code(f"%%writefile {rel}\n" + path.read_text(encoding="utf-8"))


def build() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.metadata.update({"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                        "language_info": {"name": "python"}})
    c = [
        md("# TAKWEEN — Structure U-Net (lines · connection points · symbol regions)\n"
           "PID2Graph (CC BY-SA 4.0, DOI 10.5281/zenodo.14803338). Self-contained: Run All."),
        md("## Setup"), code(CONFIG_CELL), code(SETUP_CELL),
        writefile("configs/default.yaml", CFG / "default.yaml"),
        writefile("src/config_utils.py", SRC / "config_utils.py"),
        md("## Data"), code(DATA_CELL), code(BUILD_CFG_CELL),
        md("## Masks"), writefile("src/graphml.py", SRC / "graphml.py"), writefile("src/masks.py", SRC / "masks.py"),
        code(QA_CELL),
        md("## Dataset"), writefile("src/dataset.py", SRC / "dataset.py"), code(DATASET_CELL),
        md("## Model"), writefile("src/model.py", SRC / "model.py"), writefile("src/metrics.py", SRC / "metrics.py"),
        code(MODEL_CELL),
        md("## Training"), writefile("src/train.py", SRC / "train.py"), code(TRAIN_CELL), code(CURVES_CELL),
        md("## Evaluation"), writefile("src/export.py", SRC / "export.py"),
        writefile("src/infer_unet.py", SRC / "infer_unet.py"), writefile("src/evaluate.py", SRC / "evaluate.py"),
        code(EVAL_CELL),
        md("## Export"), code(EXPORT_CELL),
        md("## Package results"), code(PACKAGE_CELL),
    ]
    nb.cells = c  # every module is written in a cell before the first cell importing it
    return nb


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--execute-smoke", action="store_true", help="run locally with SMOKE_TEST=True")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    nb = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    nbf.write(nb, OUT)
    log.info("wrote %s (%d cells)", OUT, len(nb.cells))
    if args.execute_smoke:
        from nbclient import NotebookClient
        run_nb = nbf.read(OUT, as_version=4)
        cfg_cell = next(c for c in run_nb.cells if c.cell_type == "code" and c.source.startswith("# ===== CONFIG"))
        cfg_cell.source = cfg_cell.source.replace("SMOKE_TEST = False", "SMOKE_TEST = True") \
                                         .replace('RUN_NAME = "kaggle_t4_v1"', 'RUN_NAME = "nb_local"')
        client = NotebookClient(run_nb, timeout=3600, kernel_name="python3",
                                resources={"metadata": {"path": str(REPO)}})
        try:
            client.execute()
        finally:
            dst = REPO / "outputs/kaggle_local/01_structure_unet.executed.ipynb"
            dst.parent.mkdir(parents=True, exist_ok=True)
            nbf.write(run_nb, dst)
            errs = [o for c in run_nb.cells if c.cell_type == "code" for o in c.get("outputs", [])
                    if o.get("output_type") == "error"]
            log.info("executed notebook -> %s | errors: %d", dst, len(errs))
            print(json.dumps([e.get("ename") + ": " + e.get("evalue", "") for e in errs]))


if __name__ == "__main__":
    main()
