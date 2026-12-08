"""Report writer (outputs/agent/reports/CR-xxx.md), PSSR checklist and the number verifier.

The verifier runs before any report is written: every number in the report must match a value in the
CR's log (tool calls, diff, affected area, engineer answers and engineer messages). Agent-written chat
messages do not count as a source. If any number has no match the report is rejected.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

DISCLAIMER = ("This report is a screening-level assessment produced by the TAKWEEN MOC agent from the P&ID graph and "
              "values supplied by the engineer. The agent assists the engineer; it does not certify a design. "
              "Every result must be reviewed and accepted by a qualified engineer under the site MOC procedure.")

OUT_OF_SCOPE = ("Transients (water hammer, surge), two-phase flow, pipe stress and detailed heat transfer are out of "
                "scope and were not evaluated.")

NUM_RE = re.compile(r"(?<![\w.\-/])(-?)(\d+(?:\.\d+)?)(?![\w])(?!\.\d)")
ANY_NUM = re.compile(r"\d+(?:\.\d+)?")
TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?")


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


# ---------------------------------------------------------------- report text (English / Arabic)

S = {
    "en": {
        "title": "{cr} · Change review report (MOC screening)",
        "demo": "**Demo data was used. Not for a real change.** Some inputs are illustrative values, not plant data; "
                "they are marked (demo, illustrative) below.",
        "th_doc": "| Report | Sheet | Date | Status |",
        "st_approved": "Approved", "st_rejected": "Rejected",
        "summary": "Summary", "change": "Change", "decision": "Decision", "results": "Result",
        "approved": "approved by {who} on {ts}", "rejected": "rejected by {who} on {ts}; the change was not applied",
        "open": "{d} by {who} on {ts}",
        "no_checks": "No check ran for this change.",
        "blocking": "Open points: the checks marked FAIL or NEEDS DATA, and the PSSR items below.",
        "record": "Record",
        "sheet": "Sheet", "opened": "Opened", "kind": "Classification", "base": "Base graph", "version": "Approved graph version",
        "stored": "Stored as", "details": "Change details",
        "area": "Affected area", "area_line": "{n} items and {p} pipe segments are affected.", "bounds": "The area stops at",
        "continues": "Continues on another sheet, not analysed: {x}. Whatever lies beyond these connectors is "
                     "outside this screening.",
        "checks": "Checks", "th_checks": "| id | check | item | result | reason |",
        "not_run_h": "Not run:",
        "not_run_note": "Not run is not a pass; it does not block approval",
        "outside_h": "Not covered by this screening (left to a process engineer; future work in Castor):",
        "outside_note": "Castor runs the core screening only. These checks apply to this change and are left to a process engineer (future work in Castor):",
        "none": "None.", "values_h": "Appendix A · Values used and their source", "key": "Key result", "th_values": "| item | value | source |",
        "h_decision": "Decision", "method_h": "Appendix B · How each check was done", "limits_h": "Limits of this screening",
        "res_pass": "acceptable: every check that ran passed", "res_fail": "not acceptable: {x}",
        "res_needs": "not decided: checks still wait for data",
        "sources_h": "### Sources of the numbers used", "no_inputs": "no numeric inputs",
        "criterion": "Criterion", "assumed": "Assumptions and simplifications",
        "method": "method", "refs": "References",
        "answers_h": "Data supplied by the engineer", "th_answers": "| item | value | card | at | source |",
        "none_needed": "None needed.", "unknown": "unknown (not used)",
        "whatif_h": "What-if review", "whatif_none": "Not required for this change (no process conditions change).",
        "loops_h": "Control loops for retuning review", "loops_none": "None in the affected area.",
        "oos_h": "Out of scope", "pssr_h": "Pre-startup safety review (PSSR)", "disc_h": "Disclaimer",
        "pssr_none": "Not needed: the change was rejected.",
        "engineer": "the engineer", "src_engineer": "engineer", "src_demo": "demo (illustrative)",
    },
    "ar": {
        "title": "{cr} · تقرير مراجعة التغيير (فحص أولي MOC)",
        "demo": "**استُخدمت بيانات عرض، لا يُستخدم لتغيير حقيقي.** بعض المدخلات قيم توضيحية وليست بيانات المصنع،"
                " ومعلّمة أدناه بـ (demo, illustrative).",
        "th_doc": "| التقرير | اللوحة | التاريخ | الحالة |",
        "st_approved": "معتمد", "st_rejected": "مرفوض",
        "summary": "الملخص", "change": "التغيير", "decision": "القرار", "results": "النتيجة",
        "approved": "اعتمده {who} في {ts}", "rejected": "رفضه {who} في {ts}، ولم يُطبَّق التغيير",
        "open": "{d} من {who} في {ts}",
        "no_checks": "لم يُشغَّل أي فحص لهذا التغيير.",
        "blocking": "نقاط مفتوحة: الفحوص غير المقبولة أو الناقصة البيانات، وبنود مراجعة ما قبل التشغيل أدناه.",
        "record": "السجل",
        "sheet": "اللوحة", "opened": "فُتح", "kind": "التصنيف", "base": "المخطط الأساسي", "version": "نسخة المخطط المعتمدة",
        "stored": "محفوظ في", "details": "تفاصيل التغيير",
        "area": "المنطقة المتأثرة", "area_line": "يتأثر {n} عنصراً و{p} مقطع أنبوب.", "bounds": "تنتهي المنطقة عند",
        "continues": "يكمل في لوحة أخرى ولم يُحلَّل: {x}. ما بعد هذه الموصلات خارج هذا الفحص.",
        "checks": "الفحوص", "th_checks": "| الرقم | الفحص | العنصر | النتيجة | السبب |",
        "not_run_h": "لم يُشغَّل:",
        "not_run_note": "«لم يُشغَّل» لا يعني مقبول، ولا يمنع الاعتماد",
        "outside_h": "خارج نطاق هذا الفحص (يراجعها مهندس عمليات؛ عمل مستقبلي في كاستور):",
        "outside_note": "كاستور يشغّل الفحص الأساسي فقط. هذه الفحوص تخص هذا التغيير ويراجعها مهندس عمليات (عمل مستقبلي في كاستور):",
        "none": "لا يوجد.", "values_h": "ملحق أ · القيم المستخدمة ومصدرها", "key": "أهم النتائج", "th_values": "| العنصر | القيمة | المصدر |",
        "h_decision": "القرار", "method_h": "ملحق ب · طريقة كل فحص", "limits_h": "حدود هذا الفحص",
        "res_pass": "مقبول: كل الفحوص التي شُغّلت مقبولة", "res_fail": "غير مقبول: {x}",
        "res_needs": "لم يُحسم: فحوص تنتظر بيانات",
        "sources_h": "### مصادر الأرقام المستخدمة", "no_inputs": "لا مدخلات رقمية",
        "criterion": "المعيار", "assumed": "الافتراضات والتبسيطات",
        "method": "الطريقة", "refs": "المراجع",
        "answers_h": "البيانات التي أدخلها المهندس", "th_answers": "| العنصر | القيمة | البطاقة | الوقت | المصدر |",
        "none_needed": "لم تُطلب بيانات.", "unknown": "غير معروفة (لم تُستخدم)",
        "whatif_h": "مراجعة ماذا لو", "whatif_none": "غير مطلوبة لهذا التغيير (لا تتغير ظروف التشغيل).",
        "loops_h": "حلقات التحكم لمراجعة الضبط", "loops_none": "لا يوجد في المنطقة المتأثرة.",
        "oos_h": "خارج النطاق", "pssr_h": "مراجعة السلامة قبل التشغيل (PSSR)", "disc_h": "إخلاء المسؤولية",
        "pssr_none": "غير مطلوبة: رُفض التغيير.",
        "engineer": "المهندس", "src_engineer": "المهندس", "src_demo": "عرض (توضيحي)",
    },
}

DISCLAIMER_AR = ("هذا التقرير فحص أولي أعدّه وكيل TAKWEEN لمراجعة التغيير من مخطط P&ID والقيم التي أدخلها المهندس. "
                 "الوكيل يساعد المهندس ولا يعتمد التصميم. كل نتيجة يجب أن يراجعها ويقبلها مهندس مؤهل وفق إجراء MOC في الموقع.")
OUT_OF_SCOPE_AR = ("الحالات العابرة (المطرقة المائية والتموّج)، والجريان ثنائي الطور، وإجهادات الأنابيب، وانتقال الحرارة "
                   "التفصيلي خارج النطاق ولم تُقيَّم.")
SURGE = {
    "resize_line": ("A smaller line raises velocity: a surge / water hammer study is recommended if valves on this line close quickly.",
                    "الخط الأصغر يرفع السرعة: يُنصح بدراسة المطرقة المائية إذا كانت صمامات هذا الخط تُغلق بسرعة."),
    "close_valve": ("Closing an actuated valve can cause water hammer: check its stroke time in a surge study.",
                    "إغلاق صمام بمشغّل قد يسبب مطرقة مائية: تحقق من زمن شوطه في دراسة المطرقة المائية."),
}
TYPE_NAMES = {
    "pump": ("Pumps", "المضخات"), "valve": ("Valves", "الصمامات"), "instrument": ("Instruments", "الأجهزة"),
    "tank": ("Tanks", "الخزانات"), "vessel": ("Vessels", "الأوعية"), "heat_exchanger": ("Heat exchangers", "المبادلات الحرارية"),
    "boundary": ("Line ends", "نهايات الخطوط"), "fitting": ("Fittings", "القطع"), "equipment": ("Equipment", "المعدات"),
}
BOUND_AR = {"line end / section cut": "نهاية خط / حد المقطع", "closed valve": "صمام مغلق", "tank": "خزان", "vessel": "وعاء"}
CLASS_AR = {"real change": "تغيير فعلي", "like for like": "استبدال مطابق", "not a change": "ليس تغييراً"}

PSSR_AR = {
    "installed": "تم تركيب التغيير كما في الفرق المؤكَّد للطلب {cr}، والكشف الميداني مطابق لنسخة المخطط المعتمدة",
    "docs": "تم تحديث P&ID وقائمة الخطوط وفهرس الأجهزة، وتحميل النسخة المعتمدة في التوأم الرقمي",
    "resize1": "الأنبوب والقطع الجديدة وفق مواصفة الخط، واختبار الضغط / التسرب للوصلات الجديدة والمفكوكة مكتمل",
    "resize2": "مراجعة دعامات الأنابيب وأحمال الفوهات للقطر الجديد (إجهادات الأنابيب خارج هذا الفحص)",
    "valve_pos": "التحقق من وضع الصمام في الموقع وفي نظام التحكم، واختبار مؤشر الوضع",
    "valve_ilk": "مراجعة واختبار الأقفال البينية والسماحيات التي تستخدم وضع هذا الصمام",
    "lfl1": "مقارنة ورقة بيانات ولوحة العنصر الجديد مع القديم (النوع، القطر، الفئة، المواد، وضع الصمام عند العطل)",
    "lfl2": "اختبار التسرب للوصلات المفكوكة مكتمل",
    "close": "إغلاق الفحص {id} ({name}، {item}): {verdict}",
    "inst": "الجهاز {item}: تأكيد المدى ونقاط الضبط في نظام التحكم",
    "whatif": "ماذا لو {id} ({what}): {verdict}؛ الحماية أو الإجراء موجود",
    "loops": "مراجعة ضبط حلقات التحكم: {x}",
    "procs": "تحديث إجراءات التشغيل وإطلاع المشغلين على التغيير",
    "studies": "تسجيل القرار بشأن الدراسات المنفصلة (المطرقة المائية، إجهادات الأنابيب)",
    "signoff": "توقيع المهندس المسؤول (الوكيل لا يعتمد التصميم)",
}


def pssr(kind: str, results: list[dict], whatif: list[dict], loops: list[dict], cr_id: str, lang: str = "en") -> list[str]:
    from .short import VERDICT, check_name
    from .labels import item_ar
    ar = lang == "ar"
    vl = VERDICT["ar" if ar else "en"]
    a = PSSR_AR
    items = [a["installed"].format(cr=cr_id) if ar else
             f"Change installed exactly as the confirmed diff of {cr_id}; field walkdown done against the approved graph version",
             a["docs"] if ar else "P&ID, line list and instrument index updated; digital twin loaded with the approved version"]
    if kind == "resize_line":
        items += [a["resize1"], a["resize2"]] if ar else [
            "New pipe and fittings to the line specification; pressure / leak test of new and disturbed joints completed",
            "Pipe supports and nozzle loads reviewed for the new size (pipe stress is outside this screening)"]
    if kind in ("close_valve", "open_valve"):
        items += [a["valve_pos"], a["valve_ilk"]] if ar else [
            "Valve position verified in the field and on the control system; position indication tested",
            "Interlocks and permissives that use this valve position reviewed and tested"]
    if kind == "replace_like_for_like":
        items += [a["lfl1"], a["lfl2"]] if ar else [
            "Datasheet and nameplate of the new item compared with the old one (type, size, class, materials, fail position)",
            "Leak test of the disturbed joints completed"]
    for r in results:
        if r["verdict"] != "PASS":
            items.append(a["close"].format(id=r["id"], name=check_name(r["name"], "ar"), item=item_ar(r["item"]),
                                           verdict=vl[r["verdict"]]) if ar
                         else f"Close check {r['id']} ({r['name']}, {r['item']}): {r['verdict']}")
        elif r["name"].startswith("Transmitter") or r["name"].startswith("Alarm"):
            items.append(a["inst"].format(item=r["item"]) if ar
                         else f"Instrument {r['item']}: range and set points confirmed on the control system")
    for w in whatif:
        if w["verdict"] != "PASS":
            items.append(a["whatif"].format(id=w["id"], what=w["what_if"], verdict=vl[w["verdict"]]) if ar
                         else f"What-if {w['id']} ({w['what_if']}): {w['verdict']}; protection or procedure in place")
    if loops:
        x = ", ".join(f"{l['label']} ({l['subtype']})" for l in loops)
        items.append(a["loops"].format(x=x) if ar else "Control loops reviewed for retuning: " + x)
    items += [a["procs"], a["studies"], a["signoff"]] if ar else [
        "Operating procedures updated and operators briefed on the change",
        "Decision on separate studies (surge / water hammer, pipe stress) recorded",
        "Engineer of record sign-off (the agent does not certify)"]
    return items


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:g}" if abs(v) >= 1e-4 else repr(v)
    return str(v)


def _md(s: Any) -> str:
    return _fmt(s).replace("|", "/").replace("\n", " ")


def when(ts: Any) -> str:
    """'2026-12-07T20:37:11+00:00' -> '2026-12-07 20:37 UTC' (the verifier reads both as a timestamp)."""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", str(ts or ""))
    return f"{m.group(1)} {m.group(2)} UTC" if m else str(ts or "")


def _items_by_type(items: list[dict], lang: str, tr: Any = str, sep: str = ", ") -> list[str]:
    """One line per item type (e.g. pumps: their tags); a label used more than once gets its service (never a graph
    id), and repeats are listed once (the count is in the area line)."""
    seen: dict[str, int] = {}
    for it in items:
        seen[it["label"]] = seen.get(it["label"], 0) + 1
    groups: dict[str, list[str]] = {}
    for it in items:
        name = it["label"] if seen[it["label"]] == 1 or not it.get("service") else f"{it['label']} ({it['service']})"
        groups.setdefault(it["type"], []).append(_md(tr(name)))
    out = []
    for typ, names in groups.items():
        t = TYPE_NAMES.get(typ, (typ.replace("_", " ").capitalize(), typ.replace("_", " ")))
        out.append(f"- {t[1] if lang == 'ar' else t[0]}: " + sep.join(dict.fromkeys(names)))
    return out


def _reason(r: dict, lang: str) -> str:
    from .render import human_reason
    from .short import reason as short_reason
    if lang != "ar" or r["verdict"] == "NEEDS DATA":
        return human_reason(r["reason"], lang)
    return short_reason(r, "ar")


def build_report(d: dict) -> str:
    """d: cr_id, sheet, base_graph, classification, change_text, area (summary), items, checks, whatif, answers,
    decision, version, kind, loops, created, pssr, lang, report_path; optional demo, graph_search, continues,
    values_used, actuated (the changed valve has an actuator)."""
    from .labels import field_name, words_ar
    from .short import VERDICT, check_name
    lang = "ar" if d.get("lang") == "ar" else "en"
    ar = lang == "ar"
    s = S[lang]
    vl = VERDICT[lang]
    nm = (lambda n: check_name(n, "ar")) if ar else (lambda n: n)
    it_ = words_ar if ar else (lambda x: x)
    sep = "، " if ar else ", "
    # where a value comes from: "[source]" in English; in Arabic brackets around Latin text reorder badly
    src = (lambda x: f"، المصدر: {_md(x)}") if ar else (lambda x: f" [{_md(x)}]")
    who = s["engineer"] if d["decision"]["who"] in ("engineer", "the engineer") else d["decision"]["who"]
    ran = [r for r in d["checks"] if r["verdict"] != "NOT RUN"]
    not_run = [r for r in d["checks"] if r["verdict"] == "NOT RUN"]
    dec = d["decision"]["decision"]
    ts = when(d["decision"]["ts"])
    status = s["st_" + dec] if "st_" + dec in s else dec
    # document control: what a reader of a printed MOC record looks for first
    L: list[str] = [f"# {s['title'].format(cr=d['cr_id'])}", "", s["th_doc"], "|---|---|---|---|",
                    f"| {d['cr_id']} | {d['sheet']} | {ts} | {status} |", ""]
    if d.get("demo"):
        L += [f"> {s['demo']}", ""]
    fails = [r for r in ran if r["verdict"] == "FAIL"]
    waits = [r for r in ran if r["verdict"] == "NEEDS DATA"]

    # 1. decision: what changed, who decided, the overall result
    L += [f"## {s['h_decision']}", ""]
    L.append(f"- **{s['change']}:** {_md(d['change_text'].splitlines()[0])}")
    L.append(f"- **{s['decision']}:** " + (s["approved"].format(who=who, ts=ts) if dec == "approved"
                                            else s["rejected"].format(who=who, ts=ts) if dec == "rejected"
                                            else s["open"].format(d=dec, who=who, ts=ts)))
    res = (s["no_checks"] if not ran else s["res_fail"].format(x=sep.join(nm(r["name"]) for r in fails)) if fails
           else s["res_needs"] if waits else s["res_pass"])
    L.append(f"- **{s['results']}:** {res}")
    from .short import key_result
    key = key_result(ran, lang)
    if key:
        L.append(f"- **{s['key']}:** {_md(key)}")
    L.append(f"- **{s['opened']}:** {when(d['created'])}")
    if d.get("version"):
        L.append(f"- **{s['version']}:** {Path(str(d['version'])).stem}")     # an id, never a server path
    if d.get("graph_search"):
        L.append(f"- {_md(d['graph_search'])}")
    L.append("")

    # 2. checks: one row each; not run and not covered as one line each
    L += [f"## {s['checks']}", "", s["th_checks"], "|---|---|---|---|---|"]
    for r in ran:
        L.append(f"| {r['id']} | {_md(nm(r['name']))} | {_md(it_(r['item']))} | **{vl[r['verdict']]}** | {_md(_reason(r, lang))} |")
    if not ran:
        L.append(f"| - | {s['none']} | | | |")
    L.append("")
    if not_run:
        L.append(f"*{s['not_run_h']}* " + sep.join(f"{r['id']} {_md(nm(r['name']))}: {_md(_reason(r, lang))}" for r in not_run)
                 + f". {s['not_run_note']}")
        L.append("")
    if d.get("outside"):
        L.append(f"*{s['outside_h']}* " + sep.join(f"{_md(nm(r['name']))} ({_md(it_(r['item']))})" for r in d["outside"]) + ".")
        L.append("")

    # appendices (after the limits): every number used, with its source, and how each check was done
    apx: list[str] = []
    rows: dict[tuple, str] = {}
    for r in ran + d["whatif"]:
        for i in r["inputs"]:
            unit = "" if i["unit"] in ("-", None, "") else " " + i["unit"]
            rows.setdefault((str(i["item"]), i["field"]),
                            f"| {_md(it_(i['item']))} | {field_name(i['field'], lang)}: {_md(i['value'])}{unit} | {_md(i['source'])} |")
    for u in d.get("unknowns", []):
        rows.setdefault((u["item_tag"], u["field"]),
                        f"| {_md(it_(u['item_tag']))} | {field_name(u['field'], lang)}: {s['unknown']} | {s['src_engineer']} |")
    apx += [f"## {s['values_h']}", ""]
    order = sorted(rows, key=lambda k: (0 if k[0] in ("plant", "") else 1, k[0]))      # grouped by item
    apx += ([s["th_values"], "|---|---|---|"] + [rows[k] for k in order]) if rows else [s["none_needed"]]
    apx.append("")

    meth = [r for r in ran + d["whatif"] if r["formula"] or r.get("limit") or r["references"] or r.get("notes")]
    if meth:
        apx += [f"## {s['method_h']}", ""]
        for r in meth:
            parts = [_md(r["formula"])] if r["formula"] else []
            if r.get("limit"):
                parts.append(f"{s['criterion']}: {_md(r['limit'])}")
            if r["references"]:
                parts.append(f"{s['refs']}: {_md('; '.join(r['references']))}")
            if r.get("notes"):
                parts.append(f"{s['assumed']}: " + "; ".join(_md(n) for n in r["notes"]))
            apx.append(f"- **{r['id']}** {_md(nm(r['name']))}: " + ". ".join(parts))
        apx.append("")

    # 5. affected area: size, bounds, the main equipment
    a = d["area"]
    L += [f"## {s['area']}", "", s["area_line"].format(n=a["n_items"], p=a["n_pipes"])]
    bounds = list(dict.fromkeys(
        f"{it_(b['label'])} ({BOUND_AR.get(b['reason'], b['reason']) if ar else b['reason']})"
        if b["label"] != b["reason"].split(" / ")[0] else (BOUND_AR.get(b["reason"], b["reason"]) if ar else b["reason"])
        for b in a["bounds"]))
    if bounds:
        L.append(f"{s['bounds']}: " + sep.join(_md(b) for b in bounds) + ".")
    main = [it for it in d["items"] if it["type"] in ("pump", "tank", "vessel", "heat_exchanger", "equipment")]
    if main:
        L.append("")
        L += _items_by_type(main, lang, it_, sep)
    if d.get("continues"):
        L += ["", s["continues"].format(x=", ".join(_md(c) for c in d["continues"]))]
    if d["whatif"]:
        L += ["", f"*{s['whatif_h']}:* " + sep.join(f"{w['id']} {w['what_if']}: {vl[w['verdict']]}" for w in d["whatif"])]
    if d["loops"]:
        L += ["", f"*{s['loops_h']}:* " + ", ".join(f"{x['label']} ({x['subtype']})" for x in d["loops"])]
    L.append("")

    # 6. before start-up (only for a change that may go ahead)
    if dec != "rejected":
        L += [f"## {s['pssr_h']}", ""] + [f"- [ ] {it}" for it in d["pssr"]] + [""]

    # 7. limits of this screening
    L += [f"## {s['limits_h']}", "", OUT_OF_SCOPE_AR if ar else OUT_OF_SCOPE]
    surge = SURGE.get(d["kind"])
    if surge and (d["kind"] != "close_valve" or d.get("actuated")):
        L.append(surge[1] if ar else surge[0])
    L += ["", DISCLAIMER_AR if ar else DISCLAIMER, ""]
    L += apx
    if ar:                                   # English name in brackets on the first use of each term
        from .terms import bracket_first
        return bracket_first("\n".join(L))
    return "\n".join(L)
