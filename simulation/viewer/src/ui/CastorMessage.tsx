import { Fragment, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

export type { Lang } from "./lang";
import type { Lang } from "./lang";

/** Data request card sent by the MOC agent (agent/schemas/data_request_card.schema.json). */
export interface CardField {
  field_id: string;
  item_tag: string;
  field: string;
  label: string;
  unit: string;
  current: { value: unknown; unit: string | null; source: string };
  why: string[];
  input_type: "number" | "choice" | "text";
  range: { min: number | null; max: number | null } | null;
  choices: string[] | null;
  format: string | null;
  hint: { text: string; label: string; source: string } | null;
  answer: { value: unknown; unit: string; raw: string; at: string; source?: string } | null;
  error: string | null;
}
export interface Card { card_id: string; cr_id: string; status: "open" | "complete"; stage?: "quick" | "deep"; fields: CardField[] }

/** Display labels per field id from the agent server (agent/server.py field_labels). */
export interface FieldLabel {
  short_en: string; short_ar: string; label_en: string; label_ar: string;
  item_en: string; item_ar: string; choices_ar: Record<string, string>;
}
export type FieldLabels = Record<string, FieldLabel>;

// ------------------------------------------------------------------ panel text (English / Arabic)

const EN = {
  greeting: "Hi, I'm Castor, the change review (MOC) agent. Ask about any part of this sheet, or describe a change and I'll check it.\nI assist the engineer; I don't certify a design.",
  connecting: "Connecting…",
  offline: "Offline",
  claude: "Claude",
  down: "agent server not running",
  thinking: "Thinking…",
  answering: "Answering",
  placeholder: "Ask about a part, or describe a change…",
  serverDown: "The agent server is not running. Start it from the repo root with {cmd} ({dev} starts it for you).",
  openSheet: "Open a sheet first.",
  close: "Close (Esc)",
  send: "Send",
  langSwitch: "Language",
  thinkingAria: "Castor is thinking",
  state: { AWAITING_CONFIRMATION: "awaiting confirmation", AWAITING_DATA: "awaiting data", CHECKED: "checked", APPROVED: "approved", REJECTED: "rejected" } as Record<string, string>,
  act: { confirm: "Confirm", correction: "Correction…", approve: "Approve", reject: "Reject", status: "Status" },
  correctionPrefill: "correction: ",
  cardTitle: "Data needed for {cr}",
  filled: "{n} of {total} filled",
  unknownCount: "{n} unknown",
  sendChecks: "Send and run checks",
  complete: "Data request {cr} complete, {n} values",
  complete1: "Data request {cr} complete, 1 value",
  complete2: "Data request {cr} complete, 2 values",
  completeMany: "Data request {cr} complete, {n} values",
  closedCard: "Data request {cr} closed",
  details: "Details",
  now: "Now",
  missing: "missing",
  neededFor: "Needed for",
  typical: "Typical, for reference only (never used)",
  fullLabel: "Asks for",
  errNumber: "Enter a number.",
  errMin: "At least {min}.",
  errMax: "At most {max}.",
  choose: "choose…",
  sent1: "Sent 1 value: {list}",
  sent2: "Sent 2 values: {list}",
  sentN: "Sent {n} values: {list}",
  sentMany: "Sent {n} values: {list}",
  answered: "answered",
  table: { id: "id", check: "check", item: "item", verdict: "verdict", reason: "reason" } as Record<string, string>,
  verdict: { PASS: "PASS", FAIL: "FAIL", "NEEDS DATA": "NEEDS DATA", "NOT RUN": "NOT RUN" } as Record<string, string>,
  reviewNow: "Review now",
  reviewNowTitle: "Open Review mode on these items (the checks wait until each is confirmed or fixed)",
  change: "Change",
  loadDemo: "Load demo data",
  loadDemoTitle: "Fill the open card with the illustrative demo values of this sheet (marked as demo everywhere)",
  demoTag: "demo",
  demoTagTitle: "Illustrative demo value, not plant data",
  stageQuick: "quick check",
  stageDeep: "deep checks",
  voice: "Voice: tap to start and stop, or hold to talk",
  recording: "Recording",
  stop: "Stop",
  escCancels: "Esc cancels",
  transcribing: "Transcribing…",
  viaServer: "Whisper on this computer",
  viaFake: "test transcriber (dev)",
  viaBrowser: "browser speech recognition",
  voiceDenied: "Microphone access was denied; allow it in the browser to use voice.",
  voiceUnavailable: "Voice input is not available in this browser.",
  voiceNothing: "Nothing was heard. Try again or type.",
  voiceFailed: "Transcription failed. Try again or type.",
  unknownTags: "Not on this drawing: {tags}. Check the tag before sending.",
  byVoice: "sent by voice",
  assumption: "assumption",
  newValue: "Send",
  all: "All",
  viewReport: "View report",
  reportTitle: "Report {cr}",
  plantBtn: "Plant data",
  plantBtnTitle: "Values the checks need, filled once for this sheet",
  plantTitle: "Plant data",
  plantIntro: "Fill these once for this sheet. A change then asks only for what is still empty. Leave a field empty if you do not know it: Castor never assumes it.",
  plantWhole: "Whole plant",
  plantFilled: "{n} of {total} filled",
  plantSave: "Save",
  plantSaved: "{n} values saved.",
  plantRefused: "{n} not accepted; the reason is under the field.",
  plantStored: "saved {at}",
  plantDown: "The agent server is not running, so plant data cannot be read or saved.",
  plantNone: "No pump on this sheet: nothing to fill.",
  reportMissing: "The report is not available.",
  download: "Download",
  downloadTitle: "Save the report as a Markdown file (.md)",
  toLatest: "Jump to latest",
  print: "Print / PDF",
  printTitle: "Print the report, or save it as PDF from the print dialog",
  otherValues: "Other values used ({n})",
  dontKnow: "I don't know",
  notKnown: (n: number) => (n === 1 ? "I don't know 1 value" : `I don't know ${n} values`),
  unknownValue: "unknown",
  undo: "Undo",
  stepOf: "Step {i} of 3 · {what}",
  earlier: "Open change from earlier",
  stepBlocked: "cannot be approved yet",
  steps: { AWAITING_CONFIRMATION: "confirm the change", AWAITING_DATA: "fill the data", CHECKED: "approve or reject" } as Record<string, string>,
  notRun: (n: number) => (n === 1 ? "1 check not run" : `${n} checks not run`),
  sources: "Where the values come from",
};
type Strings = typeof EN;

const AR: Strings = {
  greeting: "مرحبا، أنا كاستور، وكيل مراجعة التغييرات (MOC). اسألني عن أي قطعة في هذه اللوحة، أو صف تغييرا وسأفحصه.\nأنا أساعد المهندس، ولا أعتمد التصميم.",
  connecting: "جار الاتصال…",
  offline: "بدون اتصال",
  claude: "Claude",
  down: "خادم الوكيل لا يعمل",
  thinking: "يفكر…",
  answering: "يجيب",
  placeholder: "اسأل عن قطعة، أو صف تغييرا…",
  serverDown: "خادم الوكيل لا يعمل. شغّله من مجلد المشروع بالأمر {cmd} (الأمر {dev} يشغّله تلقائيا).",
  openSheet: "افتح لوحة أولا.",
  close: "إغلاق (Esc)",
  send: "إرسال",
  langSwitch: "اللغة",
  thinkingAria: "كاستور يفكر",
  state: { AWAITING_CONFIRMATION: "بانتظار التأكيد", AWAITING_DATA: "بانتظار البيانات", CHECKED: "تم الفحص", APPROVED: "معتمد", REJECTED: "مرفوض" },
  act: { confirm: "تأكيد", correction: "تصحيح…", approve: "اعتماد", reject: "رفض", status: "الحالة" },
  correctionPrefill: "تصحيح: ",
  cardTitle: "البيانات المطلوبة لـ {cr}",
  filled: "{n} من {total} مكتملة",
  unknownCount: "غير معروفة: {n}",
  sendChecks: "أرسل وشغّل الفحوص",
  complete: "طلب البيانات {cr} مكتمل، {n} قيم",
  complete1: "طلب البيانات {cr} مكتمل، قيمة واحدة",
  complete2: "طلب البيانات {cr} مكتمل، قيمتان",
  completeMany: "طلب البيانات {cr} مكتمل، {n} قيمة",
  closedCard: "أُغلق طلب البيانات {cr}",
  details: "تفاصيل",
  now: "الحالي",
  missing: "غير موجود",
  neededFor: "مطلوب لـ",
  typical: "قيمة نموذجية للمرجع فقط (لا تُستخدم)",
  fullLabel: "المطلوب",
  errNumber: "أدخل رقما.",
  errMin: "لا تقل عن {min}.",
  errMax: "لا تزيد عن {max}.",
  choose: "اختر…",
  sent1: "أرسلتُ قيمة واحدة: {list}",
  sent2: "أرسلتُ قيمتين: {list}",
  sentN: "أرسلتُ {n} قيم: {list}",
  sentMany: "أرسلتُ {n} قيمة: {list}",
  answered: "تمت الإجابة",
  table: { id: "الرقم", check: "الفحص", item: "العنصر", verdict: "النتيجة", reason: "السبب" },
  verdict: { PASS: "مقبول", FAIL: "غير مقبول", "NEEDS DATA": "تنقصه بيانات", "NOT RUN": "لم يُشغَّل" },
  reviewNow: "راجع الآن",
  reviewNowTitle: "افتح وضع المراجعة على هذه العناصر (تنتظر الفحوصات حتى يتم تأكيد أو تصحيح كل منها)",
  change: "تغيير",
  loadDemo: "حمّل بيانات العرض",
  loadDemoTitle: "املأ البطاقة المفتوحة بقيم العرض التوضيحية لهذا المخطط (معلمة كقيم عرض في كل مكان)",
  demoTag: "عرض",
  demoTagTitle: "قيمة عرض توضيحية، ليست بيانات المصنع",
  stageQuick: "فحص سريع",
  stageDeep: "فحوصات معمقة",
  voice: "الصوت: اضغط للبدء والإيقاف، أو اضغط مطولاً للتحدث",
  recording: "جارٍ التسجيل",
  stop: "إيقاف",
  escCancels: "Esc للإلغاء",
  transcribing: "جارٍ تحويل الصوت إلى نص…",
  viaServer: "Whisper على هذا الجهاز",
  viaFake: "محوّل اختبار (تطوير)",
  viaBrowser: "التعرف على الكلام في المتصفح",
  voiceDenied: "تم رفض الوصول إلى الميكروفون؛ اسمح به في المتصفح لاستخدام الصوت.",
  voiceUnavailable: "الإدخال الصوتي غير متاح في هذا المتصفح.",
  voiceNothing: "لم يُسمع شيء. حاول مرة أخرى أو اكتب.",
  voiceFailed: "فشل تحويل الصوت. حاول مرة أخرى أو اكتب.",
  unknownTags: "غير موجود في المخطط: {tags}. تحقق من الوسم قبل الإرسال.",
  byVoice: "أرسلت بالصوت",
  assumption: "افتراض",
  newValue: "إرسال",
  all: "الكل",
  viewReport: "عرض التقرير",
  reportTitle: "تقرير {cr}",
  plantBtn: "بيانات المصنع",
  plantBtnTitle: "القيم التي تحتاجها الفحوص، تُعبّأ مرة واحدة لهذا المخطط",
  plantTitle: "بيانات المصنع",
  plantIntro: "عبّئها مرة واحدة لهذا المخطط، وبعدها أي تغيير يسأل فقط عن الناقص. اترك الحقل فارغاً إذا لا تعرفه: كاستور لا يفترض أي قيمة.",
  plantWhole: "المصنع كاملاً",
  plantFilled: "{n} من {total} معبّأة",
  plantSave: "حفظ",
  plantSaved: "حُفظت {n} قيم.",
  plantRefused: "{n} لم تُقبل؛ السبب تحت الحقل.",
  plantStored: "محفوظة {at}",
  plantDown: "خادم الوكيل لا يعمل، فلا يمكن قراءة بيانات المصنع أو حفظها.",
  plantNone: "لا توجد مضخة في هذا المخطط: لا شيء للتعبئة.",
  reportMissing: "التقرير غير متاح.",
  download: "تحميل",
  downloadTitle: "حفظ التقرير كملف Markdown (.md)",
  toLatest: "إلى آخر رسالة",
  print: "طباعة / PDF",
  printTitle: "اطبع التقرير، أو احفظه PDF من نافذة الطباعة",
  otherValues: "قيم أخرى مستخدمة ({n})",
  dontKnow: "لا أعرفها",
  notKnown: (n: number) => (n === 1 ? "لا أعرف قيمة واحدة" : n === 2 ? "لا أعرف قيمتين" : n <= 10 ? `لا أعرف ${n} قيم` : `لا أعرف ${n} قيمة`),
  unknownValue: "غير معروفة",
  undo: "تراجع",
  stepOf: "الخطوة {i} من 3 · {what}",
  earlier: "تغيير مفتوح من قبل",
  stepBlocked: "لا يمكن اعتماده بعد",
  steps: { AWAITING_CONFIRMATION: "أكّد التغيير", AWAITING_DATA: "أكمل البيانات", CHECKED: "اعتمد أو ارفض" },
  sources: "مصادر القيم",
  notRun: (n: number) => (n === 1 ? "فحص واحد لم يُشغَّل" : n === 2 ? "فحصان لم يُشغَّلا" : n <= 10 ? `${n} فحوص لم تُشغَّل` : `${n} فحصاً لم يُشغَّل`),
};

export const STR: Record<Lang, Strings> = { en: EN, ar: AR };

/** Fill {name} placeholders. */
export function fmt(s: string, args: Record<string, string | number>): string {
  return s.replace(/\{(\w+)\}/g, (m, k: string) => (k in args ? String(args[k]) : m));
}

export const HAS_ARABIC = /[؀-ۿ]/;

// ------------------------------------------------------------------ left-to-right islands in Arabic text

/** A run of Latin words, tags, numbers and units ("CR-001", "ACW-PU-211A", "4 in", "m3/h"). */
const LTR_RUN = /['"]?[A-Za-z0-9٠-٩][\x21-\x7e٠-٩]*(?:[ \t]+['"]?[A-Za-z0-9٠-٩(][\x21-\x7e٠-٩]*)*/g;

/** One line: without Arabic it is a single left-to-right run; with Arabic, the Latin runs inside it are. */
function BidiLine({ text }: { text: string }): ReactNode {
  // text without Arabic (an English server message, a check name) is one left-to-right run
  if (!HAS_ARABIC.test(text)) return text ? <span dir="ltr" className="ltr block">{text}</span> : null;
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(LTR_RUN)) {
    let run = m[0];
    const trail = run.match(/[.,:;]+$/)?.[0] ?? "";         // sentence punctuation stays in the Arabic flow
    if (trail) run = run.slice(0, run.length - trail.length);
    if (run.endsWith(")") && !run.includes("(")) run = run.slice(0, -1);
    run = run.replace(/[\s(]+$/, "");                      // "6 in (افتراض)": the bracket opens Arabic text
    if (/['"]$/.test(run) && run[0] !== run[run.length - 1]) run = run.slice(0, -1);   // closing quote of Arabic text
    const at = m.index ?? 0;
    out.push(text.slice(last, at));
    out.push(<span key={at} dir="ltr" className="ltr">{run}</span>);
    last = at + run.length;
  }
  out.push(text.slice(last));
  return <>{out}</>;
}

/** In Arabic, keep tags, units, numbers, code and English lines left-to-right (line by line). */
export function Bidi({ text, rtl }: { text: string; rtl: boolean }): ReactNode {
  if (!rtl) return text;
  const lines = text.split("\n");
  if (lines.length === 1) return <BidiLine text={text} />;
  return <>{lines.map((l, i) => <span key={i} className="bline"><BidiLine text={l} /></span>)}</>;
}

// ------------------------------------------------------------------ agent text with tables

const VERDICT = /^(PASS|FAIL|NEEDS DATA|NOT RUN)$/;
/** "- item", "* item", "• item", "1. item" */
const LIST_ITEM = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** Agent text: plain lines, plus markdown-style tables (| a | b |) shown as real tables. */
export function AgentText({ text, lang }: { text: string; lang: Lang }) {
  const t = STR[lang] ?? STR.en;
  const rtl = lang === "ar";
  const lines = text.split("\n");
  const out: ReactNode[] = [];
  const cell = (c: string, k: number): ReactNode => {
    const v = c.trim().replace(/^\*\*(.+)\*\*$/, "$1");     // a bold cell (the report's result column) shows as plain text or a chip
    if (VERDICT.test(v)) {
      return <td key={k}><span className={`verdict ${v === "PASS" ? "ok" : v === "FAIL" ? "bad" : v === "NOT RUN" ? "nr" : "nd"}`}>{t.verdict[v] ?? v}</span></td>;
    }
    return <td key={k}><Bidi text={v} rtl={rtl} /></td>;
  };
  for (let i = 0; i < lines.length; ) {
    if (lines[i].trimStart().startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trimStart().startsWith("|")) {
        const cells = lines[i].trim().replace(/^\||\|$/g, "").split("|");
        if (!cells.every((c) => /^\s*:?-{2,}:?\s*$/.test(c))) rows.push(cells);
        i++;
      }
      const [head, ...body] = rows;
      out.push(
        <div className="castor-table" key={`t${i}`}>
          <table>
            <thead><tr>{head.map((h, k) => <th key={k}>{t.table[h.trim()] ?? h.trim()}</th>)}</tr></thead>
            <tbody>{body.map((r, k) => <tr key={k}>{r.map(cell)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(lines[i]);
    if (h) {
      out.push(<h4 key={`h${i}`} className={`castor-h${h[1].length}`}><Bidi text={h[2]} rtl={rtl} /></h4>);
      i++;
      continue;
    }
    if (LIST_ITEM.test(lines[i])) {
      const items: string[] = [];
      const ordered = /^\s*\d+[.)]\s/.test(lines[i]);
      while (i < lines.length && LIST_ITEM.test(lines[i])) items.push(lines[i++].replace(LIST_ITEM, "").replace(/`/g, ""));
      const Tag = ordered ? "ol" : "ul";
      out.push(<Tag key={`l${i}`} className="castor-list">{items.map((it, k) => <li key={k}><Bidi text={it} rtl={rtl} /></li>)}</Tag>);
      continue;
    }
    const block: string[] = [];
    while (i < lines.length && !lines[i].trimStart().startsWith("|") && !/^#{1,6}\s/.test(lines[i]) && !LIST_ITEM.test(lines[i])) block.push(lines[i++].replace(/`/g, ""));
    const s = block.join("\n").replace(/^\n+|\n+$/g, "");
    if (s) out.push(<p key={`p${i}`}><Bidi text={s} rtl={rtl} /></p>);
  }
  return <>{out}</>;
}

// ------------------------------------------------------------------ report (Markdown subset)

/** **bold** and `code` inside one line; the text between keeps its Arabic / Latin direction. */
function Inline({ text, rtl }: { text: string; rtl: boolean }): ReactNode {
  return <>{text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)/).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? <b key={i}><Bidi text={part.slice(2, -2)} rtl={rtl} /></b>
      : part.startsWith("*") && part.endsWith("*") && part.length > 2 ? <i key={i}><Bidi text={part.slice(1, -1)} rtl={rtl} /></i>
      : part.startsWith("`") && part.endsWith("`") && part.length > 2 ? <code key={i} dir="ltr">{part.slice(1, -1)}</code>
      : part ? <Bidi key={i} text={part} rtl={rtl} /> : null)}</>;
}

/** The screening report: headings, lists (nested, checkboxes), quotes, tables and paragraphs. */
export function ReportView({ text, lang }: { text: string; lang: Lang }) {
  const rtl = lang === "ar";
  const lines = text.split("\n");
  const out: ReactNode[] = [];
  const item =(raw: string) => {
    const box = /^\[ \]\s+/.exec(raw);
    const body = box ? raw.slice(box[0].length) : raw;
    return <>{box && <span className="rp-box" aria-hidden />}<Inline text={body} rtl={rtl} /></>;
  };
  for (let i = 0; i < lines.length; ) {
    const ln = lines[i];
    if (ln.trimStart().startsWith("|")) {
      const block: string[] = [];
      while (i < lines.length && lines[i].trimStart().startsWith("|")) block.push(lines[i++]);
      out.push(<AgentText key={`t${i}`} text={block.join("\n")} lang={lang} />);
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(ln);
    if (h) {
      const Tag = (h[1].length === 1 ? "h2" : h[1].length === 2 ? "h3" : "h4") as "h2" | "h3" | "h4";
      out.push(<Tag key={`h${i}`} className={`rp-h${h[1].length}`}><Inline text={h[2]} rtl={rtl} /></Tag>);
      i++;
      continue;
    }
    if (/^\s*- /.test(ln)) {
      // one list; "  - " lines nest under the item before them
      const items: { text: string; sub: string[] }[] = [];
      while (i < lines.length && /^\s*- /.test(lines[i])) {
        const m = /^(\s*)- (.*)$/.exec(lines[i++])!;
        if (m[1].length >= 2 && items.length) items[items.length - 1].sub.push(m[2]);
        else items.push({ text: m[2], sub: [] });
      }
      out.push(
        <ul key={`l${i}`} className="rp-list">
          {items.map((it, k) => (
            <li key={k} className={/^\[ \]/.test(it.text) ? "rp-check" : undefined}>
              {item(it.text)}
              {it.sub.length > 0 && <ul className="rp-list">{it.sub.map((x, j) => <li key={j}>{item(x)}</li>)}</ul>}
            </li>
          ))}
        </ul>,
      );
      continue;
    }
    if (ln.startsWith("> ")) {
      out.push(<blockquote key={`q${i}`} className="rp-note"><Inline text={ln.slice(2)} rtl={rtl} /></blockquote>);
      i++;
      continue;
    }
    const block: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(\s*- |#{1,6}\s|\||> )/.test(lines[i].trimStart())) block.push(lines[i++]);
    if (block.length) out.push(<p key={`p${i}`}>{block.map((b, k) => <span key={k} className="bline"><Inline text={b} rtl={rtl} /></span>)}</p>);
    else i++;
  }
  return <div className={`rp${rtl ? " rtl" : ""}`}>{out}</div>;
}

// ------------------------------------------------------------------ data request card form

const AR_DIGITS: Record<string, string> = { "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9", "٫": ".", "،": "," };

/** Client check of a number field (the server validates again, with units). Returns an error or null. */
export function checkNumber(raw: string, f: CardField, t: Strings): string | null {
  const s = raw.replace(/[٠-٩٫،]/g, (c) => AR_DIGITS[c]).trim();
  const m = s.match(/^[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?/);
  if (!m) return t.errNumber;
  const rest = s.slice(m[0].length).trim();
  if (rest && rest !== f.unit) return null;                 // another unit: the server converts and checks the range
  const v = Number(m[0].replace(",", "."));
  if (f.range?.min != null && v < f.range.min) return fmt(t.errMin, { min: `${f.range.min} ${f.unit}` });
  if (f.range?.max != null && v > f.range.max) return fmt(t.errMax, { max: `${f.range.max} ${f.unit}` });
  return null;
}

function shown(v: unknown, unit: string | null): string {
  return `${typeof v === "object" ? JSON.stringify(v) : String(v)}${unit && unit !== "-" ? ` ${unit}` : ""}`;
}

interface Row { f: CardField; lab: FieldLabel | undefined }

/** Card value meaning "I don't know": the agent logs it, never uses it, and the check stays "needs data". */
const UNKNOWN = "unknown";

/** Card group header: the item once ("discharge line of ACW-PU-211C"), its line number small under it. */
function ItemHead({ name, rtl }: { name: string; rtl: boolean }) {
  const m = /^(.*?)\s*\(([^()]+)\)$/.exec(name);
  return (
    <h4 className="cc-group">
      <Bidi text={m ? m[1] : name} rtl={rtl} />
      {m && <small dir="ltr">{m[2]}</small>}
    </h4>
  );
}

/** The data request card as a form; Send turns it into "CR-xxx" + "Fnn = value" lines for the agent. */
export function CardForm({ card, labels, lang, disabled, done = false, onSend }: {
  card: Card; labels: FieldLabels; lang: Lang; disabled: boolean;
  /** replaced by a newer card of the same CR: this round is finished */
  done?: boolean; onSend: (msg: string, shown: string) => void;
}) {
  const t = STR[lang] ?? STR.en;
  const rtl = lang === "ar";
  const [vals, setVals] = useState<Record<string, string>>({});
  const [errs, setErrs] = useState<Record<string, string | null>>({});
  const [info, setInfo] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [sentIds, setSentIds] = useState<Set<string>>(() => new Set());   // fields answered from this card
  const formRef = useRef<HTMLFormElement>(null);

  const groups = useMemo(() => {
    const m = new Map<string, Row[]>();
    for (const f of card.fields) {
      const lab = labels[f.field_id];
      const key = f.item_tag;
      if (!m.has(key)) m.set(key, []);
      m.get(key)!.push({ f, lab });
    }
    return [...m.entries()];
  }, [card, labels]);

  const pending = Object.entries(vals).filter(([, v]) => v.trim());
  // a value left as unknown is not filled: it is counted apart, and the progress bar does not move for it
  const isUnknown = (f: CardField) => vals[f.field_id] === UNKNOWN || f.answer?.source === "unknown (engineer)";
  const unknownN = card.fields.filter(isUnknown).length;
  const filled = card.fields.filter((f) => !isUnknown(f) && (f.answer || (vals[f.field_id] ?? "").trim())).length;
  const blocked = pending.some(([id]) => errs[id]);

  const complete = card.status === "complete" || done;
  const locked = disabled || complete;            // a finished card is read-only (its field ids belong to its round)
  // collapsed line: "complete, N values" only when every field was answered; a card left by a closed CR says "closed"
  const doneLabel = () => {
    const n = card.fields.length;
    if (card.fields.some((f) => !f.answer && !sentIds.has(f.field_id))) return fmt(t.closedCard, { cr: card.cr_id });
    const key = n === 1 ? "complete1" : n === 2 ? "complete2" : n <= 10 ? "complete" : "completeMany";
    return fmt(t[key], { cr: card.cr_id, n });
  };
  if (complete && !expanded) {
    return (
      <button type="button" className="castor-card-done" onClick={() => setExpanded(true)} aria-expanded={false}>
        <span className="cc-tick" aria-hidden>✓</span>
        <Bidi text={doneLabel()} rtl={rtl} />
        <span className="cc-chev" aria-hidden>▾</span>
      </button>
    );
  }

  const validate = (f: CardField, v: string): string | null =>
    (v === UNKNOWN ? null : f.input_type === "number" && v.trim() ? checkNumber(v, f, t) : null);
  const set = (f: CardField, v: string) => {
    setVals((s) => ({ ...s, [f.field_id]: v }));
    if (errs[f.field_id] !== undefined) setErrs((e) => ({ ...e, [f.field_id]: validate(f, v) }));
  };

  const submit = () => {
    const e: Record<string, string | null> = {};
    for (const [id, v] of pending) {
      const f = card.fields.find((x) => x.field_id === id);
      if (f) e[id] = validate(f, v);
    }
    setErrs((x) => ({ ...x, ...e }));
    if (!pending.length || Object.values(e).some(Boolean)) return;
    onSend(`${card.cr_id}\n` + pending.map(([id, v]) => `${id} = ${v.trim()}`).join("\n"), sentSummary(pending));
    setSentIds((x) => new Set([...x, ...pending.map(([id]) => id)]));
    setVals({});
    setErrs({});
  };

  /** "Sent 3 values: 80 m3/h, 35 m, water 25 °C" (never the field ids). */
  const sentSummary = (rows: [string, string][]): string => {
    const known = rows.filter(([, v]) => v !== UNKNOWN);
    const k = rows.length - known.length;
    const shown = known.map(([id, v]) => {
      const f = card.fields.find((x) => x.field_id === id);
      const val = f?.input_type === "choice" && rtl ? labels[id]?.choices_ar[v.trim()] ?? v.trim() : v.trim();
      const unit = f?.input_type === "number" && f.unit && f.unit !== "-" && !/[a-zA-Z°%]\s*$/.test(val) ? ` ${f.unit}` : "";
      return (val + unit).replace(/\bdeg\s?C\b/g, "°C").replace(/\bdeg\s?F\b/g, "°F");
    });
    const n = shown.length;
    const key = n === 1 ? "sent1" : n === 2 ? "sent2" : n <= 10 ? "sentN" : "sentMany";
    const sent = n ? fmt(t[key], { n, list: shown.join(rtl ? "، " : ", ") }) : "";
    const unk = k ? t.notKnown(k) : "";
    return [sent, unk].filter(Boolean).join(rtl ? "، " : "; ");
  };

  /** Enter: next empty field; on the last field (or when none is empty after it) send. */
  const onKey = (e: KeyboardEvent<HTMLElement>, f: CardField) => {
    if (e.key !== "Enter" || e.shiftKey) return;
    e.preventDefault();
    const v = vals[f.field_id] ?? "";
    setErrs((x) => ({ ...x, [f.field_id]: validate(f, v) }));
    const inputs = [...(formRef.current?.querySelectorAll<HTMLElement>("[data-fid]") ?? [])];
    const at = inputs.indexOf(e.currentTarget);
    const next = inputs.slice(at + 1).find((el) => {
      const id = el.dataset.fid!;
      const fld = card.fields.find((x) => x.field_id === id);
      return !fld?.answer && !(vals[id] ?? "").trim() && el.tagName !== "BUTTON";
    });
    if (next) next.focus();
    else submit();
  };

  const control = (f: CardField, lab: FieldLabel | undefined, labelId: string) => {
    const v = vals[f.field_id] ?? "";
    if (v === UNKNOWN || f.answer?.source === "unknown (engineer)") {
      return (
        <span className="cc-unknown" aria-labelledby={labelId}>
          <span>{t.unknownValue}</span>
          {v === UNKNOWN && !locked && <button type="button" className="cc-link" onClick={() => set(f, "")}>{t.undo}</button>}
        </span>
      );
    }
    // the range is a useful hint only when it is narrow (0 to 100000 is just a sanity bound)
    const r = f.range;
    const showRange = f.input_type === "number" && r?.min != null && r?.max != null && r.max < 1e4 && r.min > -1e4;
    const placeholder = f.answer ? f.answer.raw : f.input_type === "text" ? (f.format ?? "") : showRange ? `${r!.min} – ${r!.max}` : "";
    if (f.input_type === "choice" && f.choices) {
      const label = (c: string) => (rtl ? lab?.choices_ar[c] ?? c : c);
      const cur = v || (f.answer ? String(f.answer.value) : "");
      if (f.choices.length <= 4) {
        return (
          <div className="cc-seg" role="radiogroup" aria-labelledby={labelId}>
            {f.choices.map((c) => (
              <button key={c} type="button" role="radio" aria-checked={cur === c} disabled={locked} data-fid={f.field_id}
                className={cur === c ? "on" : ""} onClick={() => set(f, c)} onKeyDown={(e) => onKey(e, f)}>{label(c)}</button>
            ))}
          </div>
        );
      }
      return (
        <select className="cc-select" aria-labelledby={labelId} disabled={locked} value={cur} data-fid={f.field_id}
          onChange={(e) => set(f, e.target.value)} onKeyDown={(e) => onKey(e, f)}>
          <option value="">{t.choose}</option>
          {f.choices.map((c) => <option key={c} value={c}>{label(c)}</option>)}
        </select>
      );
    }
    const unit = f.unit && f.unit !== "-" ? f.unit : "";
    return (
      <span className={`cc-input${f.input_type === "text" ? " text" : ""}`} dir="ltr">
        <input aria-labelledby={labelId} disabled={locked} value={v} placeholder={placeholder} data-fid={f.field_id}
          inputMode={f.input_type === "number" ? "decimal" : "text"} autoComplete="off" spellCheck={false}
          onChange={(e) => set(f, e.target.value)}
          onBlur={() => setErrs((x) => ({ ...x, [f.field_id]: validate(f, v) }))}
          onKeyDown={(e) => onKey(e, f)} />
        {unit && <span className="cc-unit">{unit}</span>}
      </span>
    );
  };

  return (
    <form ref={formRef} className="castor-card" onSubmit={(e) => { e.preventDefault(); submit(); }} noValidate>
      <div className="cc-head">
        <b><Bidi text={fmt(t.cardTitle, { cr: card.cr_id })} rtl={rtl} /></b>
        {card.stage && <span className={`cc-stage ${card.stage}`}>{card.stage === "quick" ? t.stageQuick : t.stageDeep}</span>}
        {complete && (
          <button type="button" className="cc-collapse" onClick={() => setExpanded(false)} aria-label="collapse">▴</button>
        )}
      </div>
      <div className="cc-progress">
        <span>
          <Bidi text={fmt(t.filled, { n: filled, total: card.fields.length })} rtl={rtl} />
          {unknownN > 0 && <em className="cc-unknown-n"> · <Bidi text={fmt(t.unknownCount, { n: unknownN })} rtl={rtl} /></em>}
        </span>
        <i style={{ ["--p" as string]: `${(100 * filled) / card.fields.length}%` }} />
      </div>

      {groups.map(([item, rows]) => (
        <Fragment key={item}>
          <ItemHead name={(rtl ? rows[0].lab?.item_ar : rows[0].lab?.item_en) ?? item} rtl={rtl} />
          {rows.map(({ f, lab }) => {
            const short = lab ? (rtl ? lab.short_ar : lab.short_en) : f.label;
            const text = short;
            const err = f.field_id in errs ? errs[f.field_id] : vals[f.field_id] === undefined ? f.error : null;
            const labelId = `cc-${card.card_id}-${f.field_id}`;
            const open = info === f.field_id;
            return (
              <div key={f.field_id} className={`cc-row${f.input_type === "text" ? " wide" : ""}${f.answer ? " done" : ""}${err ? " err" : ""}`}>
                <span className="cc-label" id={labelId}>
                  {f.answer && <span className="cc-ok" aria-label={t.answered}>✓</span>}
                  {f.answer?.source?.startsWith("demo") && <span className="cc-demo" title={t.demoTagTitle}>{t.demoTag}</span>}
                  <Bidi text={text} rtl={rtl} />
                  <button type="button" className={`cc-info${open ? " on" : ""}`} aria-expanded={open} aria-label={t.details}
                    title={t.details} onClick={() => setInfo(open ? null : f.field_id)}>i</button>
                </span>
                {control(f, lab, labelId)}
                {!locked && !f.answer && vals[f.field_id] !== UNKNOWN && (
                  // under the input, so it does not take width from the label
                  <button type="button" className="cc-link cc-dontknow" onClick={() => set(f, UNKNOWN)}>{t.dontKnow}</button>
                )}
                {open && (
                  <dl className="cc-details">
                    <dt>{t.fullLabel}</dt><dd><Bidi text={lab ? (rtl ? lab.label_ar : lab.label_en) : f.label} rtl={rtl} /></dd>
                    <dt>{t.now}</dt>
                    <dd><Bidi text={f.current.value === null || f.current.value === undefined ? t.missing : `${shown(f.current.value, f.current.unit)} (${f.current.source})`} rtl={rtl} /></dd>
                    <dt>{t.neededFor}</dt><dd><Bidi text={f.why.join("; ")} rtl={rtl} /></dd>
                    {f.hint && <><dt>{t.typical}</dt><dd><Bidi text={`${f.hint.text} (${f.hint.source})`} rtl={rtl} /></dd></>}
                  </dl>
                )}
                {err && <span className="cc-err" role="alert"><Bidi text={err} rtl={rtl} /></span>}
              </div>
            );
          })}
        </Fragment>
      ))}

      {!complete && <button type="submit" className="cc-send" disabled={disabled || !pending.length || blocked}>{t.sendChecks}</button>}
    </form>
  );
}
