import { useRef, useState } from "react";
import { useApp } from "../store";
import type { SheetEntry } from "../data/loadGraph";

type Step = { key: string; label: string; note: string; state: "done" | "active" | "todo" };

export function LeftPanel({ sheets, onSheet, onUpload }: { sheets: SheetEntry[]; onSheet: (id: string) => void; onUpload: (f: File) => void }) {
  const sheetId = useApp((s) => s.sheetId);
  const status = useApp((s) => s.status);
  const uploadName = useApp((s) => s.uploadName);
  const graph = useApp((s) => s.graph);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const loaded = status === "ready" && !!graph;
  const vision = status === "vision";
  const steps: Step[] = [
    { key: "upload", label: "Upload", note: uploadName ?? (loaded ? "reference sheet" : "P&ID image"), state: loaded || vision ? "done" : "active" },
    { key: "detect", label: "Detect", note: vision ? "vision models not connected" : "reference annotations", state: loaded ? "done" : vision ? "active" : "todo" },
    { key: "graph", label: "Graph", note: graph ? `${graph.nodes.length} nodes · ${graph.edges.length} edges` : "graph.json", state: loaded ? "done" : "todo" },
    { key: "twin", label: "3D Twin", note: "assets · routing · supports", state: loaded ? "active" : "todo" },
    { key: "sim", label: "Simulate", note: "hydraulics — next phase", state: "todo" },
  ];
  const main = sheets.filter((s) => !s.id.includes("_pumps")).sort((a, b) => Number(a.id.split("_")[1]) - Number(b.id.split("_")[1]));
  const sections = sheets.filter((s) => s.id.includes("_pumps"));
  return (
    <aside className="panel left">
      <section className="blk">
        <h3>Source drawing</h3>
        <div
          className={`drop${drag ? " is-drag" : ""}${vision ? " is-warn" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) onUpload(f); }}
          onClick={() => input.current?.click()}
          role="button" tabIndex={0}
        >
          <svg viewBox="0 0 40 40" className="drop-ic" aria-hidden><path d="M8 30 V10 h16 l8 8 v12 Z M24 10 v8 h8" /><path d="M20 26 v-9 m-4 4 l4 -4 l4 4" /></svg>
          <div>
            <b>{uploadName ?? "Drop a P&ID"}</b>
            <span>{uploadName ? (vision ? "no reference graph for this image" : "matched an OPEN100 sheet") : "PNG · JPG · PDF — or click to browse"}</span>
          </div>
          <input ref={input} type="file" accept="image/*,.pdf" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onUpload(f); e.target.value = ""; }} />
        </div>
      </section>

      <section className="blk grow">
        <h3>OPEN100 reference sheets <span className="cnt">{main.length}</span></h3>
        <div className="sheets">
          {main.map((s) => {
            const n = s.id.split("_")[1];
            const sec = sections.filter((x) => x.drawing?.sheet_id === s.drawing?.sheet_id);
            return (
              <div key={s.id} className={`sheet${sheetId === s.id ? " on" : ""}${sec.some((x) => x.id === sheetId) ? " has-on" : ""}`}>
                <button className="sheet-main" onClick={() => onSheet(s.id)}>
                  <span className="thumb" style={{ backgroundImage: s.drawing ? `url(${s.drawing.thumb})` : undefined }} />
                  <span className="sheet-meta"><b>Sheet {n.padStart(2, "0")}</b><small>{s.nodes} · {s.edges}</small></span>
                </button>
                {sec.map((x) => (
                  <button key={x.id} className={`sheet-sec${sheetId === x.id ? " on" : ""}`} onClick={() => onSheet(x.id)}>↳ pump bank section</button>
                ))}
              </div>
            );
          })}
        </div>
      </section>

      <section className="blk">
        <h3>Pipeline</h3>
        <ol className="steps">
          {steps.map((s) => (
            <li key={s.key} className={`step is-${s.state}`}>
              <span className="mark">{s.state === "done" ? "✓" : ""}</span>
              <span className="step-txt"><b>{s.label}</b><small>{s.note}</small></span>
            </li>
          ))}
        </ol>
      </section>
      <footer className="titleblock">
        <span>DATA</span><b>PID2Graph · OPEN100</b>
        <span>LICENCE</span><b>CC BY-SA 4.0</b>
        <span>MODE</span><b>demo · reference graphs</b>
      </footer>
    </aside>
  );
}
