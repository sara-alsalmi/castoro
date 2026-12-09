"""What a piece of drawing text means: one rule-based classifier, no model.

Ported from the team's OCR v7 notebook (Aleenw/capstone-project, ocr/ver7-ocr.ipynb): ISA-5.1 tags, line numbers,
equipment tags, set points, valve states, physical values with SI conversion, layered v5 -> v6 -> v7 into one pass.
Added here (gaps found on OPEN100/7 and on the CW-ENG-0042 test drawing):
  - line specs written as 'DN125 PVC PN10' (size, material, pressure class) -> line_spec
  - off-page references: 'ACW PID 210-2 (F-1)', 'WTS PID 160-1', 'TBS-240-1' -> drawing_reference
  - drawing numbers such as 'CW-ENG-0042' are not equipment -> drawing_metadata
  - STR (strainer) and a few common equipment codes
Every category except the exact tag/line/equipment patterns carries review=True: the engineer confirms it.

  classify("P-201A") -> ("equipment_tag", {...})
"""
from __future__ import annotations

import re

# ----------------------------------------------------------------- normalise
def normalize(text: str) -> str:
    t = str(text).strip().upper()
    for a, b in (("“", '"'), ("”", '"'), ("″", '"'), ("³", "3"), ("²", "2"), ("º", "°")):
        t = t.replace(a, b)
    for dash in ("–", "—", "−", "‐", "‒"):
        t = t.replace(dash, "-")
    t = re.sub(r"\s*-\s*", "-", t)
    return re.sub(r"\s+", " ", t)


