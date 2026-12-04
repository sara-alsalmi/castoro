import { useMemo } from "react";
import { useApp } from "../store";
import { boundsOf, edgePoints, graphBounds, nodeCentre, type V2 } from "./model";
import { NodeGlyph } from "./icons";
import { PanZoom } from "./PanZoom";
import type { GEdge, Graph } from "../data/types";

function arrowAt(g: Graph, e: GEdge): { p: V2; a: number } | null {
  const pts = edgePoints(g, e);
  let best = -1, bi = 0;
  for (let i = 1; i < pts.length; i++) {
    const L = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    if (L > best) { best = L; bi = i; }
  }
  if (best < 18) return null;
  const a = pts[bi - 1], b = pts[bi];
  const rev = e.props.flow?.value === "reverse";
  const ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI + (rev ? 180 : 0);
  return { p: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], a: ang };
}

export function GraphView() {
  const graph = useApp((s) => s.graph)!;
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const signals = useApp((s) => s.signals);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const fit = useMemo(() => graphBounds(graph, 80), [graph]);
  const focus = useMemo(() => boundsOf(graph, selected), [graph, selected]);
  const on = (k: "node" | "edge", id: string) => (selected?.kind === k && selected.id === id ? " is-sel" : hovered?.kind === k && hovered.id === id ? " is-hov" : "");
  const neigh = useMemo(() => {
    if (selected?.kind !== "node") return new Set<string>();
    return new Set(graph.edges.filter((e) => e.from === selected.id || e.to === selected.id).flatMap((e) => [e.from, e.to, e.id]));
  }, [graph, selected]);
  return (
    <div className="view view-graph">
      <PanZoom className="pz" fit={fit} focus={focus} onBackground={() => select(null)}>
        <defs>
          <pattern id="gv-grid" width="40" height="40" patternUnits="userSpaceOnUse">
            <path d="M 40 0 L 0 0 0 40" className="gv-gridline" />
          </pattern>
        </defs>
        <rect x={fit[0] - 4000} y={fit[1] - 4000} width={fit[2] - fit[0] + 8000} height={fit[3] - fit[1] + 8000} fill="url(#gv-grid)" pointerEvents="none" />
        {graph.edges.filter((e) => signals || e.kind !== "signal").map((e) => {
          const arr = e.kind === "pipe" && e.props.flow?.value && e.props.flow.value !== "unknown" ? arrowAt(graph, e) : null;
          const tap = e.props.role?.value === "instrument_tap";
          return (
            <g key={e.id} className={`gv-edge k-${e.kind}${tap ? " is-tap" : ""}${on("edge", e.id)}${neigh.has(e.id) ? " is-near" : ""}`}
              onClick={(ev) => { ev.stopPropagation(); select({ kind: "edge", id: e.id }); }}
              onPointerEnter={() => hover({ kind: "edge", id: e.id })} onPointerLeave={() => hover(null)}>
              <polyline className="hit" points={edgePoints(graph, e).map((p) => p.join(",")).join(" ")} />
              <polyline className="line" points={edgePoints(graph, e).map((p) => p.join(",")).join(" ")} />
              {arr && <path className="arrow" d="M -6 -4.5 L 6 0 L -6 4.5 Z" transform={`translate(${arr.p[0]} ${arr.p[1]}) rotate(${arr.a})`} />}
            </g>
          );
        })}
        {graph.nodes.map((n) => {
          const [cx, cy] = nodeCentre(n);
          const s = n.type === "junction" ? 10 : Math.max(22, Math.min(n.type === "pump" ? 62 : 50, Math.max(n.bbox_px[2] - n.bbox_px[0], n.bbox_px[3] - n.bbox_px[1])));
          return (
            <g key={n.id} className={`gv-node t-${n.type}${on("node", n.id)}${neigh.has(n.id) ? " is-near" : ""}`} transform={`translate(${cx} ${cy})`}
              onClick={(ev) => { ev.stopPropagation(); select({ kind: "node", id: n.id }); }}
              onPointerEnter={() => hover({ kind: "node", id: n.id })} onPointerLeave={() => hover(null)}>
              <circle className="halo" r={s * 0.78} />
              <NodeGlyph n={n} s={s} label />
              {n.type !== "junction" && n.type !== "instrument" && n.tag?.value && <text className="gv-tag" y={s * 0.5 + 16}>{n.tag.value}</text>}
            </g>
          );
        })}
      </PanZoom>
      <div className="view-tools">
        <span className="legend"><i className="lg-pipe" />process</span>
        <span className="legend"><i className="lg-tap" />instrument tap</span>
        <span className="legend"><i className="lg-signal" />signal</span>
        <span className="tool-note">{graph.nodes.length} nodes · {graph.edges.length} edges</span>
      </div>
    </div>
  );
}
