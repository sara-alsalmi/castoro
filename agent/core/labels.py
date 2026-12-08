"""Display labels shared by the chat replies and the viewer bridge: short field names, Arabic choices,
Arabic item forms. Display only: values and commands stay in English."""
from __future__ import annotations

import re

from ..tools.water import FLUID_TEMPS_C

# Short row labels for the viewer's card form (the long label stays in the info popup).
SHORT: dict[str, tuple[str, str]] = {
    "flow_rate": ("design flow (now)", "التدفق التصميمي (الحالي)"),
    "length": ("straight length", "طول الأنابيب المستقيمة"),
    "elbows": ("90 degree elbows", "أكواع 90 درجة"),
    "fittings": ("valves and fittings", "الصمامات والوصلات"),
    "pump_carries_line_flow": ("only pump on the line", "المضخة الوحيدة على الخط"),
    "pump_efficiency": ("pump efficiency", "كفاءة المضخة"),
    "motor_rating": ("motor rated power", "القدرة المقننة للمحرك"),
    "flow": ("flow", "التدفق"),
    "inside_diameter": ("new inside diameter", "القطر الداخلي الجديد"),
    "inside_diameter_existing": ("existing inside diameter", "القطر الداخلي الحالي"),
    "roughness": ("pipe roughness", "خشونة الأنبوب"),
    "velocity_limit": ("max velocity", "أقصى سرعة"),
    "dp_limit": ("max pressure drop", "أقصى هبوط ضغط"),
    "density": ("fluid density", "كثافة المائع"),
    "viscosity": ("fluid viscosity", "لزوجة المائع"),
    "pump_curve": ("pump curve", "منحنى المضخة"),
    "npshr_curve": ("NPSHr curve", "منحنى صافي الرفع المطلوب"),
    "static_head": ("static head", "الرفع الاستاتيكي"),
    "min_continuous_flow": ("minimum continuous flow", "أدنى تدفق مستمر"),
    "required_flow": ("required process flow", "التدفق المطلوب للعملية"),
    "suction_surface_pressure": ("suction surface pressure", "الضغط على سطح السحب"),
    "atmospheric_pressure": ("atmospheric pressure", "الضغط الجوي"),
    "vapour_pressure": ("vapour pressure", "ضغط البخار"),
    "suction_static_head": ("suction static head", "ارتفاع السائل فوق المضخة"),
    "suction_loss": ("suction line loss", "فقد خط السحب"),
    "npsh_margin": ("NPSH margin", "هامش NPSH"),
    "flow_after_change": ("flow after the change", "التدفق بعد التغيير"),
    "recirculation_flow": ("recirculation flow", "تدفق إعادة التدوير"),
    "fail_position": ("fail position", "وضع الصمام عند العطل"),
    "required_fail_position": ("required fail position", "وضع الصمام المطلوب عند العطل"),
    "rated_cv": ("rated Cv", "Cv المقنن"),
    "valve_dp": ("valve pressure drop", "هبوط الضغط عبر الصمام"),
    "valve_type": ("valve type", "نوع الصمام"),
    "max_upstream_pressure": ("max upstream pressure", "أقصى ضغط قبل الصمام"),
    "flange_class": ("flange class", "فئة الشفة"),
    "design_temperature": ("design temperature", "حرارة التصميم"),
    "material_group": ("material group", "مجموعة المادة"),
    "can_be_blocked_in": ("can be blocked in", "يمكن حجزه"),
    "liquid_full": ("liquid-full", "ممتلئ بالسائل"),
    "heat_source": ("heat source", "مصدر الحرارة"),
    "relief_installed": ("thermal relief installed", "صمام تنفيس حراري مركب"),
    "volume_now": ("volume at normal level", "الحجم عند المستوى العادي"),
    "volume_max": ("volume at high-high level", "الحجم عند المستوى العالي جدا"),
    "volume_min": ("volume at low-low level", "الحجم عند المستوى المنخفض جدا"),
    "flow_in_after": ("inflow after the change", "التدفق الداخل بعد التغيير"),
    "flow_out_after": ("outflow after the change", "التدفق الخارج بعد التغيير"),
    "response_time": ("operator response time", "زمن استجابة المشغل"),
    "range_lower": ("range lower value", "الحد الأدنى للمدى"),
    "range_upper": ("range upper value", "الحد الأعلى للمدى"),
    "setpoints": ("alarm / trip set points", "نقاط الإنذار والفصل"),
    "instrument_type": ("instrument type", "نوع الجهاز"),
    "bore": ("orifice bore", "قطر فتحة الصفيحة"),
    "discharge_coefficient": ("discharge coefficient", "معامل التصريف"),
    "dp_range": ("dp transmitter range", "مدى مرسل فرق الضغط"),
    "equipment_type": ("equipment type", "نوع المعدة"),
    "fluid": ("fluid and temperature", "المائع ودرجة الحرارة"),
    "existing_nps": ("size before the change", "القطر قبل التغيير"),
    "expected_flow": ("expected flow", "التدفق المتوقع"),
    "min_flow_protection": ("minimum-flow protection", "حماية الحد الأدنى للتدفق"),
    "pump_stopped_before_closing": ("pump stopped before closing", "إيقاف المضخة قبل الإغلاق"),
    "shutoff_head": ("shut-off head", "رفع الإغلاق"),
    "max_suction_pressure": ("max suction pressure", "أقصى ضغط سحب"),
    "schedule": ("pipe schedule", "جدول السماكة"),
}

