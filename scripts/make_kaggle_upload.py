"""Build a Kaggle-ready PID2Graph subset zip, streamed member-by-member.

Contains only the Patched subsets (Synthetic, Dataset PID, OPEN100) and the Complete
OPEN100 sheets, stored uncompressed (ZIP_STORED, original paths) plus LICENSE.txt.
Checks free disk space first and stops if insufficient.

Usage:
    python scripts/make_kaggle_upload.py [--zip .../PID2Graph.zip] [--dst .../pid2graph-patched.zip]
"""
from __future__ import annotations

import argparse
import logging
import shutil
import zipfile
from collections import Counter
from pathlib import Path

from tqdm import tqdm

DEFAULT_ZIP = Path.home() / "Downloads" / "PID2Graph.zip"
DEFAULT_DST = Path.home() / "Downloads" / "pid2graph-patched.zip"
KEEP = (
    "PID2Graph/Patched/PID2Graph Synthetic/",
    "PID2Graph/Patched/Dataset PID/",
    "PID2Graph/Patched/PID2Graph OPEN100/",
    "PID2Graph/Complete/PID2Graph OPEN100/",
)
LICENSE = """PID2Graph (subset repackaged for Kaggle: Patched/{Synthetic, Dataset PID, OPEN100}
and Complete/OPEN100; files unmodified)

Source: Stürmer et al. (2025). PID2Graph. Zenodo. https://doi.org/10.5281/zenodo.14803338
License: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)
         https://creativecommons.org/licenses/by-sa/4.0/

You must give appropriate credit, provide a link to the license, and indicate if changes
were made. If you remix, transform, or build upon the material, you must distribute your
contributions under the same license as the original.
Changes: members selected and re-stored without compression; no file content modified.
"""
SAFETY_MARGIN = 1.5e9  # bytes kept free beyond the output size

log = logging.getLogger("make_kaggle_upload")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", type=Path, default=DEFAULT_ZIP)
    ap.add_argument("--dst", type=Path, default=DEFAULT_DST)
    ap.add_argument("--force", action="store_true", help="rebuild even if dst exists")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    with zipfile.ZipFile(args.zip) as src:
        members = [i for i in src.infolist() if i.filename.startswith(KEEP) and not i.is_dir()]
        need = sum(i.file_size for i in members) + 200 * len(members)  # payload + headers
        free = shutil.disk_usage(args.dst.parent).free
        log.info("%d members, ~%.2f GB uncompressed; free on %s: %.1f GB",
                 len(members), need / 1e9, args.dst.anchor, free / 1e9)
        if args.dst.exists() and not args.force:
            with zipfile.ZipFile(args.dst) as z:
                if len(z.infolist()) == len(members) + 1:
                    log.info("%s already complete (%d entries); use --force to rebuild", args.dst, len(members) + 1)
                    return
        if free < need + SAFETY_MARGIN:
            raise SystemExit(f"Insufficient disk space: need {(need + SAFETY_MARGIN) / 1e9:.1f} GB, "
                             f"have {free / 1e9:.1f} GB. Aborting.")

        tmp = args.dst.with_suffix(".zip.part")
        counts, sizes = Counter(), Counter()
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as out:
            out.writestr("LICENSE.txt", LICENSE.encode("utf-8"))
            for info in tqdm(members, desc="copy", unit="file", mininterval=2):
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_STORED
                zi.file_size = info.file_size
                with src.open(info) as fi, out.open(zi, "w", force_zip64=info.file_size > 2**31) as fo:
                    shutil.copyfileobj(fi, fo, 1 << 20)
                top = next(k for k in KEEP if info.filename.startswith(k))
                counts[top] += 1
                sizes[top] += info.file_size
        tmp.replace(args.dst)

    for k in KEEP:
        log.info("%-42s files=%6d  %.2f GB", k, counts[k], sizes[k] / 1e9)
    log.info("wrote %s: %.2f GB, %d entries (incl. LICENSE.txt)",
             args.dst, args.dst.stat().st_size / 1e9, sum(counts.values()) + 1)


if __name__ == "__main__":
    main()
