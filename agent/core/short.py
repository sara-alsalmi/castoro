"""Short chat replies (Part 2): one line per check, one line per stored value, assumptions, deep-check reason.

Everything long (formulas, inputs, sources, item lists) goes to the Details block and the report. Check names,
verdicts and reasons are given in English and Arabic; tags, units and numbers stay left to right. Numbers
are never computed here: they are copied from the check results and stored values (display rounding only
for the stored-value lines, the full value is in Details and the report).
"""
from __future__ import annotations

import re
from typing import Any, Optional

VERDICT = {
    "en": {"PASS": "PASS", "FAIL": "FAIL", "NEEDS DATA": "NEEDS DATA", "NOT RUN": "NOT RUN"},
    "ar": {"PASS": "مقبول", "FAIL": "غير مقبول", "NEEDS DATA": "تنقصه بيانات", "NOT RUN": "لم يُشغَّل"},
}

# full check name -> (short English, Arabic as an engineer would write it)
CHECK_NAMES: dict[str, tuple[str, str]] = {
    "Line velocity and pressure drop, old vs new size": ("Line velocity and pressure drop", "سرعة الخط وهبوط الضغط"),
    "Velocity and pressure drop of the line it opens": ("Line velocity and pressure drop", "سرعة الخط وهبوط الضغط"),
    "Like-for-like confirmation (same type, size, class, materials, fail position)": ("Like-for-like", "استبدال بمثيل مطابق"),
    "Pump head at the new operating point (system curve vs pump curve)": ("Pump operating point", "نقطة تشغيل المضخة"),
    "NPSH available vs required at the new flow": ("NPSH", "صافي الرفع الموجب عند السحب"),
    "Instrument identification": ("Instrument type", "تحديد نوع الجهاز"),
    "Alarm and trip set points still meaningful": ("Alarm and trip set points", "نقاط الإنذار والفصل"),
    "Instrument range and set points": ("Instrument range and set points", "مدى الجهاز ونقاط الضبط"),
    "Control valve capacity (required vs rated Cv)": ("Control valve capacity", "سعة صمام التحكم"),
    "Orifice plate beta ratio and differential pressure": ("Orifice plate", "صفيحة الفتحة (orifice)"),
    "Equipment identification (type unknown on the drawing)": ("Equipment type", "تحديد نوع المعدة"),
    "Fail position stated and consistent with the change": ("Fail position", "وضع الصمام عند العطل"),
    "Pump minimum flow / deadhead": ("Pump minimum flow", "أدنى تدفق للمضخة"),
    "Pump suction isolated (running dry)": ("Pump suction", "سحب المضخة"),
    "Motor power at the new operating point": ("Motor power", "قدرة المحرك"),
    "Pump flow after opening (run-out)": ("Pump flow after opening", "تدفق المضخة بعد الفتح"),
    "Flange rating vs pump shut-off pressure upstream (ASME B16.5)": ("Flange rating", "تصنيف الشفّات"),
    "Thermal relief of a blocked-in liquid-full section": ("Thermal relief", "التنفيس الحراري"),
    "Tank level: time to overflow or run dry at the new flows": ("Tank level", "مستوى الخزان"),
    "Check valve on each parallel pump discharge (reverse flow)": ("Check valves on parallel pumps", "صمامات عدم الرجوع للمضخات المتوازية"),
}

# what the quick check is called in "3 values needed for the line check"
QUICK_NAME = {
    "resize_line": ("line check", "فحص الخط"),
    "open_valve": ("line check", "فحص الخط"),
    "close_valve": ("valve check", "فحص الصمام"),
    "replace_like_for_like": ("like-for-like check", "فحص الاستبدال"),
}

