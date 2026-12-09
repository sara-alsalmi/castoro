import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApp, type Sel } from "../store";
import type { Graph } from "../data/types";
import { postReview, type ReviewFix } from "../agent/agent";
import { Icon } from "./chrome";
import { edgePoints } from "./model";
import { reviewParts, reviewRows, typeOptions, type Ends, type ReviewPart } from "./confidence";
import { REVIEW_STR, endsTextL, kindHeading, partTitleL, typeLabel } from "./reviewText";

/** Review text follows the app language (top bar switch). */
function useLang() {
  const LANG = useApp((s) => s.lang);
  return { LANG, R: REVIEW_STR[LANG], DIR: LANG === "ar" ? "rtl" : "ltr" } as const;
}

const SAVED_MS = 4000;

/** Parts in Review scope (all, or only the ones of a change request), lowest confidence first. */
function useParts(): ReviewPart[] {
  const graph = useApp((s) => s.graph);
  const th = useApp((s) => s.thresholds);
  const only = useApp((s) => s.reviewOnly);
  return useMemo(() => {
    if (!graph) return [];
    const parts = reviewParts(reviewRows(graph, th));
    return only ? parts.filter((p) => only.includes(p.key)) : parts;
  }, [graph, th, only]);
}

/** Neutral bar over the 3D view: "11 parts to confirm" and a Review button. Hidden when there is nothing to confirm. */
export function ReviewBar() {
  const graph = useApp((s) => s.graph);
  const th = useApp((s) => s.thresholds);
  const open = useApp((s) => s.reviewOpen);
  const set = useApp((s) => s.set);
  const n = useMemo(() => (graph ? reviewParts(reviewRows(graph, th)).length : 0), [graph, th]);
  const { LANG, R, DIR } = useLang();
  if (!n || open) return null;
  return (
    <div className="review-bar" role="status" dir={DIR} lang={LANG}>
      <span>{R.bar(n)}</span>
      <button className="rb-btn" onClick={() => set({ reviewOpen: true, reviewOnly: null, treeOpen: false })}>{R.review}</button>
    </div>
  );
}

