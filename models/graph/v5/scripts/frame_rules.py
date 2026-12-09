"""Fix 5: ignore the drawing frame. Every OPEN100 sheet has an outer border with grid numbers; YOLO reads
those marks as symbols and the U-Net reads the border as pipes. GT-free rule: anything inside a band of
FRAC x the sheet's shorter side from the sheet edge is dropped (symbols whose box touches the band,
points inside it, lines with both ends inside it). Dropped items are counted in pipeline.frame_filter.
Usage: python frame_rules.py <in dir *.takween.json> <out dir> [frac]"""
import json, sys
from pathlib import Path

def apply(d, frac=0.03):
    W, H = d["size"]
    band = frac * min(W, H)
    def edge(x, y):
        return min(x, y, W - x, H - y)
    syms = [s for s in d["symbols"] if min(s["box"][0], s["box"][1], W - s["box"][2], H - s["box"][3]) >= band]
    pts = [p for p in d["points"] if edge(*p["xy"]) >= band]
    lines = [l for l in d["lines"] if not (edge(*l["p1"]) < band and edge(*l["p2"]) < band)]
    rep = {"band_px": round(band, 1), "symbols_dropped": len(d["symbols"]) - len(syms),
           "points_dropped": len(d["points"]) - len(pts), "lines_dropped": len(d["lines"]) - len(lines)}
    d = dict(d, symbols=syms, points=pts, lines=lines)
    d["pipeline"] = dict(d.get("pipeline", {}), frame_filter=rep)
    return d, rep

if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    frac = float(sys.argv[3]) if len(sys.argv) > 3 else 0.03
    dst.mkdir(parents=True, exist_ok=True)
    for tj in sorted(src.glob("*.takween.json")):
        d, rep = apply(json.loads(tj.read_text()), frac)
        (dst / tj.name).write_text(json.dumps(d))
        stem = tj.name.split(".")[0]
        if (src / f"{stem}.predict.json").exists():
            (dst / f"{stem}.predict.json").write_text((src / f"{stem}.predict.json").read_text())
        print(stem, rep)