N = r"(-?\d+(?:\.\d+)?)"
# (pattern on the English reason, short English, Arabic); groups are numbers / tags copied as they are
REASONS: list[tuple[str, str, str]] = [
    (rf"velocity {N} m/s above limit {N} m/s", "velocity {0} m/s above the {1} m/s limit",
     "السرعة {0} m/s أعلى من الحد {1} m/s"),
    (rf"velocity {N} m/s <= limit {N} m/s", "velocity {0} m/s within the {1} m/s limit",
     "السرعة {0} m/s ضمن الحد {1} m/s"),
    (rf"velocity {N} m/s <= {N} m/s", "velocity {0} m/s within the {1} m/s limit", "السرعة {0} m/s ضمن الحد {1} m/s"),
    (rf"pressure drop {N} bar/100 m above limit {N} bar/100 m", "pressure drop {0} bar/100 m above the {1} limit",
     "هبوط الضغط {0} bar/100 m أعلى من الحد {1}"),
    (rf"pressure drop {N} bar/100 m <= {N} bar/100 m", "pressure drop {0} bar/100 m within the {1} limit",
     "هبوط الضغط {0} bar/100 m ضمن الحد {1}"),
    (rf"pressure drop {N} bar \(was {N} bar\), no company limit stored", "pressure drop {0} bar (was {1} bar), no limit stored",
     "هبوط الضغط {0} bar (كان {1} bar)، ولا يوجد حد معتمد"),
    (rf"pressure drop {N} bar, no company limit stored", "pressure drop {0} bar, no limit stored",
     "هبوط الضغط {0} bar، ولا يوجد حد معتمد"),
    (rf"line loss increase {N} % > {N} % trigger", "line loss rose {0} % (limit {1} %)",
     "زاد فقد الخط {0} % (الحد {1} %)"),
    (rf"line loss increase {N} % <= {N} % trigger and velocity {N} m/s <= {N} m/s",
     "line loss rose {0} % (trigger {1} %), velocity {2} m/s within {3} m/s",
     "زاد فقد الخط {0} % (حد التحفيز {1} %)، والسرعة {2} m/s ضمن {3} m/s"),
    (rf"operating (flow and pump head|flow) change {N} % <= {N} % trigger",
     "operating {0} change {1} %, within the {2} % trigger",
     "تغيّر {0} {1} %، ضمن حد التحفيز {2} %"),
    (rf"new flow {N} m3/h below pump minimum continuous flow {N} m3/h", "new flow {0} m3/h below the pump minimum {1} m3/h",
     "التدفق الجديد {0} m3/h أقل من أدنى تدفق للمضخة {1} m3/h"),
    (rf"new flow {N} m3/h below required process flow {N} m3/h", "new flow {0} m3/h below the required {1} m3/h",
     "التدفق الجديد {0} m3/h أقل من المطلوب {1} m3/h"),
    (rf"new operating point {N} m3/h at {N} m;.*", "new operating point {0} m3/h at {1} m, flows above the minimums",
     "نقطة التشغيل الجديدة {0} m3/h عند {1} m، والتدفق فوق الحدود الدنيا"),
    (rf"NPSHa {N} m >= NPSHr {N} m \+ margin {N} m", "NPSHa {0} m covers NPSHr {1} m plus {2} m margin",
     "NPSHa {0} m يغطي NPSHr {1} m مع هامش {2} m"),
    (rf"NPSHa {N} m < NPSHr {N} m \+ margin {N} m", "NPSHa {0} m below NPSHr {1} m plus {2} m margin",
     "NPSHa {0} m أقل من NPSHr {1} m مع هامش {2} m"),
    (r"change on the discharge side; new pump flow not computed \(pump check not run\)",
     "pump flow not computed yet (pump check not run)", "لم يُحسب تدفق المضخة بعد (فحص المضخة لم يُشغَّل)"),
    (r"change on the discharge side and the new pump flow is not above the design flow",
     "discharge-side change; pump flow not above design", "التغيير في جهة الطرد والتدفق لا يتجاوز التصميمي"),
    (r"change on the suction side of the pump", "change on the pump suction side", "التغيير في جهة سحب المضخة"),
    (rf"new pump flow {N} % above the design flow", "pump flow {0} % above design", "تدفق المضخة أعلى من التصميمي بنسبة {0} %"),
    (r"operating flow and pressure after the change not computed \(pump check not run\)",
     "operating point not computed yet (pump check not run)", "لم تُحسب نقطة التشغيل بعد (فحص المضخة لم يُشغَّل)"),
    (rf"operating flow changes by {N} % > {N} %", "operating flow changes {0} %, above {1} %",
     "يتغير تدفق التشغيل {0} %، أكثر من {1} %"),
    (rf"pump head \(discharge pressure\) changes by {N} % > {N} %", "pump head changes {0} %, above {1} %",
     "يتغير رفع المضخة {0} %، أكثر من {1} %"),
    (r"line loss before and after the change not computed", "line loss not computed yet", "لم يُحسب فقد الخط بعد"),
    (r"the tank's inflow and outflow paths do not go through the changed (line|valve)",
     "tank flows do not pass the changed {0}", "تدفقات الخزان لا تمر عبر {0} المتغيّر"),
    (r"the tank's flow path goes through the changed (line|valve)", "tank flow passes the changed {0}",
     "تدفق الخزان يمر عبر {0} المتغيّر"),
    (r"in and out flows balance; level steady", "in and out flows balance", "التدفق الداخل يساوي الخارج والمستوى ثابت"),
    (rf"time to (overflow|run dry) {N} min >= response time.*", "time to {0} {1} min, enough for the operator",
     "زمن {0} {1} min يكفي لاستجابة المشغل"),
    (rf"time to (overflow|run dry) {N} min < response time.*", "time to {0} {1} min, shorter than the response time",
     "زمن {0} {1} min أقصر من زمن استجابة المشغل"),
    (r"minimum-flow protection not stated", "minimum-flow protection not stated", "لم تُذكر حماية أدنى تدفق"),
    (r"(.+) loses every discharge path and has no minimum-flow protection",
     "{0} loses its discharge path, no minimum-flow protection", "{0} يفقد مسار الطرد ولا توجد حماية أدنى تدفق"),
    (r"(.+) has minimum-flow protection \(engineer\)", "{0} has minimum-flow protection", "{0} لديه حماية أدنى تدفق"),
    (r"(.+) loses every discharge path; its recirculation must still pass the pump minimum flow",
     "{0} loses its discharge path; recirculation checked", "{0} يفقد مسار الطرد؛ يُفحص تدفق إعادة التدوير"),
    (r"new pump operating point computed", "new operating point computed", "حُسبت نقطة التشغيل الجديدة"),
    (rf"shaft power {N} kW <= motor rating {N} kW", "shaft power {0} kW within the {1} kW motor",
     "قدرة العمود {0} kW ضمن قدرة المحرك {1} kW"),
    (rf"shaft power {N} kW > motor rating {N} kW", "shaft power {0} kW above the {1} kW motor",
     "قدرة العمود {0} kW أعلى من قدرة المحرك {1} kW"),
    (r"flow sharing after opening is not calculated by Súndoq.*", "not calculated by Súndoq; check with a hydraulic model",
     "لا يحسبه سُندُق؛ يُراجع بنموذج هيدروليكي"),
    (r"other pumps share this line flow.*", "other pumps share the line; needs a hydraulic network model",
     "مضخات أخرى تشارك الخط؛ يحتاج نموذج شبكة هيدروليكي"),
    (r"every pump keeps a discharge path; the line does not see pump shut-off pressure",
     "every pump keeps a discharge path", "كل المضخات تحتفظ بمسار طرد"),
    (r"blocked-in question not answered", "blocked-in question not answered", "لم تتم الإجابة عن سؤال الحجز"),
    (r"the closed section can stay liquid-full and blocked at both ends \(engineer\)",
     "section can be blocked in liquid-full", "المقطع قد يُحجز ممتلئاً بالسائل"),
    (r"the closed section cannot be blocked in liquid-full \(engineer\)",
     "section cannot be blocked in liquid-full", "المقطع لا يمكن حجزه ممتلئاً بالسائل"),
    (r"valve type unknown on the drawing", "valve type unknown on the drawing", "نوع الصمام غير معروف في المخطط"),
    (r"(.+) valve has a fail-safe actuator", "{0} valve has a fail-safe actuator", "صمام {0} له مشغّل بوضع أمان"),
    (r"(.+) valve: no fail-safe actuator.*", "{0} valve has no fail-safe actuator", "صمام {0} بلا مشغّل بوضع أمان"),
    (r"(.+) valve is not actuated; no fail position", "{0} valve is not actuated", "صمام {0} غير مزوّد بمشغّل"),
    (r"fail position '(.+)' matches required '(.+)'", "fail position {0} as required", "وضع الصمام عند العطل {0} كما هو مطلوب"),
    (r"fail position '(.+)' differs from required '(.+)'", "fail position {0}, required {1}",
     "وضع الصمام عند العطل {0} والمطلوب {1}"),
    (rf"flow through pump {N} m3/h >= minimum {N} m3/h", "flow {0} m3/h above the {1} m3/h minimum",
     "التدفق {0} m3/h فوق الحد الأدنى {1} m3/h"),
    (rf"deadhead \(no flow path\): {N} m3/h < minimum {N} m3/h", "deadhead: {0} m3/h, minimum {1} m3/h",
     "تشغيل على صمام مغلق: {0} m3/h والحد الأدنى {1} m3/h"),
    (rf"below minimum continuous flow: {N} m3/h < minimum {N} m3/h", "flow {0} m3/h below the {1} m3/h minimum",
     "التدفق {0} m3/h أقل من الحد الأدنى {1} m3/h"),
    (r"no suction source; the pump is stopped before closing \(engineer\)", "no suction; pump stopped first",
     "لا مصدر للسحب؛ تُوقف المضخة قبل الإغلاق"),
    (r"no suction source while the pump runs: .*", "no suction while the pump runs: it would run dry",
     "لا مصدر للسحب والمضخة تعمل: ستعمل جافة وتتكهف"),
    (r"no thermal relief need \(not blocked in liquid-full with heat input\)", "no thermal relief needed",
     "لا حاجة لتنفيس حراري"),
    (r"blocked-in liquid-full section with heat input; thermal relief installed", "thermal relief installed",
     "صمام التنفيس الحراري مركّب"),
    (r"blocked-in liquid-full section with heat input and no thermal relief", "blocked in with heat input, no thermal relief",
     "مقطع محجوز مع مصدر حرارة وبلا تنفيس حراري"),
    (r"no check valve on discharge of (.+)", "no check valve on {0}", "لا يوجد صمام عدم رجوع على {0}"),
    (r"check valve present on discharge of (.+)", "check valve on {0}", "صمام عدم رجوع موجود على {0}"),
    (r"engineer confirmed an identical replacement; no process conditions change", "identical replacement confirmed",
     "تم تأكيد الاستبدال المطابق"),
    (r"not stated as identical: (.+)", "not stated as identical: {0}", "لم يُذكر أنه مطابق في: {0}"),
    (r"identified by the engineer as (.+?)(;.*)?", "identified as {0}", "حُدّد على أنه {0}"),
    (r"instrument type unknown on the drawing", "instrument type unknown", "نوع الجهاز غير معروف"),
    (r"equipment type unknown; no check runs on it until identified", "equipment type unknown", "نوع المعدة غير معروف"),
    (r"no alarm or trip set points on this instrument", "no alarm or trip set points", "لا توجد نقاط إنذار أو فصل"),
    (rf"set points bracket the new value {N} ?(.*)", "set points still bracket {0} {1}", "نقاط الضبط ما زالت تحيط بـ {0} {1}"),
    (rf"{N}(.*) inside range {N}-{N}.*", "{0}{1} inside range {2}-{3}", "{0}{1} ضمن المدى {2}-{3}"),
    (rf"{N}(.*) outside range {N}-{N}.*", "{0}{1} outside range {2}-{3}", "{0}{1} خارج المدى {2}-{3}"),
]

