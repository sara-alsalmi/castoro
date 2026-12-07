import { Fragment, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

export type Lang = "en" | "ar";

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
  greeting: "Hi, I'm Castor, the change review (MOC) agent. Describe a change to this sheet and I'll check it.\nI assist the engineer; I don't certify a design.",
  connecting: "Connecting…",
  offline: "MOC agent · offline (rule-based)",
  claude: "MOC agent · Claude ({model})",
  down: "agent server not running",
  thinking: "Thinking…",
  answering: "Answering",
  placeholder: "Describe a change...",
  serverDown: "The agent server is not running. Start it from the repo root with {cmd} ({dev} starts it for you).",
  openSheet: "Open a sheet first.",
  close: "Close (Esc)",
  send: "Send",
  voice: "Voice coming soon",
  langSwitch: "Language",
  thinkingAria: "Castor is thinking",
  state: { AWAITING_CONFIRMATION: "awaiting confirmation", AWAITING_DATA: "awaiting data", CHECKED: "checked", APPROVED: "approved", REJECTED: "rejected" } as Record<string, string>,
  act: { confirm: "Confirm", correction: "Correction…", approve: "Approve", reject: "Reject", status: "Status" },
  correctionPrefill: "correction: ",
  cardTitle: "Data needed for {cr}",
  filled: "{n} of {total} filled",
  sendChecks: "Send and run checks",
  complete: "Data request {cr} complete, {n} values",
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
};
type Strings = typeof EN;

const AR: Strings = {
  greeting: "مرحبا، أنا كاستور، وكيل مراجعة التغييرات (MOC). صف تغييرا على هذه اللوحة وسأفحصه.\nأنا أساعد المهندس، ولا أعتمد التصميم.",
  connecting: "جار الاتصال…",
  offline: "وكيل MOC · بدون اتصال (قواعد)",
  claude: "وكيل MOC · Claude ({model})",
  down: "خادم الوكيل لا يعمل",
  thinking: "يفكر…",
  answering: "يجيب",
  placeholder: "صف التغيير...",
  serverDown: "خادم الوكيل لا يعمل. شغّله من مجلد المشروع بالأمر {cmd} (الأمر {dev} يشغّله تلقائيا).",
  openSheet: "افتح لوحة أولا.",
  close: "إغلاق (Esc)",
  send: "إرسال",
  voice: "الصوت قريبا",
  langSwitch: "اللغة",
  thinkingAria: "كاستور يفكر",
  state: { AWAITING_CONFIRMATION: "بانتظار التأكيد", AWAITING_DATA: "بانتظار البيانات", CHECKED: "تم الفحص", APPROVED: "معتمد", REJECTED: "مرفوض" },
  act: { confirm: "تأكيد", correction: "تصحيح…", approve: "اعتماد", reject: "رفض", status: "الحالة" },
  correctionPrefill: "تصحيح: ",
  cardTitle: "البيانات المطلوبة لـ {cr}",
  filled: "{n} من {total} مكتملة",
  sendChecks: "أرسل وشغّل الفحوص",
  complete: "طلب البيانات {cr} مكتمل، {n} قيم",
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
  answered: "تمت الإجابة",
  table: { id: "الرقم", check: "الفحص", item: "العنصر", verdict: "النتيجة", reason: "السبب" },
  verdict: { PASS: "ناجح", FAIL: "راسب", "NEEDS DATA": "بحاجة لبيانات", "NOT RUN": "لم يشغّل" },
  reviewNow: "راجع الآن",
  reviewNowTitle: "افتح وضع المراجعة على هذه العناصر (تنتظر الفحوصات حتى يتم تأكيد أو تصحيح كل منها)",
  change: "تغيير",
  loadDemo: "حمّل بيانات العرض",
  loadDemoTitle: "املأ البطاقة المفتوحة بقيم العرض التوضيحية لهذا المخطط (معلمة كقيم عرض في كل مكان)",
  demoTag: "عرض",
  demoTagTitle: "قيمة عرض توضيحية، ليست بيانات المصنع",
  stageQuick: "فحص سريع",
  stageDeep: "فحوصات معمقة",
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

/** Agent text: plain lines, plus markdown-style tables (| a | b |) shown as real tables. */
export function AgentText({ text, lang }: { text: string; lang: Lang }) {
  const t = STR[lang] ?? STR.en;
  const rtl = lang === "ar";
  const lines = text.split("\n");
  const out: ReactNode[] = [];
  const cell = (c: string, k: number): ReactNode => {
    const v = c.trim();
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
    const block: string[] = [];
    while (i < lines.length && !lines[i].trimStart().startsWith("|")) block.push(lines[i++]);
    const s = block.join("\n").replace(/^\n+|\n+$/g, "");
    if (s) out.push(<p key={`p${i}`}><Bidi text={s} rtl={rtl} /></p>);
  }
  return <>{out}</>;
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

/** The data request card as a form; Send turns it into "CR-xxx" + "Fnn = value" lines for the agent. */
export function CardForm({ card, labels, lang, disabled, done = false, onSend }: {
  card: Card; labels: FieldLabels; lang: Lang; disabled: boolean;
  /** replaced by a newer card of the same CR: this round is finished */
  done?: boolean; onSend: (msg: string) => void;
}) {
  const t = STR[lang] ?? STR.en;
  const rtl = lang === "ar";
  const [vals, setVals] = useState<Record<string, string>>({});
  const [errs, setErrs] = useState<Record<string, string | null>>({});
  const [info, setInfo] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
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
  const grouped = groups.length > 1;

  const pending = Object.entries(vals).filter(([, v]) => v.trim());
  const filled = card.fields.filter((f) => f.answer || (vals[f.field_id] ?? "").trim()).length;
  const blocked = pending.some(([id]) => errs[id]);

  const complete = card.status === "complete" || done;
  const locked = disabled || complete;            // a finished card is read-only (its field ids belong to its round)
  if (complete && !expanded) {
    return (
      <button type="button" className="castor-card-done" onClick={() => setExpanded(true)} aria-expanded={false}>
        <span className="cc-tick" aria-hidden>✓</span>
        <Bidi text={fmt(t.complete, { cr: card.cr_id, n: card.fields.length })} rtl={rtl} />
        <span className="cc-chev" aria-hidden>▾</span>
      </button>
    );
  }

  const validate = (f: CardField, v: string): string | null => (f.input_type === "number" && v.trim() ? checkNumber(v, f, t) : null);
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
    onSend(`${card.cr_id}\n` + pending.map(([id, v]) => `${id} = ${v.trim()}`).join("\n"));
    setVals({});
    setErrs({});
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
        <span><Bidi text={fmt(t.filled, { n: filled, total: card.fields.length })} rtl={rtl} /></span>
        <i style={{ ["--p" as string]: `${(100 * filled) / card.fields.length}%` }} />
      </div>

      {groups.map(([item, rows]) => (
        <Fragment key={item}>
          {grouped && <h4 className="cc-group"><Bidi text={rtl ? rows[0].lab?.item_ar ?? item : item} rtl={rtl} /></h4>}
          {rows.map(({ f, lab }) => {
            const short = lab ? (rtl ? lab.short_ar : lab.short_en) : f.label;
            const itemName = lab ? (rtl ? lab.item_ar : lab.item_en) : f.item_tag;
            const text = grouped ? short : rtl ? `${short} – ${itemName}` : `${itemName} ${short}`;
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
