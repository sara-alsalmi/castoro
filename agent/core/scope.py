"""What Castor does not check, answered in one sentence that names who should check it (never guessed).

Castor covers steady-state, single-phase water hydraulics for line resize, valve close / open and like-for-like
replacement. The topics below are recognised in English and Arabic before any check or LLM call.
"""
from __future__ import annotations

import re
from typing import Optional

# (key, English pattern, Arabic pattern, English topic, Arabic topic, English who, Arabic who)
TOPICS: list[tuple[str, str, str, str, str, str, str]] = [
    ("surge", r"water\s*hammer|\bsurge\b|\btransients?\b",
     r"المطرقة المائية|مطرقة مائية|الطرق المائي|التموج|الحالات العابرة",
     "Water hammer and surge", "المطرقة المائية والتموّج (surge)",
     "a surge (transient) study by a hydraulic analyst", "دراسة الحالات العابرة (surge study) لدى محلل هيدروليكي"),
    ("two_phase", r"two[\s-]*phase|multi[\s-]*phase|\bgas\s+(?:flow|line|service)|\bflashing\b|compressible",
     r"ثنائي الطور|متعدد الأطوار|تدفق غاز|خط غاز|خط الغاز|تبخر مفاجئ",
     "Gas and two-phase flow", "تدفق الغاز والتدفق ثنائي الطور (two-phase)",
     "a process engineer with a gas or two-phase flow tool", "مهندس عمليات بأداة لتدفق الغاز أو ثنائي الطور"),
    ("heat", r"heat\s+transfer|heat\s+loss|insulation\s+thickness|heat\s+exchanger\s+(?:duty|sizing)",
     r"انتقال الحرارة|نقل الحرارة|الفقد الحراري|سماكة العزل",
     "Heat transfer", "انتقال الحرارة (heat transfer)",
     "a process or thermal engineer", "مهندس عمليات أو مهندس حراري"),
    ("relief_sizing", r"(?:relief|safety|psv|prv)\s*(?:valve)?\s*sizing|size\s+(?:the\s+)?(?:relief|safety|psv|prv)|relief\s+load",
     r"تحجيم صمام (?:الأمان|التنفيس)|حجم صمام (?:الأمان|التنفيس)|حمل التنفيس",
     "Relief valve sizing", "تحجيم صمام الأمان (relief valve sizing)",
     "a relief systems engineer (API 520 / API 521)", "مهندس أنظمة التنفيس (API 520 / API 521)"),
    ("pipe_stress", r"pipe\s+stress|stress\s+analysis|nozzle\s+loads?|support\s+loads?",
     r"إجهاد(?:ات)? الأنابيب|تحليل الإجهاد|أحمال الفوهات|أحمال الدعامات",
     "Pipe stress", "إجهادات الأنابيب (pipe stress)",
     "a piping stress engineer", "مهندس إجهادات الأنابيب"),
    ("control", r"(?:loop|pid|controller)\s+tuning|control\s+(?:loop\s+)?dynamics|\btuning\b",
     r"ضبط (?:حلقة|حلقات) التحكم|ديناميكية التحكم|معاملات المتحكم",
     "Control dynamics and tuning", "ديناميكية التحكم وضبط الحلقات (control tuning)",
     "a control engineer", "مهندس التحكم"),
    ("interlock", r"\binterlocks?\b|trip\s+logic|\besd\b|emergency\s+shut\s*-?down|\bsis\b|\bsil\b",
     r"التعشيق|منطق الفصل|الإيقاف الطارئ|إيقاف الطوارئ|نظام السلامة الآلي",
     "Interlocks, trips and emergency shutdown", "منطق التعشيق والفصل والإيقاف الطارئ (ESD)",
     "the safety instrumented system (SIS) team in the HAZOP", "فريق نظام السلامة الآلي (SIS) ضمن دراسة HAZOP"),
    ("fluid", r"\b(?:steam|oil|crude|diesel|gasoline|petrol|ammonia|chlorine|acid|caustic|slurry|hydrocarbons?|"
              r"natural\s+gas|nitrogen|glycol)\b",
     r"زيت|نفط|ديزل|بنزين|أمونيا|كلور|حمض|صودا كاوية|غاز طبيعي|نيتروجين|جلايكول|بخار الماء",
     "Fluids other than water", "الموائع غير الماء",
     "a process engineer with the fluid's properties (Castor uses water properties only)",
     "مهندس عمليات بخصائص ذلك المائع (كاستور يستخدم خصائص الماء فقط)"),
]

_EN = {k: re.compile(en, re.IGNORECASE) for k, en, *_ in TOPICS}
_AR = {k: re.compile(ar) for k, _, ar, *_ in TOPICS}


def topic(text: str) -> Optional[str]:
    """Key of the first out-of-scope topic named in the text, or None."""
    for k, *_ in TOPICS:
        if _EN[k].search(text) or _AR[k].search(text):
            return k
    return None


def reply(key: str, lang: str) -> str:
    """The topic is outside Castor's checks and who should check it, then what Castor does check."""
    row = next(t for t in TOPICS if t[0] == key)
    if lang == "ar":
        return (f"{row[4]} خارج ما يفحصه كاستور (الهيدروليكا المستقرة للماء بطور واحد)، "
                f"ويُراجَع لدى {row[6]}.\n" + NEXT["ar"])
    return (f"{row[3]}: outside what Castor checks (steady-state, single-phase water hydraulics); "
            f"{row[5]} should check it.\n" + NEXT["en"])


NEXT = {"en": "Next: Castor checks a line resize, closing or opening a valve, and a like-for-like replacement; "
              "describe one of those to start.",
        "ar": "التالي: كاستور يفحص تغيير قطر الخط، وإغلاق الصمام أو فتحه، والاستبدال بمثيل مطابق؛ اكتب أحدها للبدء."}