/** The P&ID around the part, large, with a thin frame on the part. */
function Crop({ g, p }: { g: Graph; p: ReviewPart }) {
  const d = useApp((s) => s.drawing);
  const { R } = useLang();
  if (!d) return <div className="rc-crop empty">{R.noDrawing}</div>;
  const [x0, y0, x1, y1] = p.bbox;
  const pad = 80;
  let w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const ar = 328 / 200;
  if (w / h < ar) w = h * ar; else h = w / ar;
  const e = p.kind === "edge" ? g.edges.find((x) => x.id === p.id) : null;
  return (
    <svg className="rc-crop" viewBox={`${cx - w / 2} ${cy - h / 2} ${w} ${h}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label={R.cropAria}>
      <image href={d.url} x={0} y={0} width={d.width} height={d.height} className="dw-img" />
      {e && <polyline className="rc-line" points={edgePoints(g, e).map((q) => q.join(",")).join(" ")} vectorEffect="non-scaling-stroke" />}
      <rect className="rc-box" x={x0 - 8} y={y0 - 8} width={x1 - x0 + 16} height={y1 - y0 + 16} rx={3} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Review mode: one compact card, one part at a time ("3 of 11"). Confirm saves what the fields show
 *  (unchanged = confirmed, changed = fixed; source "engineer", confidence 1, logged, new graph version). */
export function ReviewPanel() {
  const graph = useApp((s) => s.graph);
  const open = useApp((s) => s.reviewOpen);
  const only = useApp((s) => s.reviewOnly);
  const sheetId = useApp((s) => s.sheetId);
  const current = useApp((s) => s.reviewCurrent);
  const selected = useApp((s) => s.selected);
  const th = useApp((s) => s.thresholds);
  const set = useApp((s) => s.set);
  const parts = useParts();
  const { LANG, R, DIR } = useLang();

  const [type, setType] = useState("");
  const [tag, setTag] = useState("");
  const [size, setSize] = useState("");
  const [ends, setEnds] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [list, setList] = useState(false);
  const [saved, setSaved] = useState<{ part: ReviewPart; fixes: ReviewFix[]; pos: number; total: number } | null>(null);
  const timer = useRef<number | null>(null);
  const order = useRef<string[]>([]);
  const before = useRef<Sel | null>(null);
  const shown = saved?.part ?? parts.find((p) => p.key === current) ?? null;

  const fill = useCallback((p: ReviewPart | null) => {
    setErr(null);
    setEnds(0);
    const r = (f: string) => p?.rows.find((x) => x.field === f);
    setType(String(r("subtype")?.read ?? ""));
    setTag(String(r("tag")?.read ?? ""));
    setSize(String(r("nps")?.read ?? ""));
  }, []);

  const go = useCallback((p: ReviewPart | undefined) => {
    setSaved(null);
    setList(false);
    fill(p ?? null);
    const st = useApp.getState();
    st.set({ reviewCurrent: p?.key ?? null, reviewPreview: null });
    if (p) st.select({ kind: p.kind, id: p.id });       // flies the camera there; Properties stay closed
  }, [fill]);

  // open: remember the selection (restored on close) and start at the lowest confidence
  useEffect(() => {
    if (open) {
      before.current = useApp.getState().selected;
      go(parts[0]);
    } else {
      if (timer.current) window.clearTimeout(timer.current);
      setSaved(null);
      setList(false);
      const st = useApp.getState();
      st.set({ reviewCurrent: null, reviewPreview: null, selected: before.current });
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // Súndoq's "Review now" while the card is open: start on that change's parts
  useEffect(() => { if (open) go(parts[0]); }, [only]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (open && !saved && !busy) order.current = parts.map((p) => p.key); }, [open, parts, saved, busy]);

  // a click on a part in 3D while reviewing opens it in the card
  useEffect(() => {
    if (!open || saved || !selected) return;
    const k = `${selected.kind}:${selected.id}`;
    if (k !== current) { const p = parts.find((x) => x.key === k); if (p) go(p); }
  }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps

  const nextAfter = useCallback((key: string) => {
    const keys = order.current;
    const at = keys.indexOf(key);
    const rest = [...keys.slice(at + 1), ...keys.slice(0, Math.max(at, 0))];
    return rest.map((k) => useParts_latest.current.find((p) => p.key === k)).find(Boolean) ?? useParts_latest.current.find((p) => p.key !== key);
  }, []);
  const useParts_latest = useRef(parts);
  useParts_latest.current = parts;

  const post = async (fixes: ReviewFix[]) => {
    if (!sheetId) throw new Error("No sheet");
    const res = await postReview(sheetId, fixes);
    set({ graph: res.graph as Graph, reviewPreview: null });
  };

  const confirm = async () => {
    if (!graph || !shown || saved || busy) return;
    const fixes: ReviewFix[] = [];
    for (const r of shown.rows) {
      const b = { kind: r.kind, id: r.id, field: r.field };
      if (r.field === "subtype") fixes.push(type && type !== String(r.read) ? { ...b, action: "fix", value: type } : { ...b, action: "correct" });
      else if (r.field === "tag") {
        const v = tag.trim();
        if (!v) return setErr(R.errTag);
        fixes.push(v !== String(r.read) ? { ...b, action: "fix", value: v } : { ...b, action: "correct" });
      } else if (r.field === "nps") {
        const v = Number(size);
        if (!size.trim() || !Number.isFinite(v) || v <= 0) return setErr(R.errSize);
        fixes.push(v !== Number(r.read) ? { ...b, action: "fix", value: v } : { ...b, action: "correct" });
      } else fixes.push(ends === 0 ? { ...b, action: "correct" } : { ...b, action: "fix", value: r.alternatives[ends - 1] });
    }
    const at = { pos: parts.findIndex((p) => p.key === shown.key) + 1, total: parts.length };
    setBusy(true);
    setErr(null);
    try {
      await post(fixes);
      setSaved({ part: shown, fixes, ...at });
      if (timer.current) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => go(nextAfter(shown.key)), SAVED_MS);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    if (!saved || busy) return;
    if (timer.current) window.clearTimeout(timer.current);
    setBusy(true);
    try {
      await post(saved.fixes.map((f) => ({ kind: f.kind, id: f.id, field: f.field, action: "undo" as const })));
      const part = saved.part;
      setSaved(null);
      fill(part);
      set({ reviewCurrent: part.key });
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const skip = () => { if (shown && !saved) go(nextAfter(shown.key)); };
  const step = (d: number) => {
    if (!shown || saved) return;
    const i = parts.findIndex((p) => p.key === shown.key);
    go(parts[(i + d + parts.length) % parts.length]);
  };

  // "Read as": preview the chosen type in 3D (swap animation), saved only on Confirm
  const pickType = (v: string) => {
    setType(v);
    if (shown?.kind === "node") set({ reviewPreview: { nodeId: shown.id, subtype: v } });
  };

  // keys: Enter = Confirm, N = Skip (Esc closes, see store.reset)
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (document.querySelector(".castor-panel.open")?.contains(t)) return;
      const tag = t.tagName;
      if (e.key === "Enter" && tag !== "SELECT" && tag !== "BUTTON" && tag !== "TEXTAREA" && tag !== "A") { e.preventDefault(); void confirm(); }
      else if ((e.key === "n" || e.key === "N") && tag !== "INPUT" && tag !== "TEXTAREA") { e.preventDefault(); skip(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);

  if (!graph) return null;
  const idx = shown ? parts.findIndex((p) => p.key === shown.key) : -1;
  const total = saved ? saved.total : parts.length;
  const pos = saved ? saved.pos : idx + 1;
  const head = only ? R.headOnly(parts.length) : R.head;
  const close = () => set({ reviewOpen: false, reviewOnly: null });
  const node = shown?.kind === "node" ? graph.nodes.find((n) => n.id === shown.id) : undefined;

  return (
    <aside className={`review-card${open ? " open" : ""}`} aria-hidden={!open} inert={!open} aria-label={R.head} dir={DIR} lang={LANG}>
      <header className="rc-head">
        <b>{head}</b>
        <button className="rc-x" onClick={close} title={R.close} aria-label={R.closeAria}><Icon name="close" size={14} /></button>
      </header>

      {list ? (
        <div className="rc-list">
          {parts.map((p) => (
            <button key={p.key} className={p.key === shown?.key ? "on" : ""} onClick={() => go(p)}>{partTitleL(LANG, graph, p)}</button>
          ))}
          {!parts.length && <p className="rc-empty">{R.nothingLeft}</p>}
        </div>
      ) : shown ? (
        <div className="rc-body" key={shown.key}>
          <div className="rc-nav">
            <button className="rc-arrow" onClick={() => step(-1)} disabled={!!saved || parts.length < 2} aria-label={R.prev}><Icon name="chevron" size={14} /></button>
            <span className="rc-pos">{R.of(Math.max(pos, 1), Math.max(total, 1))}</span>
            <button className="rc-arrow next" onClick={() => step(1)} disabled={!!saved || parts.length < 2} aria-label={R.next}><Icon name="chevron" size={14} /></button>
            <button className="rc-link" onClick={() => setList(true)}>{R.all}</button>
          </div>
          <h3 className="rc-title">{partTitleL(LANG, graph, shown)}</h3>
          <p className={`rc-why${shown.confidence < th.needs_review_below ? " low" : ""}`}>
            {R.why(shown.rows.map((r) => R.field[r.field]), shown.confidence < th.needs_review_below)}
          </p>
          <Crop g={graph} p={shown} />

          {shown.rows.map((r) => (
            <label className="rc-field" key={r.key}>
              {r.field === "subtype" && (
                <>
                  <span>{R.readAs}</span>
                  <select value={node && type.startsWith(`${node.type}:`) ? type.slice(node.type.length + 1) : type}
                    onChange={(e) => pickType(e.target.value)} disabled={!!saved}>
                    {(() => {
                      const o = typeOptions(node, r);
                      return (
                        <>
                          {o.model.map((v) => <option key={v} value={v}>{typeLabel(LANG, node?.type, v)}</option>)}
                          {o.rest.length > 0 && <option disabled>──────────</option>}
                          {o.rest.map((v) => <option key={v} value={v}>{typeLabel(LANG, node?.type, v)}</option>)}
                          {o.kinds.map((k) => (
                            <optgroup key={k.kind} label={kindHeading(LANG, k.kind)}>
                              {k.values.map((v) => <option key={v} value={v}>{typeLabel(LANG, node?.type, v)}</option>)}
                            </optgroup>
                          ))}
                        </>
                      );
                    })()}
                  </select>
                </>
              )}
              {r.field === "tag" && (
                <>
                  <span>{R.tag}</span>
                  <input value={tag} onChange={(e) => setTag(e.target.value)} spellCheck={false} autoComplete="off" disabled={!!saved} />
                </>
              )}
              {r.field === "nps" && (
                <>
                  <span>{R.size}</span>
                  <span className="rc-unit"><input value={size} onChange={(e) => setSize(e.target.value)} inputMode="decimal" disabled={!!saved} /><em>{R.unit}</em></span>
                </>
              )}
              {r.field === "polyline_px" && (
                <>
                  <span>{R.connects}</span>
                  <select value={ends} onChange={(e) => setEnds(Number(e.target.value))} disabled={!!saved}>
                    {[r.read as Ends, ...(r.alternatives as Ends[])].map((x, i) => <option key={i} value={i}>{endsTextL(LANG, graph, x)}</option>)}
                  </select>
                </>
              )}
            </label>
          ))}

          {err && <div className="rc-err" role="alert">{err}</div>}
          {saved ? (
            <div className="rc-saved" role="status">{R.saved}<button className="rc-link" onClick={() => void undo()} disabled={busy}>{R.undo}</button></div>
          ) : (
            <div className="rc-actions">
              <button className="rc-confirm" onClick={() => void confirm()} disabled={busy}>{R.confirm}<kbd>Enter</kbd></button>
              <button className="rc-link" onClick={skip} disabled={busy}>{R.skip}<kbd>N</kbd></button>
            </div>
          )}
        </div>
      ) : (
        <div className="rc-body"><p className="rc-empty">{only ? R.doneOnly : R.doneAll}</p></div>
      )}
      {list && <div className="rc-foot"><button className="rc-link" onClick={() => setList(false)}>{R.back}</button></div>}
    </aside>
  );
}
