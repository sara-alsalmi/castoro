"""Fix 4: GT-free OCR text clean-up applied to takween.json (after symbol_rules, before make_candidate).

1. Bubble join: PaddleOCR reads an instrument bubble's two lines as separate items ('PT' over '1007A').
   Items whose centre lies inside the same instrumentation box are joined top to bottom ('PT 1007A').
2. Re-classification with the pipeline's own classify_text, plus two patterns it misses:
   - line numbers written SIZE-<service>-<number>-SPEC-<spec> (e.g. SIZE-MSS-140089-SPEC-HC-X);
   - drawing references in the title block / continuation flags ('OPEN 100', 'PID 140', 'ES PID 180-1'),
     which the instrument-tag pattern wrongly accepts.
Usage: python text_rules.py <pkg> <in dir with *.takween.json> <out dir>
"""
import json
import re
import sys
from pathlib import Path

LINE_NO_SPEC = re.compile(r"^(SIZE|\d{1,3}\"?)-[A-Z]{1,6}-\d{3,7}-SPEC-[A-Z0-9-]+$")
DRAWING_REF = re.compile(r"^(OPEN\s?\d+|([A-Z]{2,5}\s)?PID[-\s]?\d+(-\d+)?)$")


def inside(box, x, y, pad):
    return box[0] - pad <= x <= box[2] + pad and box[1] - pad <= y <= box[3] + pad


def join_bubbles(text, symbols):
    used, joined = set(), []
    for s in symbols:
        if s["class"] != "instrumentation":
            continue
        b = s["box"]
        pad = 0.1 * max(b[2] - b[0], b[3] - b[1])
        idx = [i for i, t in enumerate(text) if i not in used and t.get("text", "").strip()
               and inside(b, (t["box"][0] + t["box"][2]) / 2, (t["box"][1] + t["box"][3]) / 2, pad)]
        if len(idx) < 2:
            continue
        idx.sort(key=lambda i: ((text[i]["box"][1] + text[i]["box"][3]) / 2, text[i]["box"][0]))
        parts = [text[i]["text"].strip() for i in idx]
        boxes = [text[i]["box"] for i in idx]
        joined.append({"text": " ".join(parts),
                       "box": [min(x[0] for x in boxes), min(x[1] for x in boxes),
                               max(x[2] for x in boxes), max(x[3] for x in boxes)],
                       "confidence": min(float(text[i].get("confidence", 1.0)) for i in idx),
                       "source": "joined_in_bubble", "parts": parts})
        used.update(idx)
    return [t for i, t in enumerate(text) if i not in used] + joined


def classify(t, classify_text):
    s = (t.get("text") or "").strip().upper()
    if LINE_NO_SPEC.match(s):
        return "line_number", {"value": s}
    if DRAWING_REF.match(s):
        return "drawing_reference", {"value": s}
    return classify_text(t.get("text"))


def main(pkg, src, dst):
    sys.path[:0] = [str(Path(pkg)), str(Path(pkg) / "integration")]
    from takween_pipeline import classify_text
    Path(dst).mkdir(parents=True, exist_ok=True)
    for tj in sorted(Path(src).glob("*.takween.json")):
        d = json.loads(tj.read_text())
        text = join_bubbles(d["text"], d["symbols"])
        for t in text:
            t["category"], t["parsed"] = classify(t, classify_text)
        d["text"] = text
        (Path(dst) / tj.name).write_text(json.dumps(d))
        stem = tj.name.split(".")[0]
        pj = Path(src) / f"{stem}.predict.json"
        if pj.exists():
            (Path(dst) / pj.name).write_text(pj.read_text())


if __name__ == "__main__":
    main(*sys.argv[1:4])
