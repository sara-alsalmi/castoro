"""Fix 3: GT-free symbol clean-up applied to takween.json before make_candidate.
- tank fragments: a large tank cut by tile borders is detected as several boxes; same-class boxes whose
  overlap covers >= 50 % of the smaller box are merged into one (union box, max score);
- low-confidence tank/pump: YOLO's weakest classes (pump AP50 0.17 in CV). Below MIN_CONF they are
  relabelled with mode (general | drop), flagged needs_review, and the original class is kept."""
import json, sys
from pathlib import Path

def inter(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0]); h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)

def area(a):
    return max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])

def merge_fragments(syms, cls="tank", cover=0.5):
    keep = [s for s in syms if s["class"] != cls]
    group = sorted([s for s in syms if s["class"] == cls], key=lambda s: -s["score"])
    merged = []
    for s in group:
        for m in merged:
            if inter(m["box"], s["box"]) >= cover * min(area(m["box"]), area(s["box"])):
                m["box"] = [min(m["box"][0], s["box"][0]), min(m["box"][1], s["box"][1]),
                            max(m["box"][2], s["box"][2]), max(m["box"][3], s["box"][3])]
                m["merged_fragments"] = m.get("merged_fragments", 1) + 1
                break
        else:
            merged.append(dict(s))
    return keep + merged

def apply(doc, min_conf=0.5, mode="general", classes=("tank", "pump"), merge=True):
    syms = doc["symbols"]
    if merge:
        syms = merge_fragments(syms)
    out = []
    for s in syms:
        if s["class"] in classes and s["score"] < min_conf and not s.get("class_source", "").startswith(("pump_fix:ocr_tag", "review:unique_tank_tag")):
            if mode == "drop":
                continue
            s = dict(s, class_before_rule=s["class"], **{"class": "general"}, class_source="rule:low_conf_" + s["class"], needs_review=True)
        out.append(s)
    doc = dict(doc, symbols=out)
    return doc

if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    min_conf, mode, merge = float(sys.argv[3]), sys.argv[4], sys.argv[5] == "1"
    dst.mkdir(parents=True, exist_ok=True)
    for tj in src.glob("*.takween.json"):
        d = apply(json.loads(tj.read_text()), min_conf, mode, merge=merge)
        (dst / tj.name).write_text(json.dumps(d))
        stem = tj.name.split(".")[0]
        if (src / f"{stem}.predict.json").exists():
            (dst / f"{stem}.predict.json").write_text((src / f"{stem}.predict.json").read_text())
