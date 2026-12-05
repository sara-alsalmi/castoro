import { useEffect, useRef, useState, type FormEvent } from "react";
import { useApp } from "../store";
import { askAgent, VOICE_AVAILABLE, type AgentContext } from "../agent/agent";
import { POSES, POSE_FOR_STATE, type AgentState, type Pose } from "../agent/poses";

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

interface Msg { id: number; from: "user" | "agent"; text: string }

const SUGGESTIONS = ["Summarize this sheet", "What happens if I close a valve?", "Check a change (MOC)"];
const GREETING = "Hi, I'm Castor. Ask me about this sheet: what it contains, what a valve change would do, or whether a change needs review.";

const TALK_MS = 1600;     // talking pose after the reply arrives
const SUCCESS_MS = 1100;  // short thumbs up, then idle

/** Castor button (bottom-right of the stage) and its chat panel. No backend yet: see agent/agent.ts. */
export function Castor() {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<AgentState>("idle");
  const [hover, setHover] = useState(false);
  const [bounce, setBounce] = useState(0);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const busy = state === "thinking" || state === "talking";
  const propsOpen = useApp((s) => !!s.selected);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);
  const timers = useRef<number[]>([]);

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
  useEffect(() => { listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" }); }, [msgs, state]);

  const later = (ms: number, f: () => void) => { timers.current.push(window.setTimeout(f, ms)); };

  const send = async (raw: string) => {
    const q = raw.trim();
    if (!q || busy) return;
    setText("");
    setMsgs((m) => [...m, { id: ++seq.current, from: "user", text: q }]);
    setState("thinking");
    const st = useApp.getState();
    const ctx: AgentContext = { sheetId: st.sheetId, selected: st.selected, valves: st.valve, pumps: st.pump };
    const reply = await askAgent(q, ctx);
    setState("talking");
    setMsgs((m) => [...m, { id: ++seq.current, from: "agent", text: reply.text }]);
    later(TALK_MS, () => {
      setState("success");
      later(SUCCESS_MS, () => setState("idle"));
    });
  };

  const onSubmit = (e: FormEvent) => { e.preventDefault(); void send(text); };

  return (
    <>
      {!open && (
        <button
          className={`castor-btn${propsOpen ? " beside-props" : ""}`}
          aria-label="Castor · AI agent"
          onPointerEnter={() => setHover(true)}
          onPointerLeave={() => setHover(false)}
          onClick={() => { setBounce((b) => b + 1); setHover(false); later(260, () => setOpen(true)); }}
        >
          <span key={bounce} className={`castor-bob${bounce ? " bounce" : ""}`}>
            <span className="castor-float">
              <CastorAvatar state={state} size={90} pose={hover && state === "idle" ? POSE_FOR_STATE.listening : undefined} />
            </span>
          </span>
          <span className="castor-tip" role="tooltip"><b>Castor</b> · AI agent</span>
        </button>
      )}

      <aside className={`castor-panel${open ? " open" : ""}`} aria-hidden={!open} inert={!open} aria-label="Castor chat">
        <header className="castor-head">
          <span className="castor-head-av"><CastorAvatar state={state} size={44} /></span>
          <div>
            <b>Castor</b>
            <small>{state === "thinking" ? "Thinking…" : state === "talking" ? "Answering" : "AI agent · not connected yet"}</small>
          </div>
          <button className="icon-btn sm" onClick={() => setOpen(false)} title="Close (Esc)" aria-label="Close">
            <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </header>

        <div className="castor-msgs" ref={listRef}>
          <div className="bubble agent">{GREETING}</div>
          {msgs.length === 0 && (
            <div className="castor-chips">
              {SUGGESTIONS.map((s) => <button key={s} className="chip" disabled={busy} onClick={() => void send(s)}>{s}</button>)}
            </div>
          )}
          {msgs.map((m) => <div key={m.id} className={`bubble ${m.from}`}>{m.text}</div>)}
          {state === "thinking" && <div className="bubble agent typing" aria-label="Castor is thinking"><i /><i /><i /></div>}
        </div>

        <form className="castor-input" onSubmit={onSubmit}>
          <button type="button" className="icon-btn castor-mic" disabled={!VOICE_AVAILABLE} title="Voice coming soon" aria-label="Voice coming soon">
            <svg className="ic" width={17} height={17} viewBox="0 0 24 24" aria-hidden><rect x="9" y="3.5" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>
          </button>
          <input ref={inputRef} value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Castor about this sheet…" aria-label="Message" />
          <button type="submit" className="castor-send" disabled={!text.trim() || busy} title="Send" aria-label="Send">
            <svg className="ic" width={16} height={16} viewBox="0 0 24 24" aria-hidden><path d="M4 12 20 4l-6 16-2.5-6.5L4 12Z" /></svg>
          </button>
        </form>
      </aside>
    </>
  );
}