AR_WORDS = {"line": "الخط", "valve": "الصمام", "overflow": "الفيضان", "run dry": "التفريغ",
            "flow and pump head": "تدفق التشغيل ورفع المضخة", "flow": "تدفق التشغيل"}


def check_name(name: str, lang: str) -> str:
    en, ar = CHECK_NAMES.get(name, (name, name))
    if name.startswith("Transmitter range covers"):
        en, ar = "Transmitter range", "مدى المرسل"
    return ar if lang == "ar" else en


def reason(r: dict, lang: str, n_values: Optional[int] = None, unknown: bool = False) -> str:
    """One short reason for one check; never internal input names."""
    v = r["verdict"]
    if v == "NEEDS DATA":
        if n_values:
            if lang == "ar":
                return ("تحتاج قيمة واحدة من البطاقة" if n_values == 1 else "تحتاج قيمتين من البطاقة" if n_values == 2
                        else f"تحتاج {n_values} قيم من البطاقة" if 3 <= n_values % 100 <= 10 else f"تحتاج {n_values} قيمة من البطاقة")
            return f"waiting for {n_values} value{'s' if n_values != 1 else ''} (card)"
        if unknown:   # no card left: the engineer marked the values unknown
            return "القيمة غير معروفة، لم يُفحص" if lang == "ar" else "value unknown, not checked"
        return "بانتظار قيم البطاقة" if lang == "ar" else "waiting for values (card)"
    text = str(r.get("reason") or "")
    first = text.split("; ")[0]
    for pat, en, ar in REASONS:
        m = re.fullmatch(pat, text) or re.fullmatch(pat, first)   # some reasons contain "; " themselves
        if m:
            groups = [g for g in m.groups() if g is not None] if m.groups() else []
            if lang == "ar":
                groups = [AR_WORDS.get(g, g) for g in groups]
            return (ar if lang == "ar" else en).format(*groups)
    return first


