"""One Arabic term per engineering idea, used the same way in replies, the report and the viewer.

The first time a term appears in an Arabic reply or report, its English name follows in brackets;
later uses in the same text stay plain. Variants listed in FORBIDDEN must not appear anywhere
(a test scans agent/ and the viewer for them).
"""
from __future__ import annotations

import re

# (Arabic term, English name). Longer terms first, so a short term never brackets inside a longer one.
TERMS: list[tuple[str, str]] = [
    ("صافي الرفع الموجب عند السحب", "NPSH"),
    ("صافي الرفع المطلوب عند السحب", "NPSHr"),
    ("وضع الصمام المطلوب عند العطل", "required fail position"),
    ("وضع الصمام عند العطل", "fail position"),
    ("يبقى على وضعه عند العطل", "fail last"),
    ("يُغلق عند العطل", "fail closed"),
    ("يفتح عند العطل", "fail open"),
    ("رفع الإغلاق", "shut-off head"),
    ("الرفع الاستاتيكي", "static head"),
    ("رفع المضخة", "pump head"),
    ("جدول السماكة", "schedule"),
    ("صمام غلوب", "globe valve"),
    ("صمام كروي", "ball valve"),
]

# Old or conflicting wording, replaced by the terms above.
FORBIDDEN: list[str] = [
    "وضع الفشل", "مفتوح عند الفشل", "مغلق عند الفشل", "صافي ضاغط", "ضاغط المضخة", "كروي غلوب",
    "صمام كرة", "سماكة الأنبوب", "بافتراض سماكة STD", "وضع العطل",
]


def bracket_first(text: str) -> str:
    """Add the English name in brackets after the first use of each term, unless brackets already follow."""
    if not text:
        return text
    done: list[str] = []                        # longer terms already handled
    for ar, en in TERMS:
        taken = [(m.start(), m.end()) for d in done for m in re.finditer(re.escape(d), text)]
        done.append(ar)
        for m in re.finditer(re.escape(ar), text):
            if any(a <= m.start() < b for a, b in taken):
                continue                        # part of a longer term
            if not re.match(r"\s*\(", text[m.end():]):
                text = text[:m.end()] + f" ({en})" + text[m.end():]
            break
    return text
