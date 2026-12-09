/**
 * Review mode text in English and Arabic, and Arabic part names (type words, connection ends).
 * The language is the app language (lang.ts). Tags, numbers and units stay as on the drawing.
 */
import type { GNode, Graph } from "../data/types";
import type { Lang } from "./lang";
import { endsText, partTitle, typeWord, type Ends, type ReviewPart } from "./confidence";
import { nameIndex, type NameInfo } from "./model";

const EN = {
  bar: (n: number) => `${n} ${n === 1 ? "part" : "parts"} to confirm`,
  review: "Review",
  head: "Confirm parts",
  headOnly: (n: number) => (n ? `${n} ${n === 1 ? "part" : "parts"} in this change to confirm` : "No parts in this change to confirm"),
  of: (i: number, n: number) => `${i} of ${n}`,
  prev: "Previous part",
  next: "Next part",
  all: "All",
  readAs: "Read as",
  tag: "Tag",
  size: "Size",
  connects: "Connects",
  confirm: "Confirm",
  skip: "Skip",
  saved: "Saved.",
  undo: "Undo",
  close: "Close (Esc)",
  closeAria: "Close review",
  back: "Back to the card",
  noDrawing: "No drawing for this sheet",
  cropAria: "P&ID around this part",
  nothingLeft: "Nothing left to confirm.",
  doneOnly: "Every part in this change is confirmed. The checks can run now.",
  doneAll: "Every part is confirmed.",
  errTag: "Type the tag, or Skip.",
  errSize: "Type the size in inches, or Skip.",
  unit: "in",
  why: (what: string[], low: boolean) => `${low ? "Low" : "Medium"} confidence in the ${what.join(" and ")}. Check it against the drawing.`,
  field: { subtype: "type", tag: "tag", polyline_px: "connection", nps: "size" } as Record<string, string>,
};
type ReviewStrings = typeof EN;

const arCount = (n: number, one: string, two: string, few: string, many: string) =>
  n === 1 ? one : n === 2 ? two : n % 100 >= 3 && n % 100 <= 10 ? few.replace("{n}", String(n)) : many.replace("{n}", String(n));

const AR: ReviewStrings = {
  bar: (n) => arCount(n, "قطعة واحدة للتأكيد", "قطعتان للتأكيد", "{n} قطع للتأكيد", "{n} قطعة للتأكيد"),
  review: "مراجعة",
  head: "تأكيد القطع",
  headOnly: (n) => (n ? arCount(n, "قطعة واحدة في هذا التغيير للتأكيد", "قطعتان في هذا التغيير للتأكيد",
    "{n} قطع في هذا التغيير للتأكيد", "{n} قطعة في هذا التغيير للتأكيد") : "لا قطع في هذا التغيير للتأكيد"),
  of: (i, n) => `${i} من ${n}`,
  prev: "القطعة السابقة",
  next: "القطعة التالية",
  all: "الكل",
  readAs: "قُرئت كـ",
  tag: "الوسم",
  size: "القطر",
  connects: "يصل بين",
  confirm: "تأكيد",
  skip: "تخطٍّ",
  saved: "حُفظ.",
  undo: "تراجع",
  close: "إغلاق (Esc)",
  closeAria: "إغلاق المراجعة",
  back: "العودة إلى البطاقة",
  noDrawing: "لا يوجد مخطط لهذه اللوحة",
  cropAria: "المخطط حول هذه القطعة",
  nothingLeft: "لا شيء بقي للتأكيد.",
  doneOnly: "تم تأكيد كل قطع هذا التغيير، ويمكن تشغيل الفحوصات الآن.",
  doneAll: "تم تأكيد كل القطع.",
  errTag: "اكتب الوسم، أو تخطَّ.",
  errSize: "اكتب القطر بالإنش، أو تخطَّ.",
  unit: "إنش",
  why: (what, low) => `ثقة ${low ? "منخفضة" : "متوسطة"} في ${what.join(" و")}. طابقها مع المخطط.`,
  field: { subtype: "النوع", tag: "الوسم", polyline_px: "التوصيل", nps: "القطر" },
};

export const REVIEW_STR: Record<Lang, ReviewStrings> = { en: EN, ar: AR };

