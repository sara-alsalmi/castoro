"""Chat text in English or Arabic. Tags, units and numbers stay in English.

Style: a heading line, a table or numbered list, then the next action. No emoji or decorative symbols.
"""
from __future__ import annotations

from typing import Any

T: dict[str, dict[str, str]] = {
    "en": {
        "confirm_head": "{cr} - please confirm the change ({cls})",
        "resize": "Change the {line} from {frm} to {to}, from {start} to {end}.",
        "from_mismatch": "Note: you stated {stated}; the graph holds {frm}.",
        "pipes": "Pipes in the line: {n}.",
        "inline": "Items on the line: {items}.",
        "insts": "Instruments on the line: {items}.",
        "close_valve": "Close {valve} ({subtype}), state from {frm} to {to}; line from {start} to {end}.",
        "open_valve": "Open {valve} ({subtype}), state from {frm} to {to}; line from {start} to {end}.",
        "lfl": "Replace {item} ({type}) with an identical item: same {same}.",
        "lfl_missing": "Not stated as identical: {missing} (this makes it a real change).",
        "area_head": "Affected area: {n} items, {p} process pipes. Bounds: {bounds}.",
        "area_types": "By type: {types}.",
        "loops": "Control loops in the area (retuning review): {loops}.",
        "unknown_eq": "Equipment of unknown type in the area (will be asked): {items}.",
        "assumed_open": "{n} valves in the area are open only by assumption; the area treats them as open.",
        "confirm_next": "Next: reply 'confirm {cr}' to run the checks, or 'correction: ...' to change the request.",
        "corrected": "{cr} - diff rebuilt from your correction.",
        "results_head": "{cr} - screening results",
        "whatif_head": "What-if review",
        "next_approve": "Next: 'approve {cr}' writes the new graph version, 'reject {cr}' discards the sandbox.",
        "next_blocked_fail": "Approval is blocked: {n} check(s) FAIL. Reply 'reject {cr}' or submit a corrected change request.",
        "next_card": "Next: fill the data request card below (reply 'F01 = value', one per line). Checks marked NEEDS DATA run when it is complete.",
        "card_head": "{card} - data request ({n} fields, all required; hints are typical values for reference only, never used)",
        "card_errors": "{n} answer(s) were not accepted ({ids}); see the reasons on the card.",
        "answers_ok": "{cr} - {n} answer(s) recorded.",
        "card_left": "{n} field(s) still open on {card}.",
        "approved": "{cr} approved by {who}. New graph version: {path}. Report: {report}.",
        "approve_conflict": "{cr} was not approved: its change no longer applies to the latest approved graph ({base}). Reject it and open a new CR.",
        "rejected": "{cr} rejected by {who}; sandbox discarded. Report: {report}.",
        "approve_blocked_state": "{cr} cannot be approved in state {state}.",
        "approve_blocked_needs": "{cr} cannot be approved: {n} check(s) still NEEDS DATA.",
        "report_rejected": "{cr}: the report failed number verification ({bad}); nothing was approved. The error is logged.",
        "no_cr": "No open change request. Describe a change, for example: Reduce the discharge line of <pump tag> from 6 in to 4 in.",
        "not_understood": "I could not read a change request from that. Supported: resize a pump discharge/suction line, close or open a valve, like-for-like replacement. Example: Reduce the discharge line of <pump tag> from 6 in to 4 in.",
        "tag_not_found": "The tag in '{target}' is not on this drawing. Please check the tag.",
        "tag_suggest": "The tag in '{target}' is not on this drawing. Did you mean: {suggestions}? Please retype the request with the exact tag.",
        "tag_ambiguous": "'{target}' matches several items: {candidates}. Please name the item (tag and type, or node id).",
        "need_new_size": "Please give the new size of the line of {target} (for example 'to 4 in').",
        "no_port": "{target} has no {side} port on the drawing; name the line through one of its valves instead.",
        "no_line": "No process line found at {target}.",
        "not_a_valve": "{target} is a {type}, not a valve.",
        "unsupported_kind": "Change type '{kind}' is not supported yet.",
        "confirmed": "{cr} confirmed by {who}.",
        "state": "{cr}: state {state}.",
        "confirm_head_short": "{cr} - please confirm",
        "area_short": "Affected area: {n} items, shown in 3D.",
        "conf_first": "Read with low confidence in this area ({n}): review them first (Review now); the checks wait until each is confirmed or fixed.",
        "conf_gate": "{cr}: the checks wait. {n} item(s) in the affected area were read with low confidence and are not confirmed yet. Open Review now, confirm or fix them, then confirm again.",
        "values_used": "Values that will be used (change with 'S1 = value'):",
        "confirm_next_short": "Next: 'confirm {cr}', or 'correction: ...'.",
        "corrected_short": "{cr} - corrected: {what}.",
        "graph_lost": "Graph search: closing {valve} leaves {pumps} without a discharge path.",
        "graph_kept": "Graph search: every pump keeps a discharge path when {valve} closes.",
        "continues": "Continues on another sheet, not analysed: {sheets}.",
        "next_card_quick": "Next: quick check data ({n} field(s)) in the card below.",
        "next_card_deep": "Next: the quick check found a risk; the card below asks {n} field(s) for the deep checks.",
        "demo_hint": "Sheet 7 demo: 'load demo data' fills the card with illustrative values.",
        "demo_none": "No demo data for this sheet.",
        "demo_no_card": "No open data request card to fill.",
        "demo_loaded": "Demo data loaded: {n} illustrative value(s), marked as such in the card, the results and the report. They are not stored as plant data.",
        "stored_changed": "{n} stored value(s) changed (source engineer).",
        "stored_errors": "Not changed:",
        "stored_after_confirm": "{cr}: stored values can be changed before 'confirm' only.",
        "items_head": "Items in the affected area",
        "resize_short": "Change the {line} from {frm} to {to}.",
        "valve_short": "{verb} {valve} ({subtype}).",
        "lfl_short": "Replace {item} with an identical item (same {same}).",
        "speech_confirm": "Heard: \"{text}\". Press Enter to send, type a corrected text, or 'cancel'.",
    },
    "ar": {
        "confirm_head": "{cr} - يرجى تأكيد التغيير ({cls})",
        "resize": "تغيير {line} من {frm} إلى {to}، من {start} إلى {end}.",
        "from_mismatch": "ملاحظة: ذكرت {stated}؛ والقيمة في المخطط {frm}.",
        "pipes": "عدد الأنابيب في الخط: {n}.",
        "inline": "العناصر على الخط: {items}.",
        "insts": "الأجهزة على الخط: {items}.",
        "close_valve": "إغلاق {valve} ({subtype})، الحالة من {frm} إلى {to}؛ الخط من {start} إلى {end}.",
        "open_valve": "فتح {valve} ({subtype})، الحالة من {frm} إلى {to}؛ الخط من {start} إلى {end}.",
        "lfl": "استبدال {item} ({type}) بعنصر مطابق: نفس {same}.",
        "lfl_missing": "لم يذكر أنه مطابق في: {missing} (وهذا يجعله تغييراً حقيقياً).",
        "area_head": "المنطقة المتأثرة: {n} عنصراً، {p} أنبوب عملية. الحدود: {bounds}.",
        "area_types": "حسب النوع: {types}.",
        "loops": "حلقات التحكم في المنطقة (مراجعة الضبط): {loops}.",
        "unknown_eq": "معدات غير معروفة النوع في المنطقة (سيتم السؤال عنها): {items}.",
        "assumed_open": "{n} صمامات في المنطقة مفتوحة بافتراض فقط؛ وتعامل كمفتوحة.",
        "confirm_next": "التالي: اكتب 'confirm {cr}' أو 'أؤكد {cr}' لتشغيل الفحوصات، أو 'تصحيح: ...' لتعديل الطلب.",
        "corrected": "{cr} - تمت إعادة بناء التغيير حسب تصحيحك.",
        "results_head": "{cr} - نتائج الفحص المبدئي",
        "whatif_head": "مراجعة ماذا لو",
        "next_approve": "التالي: 'approve {cr}' أو 'اعتماد {cr}' يكتب نسخة جديدة من المخطط، و'reject {cr}' أو 'رفض {cr}' يلغي النسخة التجريبية.",
        "next_blocked_fail": "الاعتماد غير ممكن: {n} فحص بنتيجة FAIL. اكتب 'رفض {cr}' أو قدم طلب تغيير مصحح.",
        "next_card": "التالي: املأ بطاقة طلب البيانات أدناه (اكتب 'F01 = القيمة'، سطر لكل حقل). الفحوصات NEEDS DATA تعمل بعد اكتمالها.",
        "card_head": "{card} - طلب بيانات ({n} حقول، كلها مطلوبة؛ القيم النموذجية للاطلاع فقط ولا تستخدم في الحساب)",
        "card_errors": "لم تقبل {n} إجابة ({ids})؛ الأسباب مذكورة في البطاقة.",
        "answers_ok": "{cr} - تم تسجيل {n} إجابة.",
        "card_left": "ما زال {n} حقل مفتوحاً في {card}.",
        "approved": "تم اعتماد {cr} بواسطة {who}. نسخة المخطط الجديدة: {path}. التقرير: {report}.",
        "approve_conflict": "لم يتم اعتماد {cr}: التعديل لم يعد ينطبق على آخر نسخة معتمدة ({base}). ارفضه وافتح طلب تغيير جديد.",
        "rejected": "تم رفض {cr} بواسطة {who}؛ وألغيت النسخة التجريبية. التقرير: {report}.",
        "approve_blocked_state": "لا يمكن اعتماد {cr} في الحالة {state}.",
        "approve_blocked_needs": "لا يمكن اعتماد {cr}: ما زال {n} فحص بحاجة إلى بيانات NEEDS DATA.",
        "report_rejected": "{cr}: فشل التحقق من أرقام التقرير ({bad})؛ لم يتم الاعتماد. تم تسجيل الخطأ.",
        "no_cr": "لا يوجد طلب تغيير مفتوح. صف التغيير، مثال: قلل خط الطرد للمضخة <الوسم> من 6 انش إلى 4 انش.",
        "not_understood": "لم أتمكن من فهم طلب تغيير. المدعوم: تغيير قطر خط طرد أو سحب مضخة، فتح أو إغلاق صمام، استبدال بمثيل مطابق.",
        "tag_not_found": "الوسم '{target}' غير موجود في هذا المخطط. يرجى التحقق منه.",
        "tag_suggest": "الوسم في '{target}' غير موجود في المخطط. هل تقصد: {suggestions}؟ يرجى إعادة كتابة الطلب بالوسم الصحيح.",
        "tag_ambiguous": "'{target}' يطابق أكثر من عنصر: {candidates}. يرجى تحديد العنصر.",
        "need_new_size": "يرجى ذكر القطر الجديد لخط {target} (مثلاً 'إلى 4 انش').",
        "no_port": "{target} ليس له منفذ {side} في المخطط؛ حدد الخط عبر أحد صماماته.",
        "no_line": "لا يوجد خط عملية عند {target}.",
        "not_a_valve": "{target} هو {type} وليس صماماً.",
        "unsupported_kind": "نوع التغيير '{kind}' غير مدعوم بعد.",
        "confirmed": "تم تأكيد {cr} بواسطة {who}.",
        "state": "{cr}: الحالة {state}.",
        "confirm_head_short": "{cr} - يرجى التأكيد",
        "area_short": "المنطقة المتأثرة: {n} عنصراً، معروضة في العرض ثلاثي الأبعاد.",
        "conf_first": "عناصر قرئت بثقة منخفضة في هذه المنطقة ({n}): راجعها أولاً (راجع الآن)؛ تنتظر الفحوصات حتى يتم تأكيد أو تصحيح كل منها.",
        "conf_gate": "{cr}: الفحوصات بانتظار المراجعة. {n} عنصر في المنطقة المتأثرة قرئ بثقة منخفضة ولم يؤكد بعد. افتح المراجعة، أكد أو صحح، ثم أكد الطلب مرة أخرى.",
        "values_used": "القيم التي ستستخدم (للتغيير اكتب 'S1 = القيمة'):",
        "confirm_next_short": "التالي: 'confirm {cr}' أو 'أؤكد {cr}'، أو 'تصحيح: ...'.",
        "corrected_short": "{cr} - تم التصحيح: {what}.",
        "graph_lost": "بحث المخطط: إغلاق {valve} يترك {pumps} بلا مسار طرد.",
        "graph_kept": "بحث المخطط: كل المضخات تحتفظ بمسار طرد عند إغلاق {valve}.",
        "continues": "يستمر في مخطط آخر، لم يحلل: {sheets}.",
        "next_card_quick": "التالي: بيانات الفحص السريع ({n} حقل) في البطاقة أدناه.",
        "next_card_deep": "التالي: وجد الفحص السريع خطراً؛ البطاقة أدناه تطلب {n} حقل للفحوصات المعمقة.",
        "demo_hint": "عرض المخطط 7: 'load demo data' أو 'حمّل بيانات العرض' يملأ البطاقة بقيم توضيحية.",
        "demo_none": "لا توجد بيانات عرض لهذا المخطط.",
        "demo_no_card": "لا توجد بطاقة طلب بيانات مفتوحة.",
        "demo_loaded": "تم تحميل بيانات العرض: {n} قيمة توضيحية، معلمة كذلك في البطاقة والنتائج والتقرير، ولا تحفظ كبيانات للمصنع.",
        "stored_changed": "تم تغيير {n} قيمة محفوظة (المصدر: المهندس).",
        "stored_errors": "لم يتغير:",
        "stored_after_confirm": "{cr}: يمكن تغيير القيم المحفوظة قبل التأكيد فقط.",
        "items_head": "العناصر في المنطقة المتأثرة",
        "resize_short": "تغيير {line} من {frm} إلى {to}.",
        "valve_short": "{verb} {valve} ({subtype}).",
        "lfl_short": "استبدال {item} بعنصر مطابق (نفس {same}).",
        "speech_confirm": "سمعت: \"{text}\". اضغط Enter للإرسال، أو اكتب النص المصحح، أو 'cancel'.",
    },
}


