"""Download the two model weights into recognition/weights/ and check their SHA-256.

  recognition/.venv/Scripts/python.exe recognition/weights/fetch_weights.py

Source: the team's experiments repository (public), pinned to one commit, so the bytes cannot change under us.
The weights are not committed here (CLAUDE.md: never commit *.pt).
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

REPO, COMMIT = "Aleenw/capstone-project", "cad7f96d2daa15bbab4da2e2e73b43c5d9b95d7e"
WEIGHTS = {   # file -> (path in the team repo, bytes, sha256)
    "yolo_final_all9.pt": ("vision/weights/yolo_final_all9.pt", 44117657,
                           "0560f9d52620354659aaca0d32a86d361260dc952387aeb6b58878eed3a5309d"),
    "structure_unet_v3_all12.pt": ("vision/weights/structure_unet_v3_all12.pt", 97926603,
                                   "77707b46b1dea77fcb24a8f09b99f7ecb5017a114c0e7e28f18a2b29ee5c5e95"),
}
HERE = Path(__file__).resolve().parent


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    bad = 0
    for name, (src, size, digest) in WEIGHTS.items():
        dst = HERE / name
        if dst.exists() and sha256(dst) == digest:
            print(f"ok      {name}")
            continue
        url = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{src}"
        print(f"fetch   {name} ({size / 1e6:.0f} MB) from {REPO}@{COMMIT[:7]}")
        tmp = dst.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if tmp.stat().st_size != size or sha256(tmp) != digest:
            tmp.unlink()
            print(f"BAD     {name}: size or SHA-256 does not match; nothing kept")
            bad += 1
            continue
        tmp.replace(dst)
        print(f"ok      {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
