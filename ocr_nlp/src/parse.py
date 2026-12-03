"""Rule-based parsing of P&ID text: ISA-5.1 instrument tags and line numbers.

Instrument tag  'TE 4089A', 'TCV 1402', 'PSV 1404', 'FIC-203', 'PIT XXX'
  -> {letters, number, suffix, variable, modifier, function, functions}
Line number     'SIZE-MSS-140076-SPEC-HC-X', '6"-CW-1001-A1'
  -> {size_in, size_m, service, number, spec}
Everything else -> category "other".
"""
from __future__ import annotations

import re

# ISA-5.1 first letters (measured / initiating variable)
FIRST = {
    "A": "analysis", "B": "burner/combustion", "C": "user's choice", "D": "user's choice",
    "E": "voltage", "F": "flow", "G": "user's choice", "H": "hand", "I": "current",
    "J": "power", "K": "time/schedule", "L": "level", "M": "user's choice (motor)",
    "N": "user's choice", "O": "user's choice", "P": "pressure", "Q": "quantity",
    "R": "radiation", "S": "speed/frequency", "T": "temperature", "U": "multivariable",
    "V": "vibration", "W": "weight/force", "X": "unclassified", "Y": "event/state",
    "Z": "position",
}
# variable modifiers that may follow the first letter
MODIFIERS = {"D": "differential", "F": "ratio", "Q": "integrate/totalize", "J": "scan", "K": "rate of change"}
# succeeding letters (readout / output functions); multi-letter matched first
FUNCTIONS = {
    "SV": "safety valve", "CV": "control valve", "E": "element", "T": "transmitter",
    "I": "indicator", "C": "controller", "V": "valve", "R": "recorder", "S": "switch",
    "A": "alarm", "G": "glass/gauge", "H": "high", "L": "low/light", "Y": "relay/compute",
    "K": "control station", "O": "orifice", "P": "test point", "Q": "totalizer", "W": "well",
    "Z": "final element/actuator", "M": "momentary", "B": "user's choice", "U": "multifunction",
    "X": "unclassified", "N": "user's choice",
}
# common non-ISA valve-operator prefixes found on P&IDs (take precedence over letter parsing)
EXCEPTIONS = {
    "MOV": ("motor", "operated valve"), "AOV": ("air", "operated valve"),
    "SOV": ("solenoid", "operated valve"), "HOV": ("hydraulic", "operated valve"),
}
# placeholders used in OPEN100 ('XXX', 'SIZE', 'SPEC')
_NUM = r"(?P<number>\d{1,6}|X{2,5})"
TAG_RE = re.compile(rf"^(?P<letters>[A-Z]{{2,5}})\s*[-\s]?\s*{_NUM}(?P<suffix>[A-Z]{{0,2}})$")
TAG_SPLIT_RE = re.compile(rf"^(?P<letters>[A-Z]{{2,5}})$")  # letters only (number on next text line)
LINE_RE = re.compile(
    r"^(?P<size>SIZE|\d{1,2}(?:[./]\d{1,2})?(?:\s?\d/\d)?)\s*(?:\"|''|IN)?\s*-\s*"
    r"(?P<service>[A-Z]{1,6})\s*-?\s*(?P<number>\d{3,7}[A-Z]?)\s*-\s*(?P<spec>[A-Z0-9][A-Z0-9\-]*)$")


def normalize(text: str) -> str:
    t = text.strip().upper()
    t = t.replace("“", '"').replace("”", '"').replace("″", '"')
    for dash in ("–", "—", "−", "‐", "‒"):
        t = t.replace(dash, "-")
    t = re.sub(r"\s*-\s*", "-", t)
    return re.sub(r"\s+", " ", t)


