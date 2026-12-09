/**
 * Drawing-reading confidence (Review mode). Same rules as agent/core/confidence.py: a value is listed when
 * it carries confidence below review_below and its source is not "engineer" (confirmed or fixed in Review
 * mode). The thresholds come from the agent (agent/data/triggers.yaml via /api/agent/health).
 *
 * Today's sheet graphs carry no confidence (dataset reference labels), so nothing is listed for them; the
 * test fixture (?fixture=confidence) has made-up values.
 */
import type { GEdge, GNode, Graph, Prop } from "../data/types";
import { nameIndex, typeTitle, type NameInfo } from "./model";

export interface Thresholds { review_below: number; needs_review_below: number }
/** Used only until /api/agent/health answers (same numbers as agent/data/triggers.yaml). */
export const DEFAULT_THRESHOLDS: Thresholds = { review_below: 0.8, needs_review_below: 0.5 };

export type Field = "subtype" | "tag" | "polyline_px" | "nps";
export type Group = "equipment and valves" | "tags" | "connections" | "line sizes";
export const GROUPS: Group[] = ["equipment and valves", "tags", "connections", "line sizes"];
const GROUP_OF: Record<Field, Group> = { subtype: "equipment and valves", tag: "tags", polyline_px: "connections", nps: "line sizes" };

export interface Ends { from: string; from_port: string; to: string; to_port: string }
export interface ReviewRow {
  key: string;                    // "node:valve74:subtype"
  kind: "node" | "edge";
  id: string;
  field: Field;
  group: Group;
  confidence: number;
  source?: string;                // who read it (ocr, model...)
  read: unknown;                  // value as read from the drawing
  alternatives: unknown[];
  bbox: [number, number, number, number];
}

type AnyProp = Prop<unknown> & { alternatives?: unknown[] };

function lowConf(p: AnyProp | undefined, below: number): number | null {
  if (!p || p.source === "engineer") return null;
  return typeof p.confidence === "number" && p.confidence < below ? p.confidence : null;
}

