import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { POSE_FOR_STATE, type AgentState } from "../agent/poses";
import { CastorAvatar } from "./Castor";

/** One-shot motions (CSS keyframes on the body + matching ones on the shadow). */
type Motion = "enter" | "hop" | "squash" | "wave";
const MOTION_MS: Record<Motion, number> = { enter: 800, hop: 600, squash: 720, wave: 1300 };

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const SPARKLES = [
  { x: -30, y: -6, s: 1, d: 0 },
  { x: 34, y: -16, s: 0.8, d: 0.08 },
  { x: -22, y: -44, s: 0.7, d: 0.16 },
  { x: 30, y: -50, s: 1.05, d: 0.04 },
  { x: 2, y: -70, s: 0.75, d: 0.2 },
];

/**
 * Castor's 2D button: transform/opacity-only animation layers.
 * shadow  - follows float / hop / squash (shrinks when he lifts)
 * lean    - tilts toward the mouse
 * lift    - hover lift
 * move    - one-shot motions (entrance, hop, click squash-and-stretch, wave rock)
 * idle    - float + breathing loop (talking: quick bounces)
 */
export function CastorButton({ state, open, className, onActivate }: { state: AgentState; open: boolean; className: string; onActivate: () => void }) {
  const reduce = useRef(reducedMotion()).current;
  const root = useRef<HTMLButtonElement>(null);
  const move = useRef<HTMLSpanElement>(null);
  const shadow = useRef<HTMLSpanElement>(null);
  const [hover, setHover] = useState(false);
  const [waving, setWaving] = useState(false);
  const [sparkle, setSparkle] = useState(0);
  const timers = useRef<number[]>([]);
  const later = (ms: number, f: () => void) => { timers.current.push(window.setTimeout(f, ms)); };
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  /** restart a keyframe motion on body + shadow (no React re-render of the images) */
  const play = useCallback((m: Motion) => {
    if (reduce) return;
    for (const el of [move.current, shadow.current]) {
      if (!el) continue;
      el.classList.remove("m-enter", "m-hop", "m-squash", "m-wave");
      void el.offsetWidth;
      el.classList.add(`m-${m}`);
    }
    later(MOTION_MS[m] + 20, () => { for (const el of [move.current, shadow.current]) el?.classList.remove(`m-${m}`); });
  }, [reduce]);

  const wave = useCallback((ms: number) => { setWaving(true); play("wave"); later(ms, () => setWaving(false)); }, [play]);

  // entrance: springy pop, then one wave hello (layout effect: no unanimated first frame)
  useLayoutEffect(() => {
    play("enter");
    later(reduce ? 300 : 820, () => wave(1500));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // idle surprises every 10-15 s: a short wave or a small hop
  const hoverRef = useRef(false);
  hoverRef.current = hover;
  useEffect(() => {
    if (reduce || state !== "idle") return;
    let id = 0;
    const next = () => {
      id = window.setTimeout(() => {
        if (!hoverRef.current && !document.hidden) (Math.random() < 0.5 ? wave(1300) : play("hop"));
        next();
      }, 10000 + Math.random() * 5000);
    };
    next();
    return () => clearTimeout(id);
  }, [state, reduce, wave, play]);

  // success: thumbs up + sparkles + a little hop
  useEffect(() => {
    if (state !== "success") return;
    setSparkle((n) => n + 1);
    play("hop");
  }, [state, play]);

  // lean / tilt toward the mouse (CSS variables, throttled to one update per frame)
  useEffect(() => {
    if (reduce) return;
    let raf = 0, last: PointerEvent | null = null;
    const apply = () => {
      raf = 0;
      const el = root.current;
      if (!el || !last) return;
      const r = el.getBoundingClientRect();
      const dx = (last.clientX - (r.left + r.width / 2)) / window.innerWidth;
      const dy = (last.clientY - (r.top + r.height / 2)) / window.innerHeight;
      const lean = Math.max(-1, Math.min(1, dx * 2.2));
      el.style.setProperty("--lean", `${(lean * 5).toFixed(2)}deg`);
      el.style.setProperty("--lean-x", `${(lean * 3).toFixed(1)}px`);
      el.style.setProperty("--lean-y", `${(Math.max(-1, Math.min(1, dy * 2)) * 1.5).toFixed(1)}px`);
    };
    const on = (e: PointerEvent) => { last = e; if (!raf) raf = requestAnimationFrame(apply); };
    window.addEventListener("pointermove", on, { passive: true });
    return () => { window.removeEventListener("pointermove", on); cancelAnimationFrame(raf); };
  }, [reduce]);

  const pose = state === "idle" && (hover || waving) ? POSE_FOR_STATE.listening : POSE_FOR_STATE[state];

  return (
    <button
      ref={root}
      className={`castor-btn s-${state}${reduce ? " still" : ""} ${className}`}
      aria-label={open ? "Castor · close chat" : "Castor · AI agent"}
      aria-expanded={open}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      onClick={() => { play("squash"); onActivate(); }}
    >
      <span className="castor-shadow" ref={shadow}><span className="castor-shadow-h"><span className="castor-shadow-i" /></span></span>
      <span className="castor-lean">
        <span className="castor-lift">
          <span className="castor-move" ref={move}>
            <span className="castor-idle">
              <CastorAvatar state={state} size={96} pose={pose} />
            </span>
          </span>
        </span>
      </span>
      <span className="castor-think" aria-hidden><i /><i /><i /></span>
      <svg className="castor-gear" viewBox="0 0 24 24" aria-hidden><path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Zm8.6 2.3-2-.4a6.8 6.8 0 0 0-.8-1.9l1.2-1.7-1.8-1.8-1.7 1.2a6.8 6.8 0 0 0-1.9-.8l-.4-2h-2.5l-.4 2a6.8 6.8 0 0 0-1.9.8L6.7 5 4.9 6.8l1.2 1.7a6.8 6.8 0 0 0-.8 1.9l-2 .4v2.5l2 .4c.2.7.5 1.3.8 1.9l-1.2 1.7 1.8 1.8 1.7-1.2c.6.3 1.2.6 1.9.8l.4 2h2.5l.4-2c.7-.2 1.3-.5 1.9-.8l1.7 1.2 1.8-1.8-1.2-1.7c.3-.6.6-1.2.8-1.9l2-.4Z" /></svg>
      {sparkle > 0 && state === "success" && !reduce && (
        <span className="castor-sparkles" key={sparkle} aria-hidden>
          {SPARKLES.map((p, i) => (
            <svg key={i} viewBox="0 0 24 24" style={{ left: `calc(50% + ${p.x}px)`, top: `calc(50% + ${p.y}px)`, ["--s" as string]: p.s, animationDelay: `${p.d}s` }}>
              <path d="M12 1.5c.6 5.2 2.3 7.9 10.5 10.5-8.2 2.6-9.9 5.3-10.5 10.5-.6-5.2-2.3-7.9-10.5-10.5C9.7 9.4 11.4 6.7 12 1.5Z" />
            </svg>
          ))}
        </span>
      )}
      <span className="castor-tip" role="tooltip"><b>Castor</b> · AI agent</span>
    </button>
  );
}