// ---------------------------------------------------------------- Arabic names
/** Arabic for each type the viewer knows (the "Read as" list and part titles). */
const AR_SUB: Record<string, Record<string, string>> = {
  valve: {
    gate: "صمام بوابة", globe: "صمام غلوب", ball: "صمام كروي", butterfly: "صمام فراشة", check: "صمام عدم رجوع",
    control: "صمام تحكم", motor_operated: "صمام بمحرك", psv: "صمام أمان", unknown: "صمام غير محدد",
  },
  instrument: {
    pressure_transmitter: "مرسل ضغط", flow_transmitter: "مرسل تدفق", flow_controller: "متحكم تدفق",
    flow_orifice: "فتحة قياس تدفق", level_gauge: "مقياس مستوى", level_transmitter: "مرسل مستوى",
    temperature_element: "عنصر حرارة", temperature_controller: "متحكم حرارة", valve_position: "مؤشر وضع الصمام",
    unknown: "جهاز قياس",
  },
  pump: { centrifugal: "مضخة طرد مركزي", positive_displacement: "مضخة إزاحة موجبة", unknown: "مضخة" },
  tank: { vertical: "خزان رأسي", horizontal: "خزان أفقي", unknown: "خزان" },
  fitting: { orifice_plate: "لوح فتحة", strainer: "مصفاة", unknown: "وصلة" },
};
const AR_TYPE: Record<string, string> = {
  valve: "صمام", instrument: "جهاز قياس", pump: "مضخة", tank: "خزان", fitting: "وصلة", vessel: "وعاء",
  heat_exchanger: "مبادل حراري", equipment: "معدة", junction: "تفرّع", inlet_outlet: "موصل صفحة",
  boundary: "حد المخطط",
};
/** Qualifier words ("discharge, pump A") */
const AR_WORD: Record<string, string> = {
  discharge: "طرد", suction: "سحب", pump: "مضخة", tank: "خزان", vessel: "وعاء", equipment: "معدة",
  "heat exchanger": "مبادل حراري", tee: "تفرّع", junction: "تفرّع", valve: "صمام",
};

/** "Read as" option label. */
export function typeLabel(lang: Lang, nodeType: string | undefined, v: string): string {
  const i = v.indexOf(":");
  if (i >= 0) {                                       // another kind: "valve:check" -> "Check valve" / "صمام عدم رجوع"
    const kind = v.slice(0, i), sub = v.slice(i + 1);
    if (lang === "ar") return AR_SUB[kind]?.[sub] ?? (sub === "unknown" ? arType(kind) : `${arType(kind)} ${typeWord(sub)}`);
    if (sub === "unknown") return kind === "equipment" ? "Equipment (other)" : typeWord(kind);
    if (kind === "instrument" || kind === "fitting") return typeWord(sub);
    return `${typeWord(sub)} ${kind}`;
  }
  if (lang === "ar") return AR_SUB[nodeType ?? ""]?.[v] ?? typeWord(v);
  return typeWord(v);
}

/** Group heading in the "Read as" list: "Valve" / "صمام". */
export const kindHeading = (lang: Lang, kind: string) => (lang === "ar" ? arType(kind) : typeWord(kind));

export function arTypeName(n: GNode | undefined): string {
  if (!n) return "قطعة";
  const st = String(n.subtype?.value ?? "");
  return AR_SUB[n.type]?.[st] ?? AR_TYPE[n.type] ?? typeWord(n.type);
}

/** Arabic type word for a category ("valve" -> "صمام"). */
export const arType = (t: string) => AR_TYPE[t] ?? typeWord(t);

/** "discharge, pump A" -> "طرد، مضخة A". */
export function arQualifier(q: string): string {
  for (const [en, ar] of Object.entries(AR_WORD).sort((a, b) => b[0].length - a[0].length))
    q = q.replace(new RegExp(`\\b${en}\\b`, "gi"), ar);
  return q.replace(/, /g, "، ");
}

const names = new WeakMap<Graph, Map<string, NameInfo>>();
export function arName(g: Graph, id: string, qualified: boolean): string {
  if (!names.has(g)) names.set(g, nameIndex(g));
  const info = names.get(g)!.get(id);
  const n = g.nodes.find((x) => x.id === id);
  const tag = n?.tag?.value as string | undefined;
  let name = tag ?? arTypeName(n);
  const num = !tag && info ? /\s(\d+)$/.exec(info.name)?.[1] : undefined;
  if (num) name += ` ${num}`;
  if (!qualified || !info?.qualifier) return name;
  return `${name} · ${arQualifier(info.qualifier)}`;
}

/** Card title: "gate valve · MOV 2111" / "صمام بمحرك · MOV 2111". */
export function partTitleL(lang: Lang, g: Graph, p: ReviewPart): string {
  if (lang !== "ar") return partTitle(g, p);
  if (p.kind === "node") {
    const n = g.nodes.find((x) => x.id === p.id);
    const tag = n?.tag?.value as string | undefined;
    return tag ? `${arTypeName(n)} · ${tag}` : arName(g, p.id, true);
  }
  const e = g.edges.find((x) => x.id === p.id);
  return e ? `خط · ${arName(g, e.from, true)} ← ${arName(g, e.to, true)}` : "خط";
}

/** Connection ends: "Gate valve · discharge, pump A → ..." / Arabic. */
export function endsTextL(lang: Lang, g: Graph, x: Ends): string {
  if (lang !== "ar") return endsText(g, x);
  return `${arName(g, x.from, true)} ← ${arName(g, x.to, true)}`;
}