def _fix_digits(s: str) -> str:
    """OCR confusions inside numeric fields."""
    return s.translate(str.maketrans({"O": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8"}))


def parse_isa_letters(letters: str) -> dict | None:
    if letters in EXCEPTIONS:
        v, f = EXCEPTIONS[letters]
        return {"variable": v, "modifier": None, "function": f, "functions": [f], "non_isa": True}
    if not letters or letters[0] not in FIRST:
        return None
    variable = FIRST[letters[0]]
    rest, modifier = letters[1:], None
    # a modifier only if the remainder still has a function (e.g. PDI, PDIT); 'PSV' -> SV function
    if len(rest) >= 2 and rest[0] in MODIFIERS and not rest.startswith("SV"):
        modifier, rest = MODIFIERS[rest[0]], rest[1:]
    funcs, i = [], 0
    while i < len(rest):
        two = rest[i:i + 2]
        if two in FUNCTIONS and len(two) == 2:
            funcs.append(FUNCTIONS[two]); i += 2
        elif rest[i] in FUNCTIONS:
            funcs.append(FUNCTIONS[rest[i]]); i += 1
        else:
            return None
    if not funcs:
        return None
    return {"variable": variable, "modifier": modifier, "function": " ".join(funcs), "functions": funcs}


def parse_tag(text: str) -> dict | None:
    t = normalize(text)
    m = TAG_RE.match(t)
    if not m:
        # tolerate OCR digit confusions: 'TE 4O89A'
        m2 = re.match(r"^(?P<letters>[A-Z]{2,5})[\s-](?P<rest>[0-9A-Z]{2,8})$", t)
        if not m2:
            return None
        body = re.match(r"^(?P<num>[0-9ODILSB]{2,6})(?P<suffix>[A-Z]{0,2})$", m2["rest"])
        if not body or not any(ch.isdigit() for ch in body["num"]):
            return None
        letters, number, suffix = m2["letters"], _fix_digits(body["num"]), body["suffix"]
    else:
        letters, number, suffix = m["letters"], m["number"], m["suffix"]
    isa = parse_isa_letters(letters)
    if isa is None:
        return None
    return {"letters": letters, "number": None if number.startswith("X") else number,
            "suffix": suffix or None, **isa}


def parse_line_number(text: str) -> dict | None:
    t = normalize(text).replace(" ", "")
    m = LINE_RE.match(t)
    if not m:
        return None
    size = m["size"]
    size_in = None
    if size != "SIZE":
        try:
            if "/" in size and "." not in size:
                whole, _, frac = size.partition(" ") if " " in size else ("0", "", size)
                n, d = frac.split("/")
                size_in = float(whole) + float(n) / float(d)
            else:
                size_in = float(size)
        except ValueError:
            size_in = None
    return {"size_in": size_in, "size_m": round(size_in * 0.0254, 4) if size_in is not None else None,
            "service": m["service"], "number": m["number"], "spec": m["spec"]}


_LETTERS_ONLY = re.compile(r"^[A-Z]{2,5}$")
_NUMBER_ONLY = re.compile(r"^(\d{2,6}|X{2,5})[A-Z]{0,2}$")


def merge_stacked_tags(items: list[dict]) -> list[dict]:
    """Instrument bubbles hold the tag on two lines ('TCV' over '1408'): merge a letters-only
    text with the number-only text directly below it into one item ('TCV 1408')."""
    used: set[int] = set()
    out: list[dict] = []
    nums = [j for j, it in enumerate(items) if _NUMBER_ONLY.match(normalize(it["text"]))]
    for i, it in enumerate(items):
        t = normalize(it["text"])
        if i in used or not _LETTERS_ONLY.match(t) or parse_isa_letters(t) is None:
            continue
        x1, y1, x2, y2 = it["box"]
        h, cx = y2 - y1, (x1 + x2) / 2
        best = None
        for j in nums:
            if j in used:
                continue
            b = items[j]["box"]
            dy = (b[1] + b[3]) / 2 - (y1 + y2) / 2
            dx = abs((b[0] + b[2]) / 2 - cx)
            if 0 < dy <= 2.5 * h and dx <= 0.6 * max(x2 - x1, b[2] - b[0]) and (best is None or dy < best[0]):
                best = (dy, j)
        if best:
            j = best[1]
            b = items[j]["box"]
            box = [min(x1, b[0]), min(y1, b[1]), max(x2, b[2]), max(y2, b[3])]
            out.append({**it, "text": f"{t} {normalize(items[j]['text'])}", "box": box,
                        "poly": [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
                        "confidence": min(it["confidence"], items[j]["confidence"]),
                        "merged_from": [it["text"], items[j]["text"]]})
            used.update({i, j})
    return out + [it for k, it in enumerate(items) if k not in used]


def classify(text: str) -> tuple[str, dict | None]:
    """-> ('line_number' | 'instrument_tag' | 'other', parsed dict or None)."""
    ln = parse_line_number(text)
    if ln:
        return "line_number", ln
    tag = parse_tag(text)
    if tag:
        return "instrument_tag", tag
    return "other", None


if __name__ == "__main__":
    for s in ["TE 4089A", "TCV 1402", "PSV 1404", "FIC-203", "PIT XXX", "PDIT 101", "MOV 1211",
              "SIZE-MSS-140076-SPEC-HC-X", '6"-CW-1001-A1', "SIZE-CVCS111031-SPEC-HC-X",
              "LUBE OIL COOLER", "FWS-PU-170A", "N1", "18\""]:
        print(f"{s!r:32} -> {classify(s)}")
