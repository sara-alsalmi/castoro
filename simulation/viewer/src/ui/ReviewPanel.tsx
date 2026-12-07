import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "../store";
import type { Graph } from "../data/types";
import { postReview, type ReviewFix } from "../agent/agent";
import { Icon } from "./chrome";
import { edgePoints } from "./model";
import { endsText, FIELD_WORD, GROUPS, itemLevels, itemName, pct, reviewRows, rowTitle, type Ends, type ReviewRow } from "./confidence";

const level = (c: number, below: number) => (c < below ? "low" : "mid");

/** "12 items need review" over the 3D view, with a Review button. Hidden when nothing is below the threshold. */
export function ReviewBar() {
  const graph = useApp((s) => s.graph);
  const th = useApp((s) => s.thresholds);
  const open = useApp((s) => s.reviewOpen);
  const set = useApp((s) => s.set);
  const n = useMemo(() => (graph ? itemLevels(reviewRows(graph, th)).size : 0), [graph, th]);
  if (!n || open) return null;
  return (
    <div className="review-bar" role="status">
      <span className="rb-dot" aria-hidden />
      <span><b>{n}</b> {n === 1 ? "item needs" : "items need"} review</span>
      <button className="btn-sm" onClick={() => set({ reviewOpen: true, reviewOnly: null, treeOpen: false })}>Review</button>
    </div>
  );
}

function rowLabel(g: Graph, r: ReviewRow): string {
  if (r.kind === "node") return itemName(g, r.id);
  const e = g.edges.find((x) => x.id === r.id);
  return e ? `line ${itemName(g, e.from)} – ${itemName(g, e.to)}` : "line";
}

function readText(g: Graph, r: ReviewRow): string {
  if (r.field === "polyline_px") return endsText(g, r.read as Ends);
  if (r.field === "nps") return `${r.read} in`;
  return String(r.read ?? "").replace(/_/g, " ");
}