def t(lang: str, key: str, **kw: Any) -> str:
    return T.get(lang, T["en"]).get(key, T["en"][key]).format(**kw)


def change_text(words: dict, cls: str, lang: str) -> str:
    a = words["action"]
    out: list[str] = []
    if a == "resize_line":
        line = words["line"] + (f" ({', '.join(words['line_numbers'])})" if words["line_numbers"] else "")
        out.append(t(lang, "resize", line=line, frm=words["from"], to=words["to"], start=words["start"], end=words["end"]))
        if words.get("from_mismatch"):
            out.append(t(lang, "from_mismatch", stated=words["stated_from"], frm=words["from"]))
        out.append(t(lang, "pipes", n=words["n_pipes"]))
        if words["inline"]:
            out.append(t(lang, "inline", items=", ".join(words["inline"])))
        if words["instruments"]:
            out.append(t(lang, "insts", items=", ".join(words["instruments"])))
    elif a in ("close_valve", "open_valve"):
        out.append(t(lang, a, valve=words["valve"], subtype=words["subtype"].replace("_", " "), frm=words["from"],
                     to=words["to"], start=words["start"], end=words["end"]))
    else:
        out.append(t(lang, "lfl", item=words["item"], type=words["type"], same=", ".join(words["same"])))
        if words["not_stated"]:
            out.append(t(lang, "lfl_missing", missing=", ".join(words["not_stated"])))
    return "\n".join(out)


