"""Offline rule-based parser (English and Arabic) for the demo commands.

Recognises: change requests (resize a pump line, close/open a valve, like-for-like replacement),
corrections, confirm / approve / reject (with CR id), card answers ('F01 = 150'), status, show card.
Spoken input is normalised first (agent/speech/normalize.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ..speech.normalize import normalize_text
from .graph_model import AR_DIGITS, GraphIndex
from .intent import ChangeIntent

CR_RE = r"CR\s*-?\s*(\d{1,4})"
TASHKEEL = re.compile("[ً-ْـ]")   # Arabic short vowels, shadda, sukun and tatweel


@dataclass
class Parsed:
    kind: str                              # change | correction | confirm | approve | reject | answers | stored | demo | status | card | yes | unknown
    cr: Optional[str] = None
    intent: Optional[ChangeIntent] = None
    answers: dict[str, str] = field(default_factory=dict)
    lang: str = "en"


def detect_lang(text: str) -> str:
    return "ar" if re.search(r"[؀-ۿ]", text) else "en"


def _cr(text: str) -> Optional[str]:
    m = re.search(CR_RE, text.translate(AR_DIGITS), re.IGNORECASE)
    return f"CR-{int(m.group(1)):03d}" if m else None


def parse_stored(text: str) -> dict[str, str]:
    """'S1 = 300 m3/h' (one per line) -> {'S1': '300 m3/h'}: change a stored value listed at confirmation."""
    out = {}
    for m in re.finditer(r"(?:^|\n|;)\s*S(\d{1,2})\s*[=:]\s*([^\n;]+)", text.translate(AR_DIGITS), re.IGNORECASE):
        out[f"S{int(m.group(1))}"] = m.group(2).strip()
    return out


def parse_answers(text: str) -> dict[str, str]:
    """'F01 = 150\\nF02: 30 m' -> {'F01': '150', 'F02': '30 m'}. Also accepts '1 = 150' and answers
    separated by ';' or by a comma before an F-id ('F01 = 150, F02 = 30 m'). Commas inside a value stay
    (1,500 or a pump curve '0:62, 80:56')."""
    out = {}
    t = text.translate(AR_DIGITS)
    parts = re.split(r"(?:^|\n|;\s*(?=F?\d{1,3}\s*[=:])|[,،]\s*(?=F\d{1,3}\s*[=:])|\s+(?=F\d{2,3}\s*[=:]))\s*(F?\d{1,3})\s*[=:]\s*", t, flags=re.IGNORECASE)
    # parts: [prefix, id1, val1, id2, val2, ...]
    for i in range(1, len(parts) - 1, 2):
        fid = parts[i].upper()
        fid = fid if fid.startswith("F") else f"F{int(fid):02d}"
        fid = f"F{int(fid[1:]):02d}"
        out[fid] = parts[i + 1].strip().rstrip(";,،").strip()
    return out


SIZE_RE = r"(\d+(?:\.\d+)?)\s*in\b"


def _sizes(t: str) -> tuple[Optional[float], Optional[float]]:
    frm = re.search(r"(?:from|من)\s*" + SIZE_RE, t, re.IGNORECASE)
    to = re.search(r"(?:to|into|الى|إلى|ل)\s*" + SIZE_RE, t, re.IGNORECASE)
    allsz = [float(x) for x in re.findall(SIZE_RE, t, re.IGNORECASE)]
    f = float(frm.group(1)) if frm else None
    tv = float(to.group(1)) if to else None
    if tv is None and len(allsz) >= 2:
        f, tv = (f if f is not None else allsz[0]), allsz[-1]
    elif tv is None and len(allsz) == 1 and f is None:
        tv = allsz[0]
    return f, tv


def _side(t: str) -> Optional[str]:
    if re.search(r"\b(discharge|outlet)\b|طرد|الطرد|تصريف|الدفع", t, re.IGNORECASE):
        return "discharge"
    if re.search(r"\b(suction|inlet)\b|سحب|السحب", t, re.IGNORECASE):
        return "suction"
    return None


def _same_attrs(t: str) -> list[str]:
    if re.search(r"\b(identical|like[- ]for[- ]like|exact(ly the)? same)\b|مطابق|مماثل تماما", t, re.IGNORECASE):
        return ["all"]
    attrs = []
    for key, pat in [("type", r"\btype\b|النوع"), ("size", r"\bsize\b|القطر|الحجم"),
                     ("pressure class", r"\b(class|rating)\b|الفئة"), ("materials", r"\bmaterials?\b|المادة|المواد"),
                     ("fail position", r"\bfail\b|وضع الفشل|عند العطل")]:
        if re.search(pat, t, re.IGNORECASE):
            attrs.append(key)
    return attrs


def _target(gi: GraphIndex, t: str, prefer: list[str]) -> Optional[str]:
    m = gi.find_in_text(t, prefer)
    if m.exact:
        return gi.tag(m.exact[0]) or m.exact[0]
    if m.suggestions:
        return "?" + "|".join(f"{tag}" for tag, _ in m.suggestions)
    return None


def _intent(gi: GraphIndex, t: str, partial: bool) -> Optional[ChangeIntent]:
    low = t.lower()
    kind = None
    if re.search(r"\b(replace|swap|change out)\b|استبدال|استبدل|بدّل|بدل", low) and _same_attrs(t):
        kind = "replace_like_for_like"
    elif re.search(r"\b(close|shut)\b|أغلق|اغلق|إغلاق|اغلاق|سكّر|سكر", low):
        kind = "close_valve"
    elif re.search(r"\bopen\b(?!\d)|افتح|فتح", low):
        kind = "open_valve"
    elif re.search(r"\b(reduce|increase|resize|change|upsize|downsize|enlarge)\b|قلل|خفض|تقليل|غير|تغيير|كبر|تكبير|زيادة", low) \
            or re.search(SIZE_RE, t):
        kind = "resize_line"
    prefer = ["pump"] if kind == "resize_line" and _side(t) else (["valve"] if kind in ("close_valve", "open_valve") else [])
    target = _target(gi, t, prefer)
    if kind is None and not partial:
        return None
    f, to = _sizes(t)
    it = ChangeIntent(kind=kind or "", target=target or "", side=_side(t), from_nps=f, to_nps=to,
                      same_attributes=_same_attrs(t) if kind == "replace_like_for_like" else [], text=t)
    if not partial and not target:
        it.target = ""
    return it


def parse(text: str, gi: GraphIndex) -> Parsed:
    lang = detect_lang(text)
    raw = text.strip()
    t = normalize_text(raw)
    low = TASHKEEL.sub("", t.lower())          # "أكّد" and "أكد" are the same command
    m = re.match(r"^\s*(?:CR-?\d+\s*[:,]?\s*)?(?=(F\d{1,3}|\d{1,3})\s*[=:])", raw.translate(AR_DIGITS), re.IGNORECASE)
    if m:
        return Parsed("answers", cr=_cr(raw[:m.end()]), answers=parse_answers(raw[m.end():]), lang=lang)
    m = re.match(r"^\s*(?:CR-?\d+\s*[:,]?\s*)?(?=S\d{1,2}\s*[=:])", raw.translate(AR_DIGITS), re.IGNORECASE)
    if m:
        return Parsed("stored", cr=_cr(raw[:m.end()]), answers=parse_stored(raw[m.end():]), lang=lang)
    if re.match(r"^\s*(load )?demo data(?!\w)|^\s*(حمل|حمّل|تحميل)\s+(ال)?بيانات\s+(ال)?(عرض|تجربة|تجريبية)", low):
        return Parsed("demo", cr=_cr(t), lang=lang)
    if re.match(r"^\s*valves open confirmed\b|^\s*(أؤكد أن الصمامات مفتوحة|الصمامات مفتوحة)", low):
        return Parsed("assume_ok", cr=_cr(t), lang=lang)
    if re.match(r"^\s*(confirm(ed)?|yes,? confirm)\b|^\s*((نعم|ايوه)[،,]?\s*)?(أؤكد|اؤكد|تأكيد|أكد|اكد)", low):
        return Parsed("confirm", cr=_cr(t), lang=lang)
    if re.match(r"^\s*approve\b|^\s*(اعتماد|اعتمد|أعتمد|موافقة)", low):
        return Parsed("approve", cr=_cr(t), lang=lang)
    if re.match(r"^\s*reject\b|^\s*(رفض|ارفض|أرفض)", low):
        return Parsed("reject", cr=_cr(t), lang=lang)
    if re.match(r"^\s*(status|state)\b|^\s*((وش|ما)\s+)?(الحالة|حالة الطلب)", low):
        return Parsed("status", cr=_cr(t), lang=lang)
    if re.match(r"^\s*(show )?card\b|^\s*البطاقة", low):
        return Parsed("card", cr=_cr(t), lang=lang)
    if re.match(r"^\s*(yes|y|ok|نعم|أجل|ايوه)\s*[.!]?\s*$", low):
        return Parsed("yes", lang=lang)
    m = re.match(r"^\s*(correction|correct|no)\s*[:,]?\s*|^\s*(تصحيح|لا)\s*[:،,]?\s*", t, re.IGNORECASE)
    if m:
        return Parsed("correction", cr=_cr(t), intent=_intent(gi, t[m.end():], partial=True), lang=lang)
    it = _intent(gi, t, partial=False)
    if it is not None:
        return Parsed("change", intent=it, lang=lang)
    return Parsed("unknown", lang=lang)
