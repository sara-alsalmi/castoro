/** Line service from the line number (drawing). Colours follow common practice for pipe
 *  identification (cooling water = green); the band/label scheme is a TAKWEEN display
 *  convention, not a specific standard. Everything stays recolourable (heatmap, selection). */
import type { GEdge, Graph } from "../data/types";

export interface Service { code: string; name: string; basic: string; band: string; text: string }

const SERVICES: { re: RegExp; s: Service }[] = [
  { re: /(^|[^A-Z])ACW([^A-Z]|$)/, s: { code: "ACW", name: "cooling water", basic: "#3f7d4f", band: "#eceae2", text: "#2f6a3f" } },
  { re: /(^|[^A-Z])(CW|CWS|CWR)([^A-Z]|$)/, s: { code: "CW", name: "cooling water", basic: "#3f7d4f", band: "#eceae2", text: "#2f6a3f" } },
  { re: /(^|[^A-Z])(FW|FWS)([^A-Z]|$)/, s: { code: "FW", name: "fire water", basic: "#a8322b", band: "#eceae2", text: "#a8322b" } },
  { re: /(^|[^A-Z])(ST|STM|LPS|MPS|HPS)([^A-Z]|$)/, s: { code: "STM", name: "steam", basic: "#9aa2a8", band: "#c9372f", text: "#7d2a24" } },
  { re: /(^|[^A-Z])(IA|PA)([^A-Z]|$)/, s: { code: "AIR", name: "air", basic: "#6fa7c9", band: "#eceae2", text: "#2c6b91" } },
];

export function serviceOfEdge(e: GEdge | undefined): Service | null {
  const ln = e?.line_no?.value;
  if (!ln) return null;
  for (const { re, s } of SERVICES) if (re.test(ln.toUpperCase())) return s;
  return null;
}

/** Service per edge id, and for junctions the service of their connected lines. */
export function serviceIndex(g: Graph): { edge: Map<string, Service>; node: Map<string, Service> } {
  const edge = new Map<string, Service>(), node = new Map<string, Service>();
  const byNode = new Map<string, Service[]>();
  for (const e of g.edges) {
    if (e.kind !== "pipe" || e.props.role?.value === "instrument_tap") continue;
    const s = serviceOfEdge(e);
    if (!s) continue;
    edge.set(e.id, s);
    for (const n of [e.from, e.to]) byNode.set(n, [...(byNode.get(n) ?? []), s]);
  }
  // propagate along unlabelled pipe edges through junctions (same line continues)
  for (let pass = 0; pass < 6; pass++) {
    for (const e of g.edges) {
      if (e.kind !== "pipe" || edge.has(e.id) || e.props.role?.value === "instrument_tap") continue;
      const a = g.nodes.find((n) => n.id === e.from), b = g.nodes.find((n) => n.id === e.to);
      const s = (a?.type === "junction" || a?.type === "valve" ? byNode.get(e.from)?.[0] : undefined) ?? (b?.type === "junction" || b?.type === "valve" ? byNode.get(e.to)?.[0] : undefined);
      if (!s) continue;
      edge.set(e.id, s);
      for (const n of [e.from, e.to]) byNode.set(n, [...(byNode.get(n) ?? []), s]);
    }
  }
  for (const [n, list] of byNode) if (g.nodes.find((x) => x.id === n)?.type === "junction") node.set(n, list[0]);
  return { edge, node };
}
