import { useEffect, useState } from "react";
import { useApp } from "../store";
import { assetFor, buildLayout, type TwinLayout } from "../three/layout";
import { loadAssetIndex, loadLib, type LoadedLib } from "../three/assets";
import { Scene, THEMES_3D, type ViewPreset } from "../three/Scene";
import type { Graph } from "../data/types";

const cache = new Map<Graph, Promise<{ layout: TwinLayout; lib: LoadedLib; ms: number }>>();
export function buildTwin(graph: Graph) {
  let p = cache.get(graph);
  if (!p) {
    p = (async () => {
      const t0 = performance.now();
      const index = await loadAssetIndex();
      const lib = await loadLib([...new Set(graph.nodes.map((n) => assetFor(n, index).asset))]);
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

export function TwinView({ initialView }: { initialView: ViewPreset }) {
  const graph = useApp((s) => s.graph)!;
  const theme = useApp((s) => s.theme);
  const labels = useApp((s) => s.labels);
  const isolated = useApp((s) => s.isolated);
  const set = useApp((s) => s.set);
  const reset = useApp((s) => s.reset);
  const [twin, setTwin] = useState<{ layout: TwinLayout; lib: LoadedLib; ms: number } | null>(null);
  const [view, setView] = useState<ViewPreset>(initialView);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setTwin(null);
    buildTwin(graph).then(setTwin).catch((e) => setErr(String(e)));
  }, [graph]);
  const isoNode = isolated ? graph.nodes.find((n) => n.id === isolated) : null;
  return (
    <div className="view view-twin">
      {twin ? (
        <Scene layout={twin.layout} lib={twin.lib} graph={graph} view={view} theme={THEMES_3D[theme]} />
      ) : (
        <div className="twin-loading"><div className="spinner" /><span>{err ?? "Assembling digital twin"}</span></div>
      )}
      <div className="view-tools">
        <div className="seg">
          {(["overview", "close", "top", "side"] as ViewPreset[]).map((v) => (
            <button key={v} className={view === v ? "on" : ""} onClick={() => { setView(v); if (view === v) reset(); }}>{v === "overview" ? "Home" : v[0].toUpperCase() + v.slice(1)}</button>
          ))}
        </div>
        <button className={`tool${labels ? " on" : ""}`} onClick={() => set({ labels: !labels })}>Labels <kbd>L</kbd></button>
        {isoNode && <button className="tool chip-iso" onClick={() => set({ isolated: null })}>Isolated: {isoNode.tag?.value ?? isoNode.id} ✕</button>}
        {twin && <span className="tool-note">{twin.layout.stats.supports} supports · {twin.layout.stats.pipeLength.toFixed(1)} m pipe · built in {twin.ms.toFixed(0)} ms</span>}
      </div>
      <div className="honesty" tabIndex={0}>
        <span className="dot" />
        <span><b>Schematic layout</b> — positions derived from the P&amp;ID, not a plot plan</span>
        <div className="honesty-pop">
          <div><em className="ok">Exact</em> connections · equipment types · line sizes</div>
          <div><em className="approx">Approximate</em> spacing · elevations · pipe routing · supports</div>
        </div>
      </div>
    </div>
  );
}
