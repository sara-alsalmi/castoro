"""Field catalogue: every engineering value a check can ask the engineer for.

Units here are the units the card shows and the sandbox stores. Hints are shown on the card as
"typical, for reference" and are NEVER used in a calculation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

REPO = Path(__file__).resolve().parents[2]
ASME_SIZES = REPO / "simulation" / "data" / "asme_sizes.json"
ASSUMPTIONS = REPO / "simulation" / "data" / "assumptions.yaml"

YES_NO = ["yes", "no"]
FAIL_POS = ["fail open", "fail closed", "fail last"]

from ..tools.water import FLUID_CHOICES  # noqa: E402


@dataclass(frozen=True)
class FieldDef:
    key: str
    label_en: str
    label_ar: str
    unit: str
    input_type: str = "number"              # number | choice | text
    min: Optional[float] = None
    max: Optional[float] = None
    choices: tuple[str, ...] = ()
    fmt: str = ""                           # text format help
    hint: str = ""                          # typical value text (reference only)
    hint_source: str = ""
    writes_subtype: bool = False            # answer goes to node.subtype


def _f(key, en, ar, unit, **kw) -> FieldDef:
    if "choices" in kw:
        kw["choices"] = tuple(kw["choices"])
    return FieldDef(key, en, ar, unit, **kw)


FIELDS: dict[str, FieldDef] = {f.key: f for f in [
    # ---- line (quick check)
    _f("fluid", "Fluid and its operating temperature", "المائع ودرجة حرارة التشغيل", "-", input_type="choice", choices=FLUID_CHOICES,
       fmt="properties from IAPWS-IF97 / IAPWS 2008 (water)"),
    _f("existing_nps", "Nominal size of the line before the change", "القطر الاسمي للخط قبل التغيير", "in", input_type="choice",
       choices=["2", "2.5", "3", "4", "5", "6", "8", "10", "12"]),
    _f("expected_flow", "Expected flow through the valve after opening", "التدفق المتوقع عبر الصمام بعد الفتح", "m3/h", min=0.001, max=1e5),
    _f("flow_rate", "Design flow through the line (before the change)", "التدفق التصميمي في الخط (قبل التغيير)", "m3/h", min=0.001, max=1e5),
    _f("length", "Straight pipe length of the line (fittings and valves are added separately)",
       "طول الأنابيب المستقيمة في الخط (الوصلات والصمامات تُحسب وحدها)", "m", min=0.1, max=1e5),
    _f("elbows", "Number of 90 degree elbows on the line (elbows are not drawn on a P&ID)",
       "عدد أكواع 90 درجة في الخط (الأكواع لا تظهر في المخطط)", "-", min=0, max=500,
       fmt="whole number, 0 if none"),
    _f("fittings", "Valves and fittings on the line (counted from the P&ID)", "الصمامات والوصلات في الخط (معدودة من المخطط)",
       "-", input_type="text",
       fmt="kind=count separated by commas; kinds: gate, ball, plug, globe, butterfly, check, tee_run, tee_branch; or 'none'"),
    _f("inside_diameter", "Inside diameter after the change", "القطر الداخلي بعد التغيير", "mm", min=1, max=3000),
    _f("inside_diameter_existing", "Inside diameter of the existing line", "القطر الداخلي للخط الحالي", "mm", min=1, max=3000),
    _f("roughness", "Absolute pipe roughness", "خشونة الأنبوب المطلقة", "mm", min=1e-4, max=10,
       hint="0.045 mm, new commercial steel", hint_source="Moody (1944), Trans. ASME 66:671"),
    _f("velocity_limit", "Maximum allowed velocity (project line sizing criterion)", "أقصى سرعة مسموحة (معيار تحجيم الخطوط)", "m/s", min=0.1, max=30),
    _f("dp_limit", "Maximum allowed pressure drop (project line sizing criterion)", "أقصى هبوط ضغط مسموح (معيار تحجيم الخطوط)", "bar/100m", min=1e-3, max=20),
    _f("density", "Fluid density at operating temperature", "كثافة المائع عند درجة حرارة التشغيل", "kg/m3", min=1, max=3000,
       hint="998.2 kg/m3, water at 20 degC", hint_source="IAPWS-95"),
    _f("viscosity", "Fluid dynamic viscosity at operating temperature", "اللزوجة الديناميكية للمائع", "mPa.s", min=1e-3, max=1e5,
       hint="1.002 mPa.s, water at 20 degC", hint_source="IAPWS 2008 viscosity formulation"),
    # ---- pump
    _f("pump_curve", "Pump curve, flow : head points", "منحنى المضخة، نقاط التدفق : الرفع", "m3/h : m", input_type="text",
       fmt="Q:H pairs separated by commas, at least 3 points, e.g. 0:62, 150:55, 250:41"),
    _f("npshr_curve", "NPSH required curve, flow : NPSHr points", "منحنى صافي الرفع المطلوب عند السحب", "m3/h : m", input_type="text",
       fmt="Q:NPSHr pairs separated by commas, at least 2 points, e.g. 50:2.1, 250:4.8"),
    _f("static_head", "Static head of the system the pump works against (destination minus source, elevation and pressure)",
       "الرفع الاستاتيكي للنظام (الوجهة ناقص المصدر، ارتفاع وضغط)", "m", min=-500, max=3000),
    _f("min_continuous_flow", "Pump minimum continuous stable flow", "أدنى تدفق مستمر مستقر للمضخة", "m3/h", min=0, max=1e5),
    _f("required_flow", "Minimum process flow the pump must still deliver after the change", "أدنى تدفق تشغيلي مطلوب بعد التغيير", "m3/h", min=0, max=1e5),
    _f("suction_surface_pressure", "Pressure on the suction source liquid surface", "الضغط على سطح سائل مصدر السحب", "barg", min=-1, max=100),
    _f("atmospheric_pressure", "Atmospheric pressure at site", "الضغط الجوي في الموقع", "bara", min=0.5, max=1.1,
       hint="1.01325 bara, standard atmosphere", hint_source="ISO 2533"),
    _f("vapour_pressure", "Fluid vapour pressure at pumping temperature", "ضغط بخار المائع عند درجة حرارة الضخ", "bara", min=0, max=100,
       hint="0.02339 bara, water at 20 degC", hint_source="IAPWS-95"),
    _f("suction_static_head", "Liquid level above pump centreline (negative = suction lift)", "ارتفاع سطح السائل فوق محور المضخة", "m", min=-50, max=500),
    _f("suction_loss", "Suction line friction loss at the design flow", "فقد الاحتكاك في خط السحب عند التدفق التصميمي", "m", min=0, max=200),
    _f("npsh_margin", "Required NPSH margin above NPSHr", "هامش NPSH المطلوب فوق NPSHr", "m", min=0, max=50,
       hint="margin ratios by application are given in ANSI/HI 9.6.1", hint_source="ANSI/HI 9.6.1"),
    _f("flow_after_change", "Flow through this pump after the change", "التدفق عبر هذه المضخة بعد التغيير", "m3/h", min=0, max=1e5),
    _f("min_flow_protection", "Does this pump have minimum-flow protection (recirculation line or low-flow trip)?",
       "هل لهذه المضخة حماية للحد الأدنى للتدفق (خط إعادة تدوير أو فصل عند انخفاض التدفق)؟", "-", input_type="choice", choices=YES_NO),
    _f("shutoff_head", "Pump shut-off head (head at zero flow)", "رفع الإغلاق (رفع المضخة عند تدفق صفر)", "m", min=0, max=3000),
    _f("max_suction_pressure", "Maximum pump suction pressure", "أقصى ضغط سحب للمضخة", "barg", min=-1, max=200),
    _f("recirculation_flow", "Flow through the minimum-flow recirculation line (from its orifice or valve datasheet)",
       "التدفق في خط إعادة التدوير للحد الأدنى (من بيانات لوح الفتحة أو الصمام)", "m3/h", min=0, max=1e5),
    _f("pump_stopped_before_closing", "Will this pump be stopped before the valve closes (and stay stopped while it is closed)?",
       "هل ستُوقف هذه المضخة قبل إغلاق الصمام (وتبقى متوقفة ما دام مغلقاً)؟", "-", input_type="choice", choices=YES_NO),
    _f("pump_carries_line_flow", "Is this pump the only pump delivering the flow of this line (no other pump in parallel)?",
       "هل هذه المضخة وحدها تضخ تدفق هذا الخط (بدون مضخة أخرى تعمل معها على التوازي)؟", "-", input_type="choice",
       choices=YES_NO),
    _f("pump_efficiency", "Pump efficiency at the operating point (from the pump curve)", "كفاءة المضخة عند نقطة التشغيل (من منحنى المضخة)",
       "%", min=1, max=100),
    _f("motor_rating", "Motor rated power (nameplate)", "القدرة المقننة للمحرك (من لوحة البيانات)", "kW", min=0.01, max=1e5),
    # ---- valves
    _f("fail_position", "Fail position of the actuated valve (from its datasheet)", "وضع الصمام عند العطل (من ورقة بياناته)", "-", input_type="choice", choices=FAIL_POS),
    _f("required_fail_position", "Safe fail position required after the change", "وضع الصمام المطلوب عند العطل بعد التغيير", "-", input_type="choice", choices=FAIL_POS),
    _f("rated_cv", "Rated Cv of the installed trim", "معامل Cv المقنن", "-", min=0.01, max=1e5),
    _f("valve_dp", "Pressure drop across the control valve at the new flow", "هبوط الضغط عبر صمام التحكم عند التدفق الجديد", "bar", min=1e-3, max=100),
    _f("valve_type", "Valve type", "نوع الصمام", "-", input_type="choice",
       choices=["check", "gate", "globe", "ball", "butterfly", "control", "other"], writes_subtype=True),
    _f("max_upstream_pressure", "Maximum pressure upstream with the valve closed (pump shutoff + max suction)",
       "أقصى ضغط قبل الصمام وهو مغلق", "barg", min=0, max=500),
    _f("flange_class", "ASME B16.5 flange class of the line", "فئة الشفة ASME B16.5", "-", input_type="choice",
       choices=["150", "300", "600"], hint="150 (project assumption, not used)", hint_source="simulation/data/assumptions.yaml flange_class"),
    _f("design_temperature", "Design temperature of the line", "درجة حرارة التصميم للخط", "degC", min=-29, max=450),
    _f("material_group", "ASME B16.5 material group", "مجموعة المادة ASME B16.5", "-", input_type="choice",
       choices=["1.1", "other"], fmt="1.1 = carbon steel A105 / A216 WCB"),
    # ---- thermal relief
    _f("can_be_blocked_in", "Can the closed section stay liquid-full and blocked at both ends?",
       "هل يمكن أن يبقى المقطع المغلق ممتلئاً بالسائل ومحبوساً من الطرفين؟", "-", input_type="choice", choices=YES_NO),
    _f("liquid_full", "Is the section liquid-full in normal operation?", "هل المقطع ممتلئ بالسائل في التشغيل العادي؟", "-", input_type="choice", choices=YES_NO),
    _f("heat_source", "Heat input to the blocked section", "مصدر الحرارة للمقطع المحبوس", "-", input_type="choice",
       choices=["none", "solar", "heat tracing", "process heat"]),
    _f("relief_installed", "Thermal relief valve installed on the section?", "هل يوجد صمام تنفيس حراري؟", "-", input_type="choice", choices=YES_NO),
    # ---- tanks
    _f("volume_now", "Liquid volume at normal level", "حجم السائل عند المستوى العادي", "m3", min=0, max=1e6),
    _f("volume_max", "Volume at high-high level (overflow / trip)", "الحجم عند المستوى العالي جداً", "m3", min=0, max=1e6),
    _f("volume_min", "Volume at low-low level (pump protection)", "الحجم عند المستوى المنخفض جداً", "m3", min=0, max=1e6),
    _f("flow_in_after", "Total inflow after the change", "إجمالي التدفق الداخل بعد التغيير", "m3/h", min=0, max=1e5),
    _f("flow_out_after", "Total outflow after the change", "إجمالي التدفق الخارج بعد التغيير", "m3/h", min=0, max=1e5),
    _f("response_time", "Operator response time required", "زمن استجابة المشغل المطلوب", "min", min=0, max=1e4),
    # ---- instruments
    _f("range_lower", "Transmitter lower range value", "الحد الأدنى لمدى المرسل", "barg", min=-1e5, max=1e5),
    _f("range_upper", "Transmitter upper range value", "الحد الأعلى لمدى المرسل", "barg", min=-1e5, max=1e5),
    _f("setpoints", "Alarm / trip set points", "نقاط ضبط الإنذار والفصل", "barg", input_type="text",
       fmt="NAME=value pairs, e.g. PAL=2.0, PAH=9.5, or 'none'"),
    _f("instrument_type", "Instrument type", "نوع الجهاز", "-", input_type="choice",
       choices=["pressure_transmitter", "flow_transmitter", "temperature_transmitter", "level_transmitter",
                "local_gauge", "switch", "other"], writes_subtype=True),
    _f("bore", "Orifice bore diameter", "قطر فتحة اللوح", "mm", min=1, max=3000),
    _f("discharge_coefficient", "Orifice discharge coefficient C", "معامل التصريف C", "-", min=0.3, max=1.0),
    _f("dp_range", "Differential pressure transmitter range (upper)", "مدى مرسل فرق الضغط", "mbar", min=0.1, max=1e5),
    # ---- equipment
    _f("equipment_type", "What is this equipment?", "ما هي هذه المعدة؟", "-", input_type="choice",
       choices=["vessel", "heat_exchanger", "filter", "column", "compressor", "mixer", "other"], writes_subtype=True),
]}

RANGE_UNIT_BY_SUBTYPE = {"pressure_transmitter": "barg", "flow_transmitter": "m3/h",
                         "temperature_element": "degC", "temperature_transmitter": "degC", "level_transmitter": "%"}


def _sizes() -> dict:
    return json.loads(ASME_SIZES.read_text(encoding="utf-8"))


def id_hint(nps: Optional[float]) -> tuple[str, str]:
    """Typical STD inside diameter for an NPS (reference only)."""
    if nps is None:
        return "", ""
    key = str(int(nps)) if float(nps).is_integer() else str(nps)
    row = _sizes()["pipe"]["rows"].get(key)
    if not row:
        return "", ""
    od, wall = row
    return (f"{(od - 2 * wall) * 25.4:.1f} mm for {key} in STD wall",
            "ASME B36.10M via simulation/data/asme_sizes.json")


def assumption_value(key: str) -> Optional[dict]:
    data = yaml.safe_load(ASSUMPTIONS.read_text(encoding="utf-8"))
    return data.get(key)


@dataclass
class Need:
    """One field a check needs for one item."""
    ref: tuple                     # ("node", id) | ("line", (edge ids...))
    key: str
    item_tag: str
    unit: Optional[str] = None     # override of FieldDef.unit
    hint: str = ""
    hint_source: str = ""
    current: Optional[dict] = None  # {value, unit, source} shown on the card
    checks: list[str] = field(default_factory=list)

    @property
    def fdef(self) -> FieldDef:
        return FIELDS[self.key]

    @property
    def the_unit(self) -> str:
        return self.unit or self.fdef.unit

    @property
    def ident(self) -> tuple:
        return (self.ref, self.key)
