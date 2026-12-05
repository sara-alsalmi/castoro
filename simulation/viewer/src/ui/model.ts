import type { GEdge, GNode, Graph, Prop } from "../data/types";
import { SHOW_REVIEW_FLAGS } from "../config";

export type V2 = [number, number];

export const nodeCentre = (n: GNode): V2 => [(n.bbox_px[0] + n.bbox_px[2]) / 2, (n.bbox_px[1] + n.bbox_px[3]) / 2];

export function edgePoints(g: Graph, e: GEdge): V2[] {
  const pl = e.props.polyline_px?.value;
  if (pl && pl.length >= 2) return pl;
  const a = g.nodes.find((n) => n.id === e.from), b = g.nodes.find((n) => n.id === e.to);
  const pa = a?.ports.find((p) => p.id === e.from_port)?.pos_px ?? (a ? nodeCentre(a) : [0, 0]);
  const pb = b?.ports.find((p) => p.id === e.to_port)?.pos_px ?? (b ? nodeCentre(b) : [0, 0]);
  return [pa, pb];
}

export function graphBounds(g: Graph, pad = 40): [number, number, number, number] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const n of g.nodes) {
    x0 = Math.min(x0, n.bbox_px[0]); y0 = Math.min(y0, n.bbox_px[1]);
    x1 = Math.max(x1, n.bbox_px[2]); y1 = Math.max(y1, n.bbox_px[3]);
  }
  for (const e of g.edges) for (const p of edgePoints(g, e)) {
    x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]);
  }
  return [x0 - pad, y0 - pad, x1 + pad, y1 + pad];
}

export function boundsOf(g: Graph, sel: { kind: "node" | "edge"; id: string } | null, pad = 60): [number, number, number, number] | null {
  if (!sel) return null;
  if (sel.kind === "node") {
    const n = g.nodes.find((x) => x.id === sel.id);
    return n ? [n.bbox_px[0] - pad, n.bbox_px[1] - pad, n.bbox_px[2] + pad, n.bbox_px[3] + pad] : null;
  }
  const e = g.edges.find((x) => x.id === sel.id);
  if (!e) return null;
  const pts = edgePoints(g, e);
  return [Math.min(...pts.map((p) => p[0])) - pad, Math.min(...pts.map((p) => p[1])) - pad, Math.max(...pts.map((p) => p[0])) + pad, Math.max(...pts.map((p) => p[1])) + pad];
}

const TITLE: Record<string, string> = {
  pump: "Pump", valve: "Valve", instrument: "Instrument", tank: "Tank", vessel: "Vessel",
  heat_exchanger: "Heat exchanger", equipment: "Equipment", inlet_outlet: "Inlet / outlet",
  junction: "Junction", boundary: "Section cut", fitting: "Fitting",
};
export const human = (s: string | null | undefined) => (s ? s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) : "—");
export const typeTitle = (t: string) => TITLE[t] ?? human(t);

export function nodeTitle(n: GNode): string {
  if (n.tag?.value) return n.tag.value;
  const st = n.subtype?.value;
  return st ? `${human(st)} ${n.type === "valve" ? "valve" : ""}`.trim() : typeTitle(n.type);
}

export const shortId = (id: string) => id.replace(/^instrumentation/, "instr ").replace(/^crossing/, "x").replace(/^cut_pipe_.*/, "section cut");

export function connected(g: Graph, id: string): { edge: GEdge; other: GNode | undefined }[] {
  return g.edges.filter((e) => e.from === id || e.to === id).map((e) => ({ edge: e, other: g.nodes.find((n) => n.id === (e.from === id ? e.to : e.from)) }));
}

export function uniqueProps<T>(props: (Prop<T> | undefined)[]): Prop<T>[] {
  const out: Prop<T>[] = [];
  for (const p of props) if (p && p.value !== null && p.value !== undefined && !out.some((o) => JSON.stringify(o.value) === JSON.stringify(p.value))) out.push(p);
  return out;
}

/** Items directly connected through this item's own pipe runs: the walk passes through
 *  pass-through points (a run's bends and instrument tap points: at most two process lines) and
 *  picks up the instruments tapped there; it stops at a tee joining 3+ process lines (a header),
 *  which is listed itself instead of everything beyond it. */