def _fix_digits(s: str) -> str:
    return s.translate(str.maketrans({"O": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8"}))


# ----------------------------------------------------------------- ISA-5.1 instrument tags
FIRST = {"A": "analysis", "B": "burner/combustion", "C": "user's choice", "D": "user's choice", "E": "voltage",
         "F": "flow", "G": "user's choice", "H": "hand", "I": "current", "J": "power", "K": "time/schedule",
         "L": "level", "M": "user's choice (motor)", "N": "user's choice", "O": "user's choice", "P": "pressure",
         "Q": "quantity", "R": "radiation", "S": "speed/frequency", "T": "temperature", "U": "multivariable",
         "V": "vibration", "W": "weight/force", "X": "unclassified", "Y": "event/state", "Z": "position"}
MODIFIERS = {"D": "differential", "F": "ratio", "Q": "integrate/totalize", "J": "scan", "K": "rate of change"}
FUNCTIONS = {"SV": "safety valve", "CV": "control valve", "E": "element", "T": "transmitter", "I": "indicator",
             "C": "controller", "V": "valve", "R": "recorder", "S": "switch", "A": "alarm", "G": "glass/gauge",
             "H": "high", "L": "low/light", "Y": "relay/compute", "K": "control station", "O": "orifice",
             "P": "test point", "Q": "totalizer", "W": "well", "Z": "final element/actuator", "M": "momentary",
             "B": "user's choice", "U": "multifunction", "X": "unclassified", "N": "user's choice"}
EXCEPTIONS = {"MOV": ("motor", "operated valve"), "AOV": ("air", "operated valve"),
              "SOV": ("solenoid", "operated valve"), "HOV": ("hydraulic", "operated valve")}
_NUM = r"(?P<number>\d{1,6}|X{2,5})"
TAG_RE = re.compile(rf"^(?P<letters>[A-Z]{{2,5}})\s*[-\s]?\s*{_NUM}(?P<suffix>[A-Z]{{0,2}})$")
NOT_TAGS = {"OPEN", "DIV", "REV", "PID", "SHEET", "NOTE", "DWG", "SIZE", "SPEC", "DN", "PN", "NPS", "SCH"}


def parse_isa_letters(letters: str) -> dict | None:
    if letters in EXCEPTIONS:
        v, f = EXCEPTIONS[letters]
        return {"variable": v, "modifier": None, "function": f, "functions": [f], "non_isa": True}
    if not letters or letters[0] not in FIRST:
        return None
    variable, rest, modifier = FIRST[letters[0]], letters[1:], None
    if len(rest) >= 2 and rest[0] in MODIFIERS and not rest.startswith("SV"):
        modifier, rest = MODIFIERS[rest[0]], rest[1:]
    funcs, i = [], 0
    while i < len(rest):
        two = rest[i:i + 2]
        if len(two) == 2 and two in FUNCTIONS:
            funcs.append(FUNCTIONS[two])
            i += 2
        elif rest[i] in FUNCTIONS:
            funcs.append(FUNCTIONS[rest[i]])
            i += 1
        else:
            return None
    if not funcs:
        return None
    return {"variable": variable, "modifier": modifier, "function": " ".join(funcs), "functions": funcs}


def parse_tag(text: str) -> dict | None:
    t = normalize(text)
    m = TAG_RE.match(t)
    if m:
        letters, number, suffix = m["letters"], m["number"], m["suffix"]
    else:                                   # tolerate OCR digit confusions: 'TE 4O89A'
        m2 = re.match(r"^(?P<letters>[A-Z]{2,5})[\s-](?P<rest>[0-9A-Z]{2,8})$", t)
        body = m2 and re.match(r"^(?P<num>[0-9ODILSB]{2,6})(?P<suffix>[A-Z]{0,2})$", m2["rest"])
        if not body or not any(ch.isdigit() for ch in body["num"]):
            return None
        letters, number, suffix = m2["letters"], _fix_digits(body["num"]), body["suffix"]
    if letters in NOT_TAGS or set(letters) == {"X"}:
        return None
    isa = parse_isa_letters(letters)
    if isa is None:
        return None
    placeholder = number.startswith("X")
    return {"letters": letters, "number": None if placeholder else number, "suffix": suffix or None, **isa,
            "review": placeholder}


# ----------------------------------------------------------------- line numbers
LINE_RE = re.compile(r"^(?P<size>SIZE|SPEC|\d{1,2}(?:[./]\d{1,2})?(?:\s?\d/\d)?)\s*(?:\"|''|IN)?\s*-\s*"
                     r"(?P<service>[A-Z]{1,6})\s*-?\s*(?P<number>\d{3}[A-Z]\d{3,4}|\d{3,7}[A-Z]?)\s*-\s*"
                     r"(?P<spec>[A-Z0-9][A-Z0-9\-]*)$")
SERVICES = {   # service code -> (meaning, phase); team v7 list
    "CW": ("cooling water", "liquid"), "CWS": ("cooling water supply", "liquid"),
    "CWR": ("cooling water return", "liquid"), "ACW": ("auxiliary cooling water", "liquid"),
    "SW": ("sea water", "liquid"), "FW": ("fire water", "liquid"), "FWS": ("feedwater system", "liquid"),
    "BFW": ("boiler feed water", "liquid"), "DW": ("demineralised water", "liquid"),
    "PW": ("process water", "liquid"), "RW": ("raw water", "liquid"), "CHS": ("chilled water supply", "liquid"),
    "CHR": ("chilled water return", "liquid"), "CO": ("condensate", "liquid"), "CD": ("condensate", "liquid"),
    "LO": ("lube oil", "liquid"), "HO": ("hot oil", "liquid"), "FO": ("fuel oil", "liquid"),
    "CH": ("chemical", "liquid"), "ST": ("steam", "gas"), "LS": ("low-pressure steam", "gas"),
    "MS": ("medium-pressure steam", "gas"), "HS": ("high-pressure steam", "gas"),
    "LPS": ("low-pressure steam", "gas"), "MPS": ("medium-pressure steam", "gas"),
    "HPS": ("high-pressure steam", "gas"), "MSS": ("main steam system", "gas"), "IA": ("instrument air", "gas"),
    "PA": ("plant air", "gas"), "N": ("nitrogen", "gas"), "N2": ("nitrogen", "gas"), "FG": ("fuel gas", "gas"),
    "NG": ("natural gas", "gas"), "H2": ("hydrogen", "gas"), "VT": ("vent", "gas"), "FL": ("flare", "gas"),
    "DR": ("drain", "liquid"), "BD": ("blowdown", "liquid"), "P": ("process", None),
    "PL": ("process liquid", "liquid"), "PG": ("process gas", "gas"),
}


def _inches(size: str) -> float | None:
    try:
        if "/" in size and "." not in size:
            whole, frac = size.split(" ", 1) if " " in size else ("0", size)
            n, d = frac.split("/")
            return float(whole) + float(n) / float(d)
        return float(size)
    except ValueError:
        return None


def parse_line_number(text: str) -> dict | None:
    m = LINE_RE.match(normalize(text).replace(" ", ""))
    if not m:
        return None
    size_in = None if m["size"] in ("SIZE", "SPEC") else _inches(m["size"])
    meaning, phase = SERVICES.get(m["service"], (None, None))
    return {"size_in": size_in, "size_m": round(size_in * 0.0254, 4) if size_in is not None else None,
            "service": m["service"], "service_meaning": meaning, "phase": phase, "number": m["number"],
            "spec": m["spec"], "size_placeholder": m["size"] in ("SIZE", "SPEC")}


# line spec written in words: 'DN125 PVC PN10', 'DN50 SS316 PN16', '6" CS CLASS 150'
MATERIALS = {"PVC": "PVC", "UPVC": "uPVC", "CPVC": "CPVC", "HDPE": "HDPE", "SS316": "stainless steel 316",
             "SS316L": "stainless steel 316L", "SS304": "stainless steel 304", "SS304L": "stainless steel 304L",
             "CS": "carbon steel", "DI": "ductile iron", "CI": "cast iron", "GRP": "glass-reinforced plastic"}
_MAT = "|".join(sorted(MATERIALS, key=len, reverse=True))
LINE_SPEC_RE = re.compile(rf"^(?:DN\s*(?P<dn>\d{{2,4}})|(?P<inch>\d{{1,2}}(?:\s?\d/\d)?)\s*(?:\"|IN))"
                          rf"(?:\s+(?P<mat>{_MAT}))?(?:\s+(?:PN\s*(?P<pn>\d{{1,3}})|CLASS\s*(?P<cls>\d{{3,4}})))?$")


def parse_line_spec(text: str) -> dict | None:
    t = normalize(text).replace("SS 316", "SS316").replace("SS 304", "SS304")
    m = LINE_SPEC_RE.match(t)
    if not m or not (m["mat"] or m["pn"] or m["cls"]):
        return None                         # a bare size is a pipe_size, below
    return {"nominal_dn": int(m["dn"]) if m["dn"] else None, "size_in": _inches(m["inch"]) if m["inch"] else None,
            "material_code": m["mat"], "material": MATERIALS.get(m["mat"]) if m["mat"] else None,
            "pn": int(m["pn"]) if m["pn"] else None, "asme_class": int(m["cls"]) if m["cls"] else None,
            "review": True}


# ----------------------------------------------------------------- equipment tags
EQUIP = {"P": "pump", "PU": "pump", "PMP": "pump", "C": "compressor", "K": "compressor", "CP": "compressor",
         "B": "blower", "BL": "blower", "FN": "fan", "V": "vessel", "VE": "vessel", "D": "drum", "DR": "drum",
         "T": "tank", "TK": "tank", "TW": "tower", "CT": "cooling tower", "R": "reactor", "E": "heat exchanger",
         "HE": "heat exchanger", "EX": "heat exchanger", "HX": "heat exchanger", "CN": "condenser", "H": "heater",
         "F": "furnace", "FL": "filter", "S": "separator", "SP": "separator", "M": "mixer", "MX": "mixer",
         "AG": "agitator", "J": "ejector", "EJ": "ejector", "CH": "chiller", "TU": "turbine", "G": "generator",
         "XR": "reactor", "SG": "steam generator", "HTR": "heater", "VCT": "volume control tank",
         "AC": "accumulator", "SX": "heat exchanger", "AXC": "heat exchanger", "XSS": "separator",
         "AN": "ion exchanger", "STR": "strainer", "FLT": "filter", "BLR": "boiler", "CMP": "compressor"}
NOT_EQUIP = {"ENG", "DWG", "DOC", "PID", "SHT", "REV", "FIG", "REF", "SPEC", "SIZE"}   # document codes
EQUIP_RE = re.compile(r"^(?:(?P<area>[A-Z0-9]{1,5})-)?(?P<code>[A-Z]{1,3})[-\s](?P<number>\d{2,5})"
                      r"(?P<suffix>[A-Z](?:/[A-Z])*)?$")


def parse_equipment(text: str) -> dict | None:
    m = EQUIP_RE.match(normalize(text))
    if not m or m["area"] in ("SIZE", "SPEC") or m["code"] in NOT_EQUIP:
        return None
    if m["code"] not in EQUIP and not (m["area"] and len(m["code"]) >= 2):   # AREA-CODE-NNN, unknown code
        return None
    trains = m["suffix"].split("/") if m["suffix"] else []
    return {"area": m["area"], "code": m["code"], "equipment_type": EQUIP.get(m["code"], "unknown"),
            "number": m["number"], "trains": trains, "n_units": max(1, len(trains)),
            "review": m["code"] not in EQUIP}


# ----------------------------------------------------------------- drawing references and metadata
DREF_RES = [
    re.compile(r"^(?P<system>[A-Z]{2,4}) PID (?P<number>\d{2,4}(?:-\d{1,2})?)(?: ?\((?P<grid>[A-Z]-?\d{1,2})\))?$"),
    re.compile(r"^(?P<system>[A-Z]{2,4})-(?P<number>\d{3}-\d{1,2})$"),               # 'TBS-240-1'
]
DOCNO_RE = re.compile(r"^[A-Z]{1,4}-(?:ENG|DWG|DOC|PID)-\d{2,6}(?:-[A-Z0-9]{1,4})?$")


def parse_drawing_reference(text: str) -> dict | None:
    t = normalize(text)
    for rx in DREF_RES:
        m = rx.match(t)
        if m:
            d = m.groupdict()
            return {"system": d["system"], "drawing": d["number"], "grid": d.get("grid"),
                    "service_meaning": SERVICES.get(d["system"], (None,))[0]}
    return None


# ----------------------------------------------------------------- physical values (SI conversion)
UNITS = {   # unit -> (quantity, factor to SI-ish, SI unit); 'F' = Fahrenheit offset
    "BARG": ("pressure (gauge)", 100.0, "kPa(g)"), "BAR(G)": ("pressure (gauge)", 100.0, "kPa(g)"),
    "BARA": ("pressure (absolute)", 100.0, "kPa(a)"), "BAR": ("pressure", 100.0, "kPa"),
    "MBAR": ("pressure", 0.1, "kPa"), "KPAG": ("pressure (gauge)", 1.0, "kPa(g)"), "KPA": ("pressure", 1.0, "kPa"),
    "MPAG": ("pressure (gauge)", 1000.0, "kPa(g)"), "MPA": ("pressure", 1000.0, "kPa"),
    "PSIG": ("pressure (gauge)", 6.894757, "kPa(g)"), "PSIA": ("pressure (absolute)", 6.894757, "kPa(a)"),
    "PSI": ("pressure", 6.894757, "kPa"), "KG/CM2G": ("pressure (gauge)", 98.0665, "kPa(g)"),
    "KG/CM2": ("pressure", 98.0665, "kPa"), "M3/HR": ("volumetric flow", 1 / 3600, "m3/s"),
    "M3/H": ("volumetric flow", 1 / 3600, "m3/s"), "NM3/H": ("volumetric flow (normal)", 1 / 3600, "Nm3/s"),
    "GPM": ("volumetric flow", 6.30902e-5, "m3/s"), "L/MIN": ("volumetric flow", 1 / 60000, "m3/s"),
    "L/S": ("volumetric flow", 1e-3, "m3/s"), "L/H": ("volumetric flow", 1e-3 / 3600, "m3/s"),
    "KG/HR": ("mass flow", 1 / 3600, "kg/s"), "KG/H": ("mass flow", 1 / 3600, "kg/s"),
    "KG/S": ("mass flow", 1.0, "kg/s"), "T/HR": ("mass flow", 1000 / 3600, "kg/s"),
    "T/H": ("mass flow", 1000 / 3600, "kg/s"), "MW": ("power", 1000.0, "kW"), "KW": ("power", 1.0, "kW"),
    "HP": ("power", 0.7457, "kW"), "°C": ("temperature", 1.0, "°C"), "DEGC": ("temperature", 1.0, "°C"),
    "DEG C": ("temperature", 1.0, "°C"), "°F": ("temperature", "F", "°C"),
    "DEGF": ("temperature", "F", "°C"), "DEG F": ("temperature", "F", "°C"),
    "RPM": ("speed", 1.0, "rpm"), "MM": ("length", 0.001, "m"), "CM": ("length", 0.01, "m"),
    "M": ("length", 1.0, "m"), "M3": ("volume", 1.0, "m3"), "L": ("volume", 0.001, "m3"),
    "ML": ("volume", 1e-6, "m3"),
}
_U = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
VALUE_RE = re.compile(rf"(?<![A-Z0-9.])(?P<v>-?\d+(?:[.,]\d+)?)\s*(?P<u>{_U})(?![A-Z0-9/])")
HEAD_RE = re.compile(r"@\s*(?P<v>\d+(?:[.,]\d+)?)\s*M(?![A-Z0-9/])")


def to_si(v: float, u: str) -> dict:
    q, f, su = UNITS[u]
    si = (v - 32) * 5 / 9 if f == "F" else v * f
    return {"quantity": q, "value": v, "unit": u, "si_value": round(si, 6), "si_unit": su}


def parse_values(text: str) -> list[dict]:
    t = normalize(text)
    heads = list(HEAD_RE.finditer(t))
    head_spans = {m.start("v") for m in heads}
    vals = [to_si(float(m["v"].replace(",", ".")), m["u"]) for m in VALUE_RE.finditer(t)
            if not (m["u"] == "M" and m.start("v") in head_spans)]
    vals += [{"quantity": "head", "value": float(m["v"].replace(",", ".")), "unit": "M",
              "si_value": float(m["v"].replace(",", ".")), "si_unit": "m"} for m in heads]
    return vals


SET_RE = re.compile(r"^(?:SET|SP|SET PRESS(?:URE)?|SET PR\.?)\s*[@=:]?\s*(?P<rest>-?\d.*)$")


def parse_setpoint(text: str) -> dict | None:
    m = SET_RE.match(normalize(text))
    vals = parse_values(m["rest"]) if m else []
    return {"setpoint": vals[0]} if vals else None


STATES = {"NO": "normally open", "NC": "normally closed", "LO": "locked open", "LC": "locked closed",
          "CSO": "car-sealed open", "CSC": "car-sealed closed", "FO": "fail open", "FC": "fail closed",
          "FL": "fail last position", "FAO": "fail open", "FAC": "fail closed"}


def parse_state(text: str) -> dict | None:
    t = normalize(text).replace(".", "").replace(" ", "")
    return {"state": t, "meaning": STATES[t]} if t in STATES else None


ROLE_PATTERNS = [
    ("design_pressure", r"DESIGN\s+PRESS(?:URE)?", "pressure"),
    ("operating_pressure", r"(?:OPERATING|OPER)\s+PRESS(?:URE)?", "pressure"),
    ("design_temperature", r"DESIGN\s+TEMP(?:ERATURE)?", "temperature"),
    ("operating_temperature", r"(?:OPERATING|OPER)\s+TEMP(?:ERATURE)?", "temperature"),
    ("pump_head", r"(?:PUMP\s+)?HEAD", "length"),
    ("pipe_length", r"PIPE\s+LENGTH", "length"),
    ("wall_thickness", r"(?:PIPE\s+|WALL\s+)?THICKNESS", "length"),
    ("elevation", r"ELEV(?:ATION)?", "length"),
    ("roughness", r"(?:PIPE\s+)?ROUGHNESS", "length"),
    ("capacity", r"(?:TANK\s+)?CAPACITY", "volume"),
]
SIZE_RE = re.compile(r'^(?:DN\s*\d+|NPS\s*\d+(?:\s+\d/\d|/\d|\.\d+)?|\d+(?:\s+\d/\d|/\d|\.\d+)?\s*(?:"|INCH(?:ES)?|IN))$')
MATERIAL_RE = re.compile(r"^(?:STAINLESS STEEL|CARBON STEEL|DUCTILE IRON|CAST IRON|HDPE|UPVC|CPVC|PVC|"
                         r"SS\s*3(?:04|16)L?|ASTM\s+A\d+[A-Z0-9]*)$")
EQUIP_WORDS = re.compile(r"\b(?:PUMPS?|TANKS?|COOLERS?|HEATERS?|EXCHANGERS?|FILTERS?|STRAINERS?|COMPRESSORS?|"
                         r"VESSELS?|CONDENSERS?|VALVES?)\b")

# categories that carry no attribute for the graph
NON_GRAPH = {"other", "drawing_metadata", "engineering_note", "reference", "partial_tag", "placeholder"}
PHYSICAL = {"pipe_size", "material", "pressure", "temperature", "flow_rate", "physical_value", "capacity", "power",
            "length", "pump_head", "pipe_length", "wall_thickness", "elevation", "roughness"}


def _value_category(v: dict) -> str:
    q = v["quantity"]
    if q.startswith("pressure"):
        return "pressure"
    if "flow" in q:
        return "flow_rate"
    return {"volume": "capacity", "length": "length", "power": "power", "temperature": "temperature"}.get(
        q, "physical_value")


def classify(text: str) -> tuple[str, dict]:
    """text -> (category, parsed). Specific patterns first; anything uncertain has review=True."""
    t = normalize(text)
    if not t:
        return "other", {"review": True}
    if t == "OPEN 100" or re.fullmatch(r"DIV\s*\d+", t) or DOCNO_RE.match(t) or re.match(r"^SHEET \d+ OF \d+$", t):
        return "drawing_metadata", {"text": t}
    if re.fullmatch(r"X+(?:[ -]X+)*", t):
        return "placeholder", {"review": True}
    for cat, fn in (("line_number", parse_line_number), ("line_spec", parse_line_spec),
                    ("drawing_reference", parse_drawing_reference), ("setpoint", parse_setpoint),
                    ("equipment_tag", parse_equipment)):
        p = fn(t)
        if p:
            return cat, p
    size = re.sub(r"^(?:PIPE\s+SIZE|VALVE\s+SIZE|NOMINAL\s+DIAMETER)\s*[:=]?\s*", "", t)
    if SIZE_RE.fullmatch(size):
        m = re.fullmatch(r"DN\s*(\d+)", size)
        return "pipe_size", {"designation": size, "nominal_dn": int(m[1]) if m else None, "review": True}
    mat = re.sub(r"^(?:PIPE\s+)?MATERIAL\s*[:=]?\s*", "", t)
    if MATERIAL_RE.fullmatch(mat):
        return "material", {"material": mat, "review": True}
    for role, pat, q in ROLE_PATTERNS:
        m = re.fullmatch(rf"(?:{pat})\s*[:=]?\s*(.+)", t)
        if m and VALUE_RE.fullmatch(m[1]):
            v = parse_values(m[1])[0]
            if v["quantity"].startswith(q):
                v["role"] = role
                return (q if q in ("pressure", "temperature") else role), {"values": [v], "review": True}
    m = VALUE_RE.fullmatch(t)
    if m:
        v = to_si(float(m["v"].replace(",", ".")), m["u"])
        v["role"] = "unspecified"
        return _value_category(v), {"values": [v], "review": True}
    p = parse_state(t)
    if p:
        return "valve_state", p
    p = parse_tag(t)
    if p:
        return "instrument_tag", p
    vals = parse_values(t)
    if vals:
        cats = {_value_category(v) for v in vals}
        return (cats.pop() if len(cats) == 1 else "physical_value"), {"values": vals, "review": True}
    if re.fullmatch(r"(?:SCH(?:EDULE)?\s*\d+[A-Z]?|CLASS\s*\d+|PN\s*\d+|SPEC(?:-[A-Z0-9]+)+)", t):
        return "specification", {"designation": t, "review": True}
    if re.match(r"^(?:NOTES?\b|TYPICAL\b|DO NOT\b|PROVIDE\b|INSTALL\b)", t):
        return "engineering_note", {"text": t}
    if re.match(r"^(?:SEE|REFER TO|CONTINUED)\b", t):
        return "reference", {"text": t}
    if EQUIP_WORDS.search(t):
        return "equipment_description", {"text": t, "review": True}
    if "SPEC" in t or re.search(r"[A-Z]{2,6}[- ]\d{3,}", t):
        return "partial_tag", {"text": t, "review": True}
    return "other", {"text": t, "review": True}


def layout_candidate(box: list[float], text: str, shape: tuple[int, int]) -> str:
    """Where on the sheet a text sits: grid labels on the border, title block bottom-right, else the network."""
    h, w = shape[:2]
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    if (x / w < .035 or x / w > .965 or y / h < .035 or y / h > .965) and re.fullmatch(r"[A-Z]|\d{1,2}", normalize(text)):
        return "border_grid"
    if y / h > .80 and x / w > .65:
        return "title_or_table"
    return "network_or_notes"
