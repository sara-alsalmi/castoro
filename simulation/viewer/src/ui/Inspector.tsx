import { useState, type ReactNode } from "react";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { GEdge, GNode, Graph, Prop } from "../data/types";
import { useMemo } from "react";
import { connected, directConnections, human, subtypeLabel, nameIndex, nodeTitle, shownReviewReasons, typeTitle, uniqueProps, type NameInfo } from "./model";
import { TypeIcon } from "./icons";
import { partTitle, pct, reviewParts, reviewRows } from "./confidence";

const SRC_WORD: Record<string, string> = { drawing: "drawing", assumption: "assumed", ocr: "OCR", model: "model", datasheet: "datasheet", reference: "reference", user: "you" };

/** Where a value came from (drawing, OCR, assumed, you...). */
export function Badge({ src }: { src?: string }) {
  if (!src) return null;
  return <span className={`badge src-${src}`} title={`source: ${src}`}>{SRC_WORD[src] ?? src}</span>;
}

/** Key figures shown as tiles under the title. */
function Specs({ items }: { items: { k: string; v: ReactNode; src?: string }[] }) {
  if (!items.length) return null;
  return (
    <div className="specs">
      {items.map((it) => (
        <div className="spec" key={it.k}>
          <span className="spec-k">{it.k}</span>
          <span className="spec-v">{it.v}</span>
          <Badge src={it.src} />
        </div>
      ))}
    </div>
  );
}

const ROLE_ORDER = ["suction", "upstream", "discharge", "downstream", "tap", "connected"];
const ROLE_TITLE: Record<string, string> = { suction: "Suction side", upstream: "Upstream", discharge: "Discharge side", downstream: "Downstream", tap: "Instrument taps", connected: "Connected" };

function Row({ k, children, src, wide, cls }: { k: string; children: ReactNode; src?: string; wide?: boolean; cls?: string }) {
  return (
    <div className={`row${wide ? " wide" : ""}${cls ? ` ${cls}` : ""}`}>
      <span className="k">{k}</span>
      <span className="v">{children}</span>
      <Badge src={src} />
    </div>
  );
}

/** One-line monospace value with ellipsis and a copy button (line numbers). */
function LineValue({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <span className="line-val">
      <span className="mono ell" title={text}>{text}</span>
      <button className="icon-btn xs" title="Copy" onClick={() => { navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1200); }}>{done ? "✓" : "⧉"}</button>
    </span>
  );
}

/** Role of the neighbour reached over `edge`, seen from node `id`. */
function roleOf(g: Graph, id: string, edge: GEdge): string {
  const n = g.nodes.find((x) => x.id === id);
  const pid = edge.from === id ? edge.from_port : edge.to_port;
  const pr = n?.ports.find((p) => p.id === pid)?.role?.value;
  if (n?.type === "pump" && (pr === "suction" || pr === "discharge")) return pr;
  if (edge.props.role?.value === "instrument_tap") return "tap";
  const f = edge.props.flow?.value;
  if (f === "forward") return edge.from === id ? "downstream" : "upstream";
  if (f === "reverse") return edge.from === id ? "upstream" : "downstream";
  return "connected";
}

const fmt = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