def area_text(area: dict, lang: str) -> str:
    bounds = ", ".join(f"{b['label']} ({b['reason']})" for b in area["bounds"]) or "-"
    types = ", ".join(f"{k} {v}" for k, v in area["by_type"].items() if k != "junction")
    out = [t(lang, "area_head", n=area["n_items"], p=area["n_pipes"], bounds=bounds), t(lang, "area_types", types=types)]
    if area["control_loops"]:
        out.append(t(lang, "loops", loops=", ".join(f"{x['label']} ({x['subtype']})" for x in area["control_loops"])))
    if area["unknown_equipment"]:
        out.append(t(lang, "unknown_eq", items=", ".join(x["label"] for x in area["unknown_equipment"])))
    if area.get("assumed_open_valves"):
        out.append(t(lang, "assumed_open", n=area["assumed_open_valves"]))
    return "\n".join(out)


def results_table(results: list[dict]) -> str:
    rows = ["| id | check | item | verdict | reason |", "|---|---|---|---|---|"]
    for r in results:
        rows.append(f"| {r['id']} | {r['name']} | {r['item']} | {r['verdict']} | {r['reason'].replace('|', '/')} |")
    return "\n".join(rows)


def whatif_list(whatif: list[dict]) -> str:
    return "\n".join(f"{i}. {w['what_if']}: {w['verdict']} - {w['reason']}" for i, w in enumerate(whatif, 1))


