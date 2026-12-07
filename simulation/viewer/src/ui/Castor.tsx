import { useEffect, useRef, useState, type FormEvent } from "react";
import { useApp } from "../store";
import { agentHealth, agentSuggestions, askAgent, VOICE_AVAILABLE, type AgentContext, type AgentHealth, type LowConfidence, type StoredValue } from "../agent/agent";
import { POSES, POSE_FOR_STATE, type AgentState, type Pose } from "../agent/poses";
import { CastorButton } from "./CastorButton";
import { AgentText, Bidi, CardForm, fmt, HAS_ARABIC, STR, type Card, type FieldLabels, type Lang } from "./CastorMessage";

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
  details?: string; low?: LowConfidence[]; values?: StoredValue[]; crId?: string | null;
}
interface CrStatus { id: string; state: string }

type ActKey = keyof typeof STR.en.act;
/** Next steps the engineer can take for a CR, by state. The commands sent are the same in both languages. */
const ACTIONS: Record<string, { key: ActKey; msg: (cr: string) => string; fill?: boolean }[]> = {
  AWAITING_CONFIRMATION: [{ key: "confirm", msg: (c) => `confirm ${c}` }, { key: "correction", msg: () => "", fill: true }, { key: "reject", msg: (c) => `reject ${c}` }],
  AWAITING_DATA: [{ key: "status", msg: (c) => `status ${c}` }, { key: "reject", msg: (c) => `reject ${c}` }],
  CHECKED: [{ key: "approve", msg: (c) => `approve ${c}` }, { key: "reject", msg: (c) => `reject ${c}` }, { key: "status", msg: (c) => `status ${c}` }],
};

/** The card text is shown as a form, so it is cut from the bubble. */
function withoutCard(text: string, card: Card | null | undefined): string {
  if (!card) return text;
  const i = text.indexOf(`${card.card_id} - `);
  return i >= 0 ? text.slice(0, i).trimEnd() : text;
}

/** Stored / reference value rows ("- S1 ...") are shown as a list with a Change button, so they are cut from the text. */
function withoutStored(text: string, values: StoredValue[] | undefined): string {
  if (!values?.length) return text;
  return text.split("\n").filter((l) => !/^- S\d+ /.test(l)).join("\n");
}

/** The agent's own line for a stored value ("S1 discharge line..., existing inside diameter: 154.05 mm (...)"),
 *  already in the reply language. */
function storedText(v: StoredValue, text: string): string {
  const line = text.split("\n").find((l) => l.startsWith(`- ${v.sid} `));
  return line ? line.slice(v.sid.length + 3) : `${v.item}: ${String(v.value)} ${v.unit ?? ""}`.trim();
}

const LANG_KEY = "takween.castor.lang";
function initialLang(): Lang {
  const saved = localStorage.getItem(LANG_KEY);
  if (saved === "en" || saved === "ar") return saved;
  return (navigator.language || "").toLowerCase().startsWith("ar") ? "ar" : "en";
}

const TALK_MS = 1600;     // talking pose after the reply arrives
const SUCCESS_MS = 1100;  // short thumbs up, then idle

/** Castor button (bottom-right of the stage) and its chat panel, talking to the MOC agent server (agent/agent.ts).
 *  The panel is English or Arabic (EN / ع switch); the rest of the viewer stays English. */