def check_rows(results: list[dict], lang: str, card: Optional[dict] = None, unknown: bool = False) -> list[dict]:
    """Structured rows for the panel (name, verdict, reason) plus the verdict code for styling."""
    out = []
    for r in results:
        n = None
        if card is not None and r["verdict"] == "NEEDS DATA":
            n = sum(1 for f in card["fields"] if any(w.startswith(r["id"] + " ") for w in f.get("why", []))) or None
        out.append({"id": r["id"], "name": check_name(r["name"], lang), "item": r["item"], "verdict": r["verdict"],
                    "verdict_label": VERDICT.get(lang, VERDICT["en"])[r["verdict"]], "reason": reason(r, lang, n, unknown and card is None),
                    "source": sources(r, lang), "what_if": r.get("what_if")})
    return out


def sources(r: dict, lang: str, most: int = 3) -> str:
    """Where the values of one check come from, short: 'demo, illustrative; counted on the P&ID; API RP 14E ...'.
    Engineer and demo values first, then the drawing, then references."""
    if r["verdict"] == "NOT RUN":
        return ""
    seen: list[str] = []
    order = []
    for inp in r.get("inputs", []):
        raw = str(inp.get("source", ""))
        txt, _ = short_source(raw, lang)
        if not txt or txt in seen:
            continue
        seen.append(txt)
        rank = 0 if raw.startswith(("engineer", "demo")) else 1 if raw.startswith("drawing") else 2
        order.append((rank, len(order), txt))
    picked = [t for _, _, t in sorted(order)[:most]]
    more = len(order) - len(picked)
    if more > 0:
        picked.append(f"+{more} في التفاصيل" if lang == "ar" else f"+{more} in Details")
    return "؛ ".join(picked) if lang == "ar" else "; ".join(picked)


