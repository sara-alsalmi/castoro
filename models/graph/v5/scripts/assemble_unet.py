"""Fix 1: build candidates from the U-Net's own lines and points (takween.json), skipping the
Graph Reconstruction layer that drops crossings and shatters lines. Same make_candidate() as V5,
called without reconstruction features, so repair and schema checks are unchanged. No ground truth."""
import json, sys
from pathlib import Path
pkg, src, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path[:0] = [str(pkg), str(pkg / "integration")]
import generate_candidate as G
out.mkdir(parents=True, exist_ok=True)
for tj in sorted(src.glob("*.takween.json"), key=lambda p: int(p.name.split(".")[0])):
    stem = tj.name.split(".")[0]
    prov = json.loads((src / f"{stem}.predict.json").read_text()) if (src / f"{stem}.predict.json").exists() else {}
    prov = dict(prov, assembly="unet_lines_points_no_reconstruction", takween_json=tj.name)
    p = G.make_candidate(tj, out, prov)
    print(stem, "->", p.name)