function NodeInspector({ g, n, names }: { g: Graph; n: GNode; names: Map<string, NameInfo> }) {
  const select = useApp((s) => s.select);
  const valve = useApp((s) => valveStateOf(s, n.id));
  const pump = useApp((s) => pumpStateOf(s, n.id));
  const userValve = useApp((s) => s.valve[n.id] !== undefined);
  const userPump = useApp((s) => s.pump[n.id] !== undefined);
  const toggleValve = useApp((s) => s.toggleValve);
  const togglePump = useApp((s) => s.togglePump);
  const conns = connected(g, n.id);
  const near = n.type === "junction" ? conns.filter((c) => c.other).map((c) => ({ node: c.other!, via: [] as string[], edge: c.edge })) : directConnections(g, n.id);
  const pipes = conns.filter((c) => c.edge.kind === "pipe");
  const lines = uniqueProps(pipes.map((c) => c.edge.line_no));
  const sizes = uniqueProps(pipes.map((c) => c.edge.props.nps));
  const extra = Object.entries(n.props ?? {}).filter(([k]) => k !== "gt_label") as [string, Prop<unknown>][];
  const review = shownReviewReasons(g, n);
  const title = names.get(n.id)?.name ?? nodeTitle(n);
  const specs = [
    ...(sizes.length ? [{ k: "Size", v: sizes.map((s) => `NPS ${s.value}${s.unit === "in" ? "″" : ""}`).join(" · "), src: sizes[0]?.source }] : []),
    ...extra.slice(0, sizes.length ? 2 : 3).map(([k, p]) => ({ k: human(k), v: fmt(p.value), src: p.source })),
  ];
  const rest = extra.slice(specs.length - (sizes.length ? 1 : 0));
  const groups = ROLE_ORDER.map((r) => ({ r, items: near.filter((c) => roleOf(g, n.id, c.edge) === r) })).filter((x) => x.items.length);
  return (
    <>
      <header className="insp-head">
        <span className="insp-ic"><TypeIcon n={n} size={26} /></span>
        <div>
          <small>{typeTitle(n.type)}{subtypeLabel(n) ? ` · ${subtypeLabel(n)}` : ""}</small>
          <h2>{title}</h2>
          {names.get(n.id)?.qualifier && <span className="qual">{names.get(n.id)!.qualifier}</span>}
        </div>
      </header>
      {review.length > 0 && <div className="insp-review"><b>Needs review</b><ul>{review.map((r) => <li key={r}>{r}</li>)}</ul></div>}
      <Specs items={specs} />

      {(n.type === "valve" || n.type === "pump") && (
        <div className="card">
          <h4>State</h4>
          {n.type === "valve" ? (
            <div className="state-row">
              <div className="seg big">
                <button className={valve === "open" ? "on" : ""} onClick={() => valve !== "open" && toggleValve(n.id)}>Open</button>
                <button className={`danger${valve === "closed" ? " on" : ""}`} onClick={() => valve !== "closed" && toggleValve(n.id)}>Closed</button>
              </div>
              <Badge src={userValve ? "user" : n.state?.source} />
            </div>
          ) : (
            <div className="state-row">
              <div className="seg big">
                <button className={`run${pump === "running" ? " on" : ""}`} onClick={() => pump !== "running" && togglePump(n.id)}>Running</button>
                <button className={pump === "stopped" ? "on" : ""} onClick={() => pump !== "stopped" && togglePump(n.id)}>Stopped</button>
              </div>
              <Badge src={userPump ? "user" : n.state?.source} />
            </div>
          )}
        </div>
      )}

      <div className="card">
        <h4>Identification</h4>
        <Row k="Type" src="drawing">{typeTitle(n.type)}</Row>
        <Row k="Subtype" src={subtypeLabel(n) ? n.subtype?.source : undefined}>{subtypeLabel(n) ?? <i className="muted">not identified</i>}</Row>
        <Row k="Tag" src={n.tag?.value ? n.tag.source : undefined}>{n.tag?.value ?? <i className="muted">not on drawing</i>}</Row>
        <Row k="Line no." wide src={lines[0]?.source}>{lines.length ? lines.map((l) => <LineValue key={String(l.value)} text={String(l.value)} />) : <i className="muted">—</i>}</Row>
        {rest.map(([k, p]) => <Row key={k} k={human(k)} src={p.source}>{fmt(p.value)}</Row>)}
      </div>

      <div className="card">
        <h4>Connected <span className="cnt">{near.length}</span></h4>
        {groups.map(({ r, items }) => (
          <div className="conn-grp" key={r}>
            {(groups.length > 1 || r !== "connected") && <span className="conn-h">{ROLE_TITLE[r] ?? r}</span>}
            <ul className="conns">
              {items.map(({ node: other, edge }) => (
                <li key={other.id}>
                  <button onClick={() => select({ kind: "node", id: other.id })}>
                    <TypeIcon n={other} />
                    <span className="conn-name">{names.get(other.id)?.full ?? nodeTitle(other)}</span>
                  </button>
                  <button className="via" onClick={() => select({ kind: "edge", id: edge.id })} title="Select the pipe">
                    NPS {fmt(edge.props.nps?.value)}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <MoreDetails rows={[["Graph id", n.id], ["Type (raw)", `${n.type}${n.subtype?.value ? ` / ${n.subtype.value}` : ""}`], ["Ports", n.ports.map((p) => `${p.id}:${p.role?.value ?? "?"}`).join("  ")], ["Box (px)", n.bbox_px.map((v) => Math.round(v)).join(", ")]]} />
    </>
  );
}

function MoreDetails({ rows }: { rows: [string, string][] }) {
  return (
    <div className="card more">
      <h4>Technical</h4>
      {rows.map(([k, v]) => <Row key={k} k={k}><span className="mono">{v}</span></Row>)}
    </div>
  );
}

function EdgeInspector({ g, e, names }: { g: Graph; e: GEdge; names: Map<string, NameInfo> }) {
  const select = useApp((s) => s.select);
  const a = g.nodes.find((n) => n.id === e.from), b = g.nodes.find((n) => n.id === e.to);
  return (
    <>
      <header className="insp-head">
        <span className="insp-ic pipe-ic"><svg viewBox="0 0 26 26" width={26} height={26}><path d="M3 9 h20 M3 17 h20" /><path d="M10 13 l6 0 m-3 -3 l3 3 l-3 3" /></svg></span>
        <div>
          <small>{e.kind === "signal" ? "Signal line" : e.props.role?.value === "instrument_tap" ? "Instrument tap" : "Process pipe"}</small>
          <h2 className="mono-h" title={e.line_no?.value ?? ""}>{e.line_no?.value ?? "No line number"}</h2>
        </div>
      </header>
      <Specs items={[
        { k: "Size", v: e.props.nps ? `NPS ${e.props.nps.value}″` : "—", src: e.props.nps?.source },
        { k: "Schedule", v: fmt(e.props.schedule?.value), src: e.props.schedule?.source },
      ]} />
      <div className="card">
        <h4>Details</h4>
        <Row k="Line no." wide src={e.line_no?.value ? e.line_no.source : undefined}>{e.line_no?.value ? <LineValue text={e.line_no.value} /> : <i className="muted">not on drawing</i>}</Row>
        <Row k="Service" src={e.props.role?.source}>{human(String(e.props.role?.value ?? "")) || "—"}</Row>
        <Row k="Flow" src={e.props.flow?.source}>{fmt(e.props.flow?.value)}{e.props.flow?.method ? <small className="method"> · {e.props.flow.method.replace(/_/g, " ")}</small> : null}</Row>
      </div>
      <div className="card">
        <h4>Connects</h4>
        <ul className="conns">
          {[a, b].map((n, i) => n && (
            <li key={i}>
              <button onClick={() => select({ kind: "node", id: n.id })}><TypeIcon n={n} /><span className="conn-name">{names.get(n.id)?.full ?? nodeTitle(n)}</span><em className="role">{i === 0 ? "from" : "to"}</em></button>
            </li>
          ))}
        </ul>
      </div>
      <MoreDetails rows={[["Graph id", e.id], ["From", `${e.from}.${e.from_port}`], ["To", `${e.to}.${e.to_port}`]]} />
    </>
  );
}

export function SheetSummary({ g }: { g: Graph }) {
  const th = useApp((s) => s.thresholds);
  const parts = useMemo(() => reviewParts(reviewRows(g, th)), [g, th]);
  const counts = new Map<string, number>();
  for (const n of g.nodes) counts.set(n.type, (counts.get(n.type) ?? 0) + 1);
  return (
    <>
      <div className="card">
        {[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([t, c]) => <Row key={t} k={typeTitle(t)}>{c}</Row>)}
        <Row k="Pipes">{g.edges.filter((e) => e.kind === "pipe").length}</Row>
        <Row k="Signal lines">{g.edges.filter((e) => e.kind === "signal").length}</Row>
      </div>
      {parts.length > 0 && (
        <div className="card">
          <h4>Reading confidence <span className="cnt">{parts.length} to confirm</span></h4>
          {parts.map((p) => <Row key={p.key} k={partTitle(g, p)}>{pct(p.confidence)}</Row>)}
        </div>
      )}
      <div className="card">
        <h4>Assumptions <span className="cnt">{g.assumptions.length}</span></h4>
        {g.assumptions.map((a) => <Row key={a.key} k={human(a.key)} src={a.source}>{fmt(a.value)}{a.unit ? ` ${a.unit}` : ""}</Row>)}
      </div>
    </>
  );
}

export function Inspector() {
  const graph = useApp((s) => s.graph);
  const selected = useApp((s) => s.selected);
  const select = useApp((s) => s.select);
  const reviewing = useApp((s) => s.reviewOpen);          // Properties stay closed while the Review card is open
  const names = useMemo(() => (graph ? nameIndex(graph) : new Map<string, NameInfo>()), [graph]);
  const node = !reviewing && selected?.kind === "node" ? graph?.nodes.find((n) => n.id === selected.id) : undefined;
  const edge = !reviewing && selected?.kind === "edge" ? graph?.edges.find((e) => e.id === selected.id) : undefined;
  return (
    <aside className={`props${node || edge ? " open" : ""}`} aria-hidden={!(node || edge)}>
      {graph && (node || edge) && (
        <div className="insp" key={`${selected!.kind}:${selected!.id}`}>
          <div className="props-bar"><span>Properties</span><button className="icon-btn sm" onClick={() => select(null)} title="Close (Esc)">✕</button></div>
          {node ? <NodeInspector g={graph} n={node} names={names} /> : <EdgeInspector g={graph} e={edge!} names={names} />}
          <div className="card sim">
            <h4>Simulation results</h4>
            <div className="sim-empty"><span>Pressure, flow, head and NPSH appear here once the simulation is connected.</span></div>
          </div>
        </div>
      )}
    </aside>
  );
}
