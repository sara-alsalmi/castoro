"""Arabic terms: one word per idea everywhere, English in brackets on the first use."""
from __future__ import annotations

from pathlib import Path

from agent.core.card import AR_CHOICES
from agent.core.labels import CHOICES_AR
from agent.core.terms import FORBIDDEN, TERMS, bracket_first

ROOT = Path(__file__).resolve().parents[2]
SCANNED = [ROOT / "agent" / "core", ROOT / "agent" / "tools", ROOT / "agent" / "server.py",
           ROOT / "simulation" / "viewer" / "src"]
# card.py keeps the old Arabic choices as accepted answers, and the parser still recognises them
ALIASES_OK = {"card.py", "parser.py", "terms.py"}


def _files():
    for p in SCANNED:
        if p.is_file():
            yield p
        else:
            yield from (f for f in p.rglob("*") if f.suffix in (".py", ".ts", ".tsx"))


def test_no_forbidden_variant_anywhere():
    hits = []
    for f in _files():
        if f.name in ALIASES_OK:
            continue
        text = f.read_text(encoding="utf-8")
        hits += [f"{f.relative_to(ROOT)}: {w}" for w in FORBIDDEN if w in text]
    assert hits == []


def test_compressor_word_only_means_compressor():
    for f in _files():
        if f.name in ALIASES_OK:
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if "ضاغط" in line:
                assert "compressor" in line, f"{f.name}: {line.strip()}"


def test_fail_choices_are_the_chosen_terms_and_old_ones_still_accepted():
    assert CHOICES_AR["fail open"] == "يفتح عند العطل"
    assert CHOICES_AR["fail closed"] == "يُغلق عند العطل"
    assert CHOICES_AR["fail last"] == "يبقى على وضعه عند العطل"
    for en in ("fail open", "fail closed", "fail last"):
        assert AR_CHOICES[CHOICES_AR[en]] == en                     # the shown Arabic answer is understood
    assert AR_CHOICES["مغلق عند الفشل"] == "fail closed"          # old wording still understood


def test_bracket_on_first_use_only():
    out = bracket_first("رفع المضخة 30 m، ثم رفع المضخة مرة ثانية")
    assert out.count("(pump head)") == 1
    assert out.startswith("رفع المضخة (pump head)")


def test_longer_term_wins_over_its_part():
    out = bracket_first("وضع الصمام المطلوب عند العطل: يُغلق عند العطل")
    assert "(required fail position)" in out and "(fail closed)" in out
    assert "(fail position)" not in out


def test_existing_brackets_kept():
    assert bracket_first("جدول السماكة (Schedule)") == "جدول السماكة (Schedule)"


def test_every_term_has_english():
    assert all(ar and en.isascii() for ar, en in TERMS)
