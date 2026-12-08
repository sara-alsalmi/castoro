/**
 * Part panel (Properties) and model tree text in English and Arabic. Tags, line numbers, numbers and units
 * stay as on the drawing; free text read from the drawing (service) is not translated.
 */
import type { GNode, Graph } from "../data/types";
import type { Lang } from "./lang";
import { human, subtypeLabel, typeTitle, type NameInfo } from "./model";
import { arName, arQualifier, arType, arTypeName } from "./reviewText";

const EN = {
  properties: "Properties",
  close: "Close (Esc)",
  needsReview: "Needs review",
  size: "Size",
  schedule: "Schedule",
  state: "State",
  open: "Open",
  closed: "Closed",
  running: "Running",
  stopped: "Stopped",
  identification: "Identification",
  details: "Details",
  tag: "Tag",
  lineNo: "Line no.",
  notOnDrawing: "not on drawing",
  connected: "Connected",
  connects: "Connects",
  from: "from",
  to: "to",
  selectPipe: "Select the pipe",
  copy: "Copy",
  service: "Service",
  flow: "Flow",
  technical: "Technical details",
  simTitle: "Simulation results",
  simNode: (t: string): string => (t === "pump" ? "Head, flow, NPSH and power appear here once the simulation is connected."
    : t === "valve" ? "Flow and pressure drop appear here once the simulation is connected."
    : "Pressure and flow appear here once the simulation is connected."),
  simEdge: "Flow, velocity and pressure drop appear here once the simulation is connected.",
  signal: "Signal line",
  tap: "Instrument tap",
  pipe: "Process pipe",
  noLineNo: "No line number",
  role: { suction: "Suction side", upstream: "Upstream", discharge: "Discharge side", downstream: "Downstream", tap: "Instrument taps", connected: "Connected" } as Record<string, string>,
  src: { drawing: "drawing", assumption: "assumed", ocr: "OCR", model: "model", datasheet: "datasheet", reference: "reference", "reference-fix": "reference", user: "you", engineer: "engineer" } as Record<string, string>,
  prop: {} as Record<string, string>,
  flowWord: { forward: "forward", reverse: "reverse", unknown: "unknown" } as Record<string, string>,
  roleWord: { process: "Process", instrument_tap: "Instrument tap" } as Record<string, string>,
  // model tree
  tree: "Model tree",
  model: "Model",
  collapse: "Collapse",
  search: "Search tag, type, line…",
  groups: { equipment: "Equipment", valves: "Valves", instruments: "Instruments", offpage: "Off-page / cuts", junctions: "Junctions", lines: "Lines" } as Record<string, string>,
  seg: (n: number) => `${n} seg`,
};
type InspStrings = typeof EN;

const AR: InspStrings = {
  properties: "الخصائص",
  close: "إغلاق (Esc)",
  needsReview: "تحتاج مراجعة",
  size: "القطر",
  schedule: "جدول السماكة (Schedule)",
  state: "الحالة",
  open: "مفتوح",
  closed: "مغلق",
  running: "تعمل",
  stopped: "متوقفة",
  identification: "التعريف",
  details: "التفاصيل",
  tag: "الوسم",
  lineNo: "رقم الخط",
  notOnDrawing: "غير موجود في المخطط",
  connected: "متصل بـ",
  connects: "يصل بين",
  from: "من",
  to: "إلى",
  selectPipe: "اختيار الأنبوب",
  copy: "نسخ",
  service: "الخدمة",
  flow: "اتجاه التدفق",
  technical: "تفاصيل تقنية",
  simTitle: "نتائج المحاكاة",
  simNode: (t) => (t === "pump" ? "يظهر هنا الرفع والتدفق و NPSH والقدرة بعد ربط المحاكاة."
    : t === "valve" ? "يظهر هنا التدفق وهبوط الضغط بعد ربط المحاكاة."
    : "يظهر هنا الضغط والتدفق بعد ربط المحاكاة."),
  simEdge: "يظهر هنا التدفق والسرعة وهبوط الضغط بعد ربط المحاكاة.",
  signal: "خط إشارة",
  tap: "وصلة جهاز قياس",
  pipe: "أنبوب عملية",
  noLineNo: "بدون رقم خط",
  role: { suction: "جهة السحب", upstream: "قبله", discharge: "جهة الطرد", downstream: "بعده", tap: "وصلات القياس", connected: "متصل" },
  src: { drawing: "المخطط", assumption: "مفترض", ocr: "OCR", model: "النموذج", datasheet: "ورقة البيانات", reference: "مرجع", "reference-fix": "مرجع", user: "أنت", engineer: "المهندس" },
  prop: { rating_class: "فئة الضغط", service: "الخدمة" },
  flowWord: { forward: "أمامي", reverse: "عكسي", unknown: "غير معروف" },
  roleWord: { process: "عملية", instrument_tap: "وصلة جهاز قياس" },
  tree: "شجرة النموذج",
  model: "النموذج",
  collapse: "طي",
  search: "ابحث بالوسم أو النوع أو الخط…",
  groups: { equipment: "المعدات", valves: "الصمامات", instruments: "أجهزة القياس", offpage: "موصلات الصفحة / القطع", junctions: "التفرعات", lines: "الخطوط" },
  seg: (n) => `${n} مقطع`,
};

export const INSP_STR: Record<Lang, InspStrings> = { en: EN, ar: AR };

/** Property name ("rating_class" -> "Rating class" / "فئة الضغط"). */
export const propName = (lang: Lang, k: string) => INSP_STR[lang].prop[k] ?? human(k);

/** Header line over the title: "Valve · Gate valve" / "صمام · صمام بوابة". */
export function kindLine(lang: Lang, n: GNode): string {
  if (lang !== "ar") return `${typeTitle(n.type)}${subtypeLabel(n) ? ` · ${subtypeLabel(n)}` : ""}`;
  const sub = subtypeLabel(n) ? arTypeName(n) : null;
  return sub && sub !== arType(n.type) ? `${arType(n.type)} · ${sub}` : arType(n.type);
}

/** Name and qualifier of a part in the app language. */
export function partName(lang: Lang, g: Graph, names: Map<string, NameInfo>, id: string): { name: string; qualifier?: string; full: string } {
  const info = names.get(id);
  if (lang !== "ar") return { name: info?.name ?? id, qualifier: info?.qualifier ?? undefined, full: info?.full ?? info?.name ?? id };
  const name = arName(g, id, false);
  const qualifier = info?.qualifier ? arQualifier(info.qualifier) : undefined;
  return { name, qualifier, full: qualifier ? `${name} · ${qualifier}` : name };
}
