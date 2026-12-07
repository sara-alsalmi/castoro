"""Voice turn: record -> transcribe -> normalise -> tag check -> engineer confirms or edits -> send.

Nothing is sent without the engineer's confirmation. A tag that matches only after ignoring spaces, hyphens
and case is replaced by the drawing's spelling; a tag that matches only approximately is asked about.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..core.graph_model import GraphIndex
from .base import SpeechInput
from .normalize import normalize_text

TAG_LIKE = re.compile(r"[A-Za-z]{1,6}(?:[\s\-_][A-Za-z]{1,6}){0,3}[\s\-_]?\d{3,}[A-Za-z]?\b")

PROMPTS = {
    "en": {
        "rec": "Recording. Press Enter to stop.",
        "none": "Nothing was heard. Try again or type the message.",
        "heard": "Heard: {raw}",
        "text": "Text:  {text}",
        "fix": "'{tok}' is not on the drawing. Did you mean {sugg}? [y/n] ",
        "ask": "Enter = send, e = edit, c = cancel: ",
        "edit": "Corrected text: ",
    },
    "ar": {
        "rec": "جار التسجيل. اضغط Enter للإيقاف.",
        "none": "لم يُسمع شيء. حاول مرة أخرى أو اكتب الرسالة.",
        "heard": "المسموع: {raw}",
        "text": "النص:   {text}",
        "fix": "'{tok}' غير موجود في المخطط. هل تقصد {sugg}؟ [y/n] ",
        "ask": "Enter = إرسال، e = تعديل، c = إلغاء: ",
        "edit": "النص المصحح: ",
    },
}


@dataclass
class TagIssue:
    token: str
    suggestions: list[str]


@dataclass
class VoiceResult:
    raw: str
    normalized: str
    confirmed: str
    replaced: list[tuple[str, str]] = field(default_factory=list)


def check_tags(text: str, gi: GraphIndex) -> tuple[str, list[TagIssue], list[tuple[str, str]]]:
    """Return (text with exact-after-normalisation tags spelled as on the drawing, fuzzy issues, replacements)."""
    issues: list[TagIssue] = []
    replaced: list[tuple[str, str]] = []
    text = re.sub(r"\b(\d{3,})\s([A-Z])\b", r"\1\2", text)     # e.g. spoken 'XX 123 A' -> 'XX 123A'
    for m in TAG_LIKE.finditer(text):
        words = m.group(0).split()
        flag = list(words)
        while len(flag) > 1 and not flag[0].isupper():     # 'close XYZ 9999' -> 'XYZ 9999'
            flag = flag[1:]
        fuzzy: Optional[TagIssue] = None
        for i in range(len(words)):
            sub = " ".join(words[i:])
            r = gi.find(sub)
            if r.exact:
                canon = gi.tag(r.exact[0]) or sub
                if sub != canon:
                    replaced.append((sub, canon))
                fuzzy = None
                break
            if fuzzy is None and r.suggestions:
                fuzzy = TagIssue(sub, [t for t, _ in r.suggestions])
        if fuzzy is not None:
            issues.append(fuzzy)
        elif flag[0].isupper() and not any(gi.find(" ".join(words[i:])).exact for i in range(len(words))):
            issues.append(TagIssue(" ".join(flag), []))      # tag-like, not on the drawing: flagged, never guessed
    for old, new in replaced:
        text = text.replace(old, new, 1)
    return text, issues, replaced


def voice_turn(speech: SpeechInput, gi: GraphIndex, input_fn: Callable[[str], str] = input,
               print_fn: Callable[[str], None] = print, lang: str = "en") -> Optional[VoiceResult]:
    p = PROMPTS["ar" if lang == "ar" else "en"]
    print_fn(p["rec"])
    raw = speech.listen(lambda: input_fn(""))
    if not raw.strip():
        print_fn(p["none"])
        return None
    normalized = normalize_text(raw)
    text, issues, replaced = check_tags(normalized, gi)
    print_fn(p["heard"].format(raw=raw))
    for iss in issues:
        if not iss.suggestions:
            continue
        ans = input_fn(p["fix"].format(tok=iss.token, sugg=iss.suggestions[0])).strip().lower()
        if ans in ("y", "yes", "نعم"):
            text = text.replace(iss.token, iss.suggestions[0], 1)
            replaced.append((iss.token, iss.suggestions[0]))
    print_fn(p["text"].format(text=text))
    ans = input_fn(p["ask"]).strip().lower()
    if ans == "c":
        return None
    if ans == "e":
        edited = input_fn(p["edit"]).strip()
        if not edited:
            return None
        text = edited
    return VoiceResult(raw=raw, normalized=normalized, confirmed=text, replaced=replaced)
