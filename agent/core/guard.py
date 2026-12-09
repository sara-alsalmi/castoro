"""Number guard for LLM text: every number Claude shows must come from a tool result or the engineer's message.

The LLM never calculates. A reply that contains any other number is not shown (the deterministic reply is).
"""
from __future__ import annotations

import re
from typing import Iterable

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?")
LIST_MARK = re.compile(r"(?m)^\s*\d{1,2}[.)]\s+")
# standard names are not values (ASME B31.3, API 610, ISA-5.1, IEC 61511, 29 CFR 1910.119)
STD_NAME = re.compile(r"\b(?:ASME|API|ANSI|ASTM|ISA|IEC|ISO|NFPA|DIN|EN|BS|MSS|NACE|IEEE)(?:\s*/\s*[A-Z]+)?[\s-]*(?:RP|STD|SP|Std)?[\s-]*[A-Z]{0,2}\d+(?:[.-]\d+)*[A-Z]?\b|\b\d+\s*CFR\s*\d+(?:\.\d+)*")


def _numbers(text: str) -> list[str]:
    t = STD_NAME.sub(" ", LIST_MARK.sub("", (text or "").translate(AR_DIGITS)))
    return [m.group(0).replace(",", ".") for m in NUM_RE.finditer(t)]


def _values(texts: Iterable[str]) -> set[float]:
    out: set[float] = set()
    for t in texts:
        t = (t or "").translate(AR_DIGITS)
        for m in re.finditer(r"\d+(?:\.\d+)?", t.replace(",", "")):
            out.add(round(float(m.group(0)), 6))
        for m in re.finditer(r"\d+(?:\.\d+)?", t):        # also digits split by separators (tags 211-A, 1,500)
            out.add(round(float(m.group(0)), 6))
    return out


def invented_numbers(text: str, sources: Iterable[str]) -> list[str]:
    """Numbers in `text` that appear in none of `sources` (tool results, engineer message, context)."""
    known = _values(sources)
    bad = []
    for n in _numbers(text):
        try:
            v = round(abs(float(n)), 6)
        except ValueError:
            continue
        if v not in known:
            bad.append(n)
    return bad
