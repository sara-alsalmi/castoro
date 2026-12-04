import { useMemo, useState } from "react";
import { useApp } from "../store";
import type { SheetEntry } from "../data/loadGraph";
import { boundsOf, edgePoints, graphBounds } from "./model";
import { PanZoom } from "./PanZoom";

export function DrawingView({ entry, mini = false }: { entry: SheetEntry | null; mini?: boolean }) {
  const graph = useApp((s) => s.graph)!;
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const set = useApp((s) => s.set);
  const [overlay, setOverlay] = useState(true);
  const fit = useMemo(() => graphBounds(graph, 80), [graph]);
  const focus = useMemo(() => boundsOf(graph, selected), [graph, selected]);
  const d = entry?.drawing;
  const on = (k: "node" | "edge", id: string) => (selected?.kind === k && selected.id === id ? " is-sel" : hovered?.kind === k && hovered.id === id ? " is-hov" : "");
  return (
    <div className="view view-drawing">
      <PanZoom className="pz" fit={fit} focus={mini && !selected ? null : focus} onBackground={() => (mini ? set({ drawingOpen: true }) : select(null))}>
        {d && <image href={d.url} x={0} y={0} width={d.width} height={d.height} className="dw-img" />}
        {overlay && (
          <g className="dw-overlay">
            {graph.edges.map((e) => (
              <polyline key={e.id} className={`dw-edge k-${e.kind}${on("edge", e.id)}`} points={edgePoints(graph, e).map((p) => p.join(",")).join(" ")}
                onClick={(ev) => { ev.stopPropagation(); select({ kind: "edge", id: e.id }); }}
                onPointerEnter={() => hover({ kind: "edge", id: e.id })} onPointerLeave={() => hover(null)} />
            ))}
            {graph.nodes.map((n) => {
              const [x0, y0, x1, y1] = n.bbox_px;
              const pad = n.type === "junction" ? 4 : 3;
              return (
                <rect key={n.id} className={`dw-node t-${n.type}${on("node", n.id)}`} x={x0 - pad} y={y0 - pad} width={x1 - x0 + 2 * pad} height={y1 - y0 + 2 * pad} rx={3}
                  onClick={(ev) => { ev.stopPropagation(); select({ kind: "node", id: n.id }); }}
                  onPointerEnter={() => hover({ kind: "node", id: n.id })} onPointerLeave={() => hover(null)} />
              );
            })}
          </g>
        )}
      </PanZoom>
      {!mini && <div className="view-tools">
        <button className={`tool${overlay ? " on" : ""}`} onClick={() => setOverlay(!overlay)}>Overlay</button>
        <span className="tool-note">{d ? `${d.sheet_id} · ${d.width}×${d.height} px` : "no drawing"}</span>
      </div>}
    </div>
  );
}