# Arabic display text for card choices (the value sent back stays the English choice).
CHOICES_AR: dict[str, str] = {
    "fail open": "يفتح عند العطل", "fail closed": "يُغلق عند العطل", "fail last": "يبقى على وضعه عند العطل",
    "yes": "نعم", "no": "لا", "none": "لا يوجد", "solar": "شمسي", "heat tracing": "تسخين مصاحب",
    "process heat": "حرارة العملية", "other": "أخرى", "check": "عدم رجوع", "gate": "بوابة", "globe": "غلوب (globe)",
    "ball": "كروي (ball)", "butterfly": "فراشة", "control": "تحكم", "pressure_transmitter": "مرسل ضغط",
    "flow_transmitter": "مرسل تدفق", "temperature_transmitter": "مرسل حرارة", "level_transmitter": "مرسل مستوى",
    "local_gauge": "مقياس محلي", "switch": "مفتاح", "vessel": "وعاء", "heat_exchanger": "مبادل حراري",
    "filter": "مرشح", "column": "عمود", "compressor": "ضاغط", "mixer": "خلاط",
}

VALVE_AR = {"check": "صمام عدم رجوع", "gate": "صمام بوابة", "globe": "صمام غلوب", "ball": "صمام كروي",
            "butterfly": "صمام فراشة", "control": "صمام تحكم", "motor_operated": "صمام بمحرك"}


SERVICE_AR = {"discharge non-return": "عدم رجوع الطرد", "suction isolation": "عزل السحب",
              "discharge isolation": "عزل الطرد"}
WORDS_AR = {"tee (branch)": "وصلة T (فرع)", "tee": "وصلة T", "line end": "نهاية خط", "plant": "المصنع"}


def words_ar(x: str) -> str:
    """Arabic form of a short agent phrase: line names, 'X discharge', 'tee (branch)', untagged valve labels,
    '(assumption)'. Tags, sizes and numbers stay as they are."""
    s = x.replace(" (assumption)", " (افتراض)").replace(" (engineer)", " (المهندس)")
    m = re.match(r"^(.+?) (discharge|suction)$", s)
    if m:
        return f"{'طرد' if m.group(2) == 'discharge' else 'سحب'} {m.group(1)}"
    m = re.match(r"^(\w+) valve( \(.+\))?$", s)
    if m and m.group(1) in VALVE_AR:
        rest = m.group(2) or ""
        svc = rest[2:-1] if rest else ""
        return VALVE_AR[m.group(1)] + (f" ({SERVICE_AR.get(svc, svc)})" if rest else "")
    return WORDS_AR.get(s, item_ar(s))


def item_ar(item: str) -> str:
    """Arabic form of an agent item label ('discharge line of X' ...); tags stay as they are."""
    m = re.match(r"^(discharge|suction) line of (.+)$", item)
    if item == "plant":
        return "المصنع"
    if m:
        return f"خط {'الطرد' if m.group(1) == 'discharge' else 'السحب'} للمضخة {m.group(2)}"
    for en, ar in (("line through ", "الخط عبر "), ("upstream of ", "قبل "), ("section at ", "المقطع عند ")):
        if item.startswith(en):
            return ar + item[len(en):]
    return item



for _t in FLUID_TEMPS_C:
    CHOICES_AR[f"water {_t} degC"] = f"ماء {_t} degC"


def field_name(key: str, lang: str) -> str:
    s = SHORT.get(key)
    if s is None:
        return key.replace("_", " ")
    return s[1] if lang == "ar" else s[0]
