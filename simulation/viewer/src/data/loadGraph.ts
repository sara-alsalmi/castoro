import { API_BASE } from "../agent/base";
import { agentGraph } from "../agent/agent";
import { uploadFileUrl, type Upload } from "../agent/uploads";
import type { Graph } from "./types";

/** Where a graph comes from. The app reads graph.json only: reference sheets, or a drawing the recognition
 *  models turned into a graph on the agent server (an upload). */
export type GraphSource =
  | { kind: "sheet"; id: string }                  // OPEN100 picker, e.g. "open100_7_pumps"
  | { kind: "url"; url: string }
  | { kind: "agent"; id: string; drawingOf: string }   // dev: test fixture served by the agent (never listed)
  | { kind: "upload"; file: File }
  | { kind: "recognised"; upload: Upload };            // an uploaded drawing the models turned into a graph

export interface SheetEntry {
  file: string;
  id: string;
  nodes: number;
  edges: number;
  sheet: { id: string; image: string; width_px: number; height_px: number; section_px: number[] | null } | null;
  drawing: { url: string; thumb: string; sha256: string; width: number; height: number; section_px: number[] | null; sheet_id: string } | null;
}

export interface LoadedGraph {
  id: string;
  graph: Graph;
  entry: SheetEntry | null;
  matchedBy?: "picker" | "image-hash";
}

export class VisionNotConnectedError extends Error {
  constructor(public readonly fileName: string, public readonly sha256: string) {
    super("Vision models are not connected yet: only the 12 OPEN100 reference sheets have a graph.");
  }
}

async function fetchJson<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return (await r.json()) as T;
}

let sheetIndex: Promise<SheetEntry[]> | null = null;
export function loadSheetIndex(): Promise<SheetEntry[]> {
  sheetIndex ??= fetchJson<SheetEntry[]>("graphs/index.json");
  return sheetIndex;
}

async function sha256(file: File): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Robustness test (dev only, `?drop=0.1&seed=42`): removes a seeded random share of the edges and
 *  the ports they used, as a vision model that missed those lines would hand over the graph. */
export function dropEdges(g: Graph, frac: number, seed: number): Graph {
  let s = seed >>> 0 || 1;
  const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
  const n = Math.round(g.edges.length * frac);
  const order = g.edges.map((_, i) => ({ i, r: rnd() })).sort((a, b) => a.r - b.r).slice(0, n);
  const gone = new Set(order.map((o) => g.edges[o.i].id));
  const freed = new Set(g.edges.filter((e) => gone.has(e.id)).flatMap((e) => [`${e.from}.${e.from_port}`, `${e.to}.${e.to_port}`]));
  const kept = g.edges.filter((e) => !gone.has(e.id));
  const used = new Set(kept.flatMap((e) => [`${e.from}.${e.from_port}`, `${e.to}.${e.to_port}`]));
  return {
    ...g,
    edges: kept,
    nodes: g.nodes.map((nd) => ({ ...nd, ports: nd.ports.filter((p) => !freed.has(`${nd.id}.${p.id}`) || used.has(`${nd.id}.${p.id}`)) })),
  };
}

function devDrop(g: Graph): Graph {
  if (!import.meta.env.DEV) return g;
  const q = new URLSearchParams(globalThis.location?.search ?? "");
  const frac = Number(q.get("drop") ?? 0);
  return frac > 0 ? dropEdges(g, frac, Number(q.get("seed") ?? 42)) : g;
}

/** Single entry point for every graph the UI shows. */
export async function loadGraph(source: GraphSource): Promise<LoadedGraph> {
  const r = await loadGraphRaw(source);
  return { ...r, graph: devDrop(r.graph) };
}

async function loadGraphRaw(source: GraphSource): Promise<LoadedGraph> {
  const index = await loadSheetIndex();
  switch (source.kind) {
    case "sheet": {
      const entry = index.find((e) => e.id === source.id) ?? null;
      const saved = (await agentGraph(source.id)) as Graph | null;
      return { id: source.id, graph: saved ?? await fetchJson<Graph>(`graphs/${source.id}.json`), entry, matchedBy: "picker" };
    }
    case "url":
      return { id: source.url, graph: await fetchJson<Graph>(source.url), entry: null };
    case "agent": {
      const body = await fetchJson<{ graph: Graph }>(`${API_BASE}/api/agent/graph?sheet_id=${encodeURIComponent(source.id)}`);
      return { id: source.id, graph: body.graph, entry: index.find((e) => e.id === source.drawingOf) ?? null, matchedBy: "picker" };
    }
    case "recognised": {
      const u = source.upload;
      const id = u.sheet_id ?? u.id;
      const graph = (await agentGraph(id)) as Graph | null;
      if (!graph) throw new Error(`No graph for ${u.name} on the agent server`);
      const url = uploadFileUrl(u.id);
      const entry: SheetEntry = {
        file: "", id, nodes: graph.nodes.length, edges: graph.edges.length, sheet: null,
        drawing: { url, thumb: url, sha256: u.sha256, width: u.width ?? 0, height: u.height ?? 0, section_px: null, sheet_id: u.name },
      };
      return { id, graph, entry, matchedBy: "picker" };
    }
    case "upload": {
      // demo mode: an upload is accepted only if it IS one of the OPEN100 reference images
      const hash = await sha256(source.file);
      const entry = index.find((e) => e.drawing?.sha256 === hash && !e.drawing.section_px && !e.id.includes("_pumps"));
      if (!entry) throw new VisionNotConnectedError(source.file.name, hash);
      return { id: entry.id, graph: await fetchJson<Graph>(`graphs/${entry.id}.json`), entry, matchedBy: "image-hash" };
    }
  }
}
