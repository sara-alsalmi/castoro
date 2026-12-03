"""Build one CAD asset: STEP master + per-part STL + parts.json + dimension check.

Usage (from the repo root):
  simulation/.venv-cad/Scripts/python.exe simulation/cad/build_cad.py gate_valve --nps 6
Output: simulation/cad/out/<asset>/
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from takween_cad.common import export_asset, print_checks  # noqa: E402

log = logging.getLogger("build_cad")
OUT = Path(__file__).resolve().parent / "out"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("build123d").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("module", help="module in takween_cad, e.g. gate_valve")
    ap.add_argument("--nps", type=float, default=6)
    args = ap.parse_args()

    t0 = time.time()
    mod = importlib.import_module(f"takween_cad.{args.module}")
    asset, checks = mod.build(args.nps)
    out = OUT / asset.name
    manifest = export_asset(asset, out)
    text = print_checks(asset.name, checks)
    (out / "dimension_check.txt").write_text(text + "\n")
    (out / "dimension_check.json").write_text(json.dumps(checks, indent=1))
    tris = {p["name"]: p["triangles"] for p in manifest["parts"]}
    log.info("triangles (CAD tessellation): %s total=%d", tris, sum(tris.values()))
    log.info("done in %.1fs -> %s", time.time() - t0, out)
    if not all(c["ok"] for c in checks):
        sys.exit(1)


if __name__ == "__main__":
    main()