export function directConnections(g: Graph, id: string): { node: GNode; via: string[]; edge: GEdge }[] {
  const out: { node: GNode; via: string[]; edge: GEdge }[] = [];
  const seen = new Set([id]);
  const processLines = (j: string) => g.edges.filter((e) => (e.from === j || e.to === j) && e.props.role?.value !== "instrument_tap").length;
  const walk = (from: string, via: string[], first: GEdge | null) => {
    for (const e of g.edges) {
      if (e.from !== from && e.to !== from) continue;
      const other = e.from === from ? e.to : e.from;
      if (seen.has(other)) continue;
      seen.add(other);
      const n = g.nodes.find((x) => x.id === other);
      if (!n) continue;
      if (n.type === "junction" && processLines(other) <= 2) walk(other, [...via, other], first ?? e);
      else out.push({ node: n, via, edge: first ?? e });
    }
  };
  walk(id, [], null);
  return out;
}

// ---------------------------------------------------------------- display names
export interface NameInfo { name: string; qualifier: string | null; full: string; tagged: boolean }

/** Tag-based names; a tag that appears on several items gets a qualifier from its nearest tagged equipment. */
export function nameIndex(g: Graph): Map<string, NameInfo> {
  const out = new Map<string, NameInfo>();
  const byTag = new Map<string, GNode[]>();
  for (const n of g.nodes) if (n.tag?.value) byTag.set(n.tag.value, [...(byTag.get(n.tag.value) ?? []), n]);
  const adj = new Map<string, string[]>();
  for (const e of g.edges) {
    adj.set(e.from, [...(adj.get(e.from) ?? []), e.to]);
    adj.set(e.to, [...(adj.get(e.to) ?? []), e.from]);
  }
  const EQUIP = new Set(["pump", "tank", "vessel", "heat_exchanger", "equipment"]);
  const nearestEquip = (id: string): GNode | null => {
    const seen = new Set([id]);
    let frontier = [id];
    while (frontier.length) {
      const next: string[] = [];
      for (const f of frontier) for (const o of adj.get(f) ?? []) {
        if (seen.has(o)) continue;
        seen.add(o);
        const n = g.nodes.find((x) => x.id === o);
        if (n && EQUIP.has(n.type) && n.tag?.value) return n;
        next.push(o);
      }
      frontier = next;
    }
    return null;
  };
  const qual = (eq: GNode) => {
    const m = /-(\d+)([A-Z])$/.exec(eq.tag!.value!);
    return m ? `${typeTitle(eq.type).toLowerCase()} ${m[2]}` : eq.tag!.value!;
  };
  // untagged items: a readable base name; equipment-like items are numbered in reading order,
  // valves and instruments get their service + nearest tagged equipment as context
  const NUMBERED = new Set(["pump", "tank", "vessel", "heat_exchanger", "equipment", "inlet_outlet", "boundary", "junction"]);
  const counters = new Map<string, number>();
  const ordered = [...g.nodes].sort((a, b) => (a.bbox_px[1] - b.bbox_px[1]) || (a.bbox_px[0] - b.bbox_px[0]));
  const numbered = new Map<string, string>();
  for (const n of ordered) {
    if (n.tag?.value || !NUMBERED.has(n.type)) continue;
    const base = baseName(n);
    const k = (counters.get(base) ?? 0) + 1;
    counters.set(base, k);
    numbered.set(n.id, `${base} ${k}`);
  }
  const ctxCount = new Map<string, number>();
  for (const n of g.nodes) {
    const tag = n.tag?.value ?? null;
    let qualifier: string | null = null;
    let name: string;
    if (tag) {
      name = tag;
      if ((byTag.get(tag)?.length ?? 0) > 1) {
        const eq = nearestEquip(n.id);
        qualifier = eq ? qual(eq) : null;
        const clash = byTag.get(tag)!.filter((o) => o.id !== n.id && nearestEquip(o.id)?.id === eq?.id);
        if (clash.length || !qualifier) qualifier = [qualifier, `#${byTag.get(tag)!.indexOf(n) + 1}`].filter(Boolean).join(" · ");
      }
    } else if (numbered.has(n.id)) {
      name = numbered.get(n.id)!;
    } else {
      name = baseName(n);
      const service = String(n.props?.service?.value ?? "").split(/\s+/)[0] || null;
      const eq = nearestEquip(n.id);
      qualifier = [service, eq ? qual(eq) : null].filter(Boolean).join(", ") || null;
      const key = `${name}|${qualifier}`;
      const k = (ctxCount.get(key) ?? 0) + 1;
      ctxCount.set(key, k);
      if (k > 1) name = `${name} ${k}`;
    }
    out.set(n.id, { name, qualifier, full: qualifier ? `${name} · ${qualifier}` : name, tagged: !!tag });
  }
  return out;
}