def verdict_line(cr_id: str, results: list[dict], lang: str, card: bool = False) -> str:
    """The first sentence of a results reply: fails (named), still needs data, or passes."""
    from .render import t
    rows = [r for r in results if not r.get("what_if")]
    fails = [r for r in rows if r["verdict"] == "FAIL"]
    if fails:
        sep = "، " if lang == "ar" else ", "
        return t(lang, "verdict_fail", cr=cr_id, n=len(fails), names=sep.join(check_name(r["name"], lang) for r in fails))
    needs = [r for r in rows if r["verdict"] == "NEEDS DATA"]
    if needs:
        return t(lang, "verdict_needs", cr=cr_id, n=len(needs))
    if card:                                  # values asked before a check can even be listed
        return t(lang, "verdict_wait", cr=cr_id)
    ran = [r for r in rows if r["verdict"] == "PASS"]
    if ran:
        return t(lang, "verdict_pass", cr=cr_id, n=len(ran))
    return t(lang, "verdict_none", cr=cr_id)


def _n(x: float) -> str:
    return f"{float(x):g}"


def key_result(results: list[dict], lang: str) -> str:
    """One line with the numbers an engineer looks at first (line and pump checks that ran); '' if none."""
    ar = lang == "ar"
    parts: list[str] = []
    for r in results:
        if r.get("what_if") or r["verdict"] not in ("PASS", "FAIL"):
            continue
        o = r.get("outputs") or {}
        if r.get("tool") == "pump_operating_point" and "new_flow_m3h" in o and "design_flow_m3h" in o:
            req = o.get("required_flow_m3h")
            s = (f"تدفق المضخة من {_n(o['design_flow_m3h'])} إلى {_n(o['new_flow_m3h'])} m3/h" if ar
                 else f"pump flow {_n(o['design_flow_m3h'])} to {_n(o['new_flow_m3h'])} m3/h")
            if req is not None:
                s += f" (المطلوب {_n(req)})" if ar else f" (required {_n(req)})"
            parts.append(s)
        elif r.get("tool") == "line_change_check" and "velocity_new_m_s" in o:
            lim = o.get("velocity_limit_m_s")
            if "velocity_old_m_s" in o:
                v = (f"سرعة الخط من {_n(o['velocity_old_m_s'])} إلى {_n(o['velocity_new_m_s'])} m/s" if ar
                     else f"line velocity {_n(o['velocity_old_m_s'])} to {_n(o['velocity_new_m_s'])} m/s")
            else:
                v = f"سرعة الخط {_n(o['velocity_new_m_s'])} m/s" if ar else f"line velocity {_n(o['velocity_new_m_s'])} m/s"
            if lim is not None:
                v += f" (الحد {_n(lim)})" if ar else f" (limit {_n(lim)})"
            parts.append(v)
            if "dp_new_bar" in o:
                parts.append((f"فقد الضغط من {_n(o['dp_old_bar'])} إلى {_n(o['dp_new_bar'])} bar" if ar
                              else f"pressure drop {_n(o['dp_old_bar'])} to {_n(o['dp_new_bar'])} bar")
                             if "dp_old_bar" in o else
                             (f"فقد الضغط {_n(o['dp_new_bar'])} bar" if ar else f"pressure drop {_n(o['dp_new_bar'])} bar"))
    if not parts:
        return ""
    line = "؛ ".join(parts) if ar else "; ".join(parts)
    return line + "." if ar else line[0].upper() + line[1:] + "."


