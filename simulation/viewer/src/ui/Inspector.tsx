import { useState, type ReactNode } from "react";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { GEdge, GNode, Graph, Prop } from "../data/types";
import { useMemo } from "react";
import { connected, directConnections, human, nameIndex, shownReviewReasons, typeTitle, uniqueProps, type NameInfo } from "./model";
import { TypeIcon } from "./icons";
import { partTitle, pct, reviewParts, reviewRows } from "./confidence";
import { INSP_STR, kindLine, partName, propName } from "./inspText";
import type { Lang } from "./lang";

function useT() {
  const lang = useApp((s) => s.lang);
  return { lang, T: INSP_STR[lang] } as const;
}

/** Where a value came from (drawing, OCR, assumed, you...). */
export function Badge({ src }: { src?: string }) {
  const { T } = useT();
  if (!src) return null;
  return <span className={`badge src-${src}`} title={src}>{T.src[src] ?? src}</span>;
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
  const { T } = useT();
  return (
    <span className="line-val">
      <span className="mono ell" title={text} dir="ltr">{text}</span>
      <button className="icon-btn xs" title={T.copy} onClick={() => { navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1200); }}>{done ? "✓" : "⧉"}</button>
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
const nps = (v: unknown, unit?: string) => `NPS ${v}${unit === undefined || unit === "in" ? "″" : ""}`;

function NodeInspector({ g, n, names, lang }: { g: Graph; n: GNode; names: Map<string, NameInfo>; lang: Lang }) {
  const T = INSP_STR[lang];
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
  const pn = partName(lang, g, names, n.id);
  const specs = [
    ...(sizes.length ? [{ k: T.size, v: sizes.map((s) => nps(s.value, s.unit)).join(" · "), src: sizes[0]?.source }] : []),
    ...extra.slice(0, sizes.length ? 2 : 3).map(([k, p]) => ({ k: propName(lang, k), v: fmt(p.value), src: p.source })),
  ];
  const rest = extra.slice(specs.length - (sizes.length ? 1 : 0));
  const groups = ROLE_ORDER.map((r) => ({ r, items: near.filter((c) => roleOf(g, n.id, c.edge) === r) })).filter((x) => x.items.length);
  return (
    <>
      <header className="insp-head">
        <span className="insp-ic"><TypeIcon n={n} size={26} /></span>
        <div>
          <small>{kindLine(lang, n)}</small>
          <h2 dir="auto">{pn.name}</h2>
          {pn.qualifier && <span className="qual">{pn.qualifier}</span>}
        </div>
      </header>
      {review.length > 0 && <div className="insp-review"><b>{T.needsReview}</b><ul>{review.map((r) => <li key={r}>{r}</li>)}</ul></div>}
      <Specs items={specs} />

      {(n.type === "valve" || n.type === "pump") && (
        <div className="card">
          <h4>{T.state}</h4>
          {n.type === "valve" ? (
            <div className="state-row">
              <div className="seg big">
                <button className={valve === "open" ? "on" : ""} onClick={() => valve !== "open" && toggleValve(n.id)}>{T.open}</button>
                <button className={`danger${valve === "closed" ? " on" : ""}`} onClick={() => valve !== "closed" && toggleValve(n.id)}>{T.closed}</button>
              </div>
              <Badge src={userValve ? "user" : n.state?.source} />
            </div>
          ) : (
            <div className="state-row">
              <div className="seg big">
                <button className={`run${pump === "running" ? " on" : ""}`} onClick={() => pump !== "running" && togglePump(n.id)}>{T.running}</button>
                <button className={pump === "stopped" ? "on" : ""} onClick={() => pump !== "stopped" && togglePump(n.id)}>{T.stopped}</button>
              </div>
              <Badge src={userPump ? "user" : n.state?.source} />
            </div>
          )}
        </div>
      )}

      <div className="card">
        <h4>{T.identification}</h4>
        <Row k={T.tag} src={n.tag?.value ? n.tag.source : undefined}>{n.tag?.value ?? <i className="muted">{T.notOnDrawing}</i>}</Row>
        {lines.length > 0 && <Row k={T.lineNo} wide src={lines[0]?.source}>{lines.map((l) => <LineValue key={String(l.value)} text={String(l.value)} />)}</Row>}
        {rest.map(([k, p]) => <Row key={k} k={propName(lang, k)} src={p.source}>{fmt(p.value)}</Row>)}
      </div>

      {near.length > 0 && (
        <div className="card">
          <h4>{T.connected} <span className="cnt">{near.length}</span></h4>
          {groups.map(({ r, items }) => (
            <div className="conn-grp" key={r}>
              {(groups.length > 1 || r !== "connected") && <span className="conn-h">{T.role[r] ?? r}</span>}
              <ul className="conns">
                {items.map(({ node: other, edge }) => (
                  <li key={other.id}>
                    <button onClick={() => select({ kind: "node", id: other.id })}>
                      <TypeIcon n={other} />
                      <span className="conn-name">{partName(lang, g, names, other.id).full}</span>
                    </button>
                    <button className="via" onClick={() => select({ kind: "edge", id: edge.id })} title={T.selectPipe} dir="ltr">
                      NPS {fmt(edge.props.nps?.value)}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      <SimCard text={T.simNode(n.type)} kind="node" id={n.id} />
      <MoreDetails rows={[["Graph id", n.id], ["Type (raw)", `${n.type}${n.subtype?.value ? ` / ${n.subtype.value}` : ""}`], ["Ports", n.ports.map((p) => `${p.id}:${p.role?.value ?? "?"}`).join("  ")], ["Box (px)", n.bbox_px.map((v) => Math.round(v)).join(", ")]]} />
    </>
  );
}

const VERDICT_CLASS: Record<string, string> = { PASS: "ok", FAIL: "bad", "NEEDS DATA": "nd", "NOT RUN": "nr" };

/** Simulation results of this part: the checks of the open change request that read it (verdict, reason,
 *  where the values come from), in the language of the reply. Empty text when no check read it. */
function SimCard({ text, kind, id }: { text: string; kind: "node" | "edge"; id: string }) {
  const { T } = useT();
  const crArea = useApp((s) => s.crArea);
  const rows = (crArea?.results ?? []).filter((r) => r.verdict !== "NOT RUN" && (kind === "node" ? r.nodes : r.edges).includes(id));
  return (
    <div className="card sim">
      <h4>{T.simTitle}{rows.length > 0 && <span className="cnt">{rows.length}</span>}</h4>
      {rows.length > 0 ? (
        <>
          <div className="sim-cr">{crArea!.cr}</div>
          <ul className="sim-rows" dir="auto">
            {rows.map((r) => (
              <li key={r.id}>
                <span>{r.name}</span>
                <span className={`verdict ${VERDICT_CLASS[r.verdict] ?? "nr"}`}>{r.verdict_label}</span>
                <small className="sr-why">{r.reason}</small>
                {r.source && <small className="sr-src">{r.source}</small>}
              </li>
            ))}
          </ul>
        </>
      ) : <div className="sim-empty"><span>{text}</span></div>}
    </div>
  );
}

/** Ids and pixel boxes: collapsed, for whoever debugs the graph. */
function MoreDetails({ rows }: { rows: [string, string][] }) {
  const { T } = useT();
  return (
    <details className="card more">
      <summary>{T.technical}</summary>
      {rows.map(([k, v]) => <Row key={k} k={k}><span className="mono" dir="ltr">{v}</span></Row>)}
    </details>
  );
}

function EdgeInspector({ g, e, names, lang }: { g: Graph; e: GEdge; names: Map<string, NameInfo>; lang: Lang }) {
  const T = INSP_STR[lang];
  const select = useApp((s) => s.select);
  const a = g.nodes.find((n) => n.id === e.from), b = g.nodes.find((n) => n.id === e.to);
  const role = String(e.props.role?.value ?? "");
  const flow = e.props.flow?.value as string | undefined;
  return (
    <>
      <header className="insp-head">
        <span className="insp-ic pipe-ic"><svg viewBox="0 0 26 26" width={26} height={26}><path d="M3 9 h20 M3 17 h20" /><path d="M10 13 l6 0 m-3 -3 l3 3 l-3 3" /></svg></span>
        <div>
          <small>{e.kind === "signal" ? T.signal : role === "instrument_tap" ? T.tap : T.pipe}</small>
          <h2 className="mono-h" dir="ltr" title={e.line_no?.value ?? ""}>{e.line_no?.value ?? T.noLineNo}</h2>
        </div>
      </header>
      <Specs items={[
        { k: T.size, v: e.props.nps ? nps(e.props.nps.value) : "—", src: e.props.nps?.source },
        { k: T.schedule, v: fmt(e.props.schedule?.value), src: e.props.schedule?.source },
      ]} />
      <div className="card">
        <h4>{T.details}</h4>
        <Row k={T.lineNo} wide src={e.line_no?.value ? e.line_no.source : undefined}>{e.line_no?.value ? <LineValue text={e.line_no.value} /> : <i className="muted">{T.notOnDrawing}</i>}</Row>
        <Row k={T.service} src={e.props.role?.source}>{T.roleWord[role] ?? (human(role) || "—")}</Row>
        <Row k={T.flow} src={e.props.flow?.source}>{flow ? T.flowWord[flow] ?? flow : "—"}</Row>
      </div>
      <div className="card">
        <h4>{T.connects}</h4>
        <ul className="conns">
          {[a, b].map((n, i) => n && (
            <li key={i}>
              <button onClick={() => select({ kind: "node", id: n.id })}><TypeIcon n={n} /><span className="conn-name">{partName(lang, g, names, n.id).full}</span><em className="role">{i === 0 ? T.from : T.to}</em></button>
            </li>
          ))}
        </ul>
      </div>
      <SimCard text={T.simEdge} kind="edge" id={e.id} />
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
  const { lang, T } = useT();
  const names = useMemo(() => (graph ? nameIndex(graph) : new Map<string, NameInfo>()), [graph]);
  const node = !reviewing && selected?.kind === "node" ? graph?.nodes.find((n) => n.id === selected.id) : undefined;
  const edge = !reviewing && selected?.kind === "edge" ? graph?.edges.find((e) => e.id === selected.id) : undefined;
  return (
    <aside className={`props${node || edge ? " open" : ""}`} aria-hidden={!(node || edge)} dir={lang === "ar" ? "rtl" : "ltr"} lang={lang}>
      {graph && (node || edge) && (
        <div className="insp" key={`${selected!.kind}:${selected!.id}`}>
          <div className="props-bar"><span>{T.properties}</span><button className="icon-btn sm" onClick={() => select(null)} title={T.close}>✕</button></div>
          {node ? <NodeInspector g={graph} n={node} names={names} lang={lang} /> : <EdgeInspector g={graph} e={edge!} names={names} lang={lang} />}
        </div>
      )}
    </aside>
  );
}