def card_form(card: dict, lang: str) -> str:
    """CLI rendering of the card JSON as a numbered form."""
    rows = [t(lang, "card_head", card=card["card_id"], n=len(card["fields"]))]
    for f in card["fields"]:
        cur = f["current"]
        cur_txt = "missing" if cur["value"] is None else f"{cur['value']}{' ' + cur['unit'] if cur.get('unit') else ''}, {cur['source']}"
        line = f"{f['field_id']}. {f['item_tag']} | {f['label']} [{f['unit']}] | now: {cur_txt}"
        if f["choices"]:
            line += f" | choose: {' / '.join(f['choices'])}"
        if f["range"]:
            line += f" | range {f['range']['min']} to {f['range']['max']}"
        if f["format"]:
            line += f" | format: {f['format']}"
        if f["hint"]:
            line += f" | typical, for reference: {f['hint']['text']} ({f['hint']['source']})"
        line += f" | for: {'; '.join(f['why'])}"
        if f["answer"] is not None:
            line += f" | answered: {f['answer']['value']}"
        if f["error"]:
            line += f" | NOT ACCEPTED: {f['error']}"
        rows.append(line)
    return "\n".join(rows)


# ------------------------------------------------------------------ short replies (Part A6)

def field_name(key: str, lang: str) -> str:
    from .labels import field_name as fn
    return fn(key, lang)