/** The P&ID around the item, zoomed (bbox_px on the sheet image). */
function Crop({ g, r }: { g: Graph; r: ReviewRow }) {
  const d = useApp((s) => s.drawing);
  if (!d) return <div className="rv-crop empty">No drawing for this sheet</div>;
  const [x0, y0, x1, y1] = r.bbox;
  const pad = 70;
  let w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const ar = 300 / 170;                         // the crop box shape
  if (w / h < ar) w = h * ar; else h = w / ar;
  const e = r.kind === "edge" ? g.edges.find((x) => x.id === r.id) : null;
  return (
    <svg className="rv-crop" viewBox={`${cx - w / 2} ${cy - h / 2} ${w} ${h}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label="P&ID crop">
      <image href={d.url} x={0} y={0} width={d.width} height={d.height} className="dw-img" />
      {e && <polyline className="rv-line" points={edgePoints(g, e).map((p) => p.join(",")).join(" ")} vectorEffect="non-scaling-stroke" />}
      <rect className="rv-box" x={x0 - 6} y={y0 - 6} width={x1 - x0 + 12} height={y1 - y0 + 12} rx={4} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Review mode: values read with low confidence, lowest first; Correct / Fix / Skip per value, Undo. */
export function ReviewPanel() {
  const graph = useApp((s) => s.graph);
  const open = useApp((s) => s.reviewOpen);
  const only = useApp((s) => s.reviewOnly);
  const th = useApp((s) => s.thresholds);
  const sheetId = useApp((s) => s.sheetId);
  const set = useApp((s) => s.set);
  const [active, setActive] = useState<string | null>(null);
  const [value, setValue] = useState("");
  const [ends, setEnds] = useState<number>(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<{ fix: ReviewFix; label: string }[]>([]);
  const [skipped, setSkipped] = useState<string[]>([]);
  const order = useRef<string[]>([]);

  const rows = useMemo(() => {
    if (!graph) return [];
    const all = reviewRows(graph, th);
    return only ? all.filter((r) => only.includes(`${r.kind}:${r.id}`)) : all;
  }, [graph, th, only]);
  const row = rows.find((r) => r.key === active) ?? null;

  const fly = useCallback((r: ReviewRow) => { useApp.getState().select({ kind: r.kind, id: r.id }); }, []);
  const pick = useCallback((r: ReviewRow | undefined) => {
    setActive(r?.key ?? null);
    setErr(null);
    if (!r) return;
    setValue(r.field === "nps" || r.field === "tag" ? String(r.read ?? "") : "");
    setEnds(0);
    fly(r);
  }, [fly]);

  // opening the panel starts at the lowest confidence; a fixed row moves on to the next one in the list
  useEffect(() => {
    if (!open) { setActive(null); setSkipped([]); return; }
    if (row) { order.current = rows.map((r) => r.key); return; }
    const prev = order.current;
    const at = active ? prev.indexOf(active) : -1;
    const next = prev.slice(at + 1).map((k) => rows.find((r) => r.key === k)).find(Boolean) ?? rows[0];
    order.current = rows.map((r) => r.key);
    pick(next);
  }, [open, rows]); // eslint-disable-line react-hooks/exhaustive-deps

  const apply = async (fix: ReviewFix, label: string, undo = false) => {
    if (!sheetId || busy) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await postReview(sheetId, [fix]);
      set({ graph: res.graph as Graph });
      setDone((d) => (undo ? d.slice(0, -1) : [...d, { fix, label }]));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const base = (r: ReviewRow) => ({ kind: r.kind, id: r.id, field: r.field });
  const correct = () => row && apply({ ...base(row), action: "correct" }, `${rowLabel(graph!, row)}: ${FIELD_WORD[row.field]} confirmed`);
  const fixWith = (v: unknown) => row && apply({ ...base(row), action: "fix", value: v },
    `${rowLabel(graph!, row)}: ${FIELD_WORD[row.field]} ${readText(graph!, row)} → ${row.field === "polyline_px" ? endsText(graph!, v as Ends) : String(v).replace(/_/g, " ")}`);
  const fixTyped = () => {
    if (!row) return;
    if (row.field === "polyline_px") return ends === 0 ? correct() : fixWith(row.alternatives[ends - 1]);
    const v = value.trim();
    if (!v) return setErr("Type the value first.");
    if (v === String(row.read)) return correct();
    return fixWith(row.field === "nps" ? Number(v) : v);
  };
  const skip = () => {
    if (!row) return;
    setSkipped((s) => [...s, row.key]);
    const i = rows.findIndex((r) => r.key === row.key);
    pick(rows[i + 1] ?? rows[0]);
  };
  const undo = () => {
    const last = done[done.length - 1];
    if (last) void apply({ ...last.fix, action: "undo", value: undefined }, last.label, true);
  };

  // keys: Enter = Correct, N = next (Skip); Enter inside a text box = Fix with the typed value
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (e.target instanceof Node && document.querySelector(".castor-panel.open")?.contains(e.target)) return;
      if (tag === "INPUT") { if (e.key === "Enter") { e.preventDefault(); void fixTyped(); } return; }
      if (tag === "TEXTAREA" || tag === "SELECT" || (tag === "BUTTON" && e.key === "Enter")) return;
      if (e.key === "Enter") { e.preventDefault(); void correct(); }
      else if (e.key === "n" || e.key === "N") { e.preventDefault(); skip(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!graph) return null;
  const below = th.needs_review_below;
  const byGroup = GROUPS.map((g) => [g, rows.filter((r) => r.group === g)] as const).filter(([, rs]) => rs.length);
  const nItems = itemLevels(rows).size;

  return (
    <aside className={`review-panel${open ? " open" : ""}`} aria-hidden={!open} inert={!open} aria-label="Review drawing reading">
      <div className="rv-head">
        <Icon name="confidence" size={16} />
        <b>Review</b>
        <small>{nItems ? `${nItems} item${nItems === 1 ? "" : "s"} below ${pct(th.review_below)}` : "nothing left to review"}</small>
        {done.length > 0 && (
          <button className="btn-sm ghost" onClick={undo} disabled={busy} title={`Undo: ${done[done.length - 1].label}`}><Icon name="undo" size={14} />Undo</button>
        )}
        <button className="icon-btn sm" onClick={() => set({ reviewOpen: false, reviewOnly: null })} title="Close (Esc)" aria-label="Close review"><Icon name="close" size={14} /></button>
      </div>
      {only && <div className="rv-filter">Items from the change request · <button className="linkish" onClick={() => set({ reviewOnly: null })}>show all</button></div>}

      {row && (
        <div className={`rv-card lv-${level(row.confidence, below)}`}>
          <div className="rv-title"><span className={`rv-pct lv-${level(row.confidence, below)}`}>{pct(row.confidence)}</span><b>{rowTitle(graph, row)}</b></div>
          <Crop g={graph} r={row} />
          <div className="rv-read"><span>Read as</span><b>{readText(graph, row)}</b><small>{FIELD_WORD[row.field]}</small></div>

          {row.field === "polyline_px" ? (
            <div className="rv-ends" role="radiogroup" aria-label="Connection ends">
              {[row.read as Ends, ...(row.alternatives as Ends[])].map((x, i) => (
                <label key={i} className={ends === i ? "on" : ""}>
                  <input type="radio" name="rv-ends" checked={ends === i} onChange={() => setEnds(i)} />
                  <span>{endsText(graph, x)}</span>{i === 0 && <small>as read</small>}
                </label>
              ))}
            </div>
          ) : (
            <>
              {row.alternatives.length > 0 && (
                <div className="rv-alts">
                  <span>Alternatives</span>
                  {row.alternatives.map((a) => (
                    <button key={String(a)} className="chip" disabled={busy} onClick={() => void fixWith(a)}>
                      {row.field === "nps" ? `${a} in` : String(a).replace(/_/g, " ")}
                    </button>
                  ))}
                </div>
              )}
              {(row.field === "tag" || row.field === "nps") && (
                <label className="rv-input">
                  <span>{row.field === "tag" ? "Tag" : "Size"}</span>
                  <input value={value} onChange={(e) => setValue(e.target.value)} spellCheck={false} autoComplete="off"
                    inputMode={row.field === "nps" ? "decimal" : "text"} aria-label={row.field === "tag" ? "Tag" : "Line size"} />
                  {row.field === "nps" && <em>in</em>}
                </label>
              )}
            </>
          )}
          {err && <div className="rv-err" role="alert">{err}</div>}
          <div className="rv-actions">
            <button className="btn-sm primary" disabled={busy} onClick={() => void correct()} title="The reading is right (Enter)">Correct <kbd>Enter</kbd></button>
            {row.field !== "subtype" && (
              <button className="btn-sm" disabled={busy} onClick={() => void fixTyped()} title="Save the value above">Fix</button>
            )}
            <button className="btn-sm ghost" disabled={busy} onClick={skip} title="Next item (N)">Skip <kbd>N</kbd></button>
          </div>
        </div>
      )}

      <div className="rv-list">
        {byGroup.map(([g, rs]) => (
          <section key={g}>
            <h4>{g}<small>{rs.length}</small></h4>
            {rs.map((r) => (
              <button key={r.key} className={`rv-row${r.key === active ? " on" : ""}${skipped.includes(r.key) ? " skipped" : ""}`} onClick={() => pick(r)}>
                <span className={`rv-dot lv-${level(r.confidence, below)}`} aria-hidden />
                <span className="rv-name">{rowLabel(graph, r)}<small>{FIELD_WORD[r.field]} read as {readText(graph, r)}</small></span>
                <span className="rv-c">{pct(r.confidence)}</span>
              </button>
            ))}
          </section>
        ))}
        {!rows.length && <p className="rv-empty">Every value read with low confidence is confirmed or fixed.</p>}
      </div>
      {done.length > 0 && <div className="rv-foot">{done.length} change{done.length === 1 ? "" : "s"} saved as a new graph version (logged; the original file is not edited)</div>}
    </aside>
  );
}
