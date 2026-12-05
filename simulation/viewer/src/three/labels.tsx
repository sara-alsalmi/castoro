import { useMemo } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import { Vector3 } from "three";
import type { TwinLayout } from "./layout";
import type { Graph } from "../data/types";
import { useApp } from "../store";
import { nameIndex, reviewIndex } from "../ui/model";

const PRIORITY: Record<string, number> = { pump: 5, tank: 5, vessel: 5, heat_exchanger: 5, equipment: 5, instrument: 3, valve: 2, inlet_outlet: 1, boundary: 1 };

/** DOM label elements by node id, filled by <LabelLayer> (outside the canvas). */
export const labelEls = new Map<string, HTMLDivElement>();

export function labelItems(layout: TwinLayout, graph: Graph) {
  const names = nameIndex(graph);
  const review = reviewIndex(graph);
  return layout.labels
    .map((l) => ({ ...l, info: names.get(l.nodeId)!, review: review.get(l.nodeId) ?? null }))
    .filter((l) => l.info?.tagged || l.review)                  // tags (never generic words) + "?" on items to review
    .sort((a, b) => prio(b) - prio(a));
}
const prio = (l: { kind: string; review: string[] | null }) => (PRIORITY[l.kind] ?? 1) + (l.review ? 4 : 0);

/** Inside the canvas: projects every label, hides lower-priority ones that would overlap. */
export function LabelProjector({ layout, graph }: { layout: TwinLayout; graph: Graph }) {
  const items = useMemo(() => labelItems(layout, graph), [layout, graph]);
  const { size } = useThree();
  const v = useMemo(() => new Vector3(), []);
  useFrame(({ camera }) => {
    const st = useApp.getState();
    const keep = st.isolated ? new Set([st.isolated, ...graph.edges.flatMap((e) => (e.from === st.isolated ? [e.to] : e.to === st.isolated ? [e.from] : []))]) : null;
    const sel = st.selected?.id;
    const order = items.map((l) => ({ l, d: camera.position.distanceTo(l.pos) }))
      .sort((a, b) => (b.l.nodeId === sel ? 1 : 0) - (a.l.nodeId === sel ? 1 : 0) || prio(b.l) - prio(a.l) || a.d - b.d);
    const placed: number[][] = [];
    for (const { l, d } of order) {
      if (!st.labels && !l.review) continue;                      // labels off: the review markers stay
      const el = labelEls.get(l.nodeId);
      if (!el) continue;
      v.copy(l.pos).project(camera);
      const x = (v.x * 0.5 + 0.5) * size.width, y = (-v.y * 0.5 + 0.5) * size.height;
      const w = el.offsetWidth + 6, h = el.offsetHeight + 4;
      const r = [x - w / 2, y - h, x + w / 2, y];
      const inView = v.z < 1 && x > -w && x < size.width + w && y > 0 && y < size.height + h;
      const hit = placed.some((q) => r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1]);
      const show = inView && !hit && (d < 70 || l.nodeId === sel) && (!keep || keep.has(l.nodeId));
      if (show) placed.push(r);
      el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
      el.style.opacity = show ? "1" : "0";
      el.style.pointerEvents = show ? "auto" : "none";
    }
  });
  return null;
}

/** Outside the canvas: the label elements themselves. */
export function LabelLayer({ layout, graph }: { layout: TwinLayout; graph: Graph }) {
  const on = useApp((s) => s.labels);
  const selected = useApp((s) => s.selected);
  const select = useApp((s) => s.select);
  const all = useMemo(() => labelItems(layout, graph), [layout, graph]);
  const items = on ? all : all.filter((l) => l.review);
  if (!items.length) return null;
  return (
    <div className="label-layer">
      {items.map((l) => (
        <div key={l.nodeId} ref={(el) => { if (el) labelEls.set(l.nodeId, el); else labelEls.delete(l.nodeId); }}
          className={`tag3d k-${l.kind}${l.review ? " needs-review" : ""}${l.info.tagged ? "" : " q-only"}${selected?.id === l.nodeId ? " is-sel" : ""}`} style={{ opacity: 0 }}
          title={l.review ? `Needs review: ${l.review.join("; ")}` : undefined}
          onClick={() => select({ kind: "node", id: l.nodeId })}>
          {l.review && <i className="q" aria-label="Needs review">?</i>}
          {l.info.tagged && <><b>{l.info.name}</b>{l.info.qualifier && <span>{l.info.qualifier}</span>}</>}
        </div>
      ))}
    </div>
  );
}