def check_lines(rows: list[dict]) -> list[str]:
    """Text form of the rows (CLI and logs): '- C01 Line velocity ...: FAIL, velocity ...'."""
    out = []
    for x in rows:
        sep = "، " if re.search(r"[؀-ۿ]", x["verdict_label"]) else ", "
        src = f" ({x['source']})" if x.get("source") else ""
        out.append(f"- {x['id']} {x['name']}: {x['verdict_label']}{sep}{x['reason']}{src}")
    return out


def deep_reason(results: list[dict], n_fields: int, lang: str, checks: Optional[list[str]] = None) -> str:
    """'Velocity 10.1 m/s is above the 3.86 m/s limit, so the pump check needs 4 values.'"""
    fired = [r for r in results if r.get("tier") == "deep" and r["verdict"] == "NEEDS DATA" and r.get("trigger")]
    if not fired:
        return ""
    first = fired[0]
    why = str(first["trigger"]).split("; ")
    pick = next((w for w in why if w.startswith("velocity")), why[0])
    m = re.fullmatch(rf"velocity {N} m/s above limit {N} m/s", pick)
    # every check the card's values are for (e.g. pump operating point and motor power on one card)
    names = list(dict.fromkeys(check_name(c, lang) for c in (checks or [first["name"]])))
    if lang == "ar":
        name = names[0] if len(names) == 1 else "، ".join(names[:-1]) + " و" + names[-1]
    else:
        name = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    if m:
        cause = (f"السرعة {m.group(1)} m/s أعلى من الحد {m.group(2)} m/s" if lang == "ar"
                 else f"Velocity {m.group(1)} m/s is above the {m.group(2)} m/s limit")
    else:
        cause = reason({"verdict": "FAIL", "reason": pick}, lang)
    if lang == "ar":
        need = ("قيمة واحدة" if n_fields == 1 else "قيمتين" if n_fields == 2
                else f"{n_fields} قيم" if 3 <= n_fields % 100 <= 10 else f"{n_fields} قيمة")
        return f"{cause}، لذلك أحتاج {need} لفحص {name}."
    return f"{cause[:1].upper() + cause[1:]}, so I need {n_fields} value{'s' if n_fields != 1 else ''} to check the {name.lower()}."


