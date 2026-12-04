import { useCallback, useEffect, useState } from "react";
import { loadGraph, loadSheetIndex, VisionNotConnectedError, type GraphSource, type SheetEntry } from "./data/loadGraph";
import { useApp, type Tab } from "./store";
import { LeftPanel } from "./ui/LeftPanel";
import { Inspector } from "./ui/Inspector";
import { AgentBar } from "./ui/AgentBar";
import { DrawingView } from "./ui/DrawingView";
import { GraphView } from "./ui/GraphView";
import { TwinView } from "./ui/TwinView";
import type { ViewPreset } from "./three/Scene";

const params = new URLSearchParams(location.search);
const TABS: { key: Tab; label: string; n: string }[] = [
  { key: "drawing", label: "Drawing", n: "1" },
  { key: "graph", label: "Graph", n: "2" },
  { key: "twin", label: "3D Twin", n: "3" },
];

function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden>
      <path d="M16 2.5 L27.7 9.25 V22.75 L16 29.5 L4.3 22.75 V9.25 Z" className="logo-hex" />
      <circle cx="16" cy="16" r="4.2" className="logo-core" />
      <path d="M16 11.8 V6.5 M19.6 18.1 L24.2 20.8 M12.4 18.1 L7.8 20.8" className="logo-spoke" />
    </svg>
  );
}

export function App() {
  const s = useApp();
  const [sheets, setSheets] = useState<SheetEntry[]>([]);
  const [entry, setEntry] = useState<SheetEntry | null>(null);

  const load = useCallback(async (src: GraphSource) => {
    const st = useApp.getState();
    st.set({ status: "loading", message: null, selected: null, isolated: null, hovered: null, valve: {}, pump: {},
      uploadName: src.kind === "upload" ? src.file.name : null });
    try {
      const g = await loadGraph(src);
      setEntry(g.entry);
      useApp.getState().set({ graph: g.graph, sheetId: g.id, status: "ready" });
    } catch (e) {
      if (e instanceof VisionNotConnectedError) useApp.getState().set({ status: "vision", graph: null, sheetId: null, message: e.sha256 });
      else useApp.getState().set({ status: "error", message: String(e) });
    }
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = s.theme;
  }, [s.theme]);

  useEffect(() => {
    loadSheetIndex().then(setSheets);
    const tab = params.get("tab") as Tab | null;
    if (tab) s.set({ tab });
    const th = params.get("theme");
    if (th === "light" || th === "dark") s.set({ theme: th });
    load({ kind: "sheet", id: params.get("sheet") ?? "open100_7_pumps" }).then(() => {
      const sel = params.get("sel");
      if (sel) { const [kind, id] = sel.split(":"); useApp.getState().select({ kind: kind as "node" | "edge", id }); }
      const closed = params.get("closed");
      if (closed) closed.split(",").forEach((id) => useApp.getState().toggleValve(id));
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      const st = useApp.getState();
      if (e.key === "Escape") st.reset();
      else if (e.key === "f" || e.key === "F") st.focus();
      else if (e.key === "l" || e.key === "L") st.set({ labels: !st.labels });
      else if (e.key === "t" || e.key === "T") st.set({ theme: st.theme === "dark" ? "light" : "dark" });
      else if (["1", "2", "3"].includes(e.key)) st.set({ tab: TABS[Number(e.key) - 1].key });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const sheetLabel = entry?.drawing?.sheet_id ?? s.sheetId ?? "—";
  return (
    <div className="app">
      <header className="top">
        <div className="brand"><Logo /><b>TAKWEEN</b><span className="bar" /><span className="ar">تكوين</span></div>
        <nav className="crumbs">
          <span>P&amp;ID → Graph → Digital twin</span>
          <i>/</i>
          <b>{s.status === "vision" ? "Unrecognised upload" : sheetLabel}</b>
          {s.sheetId?.includes("_pumps") && <><i>/</i><span>pump bank section</span></>}
        </nav>
        <div className="top-actions">
          <button className={`tog${s.signals ? " on" : ""}`} onClick={() => s.set({ signals: !s.signals })} title="Show signal lines">Signals</button>
          <button className={`tog${s.labels ? " on" : ""}`} onClick={() => s.set({ labels: !s.labels })} title="Labels (L)">Labels</button>
          <button className="theme-sw" onClick={() => s.set({ theme: s.theme === "dark" ? "light" : "dark" })} title="Theme (T)" aria-label="Toggle theme">
            <span className="knob" />
          </button>
        </div>
      </header>

      <LeftPanel sheets={sheets} onSheet={(id) => load({ kind: "sheet", id })} onUpload={(file) => load({ kind: "upload", file })} />

      <main className="centre">
        <div className="tabs" role="tablist">
          {TABS.map((t) => (
            <button key={t.key} role="tab" aria-selected={s.tab === t.key} className={s.tab === t.key ? "on" : ""} onClick={() => s.set({ tab: t.key })}>
              {t.label}<kbd>{t.n}</kbd>
            </button>
          ))}
          <div className="tab-ink" style={{ transform: `translateX(${TABS.findIndex((t) => t.key === s.tab) * 100}%)` }} />
          <div className="kbd-hints"><kbd>Esc</kbd> reset <kbd>F</kbd> focus <kbd>L</kbd> labels <kbd>T</kbd> theme</div>
        </div>
        <div className="stage-wrap">
          {s.status === "vision" ? (
            <div className="vision">
              <div className="vision-card">
                <svg viewBox="0 0 64 64" aria-hidden><rect x="10" y="8" width="44" height="48" rx="3" /><path d="M18 22 h28 M18 30 h20 M18 38 h24" /><circle cx="46" cy="46" r="11" className="v-dot" /><path d="M42 46 h8" className="v-dash" /></svg>
                <h2>Vision models not connected yet</h2>
                <p><b>{s.uploadName}</b> is not one of the 12 OPEN100 reference sheets, so there is no graph for it.
                  Symbol, line and text detection will turn uploads like this into a graph.json in the next integration step.</p>
                <code>sha256 {s.message?.slice(0, 16)}…</code>
                <button className="btn" onClick={() => load({ kind: "sheet", id: "open100_7_pumps" })}>Open the sheet 7 demo instead</button>
              </div>
            </div>
          ) : s.status === "error" ? (
            <div className="vision"><div className="vision-card"><h2>Could not load</h2><p>{s.message}</p></div></div>
          ) : !s.graph ? (
            <div className="twin-loading"><div className="spinner" /><span>Loading graph</span></div>
          ) : (
            <>
              <div className={`pane${s.tab === "drawing" ? " on" : ""}`}><DrawingView entry={entry} /></div>
              <div className={`pane${s.tab === "graph" ? " on" : ""}`}><GraphView /></div>
              <div className={`pane${s.tab === "twin" ? " on" : ""}`}><TwinView initialView={(params.get("view") as ViewPreset) ?? "overview"} /></div>
            </>
          )}
        </div>
        <AgentBar />
      </main>

      <Inspector />
    </div>
  );
}
