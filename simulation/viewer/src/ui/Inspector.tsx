import type { ReactNode } from "react";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { GEdge, GNode, Graph, Prop } from "../data/types";
import { useMemo } from "react";
import { connected, human, nameIndex, nodeTitle, reach, shortId, typeTitle, uniqueProps, type NameInfo } from "./model";
import { TypeIcon } from "./icons";

export function Badge({ src }: { src?: string }) {
  if (!src) return null;
  return <span className={`badge src-${src}`} title={`source: ${src}`}>{src}</span>;
}

function Row({ k, children, src }: { k: string; children: ReactNode; src?: string }) {
  return (
    <div className="row">
      <span className="k">{k}</span>
      <span className="v">{children}</span>
      <Badge src={src} />
    </div>
  );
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
  const near = n.type === "junction" ? conns.filter((c) => c.other).map((c) => ({ node: c.other!, via: [] as string[], edge: c.edge })) : reach(g, n.id);
  const pipes = conns.filter((c) => c.edge.kind === "pipe");
  const lines = uniqueProps(pipes.map((c) => c.edge.line_no));
  const sizes = uniqueProps(pipes.map((c) => c.edge.props.nps));
  const extra = Object.entries(n.props ?? {}).filter(([k]) => k !== "gt_label");
  return (
    <>
      <header className="insp-head">
        <span className="insp-ic"><TypeIcon n={n} size={26} /></span>
        <div>
          <small>{typeTitle(n.type)}{n.subtype?.value ? ` · ${human(n.subtype.value)}` : ""}</small>
          <h2>{names.get(n.id)?.name ?? nodeTitle(n)}</h2>
          <code>{names.get(n.id)?.qualifier ? <b className="qual">{names.get(n.id)!.qualifier}</b> : null}{n.id}</code>
        </div>
      </header>
      <div className="card">
        <Row k="Type" src="drawing">{typeTitle(n.type)}</Row>
        <Row k="Subtype" src={n.subtype?.source}>{human(n.subtype?.value)}</Row>
        <Row k="Tag" src={n.tag?.value ? n.tag.source : undefined}>{n.tag?.value ?? <i className="muted">not on drawing</i>}</Row>
        <Row k="Line no." src={lines[0]?.source}>{lines.length ? lines.map((l) => <div key={String(l.value)} className="mono">{String(l.value)}</div>) : <i className="muted">—</i>}</Row>
        <Row k="Size" src={sizes[0]?.source}>{sizes.length ? sizes.map((s) => `NPS ${s.value}${s.unit === "in" ? "″" : ""}`).join(" · ") : "—"}</Row>
        {extra.map(([k, p]) => <Row key={k} k={human(k)} src={(p as Prop<unknown>).source}>{fmt((p as Prop<unknown>).value)}</Row>)}
      </div>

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
        <h4>Connected <span className="cnt">{near.length}</span></h4>
        <ul className="conns">
          {near.map(({ node: other, via, edge }) => (
            <li key={other.id}>
              <button onClick={() => select({ kind: "node", id: other.id })}>
                <TypeIcon n={other} />
                <span>{names.get(other.id)?.full ?? nodeTitle(other)}</span>
                <small>{via.length ? `via ${via.length === 1 ? "tee" : `${via.length} tees`}` : shortId(other.id)}</small>
              </button>
              <button className="via" onClick={() => select({ kind: "edge", id: edge.id })} title="select the pipe">
                {edge.props.role?.value === "instrument_tap" ? "tap" : edge.kind} · NPS {fmt(edge.props.nps?.value)}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </>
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
          <h2 className="mono-h">{e.line_no?.value ?? "No line number"}</h2>
          <code>{e.id}</code>
        </div>
      </header>
      <div className="card">
        <Row k="Line no." src={e.line_no?.value ? e.line_no.source : undefined}>{e.line_no?.value ?? <i className="muted">not on drawing</i>}</Row>
        <Row k="Size" src={e.props.nps?.source}>{e.props.nps ? `NPS ${e.props.nps.value}″` : "—"}</Row>
        <Row k="Schedule" src={e.props.schedule?.source}>{fmt(e.props.schedule?.value)}</Row>
        <Row k="Flow" src={e.props.flow?.source}>{fmt(e.props.flow?.value)}{e.props.flow?.method ? <small className="method"> · {e.props.flow.method.replace(/_/g, " ")}</small> : null}</Row>
        <Row k="Service" src={e.props.role?.source}>{human(String(e.props.role?.value ?? ""))}</Row>
      </div>
      <div className="card">
        <h4>Connects</h4>
        <ul className="conns">
          {[a, b].map((n, i) => n && (
            <li key={i}>
              <button onClick={() => select({ kind: "node", id: n.id })}><TypeIcon n={n} /><span>{names.get(n.id)?.full ?? nodeTitle(n)}</span><small>{i === 0 ? "from" : "to"} · {shortId(n.id)}</small></button>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

export function SheetSummary({ g }: { g: Graph }) {
  const counts = new Map<string, number>();
  for (const n of g.nodes) counts.set(n.type, (counts.get(n.type) ?? 0) + 1);
  return (
    <>
      <div className="card">
        {[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([t, c]) => <Row key={t} k={typeTitle(t)}>{c}</Row>)}
        <Row k="Pipes">{g.edges.filter((e) => e.kind === "pipe").length}</Row>
        <Row k="Signal lines">{g.edges.filter((e) => e.kind === "signal").length}</Row>
      </div>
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
  const names = useMemo(() => (graph ? nameIndex(graph) : new Map<string, NameInfo>()), [graph]);
  const node = selected?.kind === "node" ? graph?.nodes.find((n) => n.id === selected.id) : undefined;
  const edge = selected?.kind === "edge" ? graph?.edges.find((e) => e.id === selected.id) : undefined;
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
