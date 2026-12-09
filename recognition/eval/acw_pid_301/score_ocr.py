"""Score the saved OCR reading of ACW-PID-301 against the exact text the drawing script placed on it."""
import json, re, sys, runpy, builtins
from pathlib import Path
import numpy as np
from PIL import Image

draw, img_up, text_json, out = map(Path, sys.argv[1:5])
gt = []
# run the drawing script with text() recording what it writes and where
src = draw.read_text(encoding="utf-8").replace("im.save(sys.argv[1])", "im.save(sys.argv[1])  # replay")
g = {"__name__": "replay"}
sys.argv = ["x", str(out / "replay.png")]
code = src.replace('def text(x, y, s, size=17, anchor="la"):\n    d.text(',
                   'def text(x, y, s, size=17, anchor="la"):\n    GT.append((s, d.textbbox((x, y), s, font=F(size), anchor=anchor)))\n    d.text(')
assert code != src
g["GT"] = gt
exec(compile(code, str(draw), "exec"), g)
same = np.array_equal(np.asarray(Image.open(out / "replay.png").convert("L")), np.asarray(Image.open(img_up).convert("L")))

# bubbles: letters above number form one tag (as an engineer types it)
items, used = [], set()
for i, (s, b) in enumerate(gt):
    if i in used: continue
    if re.fullmatch(r"[A-Z]{2,4}", s) and i + 1 < len(gt) and re.fullmatch(r"\d{4,6}", gt[i + 1][0]) and abs((b[0]+b[2])/2 - (gt[i+1][1][0]+gt[i+1][1][2])/2) < 5:
        b2 = gt[i + 1][1]; items.append((f"{s} {gt[i+1][0]}", (min(b[0], b2[0]), b[1], max(b[2], b2[2]), b2[3]), "instrument tag")); used.add(i + 1)
    else:
        items.append((s, b, None))

def group(s, k):
    if k: return k
    if re.fullmatch(r"\d+|[A-H]", s): return "grid label"
    if re.match(r'\d+"-', s): return "line number"
    if re.fullmatch(r"[A-Z]{2,4} \d{4,6}", s): return "instrument tag"
    if re.fullmatch(r"ACW-[A-Z]{2}-\d{3}[A-Z]?", s): return "equipment tag"
    return "notes, data and titles"
gt_items = [dict(text=s, box=b, group=group(s, k)) for s, b, k in items if s.strip()]
pred = json.loads(text_json.read_text(encoding="utf-8"))
key = lambda t: re.sub(r"\s+", "", t.upper().replace("”", '"').replace("″", '"'))

def lev(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1): new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]

def overlap(a, b, pad=6):
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])

taken, rows = set(), []
for gi in gt_items:
    cands = [(p, k) for k, p in enumerate(pred) if k not in taken and overlap(gi["box"], p["box"])]
    exact = [(p, k) for p, k in cands if key(p["text"]) == key(gi["text"])]
    best = exact[0] if exact else (min(cands, key=lambda c: lev(key(c[0]["text"]), key(gi["text"]))) if cands else None)
    if best: taken.add(best[1])
    rows.append(dict(**gi, read=best[0]["text"] if best else "", exact=bool(exact),
                     cer=(lev(key(best[0]["text"]), key(gi["text"])) / max(1, len(key(gi["text"])))) if best else 1.0))
extra = [p["text"] for k, p in enumerate(pred) if k not in taken]

res = {"drawing": "ACW-PID-301 (2990 x 1990 px, drawn by the team in the OPEN100 style)",
       "ground_truth": "every text the drawing script placed, with its box; instrument bubbles joined as one tag",
       "replayed_image_identical_to_upload": same,
       "matching": "a placed text counts as read when an OCR box overlapping it has the same characters (case and spaces ignored)",
       "groups": {}}
for name in ["all"] + sorted({r["group"] for r in rows}):
    rs = [r for r in rows if name == "all" or r["group"] == name]
    res["groups"][name] = dict(placed=len(rs), read_exactly=sum(r["exact"] for r in rs),
                               recall=round(sum(r["exact"] for r in rs) / len(rs), 3),
                               mean_cer=round(float(np.mean([min(1, r["cer"]) for r in rs])), 3))
res["ocr_boxes"] = len(pred)
res["ocr_boxes_not_matching_a_placed_text"] = extra
res["precision_all"] = round(sum(r["exact"] for r in rows) / len(pred), 3)
res["misses"] = [dict(text=r["text"], group=r["group"], read=r["read"]) for r in rows if not r["exact"]]
(out / "ocr_eval.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k != "misses"}, ensure_ascii=False, indent=1))
print("MISSES"); [print(" ", m) for m in res["misses"]]
