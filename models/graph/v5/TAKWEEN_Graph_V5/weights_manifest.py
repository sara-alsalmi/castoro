"""Known model weights: expected file names, recorded SHA-256 and where to look.

Hashes come from the Castoro/multi-drawing notebook runs (recorded at run time) and were
re-checked for the files in the uploaded bundle '-.zip' on 2026-12-08.
The checkpoint of the CNN junction/crossing classifier is NOT listed: it is not in any project file.
"""
from __future__ import annotations

import glob
import hashlib
from pathlib import Path

WEIGHTS = {
    "yolo": {
        "file": "yolo_final_all9.pt",
        "sha256": "0560f9d52620354659aaca0d32a86d361260dc952387aeb6b58878eed3a5309d",
        "role": "M1 symbol detection (7 classes), YOLO26m fine-tuned",
    },
    "unet": {
        "file": "structure_unet_v3_all12.pt",
        "archive": "structure_unet_v3_all12.pt.zip",   # the .pt is itself a zip; unzip/rename before torch.load
        "sha256": "77707b46b1dea77fcb24a8f09b99f7ecb5017a114c0e7e28f18a2b29ee5c5e95",
        "role": "M2 structure U-Net v3 (lines, points, symbols heads)",
    },
    "vgg16": {
        "file": "best_vgg16.keras",
        "sha256": "269d39caa1a507ee2cb23f1c7126465424f6ce754600f2be8da4adde32ffdcfe",
        "role": "VGG16 crop classifier, 10 classes incl. connector and crossing (substitute for the junction CNN)",
    },
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def locate(name, roots=("/kaggle/input", "/kaggle/working", "/home/claude")):
    """Find the weight file (or its archive) under the given roots. Returns a path or None."""
    spec = WEIGHTS[name]
    for pattern in (spec["file"], spec.get("archive", "")):
        if not pattern:
            continue
        for root in roots:
            hits = glob.glob(f"{root}/**/{pattern}", recursive=True)
            if hits:
                return Path(hits[0])
    return None


def verify(name, path):
    """Return a status dict. A file whose hash differs from the recorded hash is a FAIL, not a warning."""
    spec = WEIGHTS[name]
    p = Path(path)
    if not p.exists():
        return {"name": name, "status": "MISSING", "path": str(path), "role": spec["role"]}
    digest = sha256(p)
    ok = digest == spec["sha256"]
    return {"name": name, "status": "OK" if ok else "HASH_MISMATCH", "path": str(p),
            "sha256": digest, "recorded_sha256": spec["sha256"], "role": spec["role"]}


def materialize(name, dst_dir, roots=("/kaggle/input", "/kaggle/working", "/home/claude")):
    """Locate, hash-verify and copy a weight to dst_dir under its expected file name.

    The U-Net archive is a PyTorch serialization zip (contains a data.pkl member) and is copied byte for
    byte under the .pt name; it is NOT unzipped. Returns (path or None, status).
    """
    import shutil
    import zipfile
    from pathlib import Path
    spec = WEIGHTS[name]
    src = locate(name, roots)
    if src is None:
        return None, "MISSING"
    src = Path(src)
    if sha256(src) != spec["sha256"]:
        return None, "HASH_MISMATCH"
    dst = Path(dst_dir) / spec["file"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix == ".zip" and spec.get("archive"):
        with zipfile.ZipFile(src) as z:
            if not any(n.endswith("data.pkl") for n in z.namelist()):
                return None, "NOT_TORCH_ARCHIVE"
    shutil.copyfile(src, dst)
    return dst, "OK"
