import type { Graph } from "./types";

/** Where a graph comes from. The app reads graph.json only; vision models are not connected yet. */
export type GraphSource =
  | { kind: "sheet"; id: string }                  // OPEN100 picker, e.g. "open100_7_pumps"
  | { kind: "url"; url: string }
  | { kind: "upload"; file: File };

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

/** Single entry point for every graph the UI shows. */
export async function loadGraph(source: GraphSource): Promise<LoadedGraph> {
  const index = await loadSheetIndex();
  switch (source.kind) {
    case "sheet": {
      const entry = index.find((e) => e.id === source.id) ?? null;
      return { id: source.id, graph: await fetchJson<Graph>(`graphs/${source.id}.json`), entry, matchedBy: "picker" };
    }
    case "url":
      return { id: source.url, graph: await fetchJson<Graph>(source.url), entry: null };
    case "upload": {
      // demo mode: an upload is accepted only if it IS one of the OPEN100 reference images
      const hash = await sha256(source.file);
      const entry = index.find((e) => e.drawing?.sha256 === hash && !e.drawing.section_px && !e.id.includes("_pumps"));
      if (!entry) throw new VisionNotConnectedError(source.file.name, hash);
      return { id: entry.id, graph: await fetchJson<Graph>(`graphs/${entry.id}.json`), entry, matchedBy: "image-hash" };
    }
  }
}