# ------------------------------------------------------------------ stored / reference values

VALUE_NAMES = {
    "inside_diameter": ("Inside diameter", "القطر الداخلي"),
    "inside_diameter_existing": ("Inside diameter", "القطر الداخلي"),
    "roughness": ("Pipe roughness", "خشونة الأنبوب"),
    "velocity_limit": ("Velocity limit", "حد السرعة"),
    "dp_limit": ("Pressure drop limit", "حد هبوط الضغط"),
    "flow_rate": ("Design flow", "التدفق التصميمي"),
    "expected_flow": ("Expected flow", "التدفق المتوقع"),
    "length": ("Straight length", "طول الأنابيب المستقيمة"),
    "fittings": ("Valves and fittings", "الصمامات والوصلات"),
    "fluid": ("Fluid", "المائع"),
    "existing_nps": ("Size before the change", "القطر قبل التغيير"),
}


def _num(v: Any) -> str:
    """Display form: at most one decimal for long decimals (the full value is in Details and the report)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        f = float(v)
        if f.is_integer():
            return str(int(f))
        s = repr(f)
        if "e" in s or "." not in s:
            return s
        if len(s.split(".")[1]) >= 2 and abs(f) >= 10:
            from decimal import ROUND_HALF_UP, Decimal
            return str(Decimal(s).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        return s
    return str(v)


def short_source(src: str, lang: str) -> tuple[str, bool]:
    """(short citation, is an assumption)."""
    s = src or ""
    if "B36.10M" in s and "STD" in s:
        return ("ASME B36.10M، بافتراض جدول السماكة STD" if lang == "ar" else "ASME B36.10M, STD wall assumed"), True
    if "Moody" in s:
        return ("Moody 1944، فولاذ تجاري" if lang == "ar" else "Moody 1944, commercial steel"), False
    if "14E" in s:
        return (("API RP 14E، مرجع غير محقق" if lang == "ar" else "API RP 14E, reference not verified"), False)
    if s.startswith("drawing") and "counted" in s:
        return (("معدودة من المخطط" if lang == "ar" else "counted on the P&ID"), False)
    m = re.search(r"(CR-\d+)", s)
    if s.startswith("engineer") or s.startswith("stored"):
        tag = m.group(1) if m else ""
        if "stored" not in s:
            return ("أدخلها المهندس" if lang == "ar" else "engineer"), False
        return ((f"محفوظة من المهندس {tag}" if lang == "ar" else f"stored, engineer {tag}").strip(), False)
    m2 = re.match(r"computed by (C\d+\w*)", s)
    if m2:
        return (f"محسوبة في {m2.group(1)}" if lang == "ar" else f"computed by {m2.group(1)}"), False
    if "IAPWS" in s:
        return ("خصائص الماء IAPWS" if lang == "ar" else "IAPWS water properties"), False
    if "illustrative" in s or s.startswith("demo"):
        return ("عرض توضيحي" if lang == "ar" else "demo, illustrative"), False
    first = s.split(";")[0].split(" via ")[0]
    return first.replace("reference: ", "").replace("rule: ", ""), False


def value_rows(stored: list[dict], lang: str) -> list[dict]:
    """Merge 'existing / new inside diameter' into one row; one short line per value."""
    rows: list[dict] = []
    by_key = {x["key"]: x for x in stored}
    done: set[str] = set()
    for x in stored:
        if x["sid"] in done:
            continue
        key = x["key"]
        name_en, name_ar = VALUE_NAMES.get(key, (key.replace("_", " "), key.replace("_", " ")))
        unit = "" if x.get("unit") in (None, "", "-") else x["unit"]
        src, assumed = short_source(x.get("source", ""), lang)
        row = {"sids": [x["sid"]], "label": name_ar if lang == "ar" else name_en, "from": None,
               "value": _num(x["value"]), "unit": unit, "source": src, "assumption": assumed,
               "full": [f"{x['sid']} {x['item']}, {x['key']}: {x['value']} {unit} ({x.get('source', '')})".strip()]}
        if key == "inside_diameter_existing" and "inside_diameter" in by_key:
            new = by_key["inside_diameter"]
            row.update({"sids": [x["sid"], new["sid"]], "from": _num(x["value"]), "value": _num(new["value"])})
            row["full"].append(f"{new['sid']} {new['item']}, {new['key']}: {new['value']} {unit} ({new.get('source', '')})")
            done.add(new["sid"])
        elif key == "inside_diameter" and "inside_diameter_existing" in by_key:
            continue                          # merged into the existing-diameter row
        row["prefill"] = f"{row['sids'][-1]} = "          # the new value (merged diameter row: the new size)
        rows.append(row)
        done.add(x["sid"])
    return rows


def value_line(r: dict) -> str:
    v = f"{r['from']} -> {r['value']}" if r["from"] is not None else r["value"]
    return f"- {'/'.join(r['sids'])} {r['label']} {v}{(' ' + r['unit']) if r['unit'] else ''} ({r['source']})"


def assumption_rows(cr_area: dict, confirmed_open: bool, lang: str) -> list[dict]:
    n = int(cr_area.get("assumed_open_valves") or 0)
    if not n or confirmed_open:
        return []
    text = (f"{n} صمامات مفتوحة بالافتراض (لا تُعرف حالتها من المخطط)" if lang == "ar"
            else f"{n} valves open by assumption (state not on the drawing)")
    return [{"key": "valves_open", "text": text, "action": "valves open confirmed",
             "action_label": "أؤكد أنها مفتوحة" if lang == "ar" else "Confirm open"}]


def limit_lines(text: str, n: int = 5) -> str:
    lines = [x for x in text.split("\n") if x.strip()]
    return "\n".join(lines[:n])