def _line_ar(line: str) -> str:
    from .labels import item_ar
    return item_ar(line)


def change_line(words: dict, lang: str) -> str:
    """The change in one line (line numbers, inline items and instruments go to the details)."""
    a = words["action"]
    if a == "resize_line":
        line = words["line"] if lang == "en" else _line_ar(words["line"])
        frm = words["stated_from"] or words["from"].split(" (")[0]
        return t(lang, "resize_short", line=line, frm=frm, to=words["to"])
    if a in ("close_valve", "open_valve"):
        verb = {("close_valve", "en"): "Close", ("open_valve", "en"): "Open",
                ("close_valve", "ar"): "إغلاق", ("open_valve", "ar"): "فتح"}[(a, lang if lang in ("en", "ar") else "en")]
        st = words["subtype"].replace("_", " ")
        if st in words["valve"] or st == "unknown":
            return f"{verb} {words['valve']}."
        return t(lang, "valve_short", verb=verb, valve=words["valve"], subtype=st)
    return t(lang, "lfl_short", item=words["item"], same=", ".join(words["same"]))


def word_diff(old: dict, new: dict, lang: str) -> str:
    """After a correction, only what changed: 'now 4 in instead of 3 in'."""
    out = []
    keys = ("to", "line", "valve", "item", "same", "action")
    for k in keys:
        if k in old and k in new and old[k] != new[k]:
            o = ", ".join(old[k]) if isinstance(old[k], list) else old[k]
            n = ", ".join(new[k]) if isinstance(new[k], list) else new[k]
            if k in ("line", "valve", "item") and lang == "ar":
                o, n = _line_ar(str(o)), _line_ar(str(n))
            out.append(f"الآن {n} بدلاً من {o}" if lang == "ar" else f"now {n} instead of {o}")
    if not out:
        return "لا تغيير" if lang == "ar" else "no change"
    return "; ".join(out)


def conf_row(r: dict) -> str:
    from .confidence import row_text
    return row_text(r)


def stored_row(x: dict, lang: str) -> str:
    unit = "" if x.get("unit") in (None, "", "-") else f" {x['unit']}"
    item = x["item"] if lang == "en" else _line_ar(x["item"])
    return f"{x['sid']} {item}, {field_name(x['key'], lang)}: {x['value']}{unit} ({x['source']})"


def graph_search(ctx: Any, lang: str) -> str:
    if ctx.intent.kind != "close_valve" or not ctx.plan.target:
        return ""
    from . import triggers as trg
    lost = trg.blocked_pumps(ctx)
    valve = ctx.gi.label(ctx.plan.target)
    if lost:
        return t(lang, "graph_lost", valve=valve, pumps=", ".join(ctx.gi.label(p) for p in lost))
    return t(lang, "graph_kept", valve=valve)


def continues_text(area: dict, lang: str) -> str:
    c = area.get("continues") or []
    return t(lang, "continues", sheets=", ".join(c)) if c else ""


def items_list(gi: Any, area: dict, lang: str) -> str:
    """Full item list of the affected area by type (details block; complete in the log and report)."""
    if not area:
        return ""
    by: dict[str, list[str]] = {}
    for n in area.get("nodes", []):
        typ = gi.node_type(n)
        if typ == "junction":
            continue
        by.setdefault(typ, []).append(gi.label(n))
    rows = [t(lang, "items_head")]
    for typ, labels in sorted(by.items()):
        rows.append(f"- {typ} ({len(labels)}): " + ", ".join(sorted(set(labels))))
    cont = continues_text(area, lang)
    if cont:
        rows.append(cont)
    return "\n".join(rows)
