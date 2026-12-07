"""Report writer (outputs/agent/reports/CR-xxx.md), PSSR checklist and the number verifier.

The verifier runs before any report is written: every number in the report must match a value in the
CR's log (tool calls, diff, affected area, engineer answers and engineer messages). Agent-written chat
messages do not count as a source. If any number has no match the report is rejected.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

DISCLAIMER = ("This report is a screening-level assessment produced by the TAKWEEN MOC agent from the P&ID graph and "
              "values supplied by the engineer. The agent assists the engineer; it does not certify a design. "
              "Every result must be reviewed and accepted by a qualified engineer under the site MOC procedure.")

OUT_OF_SCOPE = ("Transients (water hammer, surge), two-phase flow, pipe stress and detailed heat transfer are out of "
                "scope and were not evaluated.")

NUM_RE = re.compile(r"(?<![\w.\-/])(-?)(\d+(?:\.\d+)?)(?![\w])(?!\.\d)")
ANY_NUM = re.compile(r"\d+(?:\.\d+)?")
TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?")


# ---------------------------------------------------------------- verifier

def _walk_numbers(x: Any, out: list[float]) -> None:
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, (int, float)):
        out.append(float(x))
    elif isinstance(x, str):
        out.extend(float(m) for m in ANY_NUM.findall(TS_RE.sub(" ", x)))
    elif isinstance(x, dict):
        for v in x.values():
            _walk_numbers(v, out)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _walk_numbers(v, out)


SOURCE_EVENTS = {"message", "classification", "diff", "confirmation", "correction", "affected_area", "tool_call",
                 "card", "answer", "verdict", "decision", "speech_confirmed", "sandbox", "values_preview"}


def allowed_numbers(events: Iterable[dict]) -> list[float]:
    vals: list[float] = []
    for ev in events:
        if ev.get("type") not in SOURCE_EVENTS:
            continue
        if ev.get("type") == "message" and ev.get("who") == "agent":
            continue
        _walk_numbers({k: v for k, v in ev.items() if k not in ("ts", "cr")}, vals)
    return vals


def numbers_in_report(text: str, identifiers: Iterable[str]) -> list[str]:
    t = TS_RE.sub(" ", text)
    for ident in sorted({i for i in identifiers if i}, key=len, reverse=True):
        if any(ch.isdigit() for ch in ident):
            t = t.replace(ident, " ")
    return [m.group(2) for m in NUM_RE.finditer(t)]


def verify_report(text: str, events: Iterable[dict], identifiers: Iterable[str]) -> list[str]:
    """Return the report numbers that match no logged value (empty list = report accepted)."""
    allowed = allowed_numbers(events)
    bad = []
    for tok in numbers_in_report(text, identifiers):
        x = float(tok)
        dec = len(tok.split(".")[1]) if "." in tok else 0
        tol = 0.5 * 10 ** (-dec) + 1e-9 * max(1.0, abs(x))
        if not any(abs(abs(v) - x) <= tol for v in allowed):
            bad.append(tok)
    return bad


# ---------------------------------------------------------------- PSSR

def pssr(kind: str, results: list[dict], whatif: list[dict], loops: list[dict], cr_id: str) -> list[str]:
    items = [f"Change installed exactly as the confirmed diff of {cr_id}; field walkdown done against the approved graph version",
             "P&ID, line list and instrument index updated; digital twin loaded with the approved version"]
    if kind == "resize_line":
        items += ["New pipe and fittings to the line specification; pressure / leak test of new and disturbed joints completed",
                  "Pipe supports and nozzle loads reviewed for the new size (pipe stress is outside this screening)"]
    if kind in ("close_valve", "open_valve"):
        items += ["Valve position verified in the field and on the control system; position indication tested",
                  "Interlocks and permissives that use this valve position reviewed and tested"]
    if kind == "replace_like_for_like":
        items += ["Datasheet and nameplate of the new item compared with the old one (type, size, class, materials, fail position)",
                  "Leak test of the disturbed joints completed"]
    for r in results:
        if r["verdict"] != "PASS":
            items.append(f"Close check {r['id']} ({r['name']}, {r['item']}): {r['verdict']}")
        elif r["name"].startswith("Transmitter") or r["name"].startswith("Alarm"):
            items.append(f"Instrument {r['item']}: range and set points confirmed on the control system")
    for w in whatif:
        if w["verdict"] != "PASS":
            items.append(f"What-if {w['id']} ({w['what_if']}): {w['verdict']}; protection or procedure in place")
    if loops:
        items.append("Control loops reviewed for retuning: " + ", ".join(f"{x['label']} ({x['subtype']})" for x in loops))
    items += ["Operating procedures updated and operators briefed on the change",
              "Decision on separate studies (surge / water hammer, pipe stress) recorded",
              "Engineer of record sign-off (the agent does not certify)"]
    return items


# ---------------------------------------------------------------- report

def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:g}" if abs(v) >= 1e-4 else repr(v)
    return str(v)


def _md(s: Any) -> str:
    return _fmt(s).replace("|", "/").replace("\n", " ")


def build_report(d: dict) -> str:
    """d: cr_id, sheet, base_graph, classification, change_text, n_ops, area (summary), items, checks, whatif,
    answers, decision, version, kind, loops, created, lang."""
    L: list[str] = []
    L.append(f"# {d['cr_id']} - MOC screening report")
    L.append("")
    if d.get("demo"):
        L.append("> **Demo data was used.** Some inputs are illustrative values from agent/examples/demo_values.yaml, "
                 "not plant data; they are marked (demo, illustrative) below. Do not use this report for a real change.")
        L.append("")
    L.append(f"- Sheet: {d['sheet']} (base graph `{d['base_graph']}`)")
    L.append(f"- Opened: {d['created']}")
    L.append(f"- Classification: {d['classification']}")
    L.append(f"- Decision: {d['decision']['decision']} by {d['decision']['who']} at {d['decision']['ts']}")
    if d.get("version"):
        L.append(f"- Approved graph version: `{d['version']}`")
    L.append("")
    L.append("## Change (confirmed by the engineer)")
    L.append("")
    L.append(d["change_text"])
    L.append("")
    L.append(f"Sandbox diff: RFC 6902 JSON Patch, {d['n_ops']} operations (see the CR log).")
    L.append("")
    L.append("## Affected area")
    L.append("")
    a = d["area"]
    L.append(f"Items: {a['n_items']}, process pipes: {a['n_pipes']}. Bounds: "
             + ", ".join(f"{b['label']} ({b['reason']})" for b in a["bounds"]) + ".")
    L.append("")
    if d.get("continues"):
        L.append("Continues on another sheet, not analysed: " + ", ".join(_md(c) for c in d["continues"])
                 + ". The sheets are not joined; whatever lies beyond these connectors is outside this screening.")
        L.append("")
    if d.get("graph_search"):
        L.append(_md(d["graph_search"]))
        L.append("")
    L.append("| item | type | subtype |")
    L.append("|---|---|---|")
    for it in d["items"]:
        L.append(f"| {_md(it['label'])} | {it['type']} | {_md(it['subtype'])} |")
    L.append("")
    L.append("## Checks")
    L.append("")
    L.append("| id | check | item | verdict | reason |")
    L.append("|---|---|---|---|---|")
    ran = [r for r in d["checks"] if r["verdict"] != "NOT RUN"]
    not_run = [r for r in d["checks"] if r["verdict"] == "NOT RUN"]
    for r in ran:
        L.append(f"| {r['id']} | {_md(r['name'])} | {_md(r['item'])} | {r['verdict']} | {_md(r['reason'])} |")
    L.append("")
    L.append("### Checks not run")
    L.append("")
    if not_run:
        L.append("A deep check runs only when its trigger fires (agent/data/triggers.yaml). NOT RUN is not a pass; "
                 "it does not block approval.")
        L.append("")
        for r in not_run:
            L.append(f"- {r['id']} {_md(r['name'])} ({_md(r['item'])}): {_md(r['reason'])}")
    else:
        L.append("None.")
    L.append("")
    if d.get("values_used"):
        L.append("### Stored and reference values used")
        L.append("")
        for x in d["values_used"]:
            unit = "" if x.get("unit") in (None, "", "-") else f" {x['unit']}"
            L.append(f"- {_md(x['item'])}, {x['key']}: {_md(x['value'])}{unit} [{_md(x['source'])}]")
        L.append("")
    L.append("### Sources of the numbers used")
    L.append("")
    for r in ran + d["whatif"]:
        L.append(f"- {r['id']} ({r['tool']}): " + ("; ".join(
            f"{_md(i['item'])} {i['field']} = {_md(i['value'])} {'' if i['unit'] in ('-', None) else i['unit']} [{i['source']}]".replace("  ", " ")
            for i in r["inputs"]) or "no numeric inputs"))
        if r["formula"]:
            L.append(f"  - method: {_md(r['formula'])}")
        if r["references"]:
            L.append(f"  - references: {_md('; '.join(r['references']))}")
    L.append("")
    L.append("## Data supplied by the engineer")
    L.append("")
    if d["answers"]:
        L.append("| item | field | value | unit | card | at | source |")
        L.append("|---|---|---|---|---|---|---|")
        for an in d["answers"]:
            src = "demo (illustrative)" if an.get("demo") else "engineer"
            L.append(f"| {_md(an['item_tag'])} | {an['field']} | {_md(an['value'])} | {an['unit']} | {an['card_id']} | {an['ts']} | {src} |")
    else:
        L.append("None needed.")
    L.append("")
    L.append("## What-if review")
    L.append("")
    if d["whatif"]:
        for w in d["whatif"]:
            L.append(f"- {w['id']} {w['what_if']}: {w['verdict']} - {_md(w['reason'])}")
    else:
        L.append("Not required for this change (no process conditions change).")
    L.append("")
    L.append("## Control loops for retuning review")
    L.append("")
    L.append(", ".join(f"{x['label']} ({x['subtype']})" for x in d["loops"]) or "None in the affected area.")
    L.append("")
    L.append("## Out of scope")
    L.append("")
    L.append(OUT_OF_SCOPE)
    if d["kind"] == "resize_line":
        L.append("A smaller line raises velocity: a surge / water hammer study is recommended if valves on this line close quickly.")
    if d["kind"] == "close_valve":
        L.append("Closing an actuated valve can cause water hammer: check its stroke time in a surge study.")
    L.append("")
    L.append("## Pre-startup safety review (PSSR)")
    L.append("")
    for it in d["pssr"]:
        L.append(f"- [ ] {it}")
    L.append("")
    L.append("## Disclaimer")
    L.append("")
    L.append(DISCLAIMER)
    L.append("")
    return "\n".join(L)