export function Castor() {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<AgentState>("idle");
  const [lang, setLangState] = useState<Lang>(initialLang);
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
  // each card is shown once, at the latest reply that carries it; a card replaced by a newer card of the
  // same CR (next data round) is done
  const lastCardOf: Record<string, number> = {};
  const newestOfCr: Record<string, string> = {};
  for (const m of msgs) if (m.card) { lastCardOf[m.card.card_id] = m.id; newestOfCr[m.card.cr_id] = m.card.card_id; }
  const busy = state === "thinking" || state === "talking";
  const lastAgentId = [...msgs].reverse().find((m) => m.from === "agent")?.id;
  const propsOpen = useApp((s) => !!s.selected);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const seq = useRef(0);
  const timers = useRef<number[]>([]);

  const setLang = (l: Lang) => { setLangState(l); localStorage.setItem(LANG_KEY, l); };

  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  // Esc closes the panel (and only that: the viewer's own Esc handling does not run)
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open]);

  useEffect(() => { if (open) inputRef.current?.focus({ preventScroll: true }); }, [open]);
  useEffect(() => { listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" }); }, [msgs.length, state]);

  // agent server status, whenever the panel opens
  useEffect(() => {
    if (!open) return;
    let live = true;
    void agentHealth().then((h) => { if (live) setHealth(h); });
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

  const send = async (raw: string) => {
    const q = raw.trim();
    if (!q || busy) return;
    setText("");
    // the panel follows the engineer into Arabic
    const l: Lang = HAS_ARABIC.test(q) ? "ar" : lang;
    if (l !== lang) setLang(l);
    const st = useApp.getState();
    const k = st.sheetId ?? "";
    const add = (m: Msg) => setChats((c) => ({ ...c, [k]: [...(c[k] ?? []), m] }));
    add({ id: ++seq.current, from: "user", text: q, lang: l });
    setState("thinking");
    const ctx: AgentContext = { sheetId: st.sheetId, selected: st.selected, valves: st.valve, pumps: st.pump };
    const reply = await askAgent(q, ctx, l);
    if (!reply.connected) setHealth(null);
    else if (health === null) void agentHealth().then(setHealth);
    if (reply.crId) setCrs((c) => ({ ...c, [k]: { id: reply.crId!, state: reply.state ?? "" } }));
    if (reply.connected) setDemo((d) => ({ ...d, [k]: !!reply.demoAvailable }));
    setState("talking");
    add({ id: ++seq.current, from: "agent", text: reply.text, card: (reply.card as Card | null) ?? null, labels: reply.fields as FieldLabels | undefined, lang: l,
      details: reply.details, low: reply.lowConfidence, values: reply.valuesUsed, crId: reply.crId });
    later(TALK_MS, () => {
      setState("success");
      later(SUCCESS_MS, () => setState("idle"));
    });
  };

  const onSubmit = (e: FormEvent) => { e.preventDefault(); void send(text); };
  const status = state === "thinking" ? t.thinking : state === "talking" ? t.answering
    : health === undefined ? t.connecting : health === null ? t.down
    : health.mode === "claude" ? fmt(t.claude, { model: health.model ?? "" }) : t.offline;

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
          <div className="castor-lang" role="group" aria-label={t.langSwitch}>
            <button type="button" className={lang === "en" ? "on" : ""} aria-pressed={lang === "en"} lang="en" onClick={() => setLang("en")}>EN</button>
            <button type="button" className={lang === "ar" ? "on" : ""} aria-pressed={lang === "ar"} lang="ar" onClick={() => setLang("ar")}>ع</button>
          </div>
          <button className="icon-btn sm" onClick={() => setOpen(false)} title={t.close} aria-label={t.close}>
            <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </header>

        <div className="castor-msgs" ref={listRef}>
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
                <button key={s} className="chip" disabled={busy} onClick={() => void send(s)} dir={HAS_ARABIC.test(s) ? "rtl" : "ltr"}>
                  <Bidi text={s} rtl={HAS_ARABIC.test(s)} />
                </button>
              ))}
            </div>
          )}
          {msgs.map((m) => m.from === "user"
            ? <div key={m.id} className="bubble user" dir="auto"><Bidi text={m.text} rtl={HAS_ARABIC.test(m.text)} /></div>
            : (
              <div key={m.id} className="castor-reply">
                <div className="bubble agent" dir={m.lang === "ar" ? "rtl" : "ltr"}>
                  <AgentText text={withoutStored(withoutCard(m.text, m.card), m.values)} lang={m.lang} />
                  {!!m.values?.length && (
                    <ul className="castor-stored">
                      {m.values.map((v) => (
                        <li key={v.sid}>
                          <code dir="ltr">{v.sid}</code>
                          <span><Bidi text={storedText(v, m.text)} rtl={m.lang === "ar"} /></span>
                          {m.id === lastAgentId && cr?.state === "AWAITING_CONFIRMATION" && (
                            <button className="chip xs" disabled={busy} onClick={() => { setText(`${v.sid} = `); inputRef.current?.focus(); }}>{STR[m.lang].change}</button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  {!!m.low?.length && (
                    <button className="chip review-now" title={STR[m.lang].reviewNowTitle}
                      onClick={() => useApp.getState().set({ reviewOpen: true, treeOpen: false, reviewOnly: [...new Set(m.low!.map((x) => `${x.kind}:${x.id}`))] })}>
                      {STR[m.lang].reviewNow} ({m.low.length})
                    </button>
                  )}
                  {m.details && (
                    <details className="castor-details">
                      <summary>{STR[m.lang].details}</summary>
                      <AgentText text={m.details} lang={m.lang} />
                    </details>
                  )}
                </div>
                {m.card && m.id === lastCardOf[m.card.card_id] && (
                  <CardForm key={m.id} card={m.card} labels={m.labels ?? {}} lang={lang} disabled={busy}
                    done={newestOfCr[m.card.cr_id] !== m.card.card_id || (cr?.id === m.card.cr_id && (cr.state === "REJECTED" || cr.state === "APPROVED"))} onSend={(x) => void send(x)} />
                )}
              </div>
            ))}
          {state === "thinking" && <div className="bubble agent typing" aria-label={t.thinkingAria}><i /><i /><i /></div>}
        </div>

        {cr && ACTIONS[cr.state] && (
          <div className="castor-cr">
            <span><code dir="ltr">{cr.id}</code> {t.state[cr.state] ?? cr.state.replace(/_/g, " ").toLowerCase()}</span>
            {ACTIONS[cr.state].map((a) => (
              <button key={a.key} className="chip" disabled={busy}
                onClick={() => (a.fill ? (setText(t.correctionPrefill), inputRef.current?.focus()) : void send(a.msg(cr.id)))}>{t.act[a.key]}</button>
            ))}
            {cr.state === "AWAITING_DATA" && demo[key] && (
              <button className="chip demo" disabled={busy} title={t.loadDemoTitle} onClick={() => void send("load demo data")}>{t.loadDemo}</button>
            )}
          </div>
        )}
        <form className="castor-input" onSubmit={onSubmit}>
          <button type="button" className="icon-btn castor-mic" disabled={!VOICE_AVAILABLE} title={t.voice} aria-label={t.voice}>
            <svg className="ic" width={17} height={17} viewBox="0 0 24 24" aria-hidden><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>
          </button>
          <textarea ref={inputRef} value={text} rows={Math.min(5, Math.max(1, text.split("\n").length))} dir={text ? "auto" : rtl ? "rtl" : "ltr"}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(text); } }}
            placeholder={t.placeholder} aria-label="Message" />
          <button type="submit" className="castor-send" disabled={!text.trim() || busy} title={t.send} aria-label={t.send}>
            <svg className="ic" width={16} height={16} viewBox="0 0 24 24" aria-hidden><path d="M4 12 20 4l-6 16-2.5-6.5L4 12Z" /></svg>
          </button>
        </form>
      </aside>
    </>
  );
}