/** The subtype as shown everywhere (header and Subtype row use the same text); null when not identified. */
export function subtypeLabel(n: GNode): string | null {
  const st = String(n.subtype?.value ?? "").toLowerCase();
  if (!st || /unknown|general|none|null/.test(st)) return null;
  switch (n.type) {
    case "valve": return `${human(st)} valve`;
    case "pump": return `${human(st)} pump`;
    case "inlet_outlet": return st === "off_page" ? "Off-page connector" : human(st);
    case "boundary": return st === "section_cut" ? "Section cut" : human(st);
    default: return human(st);
  }
}

/** Generic readable name for an item type (no ids, no "unknown"). */
export function baseName(n: GNode): string {
  const st = String(n.subtype?.value ?? "").toLowerCase();
  const known = st && !/unknown|general|none|null/.test(st);
  switch (n.type) {
    case "valve": return known ? `${human(st)} valve` : "Valve";
    case "instrument": return known ? human(st) : "Instrument";
    case "junction": return st === "tee" ? "Tee" : "Junction";
    case "boundary": return "Section cut";
    case "inlet_outlet": return "Off-page connector";
    case "fitting": return known ? human(st) : "Fitting";
    default: return typeTitle(n.type);
  }
}

// ---------------------------------------------------------------- needs review
const INLINE_TYPES = new Set(["valve", "fitting"]);
/** Why an item should be checked by a person (empty: nothing found). Structural checks only - they
 *  hold for any drawing, including uploads where the vision step may miss or break lines. */
export function reviewReasons(g: Graph, n: GNode): string[] {
  if (n.type === "boundary") return [];
  const es = g.edges.filter((e) => e.from === n.id || e.to === n.id);
  const process = es.filter((e) => e.props.role?.value !== "instrument_tap");
  const out: string[] = [];
  if (n.type === "junction") {
    if (process.length === 1 && es.length === 1) out.push("Line ends here without an item: a connection may be missing");
    return out;
  }
  if (!es.length) out.push("Not connected to any line on the drawing");
  else if ((INLINE_TYPES.has(n.type) || (n.type === "instrument" && /flow_?meter/.test(String(n.subtype?.value ?? "")))) && process.length === 1)
    out.push("In-line item with one pipe connection: the other side may be missing");
  if (n.type === "pump" && es.length) {
    const roles = new Set(n.ports.map((p) => p.role?.value));
    if (!roles.has("suction") || !roles.has("discharge")) out.push("Suction / discharge side not identified");
  }
  if (n.type === "instrument" && es.length && es.every((e) => {
    const o = g.nodes.find((x) => x.id === (e.from === n.id ? e.to : e.from));
    return o?.type === "junction" && !g.edges.some((f) => (f.from === o.id || f.to === o.id) && f.props.role?.value !== "instrument_tap");
  })) out.push("Tapped onto a line that is not on the drawing");
  const conf = n.props?.confidence?.value;
  if (typeof conf === "number" && conf < 0.5) out.push(`Low detection confidence (${conf.toFixed(2)})`);
  return out;
}

/** Review flags to show: empty while SHOW_REVIEW_FLAGS is off (see config.ts). */
export const shownReviewReasons = (g: Graph, n: GNode): string[] => (SHOW_REVIEW_FLAGS ? reviewReasons(g, n) : []);

export function reviewIndex(g: Graph): Map<string, string[]> {
  const m = new Map<string, string[]>();
  if (!SHOW_REVIEW_FLAGS) return m;
  for (const n of g.nodes) { const r = reviewReasons(g, n); if (r.length) m.set(n.id, r); }
  return m;
}
