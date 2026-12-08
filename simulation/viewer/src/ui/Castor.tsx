import { useEffect, useRef, useState, type FormEvent, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { useApp } from "../store";
import { agentCompare, agentGraph, agentHealth, agentReport, agentSuggestions, askAgent, type AgentContext, type AgentHealth, type AskRow, type Decision, type LowConfidence, type ReplyExtra, type VoiceText } from "../agent/agent";
import { POSES, POSE_FOR_STATE, type AgentState, type Pose } from "../agent/poses";
import { CastorButton } from "./CastorButton";
import { AgentText, Bidi, CardForm, fmt, ReportView, HAS_ARABIC, STR, type Card, type FieldLabels, type Lang } from "./CastorMessage";
import { useVoice } from "./useVoice";
import type { Graph } from "../data/types";
import { nameIndex } from "./model";
import { partName } from "./inspText";
import { reducedMotion, swapOutMany } from "../three/swap";

const APPLY_FLY_MS = 900;   // the camera reaches the change before it is swapped in
const APPLY_OUT_MS = 320;   // the old parts fade out (the new ones grow back in when the twin is rebuilt)

/** Castor in a pose: every pose is stacked on one aligned canvas, the active one fades in. */
export function CastorAvatar({ state, size, pose }: { state: AgentState; size: number; pose?: Pose }) {
  const active = pose ?? POSE_FOR_STATE[state];
  return (
    <span className="castor-av" style={{ width: size, height: size }} aria-hidden>
      {(Object.keys(POSES) as Pose[]).map((p) => (
        <img key={p} src={POSES[p]} alt="" draggable={false} className={p === active ? "on" : ""} />
      ))}
    </span>
  );
}

interface Msg {
  id: number; from: "user" | "agent"; text: string; card?: Card | null; labels?: FieldLabels; lang: Lang;
  details?: string; low?: LowConfidence[]; extra?: ReplyExtra; crId?: string | null;
  /** change request whose screening report this reply points to ("View report") */
  report?: string;
  /** the engineer's message came from voice input (edited or not) */
  voice?: boolean;
}
interface CrStatus { id: string; state: string }

type ActKey = keyof typeof STR.en.act;
/** Next steps the engineer can take for a CR, by state. The commands sent are the same in both languages. */
const ACTIONS: Record<string, { key: ActKey; msg: (cr: string) => string; fill?: boolean }[]> = {
  AWAITING_CONFIRMATION: [{ key: "confirm", msg: (c) => `confirm ${c}` }, { key: "correction", msg: () => "", fill: true }, { key: "reject", msg: (c) => `reject ${c}` }],
  AWAITING_DATA: [{ key: "status", msg: (c) => `status ${c}` }, { key: "reject", msg: (c) => `reject ${c}` }],
  CHECKED: [{ key: "approve", msg: (c) => `approve ${c}` }, { key: "reject", msg: (c) => `reject ${c}` }, { key: "status", msg: (c) => `status ${c}` }],
};

/** The "Next: 'confirm CR-xxx' ..." lines: the buttons under the chat do that. */
const NEXT_LINE = /^\s*(Next:|التالي:)/;
function withoutNext(text: string): string {
  return text.split("\n").filter((l) => !NEXT_LINE.test(l)).join("\n");
}

/** Engineer-facing text: degree sign, no file paths (the report opens from a button). */
const REPORT_REF = /\s*(?:Report|التقرير): \S*?(CR-\d+)\.md\.?/;
function tidy(text: string): { text: string; report?: string } {
  const report = REPORT_REF.exec(text)?.[1];
  const out = text
    .replace(REPORT_REF, "")
    .replace(/New graph version: \S+?\.json\.?/, "New graph version saved.")
    .replace(/نسخة المخطط الجديدة: \S+?\.json\.?/, "وحُفظت نسخة جديدة من المخطط.")
    .replace(/\bdeg ?C\b/g, "°C");
  return { text: out, report };
}
const deg = (s: string) => s.replace(/\bdeg ?C\b/g, "°C");

/** Language of one message: Arabic letters -> Arabic; typed English words -> English; else the panel's. */
function messageLang(q: string, panel: Lang, typed: boolean): Lang {
  if (HAS_ARABIC.test(q)) return "ar";
  if (typed && !/^\s*[FS]\d+\s*=/m.test(q) && /\b[a-z]{3,}\b/.test(q)) return "en";
  return panel;
}

/** The card text is shown as a form, so it is cut from the bubble. */
function withoutCard(text: string, card: Card | null | undefined): string {
  if (!card) return text;
  const i = text.indexOf(`${card.card_id} - `);
  return i >= 0 ? text.slice(0, i).trimEnd() : text;
}


/** Where the engineer is in a change request: 1 confirm, 2 data, 3 decide. */
const STEP: Record<string, number> = { AWAITING_CONFIRMATION: 1, AWAITING_DATA: 2, CHECKED: 3 };

const VERDICT_CLASS: Record<string, string> = { PASS: "ok", FAIL: "bad", "NEEDS DATA": "nd", "NOT RUN": "nr" };

/** A value missing from the request (the new size): chosen here, sent as the original request plus the value. */
function AskCard({ ask, lang, disabled, onSend }: { ask: AskRow; lang: Lang; disabled: boolean; onSend: (m: string) => void }) {
  const [v, setV] = useState("");
  const t = STR[lang];
  return (
    <form className="castor-card ask" onSubmit={(e) => { e.preventDefault(); if (v) onSend(ask.resend + fmt(ask.suffix, { v })); }}>
      <label className="cc-row">
        <span className="cc-label">{ask.label}</span>
        <span className="cc-input" dir="ltr">
          <select className="cc-select" value={v} disabled={disabled} onChange={(e) => setV(e.target.value)} aria-label={ask.label}>
            <option value="">{t.choose}</option>
            {ask.choices.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <span className="cc-unit">{ask.unit}</span>
        </span>
      </label>
      <small className="muted" dir="ltr">{ask.source}</small>
      <button type="submit" className="cc-send" disabled={disabled || !v}>{t.newValue}</button>
    </form>
  );
}

export const compareLoader: { current: ((sheet: string, cr: string) => Promise<void>) | null } = { current: null };
const TALK_MS = 1600;     // talking pose after the reply arrives
const SUCCESS_MS = 1100;  // short thumbs up, then idle

/** Castor button (bottom-right of the stage) and its chat panel, talking to the MOC agent server (agent/agent.ts).
 *  The panel follows the app language; a message written in the other language is answered in that language. */
export function Castor() {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<AgentState>("idle");
  const lang = useApp((x) => x.lang);
  const sheetId = useApp((s) => s.sheetId);
  const [chats, setChats] = useState<Record<string, Msg[]>>({});
  const [crs, setCrs] = useState<Record<string, CrStatus | null>>({});
  const [health, setHealth] = useState<AgentHealth | null | undefined>(undefined);
  const [suggest, setSuggest] = useState<string[]>([]);
  const [demo, setDemo] = useState<Record<string, boolean>>({});
  const [text, setText] = useState("");
  const t = STR[lang];
  const rtl = lang === "ar";
  const key = sheetId ?? "";
  const msgs = chats[key] ?? [];
  const cr = crs[key] ?? null;
  // approval is blocked while a check of this CR fails or still needs data (the agent refuses it anyway)
  const lastChecks = cr ? [...msgs].reverse().find((m) => m.crId === cr.id && m.extra?.checks?.length)?.extra?.checks : undefined;
  const blocked = cr?.state === "CHECKED" && !!lastChecks?.some((c) => c.verdict === "FAIL" || c.verdict === "NEEDS DATA");
  // each card is shown once, at the latest reply that carries it; a card replaced by a newer card of the
  // same CR (next data round) is done
  const lastCardOf: Record<string, number> = {};
  const newestOfCr: Record<string, string> = {};
  for (const m of msgs) if (m.card) { lastCardOf[m.card.card_id] = m.id; newestOfCr[m.card.cr_id] = m.card.card_id; }
  const busy = state === "thinking" || state === "talking";
  const lastAgentId = [...msgs].reverse().find((m) => m.from === "agent")?.id;
  const propsOpen = useApp((s) => !!s.selected);
  const graph = useApp((s) => s.graph);
  // suggestions name untagged items by graph id ("gate valve (valve47)"): shown with the part panel's words
  const shownSuggestion = (s: string): string => {
    if (!graph) return s;
    const names = nameIndex(graph);
    return s.replace(/\s*\(([a-z_]+\d+)\)/g, (all, id: string) => {
      if (!graph.nodes.some((n) => n.id === id)) return all;
      const q = partName(HAS_ARABIC.test(s) ? "ar" : "en", graph, names, id).qualifier;
      return q ? ` · ${q}` : "";
    });
  };
  // a change opened before this page was loaded has no card in this chat: say so on its bar
  const crEarlier = !!cr && !msgs.some((m) => m.card?.cr_id === cr.id);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const seq = useRef(0);
  const timers = useRef<number[]>([]);

  const [unknown, setUnknown] = useState<string[]>([]);
  const fromVoice = useRef(false);
  const mirrorRef = useRef<HTMLDivElement>(null);
  const downAt = useRef(0);

  const onVoiceText = (v: VoiceText) => {
    setText(v.text);
    setUnknown(v.unknown.map((u) => u.token));
    fromVoice.current = true;
    requestAnimationFrame(() => {
      const el = inputRef.current;
      if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
    });
  };
  const voice = useVoice({ sheetId, lang, serverStt: !!health && health.stt !== undefined && health.stt !== "none", onText: onVoiceText });
  const recording = voice.phase === "recording";

  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  // Esc cancels a recording; otherwise it closes the panel (and only that: the viewer's own Esc does not run)
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      if (voice.phase !== "idle") voice.cancel();
      else setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, voice]);

  // tags heard but not on the drawing stay highlighted while they are in the text
  const shownUnknown = unknown.filter((u) => text.includes(u));
  const mirror = (): ReactNode[] => {
    if (!shownUnknown.length) return [text];
    const re = new RegExp(`(${shownUnknown.map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "g");
    return text.split(re).map((part, i) => (shownUnknown.includes(part) ? <mark key={i}>{part}</mark> : part));
  };

  const micDown = (e: RPointerEvent) => {
    e.preventDefault();
    if (voice.phase === "recording") { voice.stop(); return; }
    if (voice.phase !== "idle") return;
    downAt.current = performance.now();
    void voice.start();
  };
  const micUp = () => {
    // held: talk while pressed; a short tap keeps recording until the next tap
    if (downAt.current && performance.now() - downAt.current > 450) voice.stop();
    downAt.current = 0;
  };
  const voiceErr = voice.error === "denied" ? t.voiceDenied : voice.error === "unavailable" ? t.voiceUnavailable
    : voice.error === "nothing" ? t.voiceNothing : voice.error === "failed" ? t.voiceFailed : null;
  const mmss = `${Math.floor(voice.elapsed / 60)}:${String(voice.elapsed % 60).padStart(2, "0")}`;

  useEffect(() => { if (open) inputRef.current?.focus({ preventScroll: true }); }, [open]);
  // scrolling like a chat app: follow the conversation only while the reader is at the end; a new reply is
  // shown from its start (not its last line), and a button brings the reader back to the latest message
  const [atEnd, setAtEnd] = useState(true);
  const following = useRef(true);
  const seen = useRef(0);
  const onListScroll = () => {
    const el = listRef.current;
    if (!el) return;
    const end = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    following.current = end;
    setAtEnd(end);
  };
  const toEnd = (smooth = true) => {
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  };
  useEffect(() => {
    const el = listRef.current;
    const last = msgs[msgs.length - 1];
    const added = msgs.length > seen.current;
    seen.current = msgs.length;
    if (!el) return;
    if (added && last?.from === "user") { following.current = true; toEnd(); return; }
    if (!following.current) { setAtEnd(false); return; }
    if (added && last?.from === "agent") {
      const node = el.querySelector<HTMLElement>(`[data-mid="${last.id}"]`);
      // the start of the reply under the top edge; never past the end
      if (node) {
        const top = node.offsetTop - el.offsetTop - 12;
        el.scrollTo({ top: Math.min(top, el.scrollHeight - el.clientHeight), behavior: "smooth" });
        return;
      }
    }
    toEnd();
  }, [msgs.length, state]);

  // agent server status, whenever the panel opens
  useEffect(() => {
    if (!open) return;
    let live = true;
    let tries = 0;
    const poll = () => void agentHealth().then((h) => {
      if (!live) return;
      if (h || ++tries >= 8) setHealth(h);          // still starting: stay on "Connecting…" and try again
      else timers.current.push(window.setTimeout(poll, 1500));
    });
    poll();
    return () => { live = false; };
  }, [open]);

  // this sheet's example requests, in the panel language
  useEffect(() => {
    if (!open) return;
    let live = true;
    setSuggest([]);
    if (sheetId) void agentSuggestions(sheetId, lang).then((s) => { if (live) setSuggest(s); });
    return () => { live = false; };
  }, [open, sheetId, lang, health]);

  const later = (ms: number, f: () => void) => { timers.current.push(window.setTimeout(f, ms)); };

  /** `shown`: what the engineer's bubble says (a data card sends "F01 = ..." but shows a short summary);
   *  `typed`: written by the engineer (buttons and cards keep the panel language). */
  const send = async (raw: string, opts: { shown?: string; typed?: boolean; lang?: Lang } = {}) => {
    const q = raw.trim();
    if (!q || busy) return;
    if (opts.typed) setText("");
    const byVoice = fromVoice.current && raw === text;
    fromVoice.current = false;
    setUnknown([]);
    // reply in the language of this message; the panel itself stays in the app language
    const l: Lang = opts.lang ?? messageLang(q, lang, !!opts.typed);
    const st = useApp.getState();
    const k = st.sheetId ?? "";
    const add = (m: Msg) => setChats((c) => ({ ...c, [k]: [...(c[k] ?? []), m] }));
    add({ id: ++seq.current, from: "user", text: opts.shown ?? q, lang: l, voice: byVoice });
    setState("thinking");
    const ctx: AgentContext = { sheetId: st.sheetId, selected: st.selected, valves: st.valve, pumps: st.pump };
    const reply = await askAgent(q, ctx, l);
    if (!reply.connected) setHealth(null);
    else if (health === null) void agentHealth().then(setHealth);
    if (reply.crId) setCrs((c) => ({ ...c, [k]: { id: reply.crId!, state: reply.state ?? "" } }));
    // the 3D twin shows the open change: its area and the changed items; cleared when the CR closes
    if (reply.crId && useApp.getState().sheetId === k) {
      const a = reply.area;
      const st2 = useApp.getState();
      const sameCr = st2.compareCr === reply.crId;
      st2.set({
        crArea: a ? { cr: reply.crId, nodes: a.nodes, edges: a.edges, changedNodes: a.changed_nodes, changedEdges: a.changed_edges, results: a.results ?? [] } : null,
        // an open change request can be compared Before / After (graphs fetched again: answers may change them)
        ...(a ? { compareCr: reply.crId, compare: null, compareShow: sameCr ? st2.compareShow : "before", applied: null, decision: null } : {}),
      });
      if (a && sameCr && st2.compareShow === "after") void loadCompare(k, reply.crId);
    }
    // approved: the agent wrote a new graph version; the twin plays the change (fly, swap, amber outline, card)
    let applying: Promise<void> | null = null;
    if (reply.graphUpdated && reply.decision?.decision === "approved") applying = applyApproved(k, reply.decision, l);
    else if (reply.graphUpdated) void agentGraph(k).then((g) => { if (g && useApp.getState().sheetId === k) useApp.getState().set({ graph: g as Graph }); });
    else if (reply.decision?.decision === "rejected") showRejected(reply.decision, l);
    if (reply.connected) setDemo((d) => ({ ...d, [k]: !!reply.demoAvailable }));
    if (applying) await applying;
    setState("talking");
    const clean = tidy(reply.text);
    add({ id: ++seq.current, from: "agent", text: clean.text, card: (reply.card as Card | null) ?? null, labels: reply.fields as FieldLabels | undefined, lang: l,
      details: reply.details ? tidy(reply.details).text : reply.details, low: reply.lowConfidence, extra: reply.extra, crId: reply.crId, report: clean.report });
    later(TALK_MS, () => {
      setState("success");
      later(SUCCESS_MS, () => setState("idle"));
    });
  };

  /** Before / After: fetch both graphs of the change request (the switch over the twin calls this too). */
  const loadCompare = async (sheet: string, cr: string) => {
    const c = await agentCompare(sheet, cr);
    const st = useApp.getState();
    if (c && st.sheetId === sheet && st.compareCr === cr) st.set({ compare: { cr, before: c.before as Graph, after: c.after as Graph } });
  };
  useEffect(() => { compareLoader.current = loadCompare; });

  /** Approval: Castor works in his corner, the camera flies to the change, the old parts fade out, the new
   *  version grows in with an amber outline, and a before -> after card offers the report. */
  const applyApproved = async (sheet: string, d: Decision, l: Lang) => {
    const st = useApp.getState();
    setState("working");
    st.set({ castorWorking: true, crArea: null, compareCr: null, compare: null, decision: null, applied: null,
      flyTo: { nodes: d.changed_nodes, edges: d.changed_edges, tick: (st.flyTo?.tick ?? 0) + 1 } });
    const quick = reducedMotion();
    if (!quick) await new Promise((res) => window.setTimeout(res, APPLY_FLY_MS));
    // the twin shows the approved graph of this request: a version built on demo values is saved but never
    // becomes the working graph, so "after" comes from the request itself, with "before" one click away
    const [g, c] = await Promise.all([agentGraph(sheet), agentCompare(sheet, d.cr),
      swapOutMany([...d.changed_nodes, ...d.changed_edges.map((e) => `edge:${e}`)], APPLY_OUT_MS)]);
    if (useApp.getState().sheetId !== sheet) return;
    useApp.getState().set({
      ...(g ? { graph: g as Graph } : {}), castorWorking: false,
      applied: { nodes: d.changed_nodes, edges: d.changed_edges },
      decision: { ...d, lang: l }, compareCr: d.cr, compareShow: "after",
      compare: c ? { cr: d.cr, before: c.before as Graph, after: c.after as Graph } : null,
    });
  };

  /** Rejected: nothing changes in the twin; the highlight clears and a short card says so. */
  const showRejected = (d: Decision, l: Lang) => {
    useApp.getState().set({ crArea: null, compareCr: null, compare: null, applied: null, decision: { ...d, lang: l } });
  };

  // "View report" on the decision card over the twin
  const reportReq = useApp((s) => s.reportReq);
  useEffect(() => { if (reportReq) void openReport(reportReq.cr, lang); }, [reportReq?.tick]); // eslint-disable-line react-hooks/exhaustive-deps

  const [report, setReport] = useState<{ cr: string; text: string; lang: Lang } | null>(null);
  const openReport = async (crId: string, l: Lang) => {
    const text = await agentReport(crId);
    setReport({ cr: crId, text: text ?? STR[l].reportMissing, lang: HAS_ARABIC.test(text ?? "") ? "ar" : "en" });
  };

  // report: save as Markdown, or print (the browser's print dialog also saves as PDF)
  const reportBody = useRef<HTMLDivElement>(null);
  const downloadReport = () => {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([report.text], { type: "text/markdown;charset=utf-8" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `${report.cr}.md` });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const printReport = () => {
    if (!report || !reportBody.current) return;
    const f = Object.assign(document.createElement("iframe"), { title: "print" });
    Object.assign(f.style, { position: "fixed", width: "0", height: "0", border: "0", right: "0", bottom: "0" });
    document.body.appendChild(f);
    const d = f.contentDocument!;
    const ar = report.lang === "ar";
    d.open();
    d.write(`<!doctype html><html lang="${report.lang}" dir="${ar ? "rtl" : "ltr"}"><head><meta charset="utf-8"><title>${report.cr}</title>
<style>body{font:12px/1.5 ${ar ? '"Readex Pro","Segoe UI",' : ""}system-ui,sans-serif;color:#1d232a;margin:24px}
h1,h2,h3,h4,.castor-h1,.castor-h2,.castor-h3{margin:14px 0 6px}table{border-collapse:collapse;width:100%;margin:6px 0}
td,th{border:1px solid #ccc;padding:3px 6px;text-align:start;vertical-align:top}p{margin:4px 0;white-space:pre-wrap}
code{font:11px ui-monospace,monospace}ul{margin:4px 0;padding-inline-start:18px}</style></head>
<body>${reportBody.current.innerHTML}</body></html>`);
    d.close();
    setTimeout(() => { f.contentWindow?.focus(); f.contentWindow?.print(); setTimeout(() => f.remove(), 1000); }, 100);
  };

  const onSubmit = (e: FormEvent) => { e.preventDefault(); void send(text, { typed: true }); };
  const status = state === "thinking" ? t.thinking : state === "talking" ? t.answering
    : health === undefined ? t.connecting : health === null ? t.down
    : health.mode === "claude" ? t.claude : t.offline;

  return (
    <>
      <CastorButton
        state={state}
        open={open}
        className={open ? "beside-chat" : propsOpen ? "beside-props" : ""}
        onActivate={() => (open ? setOpen(false) : later(260, () => setOpen(true)))}
      />

      <aside className={`castor-panel${open ? " open" : ""}${rtl ? " rtl" : ""}`} dir={rtl ? "rtl" : "ltr"} lang={lang}
        aria-hidden={!open} inert={!open} aria-label="Castor chat">
        <header className="castor-head">
          <span className="castor-head-av"><CastorAvatar state={state} size={44} /></span>
          <div>
            <b>{rtl ? "كاستور" : "Castor"}</b>
            <small><Bidi text={status} rtl={rtl} /></small>
          </div>
          <button className="icon-btn sm" onClick={() => setOpen(false)} title={t.close} aria-label={t.close}>
            <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </header>

        {report && (
          <div className="castor-report" role="dialog" aria-label={fmt(t.reportTitle, { cr: report.cr })}>
            <header>
              <b><Bidi text={fmt(t.reportTitle, { cr: report.cr })} rtl={rtl} /></b>
              <button className="chip xs" onClick={downloadReport} title={t.downloadTitle}>{t.download}</button>
              <button className="chip xs" onClick={printReport} title={t.printTitle}>{t.print}</button>
              <button className="icon-btn sm" onClick={() => setReport(null)} title={t.close} aria-label={t.close}>
                <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
              </button>
            </header>
            <div className="castor-report-body" ref={reportBody} dir={report.lang === "ar" ? "rtl" : "ltr"} lang={report.lang}><ReportView text={report.text} lang={report.lang} /></div>
          </div>
        )}
        <div className="castor-msgs-wrap">
        <div className="castor-msgs" ref={listRef} onScroll={onListScroll}>
          <div className="bubble agent"><p><Bidi text={t.greeting} rtl={rtl} /></p></div>
          {health === null && (
            <div className="bubble agent warn">
              {t.serverDown.split(/(\{cmd\}|\{dev\})/).map((part, i) =>
                part === "{cmd}" ? <code key={i} dir="ltr">python -m agent.server</code>
                  : part === "{dev}" ? <code key={i} dir="ltr">npm run dev</code> : part)}
            </div>
          )}
          {!sheetId && <div className="bubble agent">{t.openSheet}</div>}
          {msgs.length === 0 && sheetId && suggest.length > 0 && (
            <div className="castor-chips">
              {suggest.map((s) => (
                <button key={s} className="chip" disabled={busy} onClick={() => void send(s, { shown: shownSuggestion(s) })} dir={HAS_ARABIC.test(s) ? "rtl" : "ltr"}>
                  <Bidi text={shownSuggestion(s)} rtl={HAS_ARABIC.test(s)} />
                </button>
              ))}
            </div>
          )}
          {msgs.map((m) => m.from === "user"
            ? (
              <div key={m.id} data-mid={m.id} className={`bubble user${m.voice ? " voice" : ""}`} dir="auto">
                {m.voice && (
                  <svg className="ic by-voice" width={12} height={12} viewBox="0 0 24 24" role="img" aria-label={STR[m.lang].byVoice}>
                    <title>{STR[m.lang].byVoice}</title><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
                  </svg>
                )}
                <Bidi text={m.text} rtl={HAS_ARABIC.test(m.text)} />
              </div>
            )
            : (
              <div key={m.id} data-mid={m.id} className="castor-reply">
                <div className="bubble agent" dir={m.lang === "ar" ? "rtl" : "ltr"}>
                  <AgentText text={m.crId ? withoutNext(withoutCard(m.text, m.card)) : withoutCard(m.text, m.card)} lang={m.lang} />
                  {!!m.extra?.values?.length && (() => {
                    // what changes and what is assumed stay visible; stored and standard values fold away
                    const vals = m.extra.values;
                    const main = vals.filter((v) => v.assumption || v.from !== null);
                    const rest = vals.filter((v) => !(v.assumption || v.from !== null));
                    const editable = m.id === lastAgentId && cr?.state === "AWAITING_CONFIRMATION";
                    const row = (v: (typeof vals)[number]) => (
                      <li key={v.sids.join("/")}>
                        <span className="cr-main">
                          <span className="cr-text"><Bidi text={deg(`${v.label} ${v.from !== null ? `${v.from} → ${v.value}` : v.value}${v.unit ? ` ${v.unit}` : ""}`)} rtl={m.lang === "ar"} /></span>
                          <small className="cr-src"><Bidi text={v.source} rtl={m.lang === "ar"} /></small>
                          {v.assumption && <em className="cr-tag">{STR[m.lang].assumption}</em>}
                        </span>
                        {editable && (
                          <button className="chip xs" disabled={busy} title={v.sids.join(", ")}
                            onClick={() => { setText(v.prefill); inputRef.current?.focus(); }}>{STR[m.lang].change}</button>
                        )}
                      </li>
                    );
                    return (
                      <>
                        <ul className="castor-rows values">
                          {main.map(row)}
                          {m.extra.assumptions?.map((x) => (
                            <li key={x.key}>
                              <span className="cr-main"><span className="cr-text"><Bidi text={x.text} rtl={m.lang === "ar"} /></span><em className="cr-tag">{STR[m.lang].assumption}</em></span>
                              {editable && (
                                <button className="chip xs" disabled={busy} onClick={() => void send(x.action, { lang: m.lang })}>{x.action_label}</button>
                              )}
                            </li>
                          ))}
                        </ul>
                        {rest.length > 0 && (
                          <details className="castor-details castor-more">
                            <summary>{fmt(STR[m.lang].otherValues, { n: rest.length })}</summary>
                            <ul className="castor-rows values">{rest.map(row)}</ul>
                          </details>
                        )}
                      </>
                    );
                  })()}
                  {!!m.extra?.checks?.length && (() => {
                    // checks that did not run fold into one line (they run after the data, or were not needed)
                    const checks = m.extra.checks;
                    const row = (c: (typeof checks)[number]) => (
                      <li key={c.id}>
                        <span className="cr-name"><Bidi text={c.name} rtl={m.lang === "ar"} /></span>
                        <span className={`verdict ${VERDICT_CLASS[c.verdict] ?? "nr"}`}>{c.verdict_label}</span>
                        <small className="cr-why"><Bidi text={deg(c.reason)} rtl={m.lang === "ar"} /></small>
                        {c.source && <small className="cr-src"><Bidi text={c.source} rtl={m.lang === "ar"} /></small>}
                      </li>
                    );
                    const ran = checks.filter((c) => c.verdict !== "NOT RUN");
                    const nr = checks.filter((c) => c.verdict === "NOT RUN");
                    return (
                      <>
                        {ran.length > 0 && <ul className="castor-rows checks">{ran.map(row)}</ul>}
                        {nr.length > 0 && (
                          <details className="castor-details castor-more">
                            <summary>{STR[m.lang].notRun(nr.length)}</summary>
                            <ul className="castor-rows checks">{nr.map(row)}</ul>
                          </details>
                        )}
                      </>
                    );
                  })()}
                  {m.extra?.next && !NEXT_LINE.test(m.extra.next) && (
                    <p className="castor-next"><Bidi text={deg(m.extra.next)} rtl={m.lang === "ar"} /></p>
                  )}
                  {!!m.low?.length && (
                    <button className="chip review-now" title={STR[m.lang].reviewNowTitle}
                      onClick={() => useApp.getState().set({ reviewOpen: true, treeOpen: false, reviewOnly: [...new Set(m.low!.map((x) => `${x.kind}:${x.id}`))] })}>
                      {STR[m.lang].reviewNow}
                    </button>
                  )}
                  {m.report && (
                    <button className="chip xs castor-report-btn" onClick={() => void openReport(m.report!, m.lang)}>{STR[m.lang].viewReport}</button>
                  )}
                  {m.details && (
                    <details className="castor-details">
                      <summary>{STR[m.lang].details}</summary>
                      <AgentText text={m.details} lang={m.lang} />
                    </details>
                  )}
                </div>
                {m.card && m.id === lastCardOf[m.card.card_id] && (
                  <CardForm key={m.id} card={m.card} labels={m.labels ?? {}} lang={m.lang} disabled={busy}
                    done={newestOfCr[m.card.cr_id] !== m.card.card_id || (cr?.id === m.card.cr_id && (cr.state === "REJECTED" || cr.state === "APPROVED"))} onSend={(x, shown) => void send(x, { shown, lang: m.lang })} />
                )}
                {m.extra?.ask && m.id === lastAgentId && (
                  <AskCard ask={m.extra.ask} lang={m.lang} disabled={busy} onSend={(x) => void send(x, { lang: m.lang })} />
                )}
              </div>
            ))}
          {state === "thinking" && <div className="bubble agent typing" aria-label={t.thinkingAria}><i /><i /><i /></div>}
        </div>
        {!atEnd && (
          <button className="castor-to-latest" onClick={() => { following.current = true; toEnd(); }} title={t.toLatest} aria-label={t.toLatest}>
            <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M12 5v14M6 13l6 6 6-6" /></svg>
            <span>{t.toLatest}</span>
          </button>
        )}
        </div>

        {cr && ACTIONS[cr.state] && (
          <div className="castor-cr">
            <span>{crEarlier && <b className="cr-earlier">{t.earlier} · </b>}<code dir="ltr">{cr.id}</code> {STEP[cr.state]
              ? fmt(t.stepOf, { i: STEP[cr.state], what: blocked ? t.stepBlocked : t.steps[cr.state] })
              : t.state[cr.state] ?? cr.state.replace(/_/g, " ").toLowerCase()}</span>
            {ACTIONS[cr.state].filter((a) => !(blocked && a.key === "approve")).map((a) => (
              <button key={a.key} className={`chip act-${a.key}`} disabled={busy}
                onClick={() => (a.fill ? (setText(t.correctionPrefill), inputRef.current?.focus()) : void send(a.msg(cr.id)))}>{t.act[a.key]}</button>
            ))}
            {import.meta.env.DEV && cr.state === "AWAITING_DATA" && demo[key] && (
              <button className="chip demo" disabled={busy} title={t.loadDemoTitle} onClick={() => void send("load demo data")}>{t.loadDemo}</button>
            )}
          </div>
        )}
        {(voice.phase !== "idle" || voiceErr || shownUnknown.length > 0) && (
          <div className={`castor-voice${recording ? " rec" : ""}`} role="status" aria-live="polite">
            {recording && (
              <>
                <i className="cv-dot" aria-hidden />
                <span>{t.recording} <b dir="ltr">{mmss}</b></span>
                <small className="muted">{t.escCancels}</small>
                <button type="button" className="chip xs" onClick={voice.stop}>{t.stop}</button>
              </>
            )}
            {voice.phase === "transcribing" && <span>{t.transcribing}</span>}
            {voice.phase !== "idle" && (
              <small className="cv-via muted">{voice.backend === "server" ? (health?.stt === "fake" ? t.viaFake : t.viaServer) : t.viaBrowser}</small>
            )}
            {voice.phase === "idle" && voiceErr && <span className="cv-err"><Bidi text={voiceErr} rtl={rtl} /></span>}
            {voice.phase === "idle" && !voiceErr && shownUnknown.length > 0 && (
              <span className="cv-warn"><Bidi text={fmt(t.unknownTags, { tags: shownUnknown.join(", ") })} rtl={rtl} /></span>
            )}
          </div>
        )}
        <form className="castor-input" onSubmit={onSubmit}>
          <button type="button" className={`icon-btn castor-mic${recording ? " on" : ""}`} disabled={!sheetId || busy || voice.phase === "transcribing"}
            title={recording ? t.stop : t.voice} aria-label={recording ? t.stop : t.voice} aria-pressed={recording}
            onPointerDown={micDown} onPointerUp={micUp} onPointerLeave={micUp}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (recording) voice.stop(); else void voice.start(); } }}>
            {recording
              ? <svg className="ic" width={15} height={15} viewBox="0 0 24 24" aria-hidden><rect x="7" y="7" width="10" height="10" rx="2" /></svg>
              : <svg className="ic" width={17} height={17} viewBox="0 0 24 24" aria-hidden><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>}
          </button>
          <div className="castor-field">
            <div className="castor-mirror" ref={mirrorRef} aria-hidden dir={text ? "auto" : rtl ? "rtl" : "ltr"}>{mirror()}{"\n"}</div>
            <textarea ref={inputRef} value={text} rows={Math.min(5, Math.max(1, text.split("\n").length))} dir={text ? "auto" : rtl ? "rtl" : "ltr"}
              onChange={(e) => { setText(e.target.value); if (!e.target.value) fromVoice.current = false; }}
              onScroll={(e) => { if (mirrorRef.current) mirrorRef.current.scrollTop = e.currentTarget.scrollTop; }}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(text, { typed: true }); } }}
              placeholder={t.placeholder} aria-label="Message" aria-invalid={shownUnknown.length > 0 || undefined} />
          </div>
          <button type="submit" className="castor-send" disabled={!text.trim() || busy} title={t.send} aria-label={t.send}>
            <svg className="ic" width={16} height={16} viewBox="0 0 24 24" aria-hidden><path d="M4 12 20 4l-6 16-2.5-6.5L4 12Z" /></svg>
          </button>
        </form>
      </aside>
    </>
  );
}