function edgeBox(g: Graph, e: GEdge): [number, number, number, number] {
  const pts = e.props.polyline_px?.value ?? [];
  const ns = [e.from, e.to].map((id) => g.nodes.find((n) => n.id === id)).filter(Boolean) as GNode[];
  const xs = [...pts.map((p) => p[0]), ...ns.flatMap((n) => [n.bbox_px[0], n.bbox_px[2]])];
  const ys = [...pts.map((p) => p[1]), ...ns.flatMap((n) => [n.bbox_px[1], n.bbox_px[3]])];
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** Values to review, grouped (fixed group order), each group sorted from the lowest confidence. */
export function reviewRows(g: Graph, th: Thresholds): ReviewRow[] {
  const rows: ReviewRow[] = [];
  for (const n of g.nodes) for (const f of ["subtype", "tag"] as const) {
    const p = n[f] as AnyProp | undefined;
    const c = lowConf(p, th.review_below);
    if (c !== null) rows.push({ key: `node:${n.id}:${f}`, kind: "node", id: n.id, field: f, group: GROUP_OF[f], confidence: c, source: p!.source,
      read: p!.value, alternatives: p!.alternatives ?? [], bbox: n.bbox_px });
  }
  for (const e of g.edges) for (const f of ["polyline_px", "nps"] as const) {
    const p = e.props[f] as AnyProp | undefined;
    const c = lowConf(p, th.review_below);
    if (c !== null) rows.push({ key: `edge:${e.id}:${f}`, kind: "edge", id: e.id, field: f, group: GROUP_OF[f], confidence: c, source: p!.source,
      read: f === "polyline_px" ? { from: e.from, from_port: e.from_port, to: e.to, to_port: e.to_port } : p!.value,
      alternatives: p!.alternatives ?? [], bbox: edgeBox(g, e) });
  }
  return rows.sort((a, b) => GROUPS.indexOf(a.group) - GROUPS.indexOf(b.group) || a.confidence - b.confidence);
}

/** Lowest confidence per item (node or edge id) among the values to review. */
export function itemLevels(rows: ReviewRow[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const r of rows) m.set(`${r.kind}:${r.id}`, Math.min(r.confidence, m.get(`${r.kind}:${r.id}`) ?? 1));
  return m;
}

/** "gate valve" / "pump" (no internal ids). */
export function typeName(n: GNode | undefined): string {
  if (!n) return "item";
  const sub = n.subtype?.value ? String(n.subtype.value).replace(/_/g, " ") : null;
  const t = typeTitle(n.type).toLowerCase();
  if (!sub || ["other", "unknown", "section cut"].includes(sub)) return t;
  return n.type === "instrument" || n.type === "fitting" ? sub : `${sub} ${n.type === "valve" ? "valve" : t}`;
}

/** Tag, or the type when there is no tag. */
export function itemName(g: Graph, id: string): string {
  const n = g.nodes.find((x) => x.id === id);
  return (n?.tag?.value as string | null | undefined) || typeName(n);
}

export const pct = (c: number) => `${Math.round(c * 100)} %`;

/** Card title, e.g. "gate valve, tag MOV 2111, 62 %". */
export function rowTitle(g: Graph, r: ReviewRow): string {
  if (r.kind === "node") {
    const n = g.nodes.find((x) => x.id === r.id);
    const tag = n?.tag?.value ? `tag ${n.tag.value}` : "no tag";
    return `${typeName(n)}, ${tag}, ${pct(r.confidence)}`;
  }
  const e = g.edges.find((x) => x.id === r.id)!;
  const what = r.field === "nps" ? `line size ${e.props.nps?.value} in` : "connection";
  return `${what}, ${itemName(g, e.from)} – ${itemName(g, e.to)}, ${pct(r.confidence)}`;
}

const names = new WeakMap<Graph, Map<string, NameInfo>>();
/** Qualified name ("check valve · discharge, pump B"): two untagged ends of the same type stay apart. */
function fullName(g: Graph, id: string): string {
  if (!names.has(g)) names.set(g, nameIndex(g));
  return names.get(g)!.get(id)?.full ?? itemName(g, id);
}

export function endsText(g: Graph, x: Ends): string {
  return `${fullName(g, x.from)} → ${fullName(g, x.to)}`;
}

export const FIELD_WORD: Record<Field, string> = { subtype: "type", tag: "tag", polyline_px: "connection", nps: "line size" };

// ---------------------------------------------------------------- Review mode: one card per part
/** Every type the viewer knows per category ("Read as" list after the model's own alternatives). */
export const TYPE_CHOICES: Record<string, string[]> = {
  valve: ["gate", "globe", "ball", "butterfly", "check", "control", "motor_operated", "psv", "unknown"],
  instrument: ["pressure_transmitter", "flow_transmitter", "flow_controller", "flow_orifice", "level_gauge",
    "level_transmitter", "temperature_element", "temperature_controller", "valve_position"],
  pump: ["centrifugal", "positive_displacement"],
  tank: ["vertical", "horizontal"],
  fitting: ["orifice_plate", "strainer"],
};

/** Kinds a part can be set to in review when the model read the kind itself wrong (a check valve read as equipment).
 *  The value is "<kind>:<subtype>"; same lists as the server (agent/core/review.py KINDS). */
export const KINDS: Record<string, string[]> = { ...TYPE_CHOICES, equipment: ["unknown"] };

/** A part to confirm: every low-confidence value of one item (node or edge). */
export interface ReviewPart {
  key: string;                    // "node:valve74"
  kind: "node" | "edge";
  id: string;
  rows: ReviewRow[];              // its values (type, tag / connection, size)
  confidence: number;             // lowest of its values (ordering only, never shown in the card)
  bbox: [number, number, number, number];
}

/** Parts to confirm, lowest confidence first. */
export function reviewParts(rows: ReviewRow[]): ReviewPart[] {
  const m = new Map<string, ReviewPart>();
  for (const r of rows) {
    const k = `${r.kind}:${r.id}`;
    const p = m.get(k) ?? { key: k, kind: r.kind, id: r.id, rows: [], confidence: 1, bbox: r.bbox };
    p.rows.push(r);
    p.confidence = Math.min(p.confidence, r.confidence);
    m.set(k, p);
  }
  const order: Field[] = ["subtype", "tag", "polyline_px", "nps"];
  for (const p of m.values()) p.rows.sort((a, b) => order.indexOf(a.field) - order.indexOf(b.field));
  return [...m.values()].sort((a, b) => a.confidence - b.confidence);
}

/** "Read as" options: the model's reading and its alternatives first, then every other type of the category. */
export function typeOptions(n: GNode | undefined, r: ReviewRow): { model: string[]; rest: string[]; kinds: { kind: string; values: string[] }[] } {
  const model = [...new Set([r.read, ...r.alternatives].map(String))];
  const rest = (TYPE_CHOICES[n?.type ?? ""] ?? []).filter((x) => !model.includes(x));
  // another kind altogether ("valve:check"), for parts whose kind can be wrong (not junctions, page ends, cuts)
  const kinds = n && n.type in KINDS
    ? Object.entries(KINDS).filter(([k]) => k !== n.type).map(([kind, subs]) => ({ kind, values: subs.map((s) => `${kind}:${s}`) }))
    : [];
  return { model, rest, kinds };
}

/** "valve:check" -> { type: "valve", subtype: "check" }; a plain subtype keeps the node's type. */
export function splitKind(v: string, type: string): { type: string; subtype: string } {
  const i = v.indexOf(":");
  return i < 0 ? { type, subtype: v } : { type: v.slice(0, i), subtype: v.slice(i + 1) };
}

const TYPE_WORD: Record<string, string> = { psv: "PSV / relief", motor_operated: "Motor-operated", positive_displacement: "Positive displacement" };
/** "Read as" label: "Gate", "Motor-operated", "PSV / relief". */
export const typeWord = (v: string) => TYPE_WORD[v] ?? cap(v.replace(/_/g, " "));
const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** Card title, same names as the part panel: "Gate valve · discharge, pump A", "Pressure transmitter · PIT 211210",
 *  "Line · Gate valve · discharge, pump A → Check valve · discharge, pump A". */
export function partTitle(g: Graph, p: ReviewPart): string {
  if (p.kind === "node") {
    const n = g.nodes.find((x) => x.id === p.id);
    const tag = n?.tag?.value as string | undefined;
    return tag ? `${cap(typeName(n))} · ${tag}` : cap(fullName(g, p.id));
  }
  const e = g.edges.find((x) => x.id === p.id);
  return e ? `Line · ${cap(fullName(g, e.from))} → ${cap(fullName(g, e.to))}` : "Line";
}
