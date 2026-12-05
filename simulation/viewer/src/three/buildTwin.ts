import type { Graph } from "../data/types";
import { assetFor, buildLayout, type TwinLayout } from "./layout";
import { loadAssetIndex, loadLib, type LoadedLib } from "./assets";

export interface BuiltTwin { layout: TwinLayout; lib: LoadedLib; ms: number }

const cache = new Map<Graph, Promise<BuiltTwin>>();
export function buildTwin(graph: Graph): Promise<BuiltTwin> {
  let p = cache.get(graph);
  if (!p) {
    p = (async () => {
      const t0 = performance.now();
      const index = await loadAssetIndex();
      const lib = await loadLib([...new Set([...graph.nodes.map((n) => assetFor(n, index).asset), "flange_pair_nps6"])]);   // + blind flanges on dead-end tap points
      const layout = buildLayout(graph, lib);
      if (layout.warnings.length) console.warn("[layout]", layout.warnings);
      const ms = performance.now() - t0;
      (window as unknown as Record<string, unknown>).__twin = { layout, ms };
      return { layout, lib, ms };
    })();
    cache.set(graph, p);
  }
  return p;
}
