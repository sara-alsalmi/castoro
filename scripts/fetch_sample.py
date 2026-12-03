"""Extract a small, reproducible local sample of PID2Graph.

Reads members directly from the full zip (local file via --zip, or HTTP range
requests via --remote) without extracting the whole archive. Writes into
data/ keeping the original folder structure (data/PID2Graph/...).
Idempotent: members already present with the correct size are skipped.

Usage:
    python scripts/fetch_sample.py [--zip C:/Users/.../PID2Graph.zip] [--remote] [--out data]
"""
from __future__ import annotations

import argparse
import logging
import random
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath

from tqdm import tqdm

URL = "https://zenodo.org/records/14803338/files/PID2Graph.zip?download=1"
DEFAULT_ZIP = Path.home() / "Downloads" / "PID2Graph.zip"
ROOT = "PID2Graph"
COMPLETE_OPEN100 = f"{ROOT}/Complete/PID2Graph OPEN100/"
PATCHED = {
    "synth": f"{ROOT}/Patched/PID2Graph Synthetic/",
    "dpid": f"{ROOT}/Patched/Dataset PID/",
    "open100": f"{ROOT}/Patched/PID2Graph OPEN100/",
}

log = logging.getLogger("fetch_sample")


def group_tiles(names: list[str], prefix: str) -> dict[str, list[str]]:
    """Map diagram_id -> sorted tile stems ('<prefix><diag>/<patch>') having png+graphml."""
    files = set(names)
    tiles: dict[str, list[str]] = defaultdict(list)
    for n in names:
        if not (n.startswith(prefix) and n.endswith(".png")):
            continue
        stem = n[:-4]
        if f"{stem}.graphml" in files:
            tiles[PurePosixPath(n[len(prefix):]).parts[0]].append(stem)
    return {d: sorted(v) for d, v in tiles.items()}


def sample_tiles(tiles: dict[str, list[str]], n_tiles: int, n_diagrams: int,
                 rng: random.Random) -> list[str]:
    """Pick n_tiles spread round-robin over n_diagrams random diagrams, reproducibly."""
    diags = sorted(tiles, key=lambda d: (len(d), d))
    chosen = rng.sample(diags, min(n_diagrams, len(diags)))
    pools = {d: rng.sample(tiles[d], len(tiles[d])) for d in chosen}
    out: list[str] = []
    while len(out) < n_tiles and any(pools.values()):
        for d in chosen:
            if pools[d] and len(out) < n_tiles:
                out.append(pools[d].pop())
    return sorted(out)


def tile_members(stems: list[str], files: set[str]) -> list[str]:
    """png + graphml per tile, plus the per-diagram '<diag>/<diag>_xy_shifts.npy' (tile offsets)."""
    out = [s + e for s in stems for e in (".png", ".graphml") if s + e in files]
    diag_dirs = sorted({s.rsplit("/", 1)[0] for s in stems})
    shifts = [f"{d}/{d.rsplit('/', 1)[1]}_xy_shifts.npy" for d in diag_dirs]
    return out + [m for m in shifts if m in files]


def open_archive(zip_path: Path, remote: bool) -> zipfile.ZipFile:
    if remote:
        from remotezip import RemoteZip
        return RemoteZip(URL)
    if not zip_path.exists():
        raise SystemExit(f"zip not found: {zip_path} (pass --zip or --remote)")
    return zipfile.ZipFile(zip_path)


def extract(z: zipfile.ZipFile, members: list[str], out_dir: Path) -> tuple[int, int]:
    """Extract members, skipping files already present with the right size."""
    fetched = skipped = 0
    for m in tqdm(members, desc="extract", unit="file"):
        info = z.getinfo(m)
        dst = out_dir / Path(*PurePosixPath(m).parts)
        if dst.exists() and dst.stat().st_size == info.file_size:
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(dst.suffix + ".part")
        with z.open(info) as src, open(tmp, "wb") as f:
            shutil.copyfileobj(src, f)
        tmp.replace(dst)
        fetched += 1
    return fetched, skipped


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", type=Path, default=DEFAULT_ZIP)
    ap.add_argument("--remote", action="store_true", help="read from Zenodo via remotezip")
    ap.add_argument("--out", type=Path, default=Path("data"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--synth-tiles", type=int, default=200)
    ap.add_argument("--synth-diagrams", type=int, default=20)
    ap.add_argument("--dpid-tiles", type=int, default=100)
    ap.add_argument("--dpid-diagrams", type=int, default=10)
    ap.add_argument("--open100-tiles", type=int, default=50)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    with open_archive(args.zip, args.remote) as z:
        names = z.namelist()
        files = set(names)
        complete = sorted(n for n in names if n.startswith(COMPLETE_OPEN100) and not n.endswith("/"))
        # Each subset uses its own RNG so adding a subset never changes another's selection.
        plan = {
            "synth": (args.synth_tiles, args.synth_diagrams),
            "dpid": (args.dpid_tiles, args.dpid_diagrams),
            "open100": (args.open100_tiles, None),
        }
        members = list(complete)
        for key, (n_tiles, n_diags) in plan.items():
            tiles = group_tiles(names, PATCHED[key])
            sel = sample_tiles(tiles, n_tiles, n_diags or len(tiles), random.Random(args.seed))
            members += tile_members(sel, files)
            log.info("%-8s tiles=%d from %d diagrams", key, len(sel),
                     len({s.rsplit('/', 2)[-2] for s in sel}))
        total = sum(z.getinfo(m).file_size for m in members)
        log.info("complete OPEN100 files=%d | %d members, %.1f MB", len(complete), len(members), total / 1e6)
        if total > 1e9:
            raise SystemExit("Sample exceeds 1 GB; aborting.")
        fetched, skipped = extract(z, members, args.out)
    log.info("done: fetched=%d skipped(existing)=%d -> %s", fetched, skipped, args.out / ROOT)


if __name__ == "__main__":
    main()
