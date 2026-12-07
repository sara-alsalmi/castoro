"""Normalise spoken engineering input (Arabic and English) before matching.

  "six inch"                    -> "6 in"
  "ست انش" / "٦ إنش"            -> "6 in"
  "X V twenty-one eleven"       -> "XV 2111"
  "اكس في ٢١١١"                 -> "XV 2111"
  "four point five bar"         -> "4.5 bar"

Adjacent spoken number groups are joined digit-wise ("twenty-one eleven" -> 2111), which is how tag
numbers are read aloud. Quantities are a single group ("one hundred fifty" -> 150).
"""
from __future__ import annotations

import re

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")

EN_UNITS = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9}
EN_TEENS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
            "seventeen": 17, "eighteen": 18, "nineteen": 19}
EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}

AR_NUMS = {"صفر": "0", "واحد": "1", "واحدة": "1", "اثنين": "2", "اثنان": "2", "إثنين": "2", "ثلاثة": "3", "ثلاث": "3",
           "اربعة": "4", "أربعة": "4", "اربع": "4", "أربع": "4", "خمسة": "5", "خمس": "5", "ستة": "6", "ست": "6",
           "سبعة": "7", "سبع": "7", "ثمانية": "8", "ثمان": "8", "تسعة": "9", "تسع": "9", "عشرة": "10", "عشر": "10",
           "نص": "0.5", "نصف": "0.5"}

AR_LETTERS = {"ايه": "A", "إيه": "A", "اي": "A", "بي": "P", "سي": "C", "دي": "D", "اف": "F", "إف": "F", "جي": "G",
              "اتش": "H", "إتش": "H", "آي": "I", "كي": "K", "ال": "L", "ام": "M", "إم": "M", "ان": "N", "إن": "N",
              "او": "O", "أو": "O", "كيو": "Q", "ار": "R", "آر": "R", "اس": "S", "إس": "S", "تي": "T", "يو": "U",
              "في": "V", "دبليو": "W", "اكس": "X", "إكس": "X", "واي": "Y", "زد": "Z"}

UNIT_WORDS = [
    (r"\b(?:inches|inch)\b|(?<=\d)\s*\"|انش|إنش|إنشات|انشات|بوصة|بوصات", " in"),
    (r"\bcubic (?:meters|metres|meter|metre) per hour\b|متر مكعب (?:في|بال)ساعة|م3/س", " m3/h"),
    (r"\bmillimet(?:er|re)s?\b|ملم|مم", " mm"),
    (r"\bbars?\b|بار", " bar"),
    (r"\b(?:meters|metres|meter|metre)\b|(?<=\d)\s*(?:متر|أمتار)", " m"),
]


def _en_numbers(text: str) -> str:
    tens = "|".join(EN_TENS)
    units = "|".join(k for k in EN_UNITS if k != "oh")
    text = re.sub(rf"(?i)\b({tens})-({units})\b", r"\1 \2", text)
    words = re.split(r"(\s+)", text)
    out: list[str] = []
    groups: list[str] = []          # digit strings of the current run
    cur: list[int] = []             # [value, last_kind]
    dec: list[str] = []
    in_dec = [False]

    def close_group() -> None:
        if cur:
            s = str(cur[0])
            if dec:
                s += "." + "".join(dec)
            groups.append(s)
        cur.clear()
        dec.clear()
        in_dec[0] = False

    def flush() -> None:
        close_group()
        if groups:
            out.append("".join(groups))
            groups.clear()

    pending_sep: list[str] = []
    for w in words:
        lw = w.lower().strip()
        if w.isspace():
            if cur or groups:
                pending_sep.append(w)
            else:
                out.append(w)
            continue
        if lw in EN_UNITS or lw in EN_TEENS or lw in EN_TENS or lw in ("hundred", "point", "and") and (cur or groups):
            pending_sep.clear()
            if lw == "and":
                continue
            if lw == "point":
                in_dec[0] = True
                continue
            if in_dec[0] and lw in EN_UNITS:
                dec.append(str(EN_UNITS[lw]))
                continue
            if lw == "hundred":
                if cur:
                    cur[:] = [cur[0] * 100, 100]
                continue
            if lw in EN_UNITS:
                v = EN_UNITS[lw]
                if cur and cur[1] in (20, 100) and (cur[0] % 10 == 0):
                    cur[:] = [cur[0] + v, 1]
                else:
                    close_group()
                    cur[:] = [v, 1]
            elif lw in EN_TEENS:
                if cur and cur[1] == 100 and cur[0] % 100 == 0:
                    cur[:] = [cur[0] + EN_TEENS[lw], 10]
                else:
                    close_group()
                    cur[:] = [EN_TEENS[lw], 10]
            else:
                if cur and cur[1] == 100 and cur[0] % 100 == 0:
                    cur[:] = [cur[0] + EN_TENS[lw], 20]
                else:
                    close_group()
                    cur[:] = [EN_TENS[lw], 20]
            continue
        flush()
        if pending_sep:
            out.append(" ")
            pending_sep.clear()
        out.append(w)
    flush()
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _ar_tokens(text: str) -> str:
    toks = text.split()
    res: list[str] = []
    i = 0
    while i < len(toks):
        # run of Arabic letter names (>= 2) -> Latin letters (a tag being spelled)
        j = i
        while j < len(toks) and toks[j] in AR_LETTERS:
            j += 1
        if j - i >= 2:
            res.append("".join(AR_LETTERS[x] for x in toks[i:j]))
            i = j
            continue
        res.append(AR_NUMS.get(toks[i], toks[i]))
        i += 1
    return " ".join(res)


def _join_spelled_letters(text: str) -> str:
    """'X V 2111' -> 'XV 2111'; 'A B C X Y 101 A' -> 'ABC-XY-101A' is left to tag matching (spaces ignored)."""
    return re.sub(r"\b((?:[A-Z]\s){1,}[A-Z])\b", lambda m: m.group(1).replace(" ", ""), text)


def normalize_text(text: str) -> str:
    s = text.translate(AR_DIGITS)
    s = _ar_tokens(s)
    s = _en_numbers(s)
    for pat, rep in UNIT_WORDS:
        s = re.sub(pat, rep, s, flags=re.IGNORECASE)
    s = _join_spelled_letters(s)
    s = re.sub(r"(\d)\s+in\b", r"\1 in", s)
    return re.sub(r"\s+", " ", s).strip()
