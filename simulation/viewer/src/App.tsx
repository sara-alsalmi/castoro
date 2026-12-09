import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { loadGraph, loadSheetIndex, VisionNotConnectedError, type GraphSource, type SheetEntry } from "./data/loadGraph";
import { useApp } from "./store";
import { Inspector, SheetSummary } from "./ui/Inspector";
import { DrawingView } from "./ui/DrawingView";
import { ModelTree } from "./ui/ModelTree";
import { Icon, IconButton } from "./ui/chrome";
import castoroLogo from "./assets/brand/castoro.webp";
import { baseName, nameIndex, typeTitle } from "./ui/model";
import { keepCamera, Scene, THEMES_3D, type ViewPreset } from "./three/Scene";
import { buildTwin, type BuiltTwin } from "./three/buildTwin";
import { LabelLayer } from "./three/labels";
import { Castor } from "./ui/Castor";
import { ReviewBar, ReviewPanel } from "./ui/ReviewPanel";
import { agentGraph, agentHealth } from "./agent/agent";
import { getUpload, sendUpload, uploadsChanged, type Upload } from "./agent/uploads";

/** The demo drawing (simulation/demo, copied to public/demo): a sheet the team drew, read by the models. */
const DEMO_URL = "/demo/acw_pid_301.png";
const DEMO_NAME = "ACW-PID-301 (demo).png";
import { MyDrawings } from "./ui/MyDrawings";
import { swapOut } from "./three/swap";
import { splitKind } from "./ui/confidence";
import type { Graph } from "./data/types";

/** Dev-only test fixtures served by the agent (agent/tests/fixtures), never listed in the sheet picker. */
const FIXTURES: Record<string, { id: string; drawingOf: string }> = {
  confidence: { id: "fixture_confidence_open100_7", drawingOf: "open100_7" },
};

const params = new URLSearchParams(location.search);
const SHOW_SHEETS = params.get("sheets") === "1";

function sheetLabel(e: SheetEntry): { title: string; sub: string } {
  const n = e.id.split("_")[1];
  return e.id.includes("_pumps") ? { title: `Sheet ${n.padStart(2, "0")} · pump bank`, sub: "section" } : { title: `Sheet ${n.padStart(2, "0")}`, sub: `${e.nodes} items` };
}

function SheetPicker({ sheets, current, onPick }: { sheets: SheetEntry[]; current: string | null; onPick: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const off = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("pointerdown", off);
    return () => window.removeEventListener("pointerdown", off);
  }, []);
  const sorted = [...sheets].sort((a, b) => Number(a.id.split("_")[1]) - Number(b.id.split("_")[1]) || a.id.length - b.id.length);
  const cur = sheets.find((s) => s.id === current);
  return (
    <div className="picker" ref={ref}>
      <button className={`picker-btn${open ? " open" : ""}`} onClick={() => setOpen(!open)}>
        <span className="picker-k">{current?.startsWith("fixture_") ? "FIXTURE" : "OPEN100"}</span>
        <b>{cur ? sheetLabel(cur).title : current?.startsWith("fixture_") ? <span className="fixture-badge" title="Dev test fixture: confidence values are made up, not a sheet">Test fixture</span> : "Choose a sheet"}</b>
        <Icon name="down" size={15} />
      </button>
      {open && (
        <div className="picker-menu" role="listbox">
          {sorted.map((s) => {
            const l = sheetLabel(s);
            return (
              <button key={s.id} role="option" aria-selected={s.id === current} className={`picker-item${s.id === current ? " on" : ""}${s.id.includes("_pumps") ? " sec" : ""}`}
                onClick={() => { onPick(s.id); setOpen(false); }}>
                <span className="pthumb" style={{ backgroundImage: s.drawing ? `url(${s.drawing.thumb})` : undefined }} />
                <span className="pmeta"><b>{l.title}</b><small>{l.sub} · {s.edges} lines</small></span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function App() {
  const s = useApp();
  const [sheets, setSheets] = useState<SheetEntry[]>([]);
  const [entry, setEntry] = useState<SheetEntry | null>(null);
  const [twin, setTwin] = useState<{ t: BuiltTwin; g: Graph } | null>(null);
  const [drag, setDrag] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  // phones: when a bottom sheet opens or closes the 3D view changes height; frame the plant (or the selected
  // part) again so it fills the visible area instead of staying sized for the full screen
  useEffect(() => {
    const host = document.querySelector(".stage");
    if (!host || !("ResizeObserver" in window)) return;
    let last = 0, timer = 0;
    const ro = new ResizeObserver(() => {
      const box = host.querySelector(":scope > div:has(> div > canvas)") as HTMLElement | null;
      const h = box?.clientHeight ?? 0;
      if (!h || window.innerWidth > 640 || (last && Math.abs(h - last) / last < 0.2)) { if (h) last = h; return; }
      last = h;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => { const st = useApp.getState(); if (st.selected) st.focus(); else st.fit(); }, 420);
    });
    const watch = () => host.querySelectorAll(":scope > div:has(> div > canvas)").forEach((el) => ro.observe(el));
    watch();
    const mo = new MutationObserver(watch);
    mo.observe(host, { childList: true });
    return () => { ro.disconnect(); mo.disconnect(); window.clearTimeout(timer); };
  }, []);
  const ar = s.lang === "ar";
  const [mouse, setMouse] = useState<[number, number]>([0, 0]);
  const fileInput = useRef<HTMLInputElement>(null);
  const [upload, setUpload] = useState<string | null>(null);
  const names = useMemo(() => {
    const m = s.graph ? nameIndex(s.graph) : new Map();
    (window as unknown as Record<string, unknown>).__names = [...m.entries()];
    return m;
  }, [s.graph]);

  // each sheet change gets a token: a slower earlier load finishing late must not overwrite the
  // current sheet (graph, twin, status-bar counts)
  const loadSeq = useRef(0);
  const load = useCallback(async (src: GraphSource) => {
    const seq = ++loadSeq.current;
    useApp.getState().set({ status: "loading", message: null, selected: null, isolated: null, crArea: null, hovered: null, valve: {}, pump: {},
      graph: null, uploadName: src.kind === "upload" ? src.file.name : null, reviewOpen: false, reviewOnly: null });
    setTwin(null);
    try {
      const g = await loadGraph(src);
      if (seq !== loadSeq.current) return;
      setEntry(g.entry);
      useApp.getState().set({ graph: g.graph, sheetId: g.id, status: "ready", drawing: g.entry?.drawing ?? null });
      const t = await buildTwin(g.graph);
      if (seq !== loadSeq.current) return;
      setTwin({ t, g: g.graph });
    } catch (e) {
      if (seq !== loadSeq.current) return;
      if (e instanceof VisionNotConnectedError) useApp.getState().set({ status: "vision", graph: null, sheetId: null, message: e.sha256 });
      else useApp.getState().set({ status: "error", message: String(e) });
    }
  }, []);

  const [pending, setPending] = useState<Upload | null>(null);
  const [failed, setFailed] = useState<Upload | null>(null);
  /** An upload from the history: a known sheet opens its twin, a recognised drawing opens its predicted graph,
   *  one still being read shows progress (and is checked again until the models finish). */
  const openUpload = useCallback((u: Upload) => {
    setUpload(u.id);
    if (u.status === "ready" && u.sheet_id) {
      void load(u.sheet_id === u.id ? { kind: "recognised", upload: u } : { kind: "sheet", id: u.sheet_id });
      return;
    }
    ++loadSeq.current;
    setTwin(null);
    useApp.getState().set({ status: "vision", graph: null, sheetId: null, uploadName: u.name, message: u.sha256, selected: null, reviewOpen: false });
    setPending(u.status === "processing" ? u : null);
    setFailed(u.status === "failed" ? u : null);
  }, [load]);

  // a drawing being read by the models: ask the server every few seconds, open it when it is ready
  useEffect(() => {
    if (!pending) return;
    const t = window.setInterval(async () => {
      try {
        const u = await getUpload(pending.id);
        if (u.status === "processing") return;
        setPending(null);
        uploadsChanged();
        if (upload === u.id) openUpload(u);
      } catch { /* server busy or restarting: try again next tick */ }
    }, 5000);
    return () => window.clearInterval(t);
  }, [pending, upload, openUpload]);

  // a recognised drawing opens before its text is read (tags, sizes): check every 10 s and reload it with the text
  const textPending = !!s.graph?.recognition && !s.graph.recognition.text && !!upload && s.sheetId === upload;
  useEffect(() => {
    if (!textPending || !upload) return;
    const t = window.setInterval(async () => {
      try {
        const g = (await agentGraph(upload)) as Graph | null;
        if (!g?.recognition?.text) return;
        window.clearInterval(t);
        const u = await getUpload(upload);
        if (useApp.getState().sheetId === upload) void load({ kind: "recognised", upload: u });
      } catch { /* try again next tick */ }
    }, 10000);
    return () => window.clearInterval(t);
  }, [textPending, upload, load]);

  /** New file: stored on the agent server (history); if the server is down, the old in-browser match is used. */
  const onFile = useCallback(async (file: File) => {
    try {
      const u = await sendUpload(file);
      uploadsChanged();
      openUpload(u);
    } catch (e) {
      setUpload(null);
      if (e instanceof TypeError) void load({ kind: "upload", file });
      else useApp.getState().set({ status: "error", graph: null, message: (e as Error).message });
    }
  }, [load, openUpload]);

  /** "Try the demo": the sample drawing goes up like any upload; the server already has its reading, so the
   *  twin opens at once and this visitor gets their own copy. */
  const tryDemo = useCallback(async () => {
    try {
      const r = await fetch(DEMO_URL);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      await onFile(new File([await r.blob()], DEMO_NAME, { type: "image/png" }));
    } catch (e) {
      useApp.getState().set({ status: "error", graph: null, message: (e as Error).message });
    }
  }, [onFile]);

  useEffect(() => { document.documentElement.dataset.theme = s.theme; }, [s.theme]);
  // no theme picked: follow the device when it switches between light and dark
  useEffect(() => {
    const m = window.matchMedia?.("(prefers-color-scheme: light)");
    if (!m) return;
    const on = (e: MediaQueryListEvent) => {
      if (!localStorage.getItem("cst-theme10")) useApp.setState({ theme: e.matches ? "light" : "dark" });
    };
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);

  // the graph was replaced in place (Review-mode fix or undo): rebuild the twin, keep the old one on screen
  // until the new one is ready, and keep the camera where it is
  // Review mode "Read as" preview: the same graph with the chosen type, never saved until Confirm
  const viewGraph = useMemo(() => {
    const g = s.graph, p = s.reviewPreview;
    if (!g || !p) return g;
    return { ...g, nodes: g.nodes.map((n) => {
      if (n.id !== p.nodeId) return n;
      const k = splitKind(p.subtype, n.type);        // "valve:check" also previews the new kind
      return { ...n, type: k.type, subtype: { ...(n.subtype ?? { source: "engineer" }), value: k.subtype } };
    }) } as Graph;
  }, [s.graph, s.reviewPreview]);
  const lastPreview = useRef<string | null>(null);
  useEffect(() => {
    const g = viewGraph;
    if (!g || !twin || twin.g === g || s.status !== "ready") return;
    let live = true;
    // a changed preview swaps the part with a short fade; saving (Confirm) or Undo rebuilds without one
    const p = s.reviewPreview;
    const pk = p ? `${p.nodeId}:${p.subtype}` : null;
    const swapId = pk !== lastPreview.current ? (p?.nodeId ?? lastPreview.current?.split(":")[0] ?? null) : null;
    const saved = !p && s.graph === g;
    lastPreview.current = pk;
    void Promise.all([buildTwin(g), swapId && !saved ? swapOut(swapId) : Promise.resolve()]).then(([t]) => {
      if (!live || (useApp.getState().graph !== g && viewGraphNow() !== g)) return;
      keepCamera.add(t.layout);
      setTwin({ t, g });
    });
    return () => { live = false; };
  }, [viewGraph]); // eslint-disable-line react-hooks/exhaustive-deps
  const viewGraphRef = useRef(viewGraph);
  viewGraphRef.current = viewGraph;
  const viewGraphNow = () => viewGraphRef.current;

  // confidence thresholds from the agent (agent/data/triggers.yaml)
  useEffect(() => { void agentHealth().then((h) => { if (h?.thresholds) useApp.getState().set({ thresholds: h.thresholds }); }); }, []);

  useEffect(() => {
    loadSheetIndex().then(setSheets);
    const th = params.get("theme");
    if (th === "light" || th === "dark") useApp.getState().set({ theme: th });
    if (params.get("labels") === "1") useApp.getState().set({ labels: true });
    if (params.get("tree") === "1") useApp.getState().set({ treeOpen: true });
    const fx = import.meta.env.DEV ? FIXTURES[params.get("fixture") ?? ""] : undefined;
    // the site starts empty: an engineer uploads a drawing; OPEN100 sheets stay in the picker as a backup
    const start = params.get("sheet");
    if (!fx && !start && params.get("demo") === "1") {
      history.replaceState(null, "", location.pathname);   // a reload does not upload the demo again
      void tryDemo();
      return;
    }
    if (!fx && !start) return;
    load(fx ? { kind: "agent", ...fx } : { kind: "sheet", id: start! }).then(() => {
      const st = useApp.getState();
      params.get("closed")?.split(",").forEach((id) => st.toggleValve(id));
      const sel = params.get("sel");
      if (sel) {
        const [kind, id] = sel.split(":");
        if (params.get("nofly") === "1") st.set({ flyOnSelect: false });
        st.select({ kind: kind as "node" | "edge", id });
        st.set({ flyOnSelect: true });
      }
      if (params.get("drawing") === "1") st.set({ drawingOpen: true });
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // phone: drag the bar on top of an open sheet to share the screen between the 3D and the panel (28%-85%)
  useEffect(() => {
    const SHEETS = ".props.open, .castor-panel.open, .tree.open, .review-card.open";
    const root = document.documentElement;
    let drag: { y: number; h: number } | null = null;
    const down = (e: PointerEvent) => {
      if (window.innerWidth > 640) return;
      const el = (e.target as HTMLElement | null)?.closest?.(SHEETS) as HTMLElement | null;
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (e.clientY - r.top > 30) return;              // only the bar at the top
      drag = { y: e.clientY, h: r.height };
      e.preventDefault();
    };
    const move = (e: PointerEvent) => {
      if (!drag) return;
      const h = Math.min(window.innerHeight * 0.85, Math.max(window.innerHeight * 0.28, drag.h + drag.y - e.clientY));
      root.style.setProperty("--sheet-h", `${Math.round(h)}px`);
    };
    const up = () => { drag = null; };
    const noScroll = (e: TouchEvent) => { if (drag) e.preventDefault(); };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    window.addEventListener("touchmove", noScroll, { passive: false });
    return () => {
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      window.removeEventListener("touchmove", noScroll);
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT" || (e.target as HTMLElement).tagName === "TEXTAREA") { if (e.key === "Escape") (e.target as HTMLElement).blur(); return; }
      const st = useApp.getState();
      if (e.key === "Escape") st.reset();
      else if (e.key === "f" || e.key === "F") (st.selected ? st.focus() : st.canGoBack ? st.back() : st.fit());
      else if (e.key === "l" || e.key === "L") st.set({ labels: !st.labels });
      else if (e.key === "t" || e.key === "T") st.set({ theme: st.theme === "dark" ? "light" : "dark" });
      else if (e.key === "m" || e.key === "M") st.set({ treeOpen: !st.treeOpen });
      else if (e.key === "c" || e.key === "C") st.set({ confidence: !st.confidence });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const screenshot = () => {
    const c = document.querySelector<HTMLCanvasElement>(".stage canvas");
    if (!c) return;
    const a = document.createElement("a");
    a.href = c.toDataURL("image/png");
    a.download = `castoro_${s.sheetId ?? "twin"}_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.png`;
    a.click();
  };

  const hovered = s.hovered;
  const hoverText = useMemo(() => {
    if (!hovered || !s.graph) return null;
    if (hovered.kind === "node") {
      const n = s.graph.nodes.find((x) => x.id === hovered.id);
      if (!n) return null;
      const info = names.get(n.id);
      const type = baseName(n);
      return { title: info?.full ?? type, sub: info?.tagged ? type.toLowerCase() : typeTitle(n.type).toLowerCase() };
    }
    const e = s.graph.edges.find((x) => x.id === hovered.id);
    return e ? { title: e.line_no?.value ?? "Pipe", sub: `NPS ${e.props.nps?.value ?? "?"}″ · ${e.props.role?.value === "instrument_tap" ? "instrument tap" : e.kind}` } : null;
  }, [hovered, s.graph, names]);

  const sel = s.selected && s.graph ? (s.selected.kind === "node" ? names.get(s.selected.id)?.full : s.graph.edges.find((e) => e.id === s.selected!.id)?.line_no?.value ?? "pipe") : null;
  const stats = twin?.t.layout.stats;

  return (
    <div className={`app${drag ? " is-drag" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }}
      onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) void onFile(f); }}>
      <header className="top">
        <a className="brand" href="/site/index.html" title="Castoro"><img className="brand-logo" src={castoroLogo} alt="Castoro" /><span className="bar" /><span className="brand-sub">{s.lang === "ar" ? "التوأم الرقمي" : "Digital twin"}</span></a>
        <span className="vsep" />
        {/* the OPEN100 reference sheets are off the public site; ?sheets=1 shows the picker for development */}
        {SHOW_SHEETS && <SheetPicker sheets={sheets} current={s.sheetId} onPick={(id) => { setUpload(null); void load({ kind: "sheet", id }); }} />}
        <button className="btn-ghost" onClick={() => fileInput.current?.click()} title="Upload a P&ID (or drop it anywhere)">
          <Icon name="upload" size={16} /><span>Upload</span>
        </button>
        <input ref={fileInput} type="file" accept="image/*,.pdf" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void onFile(f); e.target.value = ""; }} />
        <MyDrawings current={upload} onOpen={openUpload} />
        <div className="top-actions">
          <IconButton icon="fit" label="Fit view" kbd="F" onClick={() => s.fit()} />
          <IconButton icon="labels" label="Labels" kbd="L" on={s.labels} onClick={() => s.set({ labels: !s.labels })} />
          <IconButton icon="confidence" label="Confidence" kbd="C" on={s.confidence} onClick={() => s.set({ confidence: !s.confidence })} />
          <IconButton icon="camera" label="Screenshot" onClick={screenshot} />
          <div className="pop-wrap">
            <IconButton icon="info" label="Sheet info" on={s.infoOpen} onClick={() => s.set({ infoOpen: !s.infoOpen })} />
            {s.infoOpen && s.graph && (
              <div className="popover info-pop">
                <div className="pop-h"><b>{entry?.drawing?.sheet_id ?? s.sheetId}</b><small>{s.graph.recognition ? "Read by the models (YOLO, U-Net, OCR) · confidence on every item" : "PID2Graph OPEN100 · CC BY-SA 4.0 · reference graph"}</small></div>
                <SheetSummary g={s.graph} />
              </div>
            )}
          </div>
          <span className="vsep" />
          <button type="button" className="lang-btn" onClick={() => s.set({ lang: s.lang === "ar" ? "en" : "ar" })}
            title={s.lang === "ar" ? "Switch to English" : "التبديل إلى العربية"} lang={s.lang === "ar" ? "en" : "ar"}>
            {s.lang === "ar" ? "English" : "عربي"}
          </button>
          <IconButton icon={s.theme === "dark" ? "sun" : "moon"} label={s.theme === "dark" ? "Light theme" : "Dark theme"} kbd="T" onClick={() => s.set({ theme: s.theme === "dark" ? "light" : "dark" })} />
          <button type="button" className="icon-btn m-menu" aria-label={ar ? "القائمة" : "Menu"} aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}>
            <Icon name="menu" />
          </button>
        </div>
      </header>
      {menuOpen && (
        <div className="m-sheet-back" onClick={() => setMenuOpen(false)}>
          <nav className="m-sheet" dir={ar ? "rtl" : "ltr"} lang={ar ? "ar" : "en"} onClick={(e) => e.stopPropagation()} aria-label={ar ? "القائمة" : "Menu"}>
            <div className="m-grip" />
            {s.graph && (<>
              <div className="m-group">{ar ? "العرض" : "View"}</div>
              <button className="m-item" onClick={() => { s.fit(); setMenuOpen(false); }}><Icon name="fit" /><span>{ar ? "ملاءمة العرض" : "Fit view"}</span></button>
              <button className={`m-item${s.labels ? " on" : ""}`} onClick={() => s.set({ labels: !s.labels })}><Icon name="labels" /><span>{ar ? "الأسماء على القطع" : "Labels"}</span><i className="m-sw" /></button>
              <button className={`m-item${s.confidence ? " on" : ""}`} onClick={() => s.set({ confidence: !s.confidence })}><Icon name="confidence" /><span>{ar ? "ثقة القراءة" : "Reading confidence"}</span><i className="m-sw" /></button>
              <button className="m-item" onClick={() => { setMenuOpen(false); screenshot(); }}><Icon name="camera" /><span>{ar ? "لقطة للعرض" : "Screenshot"}</span></button>
              <div className="m-group">{ar ? "عن الرسمة" : "This drawing"}</div>
              <div className="m-info"><SheetSummary g={s.graph} /></div>
            </>)}
            <div className="m-group">{ar ? "الإعدادات" : "Settings"}</div>
            <button className="m-item" onClick={() => s.set({ lang: ar ? "en" : "ar" })}><span className="m-glyph">{ar ? "En" : "ع"}</span><span>{ar ? "English" : "عربي"}</span></button>
            <button className="m-item" onClick={() => s.set({ theme: s.theme === "dark" ? "light" : "dark" })}><Icon name={s.theme === "dark" ? "sun" : "moon"} /><span>{s.theme === "dark" ? (ar ? "الوضع الفاتح" : "Light theme") : (ar ? "الوضع الداكن" : "Dark theme")}</span></button>
          </nav>
        </div>
      )}

      <main className="stage" onPointerMove={(e) => setMouse((e.target as HTMLElement).tagName === "CANVAS" ? [e.clientX, e.clientY] : [-1, -1])}>
        {s.status === "vision" ? (
          <div className="vision">
            <div className="vision-card">
              <svg viewBox="0 0 64 64" aria-hidden><rect x="10" y="8" width="44" height="48" rx="3" /><path d="M18 22 h28 M18 30 h20 M18 38 h24" /><circle cx="46" cy="46" r="11" className="v-dot" /><path d="M42 46 h8" className="v-dash" /></svg>
              {pending ? (<>
                <h2 dir="auto">{s.lang === "ar" ? "جاري قراءة الرسمة" : "Reading the drawing"}</h2>
                <p dir="auto"><b>{s.uploadName}</b>{s.lang === "ar"
                  ? ": النماذج تقرأ الرسمة الآن: الرموز ثم الخطوط ثم تتبع الأنابيب ثم النصوص. تفتح هنا تلقائياً لما تخلص."
                  : ": the models are reading the drawing now: symbols, lines, pipe tracing, then text. It opens here when done."}</p>
                <div className="spinner" />
              </>) : failed ? (<>
                <h2 dir="auto">{s.lang === "ar" ? "ما قدرنا نقرأ الرسمة" : "The drawing could not be read"}</h2>
                <p dir="auto"><b>{s.uploadName}</b>{failed.error === "models_not_connected"
                  ? (s.lang === "ar" ? ": نماذج القراءة غير مثبتة على هذا الخادم (recognition/README.md)." : ": the recognition models are not installed on this server (recognition/README.md).")
                  : (s.lang === "ar" ? ": توقفت القراءة بخطأ. التفاصيل في سجل الخادم؛ جرّب «إعادة المحاولة» في «رسوماتي»." : ": recognition stopped with an error. Details are in the server log; use Try again in My drawings.")}</p>
              </>) : (<>
                <h2>Vision models not connected yet</h2>
                <p dir="auto"><b>{s.uploadName}</b>{s.lang === "ar" ? ": خادم القراءة غير متاح الآن. جرّب بعد قليل." : ": the reading server is not available right now. Please try again in a moment."}</p>
              </>)}
              <code>sha256 {s.message?.slice(0, 16)}…</code>
            </div>
          </div>
        ) : s.status === "idle" && !s.graph ? (
          <div className="vision">
            <div className="vision-card">
              <svg viewBox="0 0 64 64" aria-hidden><rect x="10" y="8" width="44" height="48" rx="3" /><path d="M18 22 h28 M18 30 h20 M18 38 h24" /></svg>
              <h2 dir="auto">{s.lang === "ar" ? "لا توجد رسمة بعد" : "No drawing yet"}</h2>
              <p dir="auto">{s.lang === "ar"
                ? "ارفع رسمة P&ID (صورة أو PDF) أو اسحبها هنا. النماذج تقرأ الرموز والخطوط والنصوص وتبني التوأم الرقمي، ثم يراجع الوكيل التغييرات عليه."
                : "Upload a P&ID (image or PDF) or drop it here. The models read symbols, lines and text and build the digital twin; the agent then reviews changes on it."}</p>
              <div className="vision-actions">
                <button className="btn" onClick={() => void tryDemo()}>{s.lang === "ar" ? "جرّب رسمة الديمو" : "Try the demo drawing"}</button>
                <button className="btn btn-quiet" onClick={() => fileInput.current?.click()}>{s.lang === "ar" ? "ارفع رسمتك" : "Upload your own"}</button>
              </div>
            </div>
          </div>
        ) : s.status === "error" ? (
          <div className="vision"><div className="vision-card"><h2>Could not load</h2><p>{s.message}</p></div></div>
        ) : twin && s.graph ? (
          <>
            <Scene layout={twin.t.layout} lib={twin.t.lib} graph={twin.g} view={(params.get("view") as ViewPreset) ?? "overview"} theme={THEMES_3D[s.theme]} />
            <LabelLayer layout={twin.t.layout} graph={twin.g} />
          </>
        ) : (
          <div className="twin-loading"><div className="spinner" /><span>Assembling digital twin</span></div>
        )}

        {s.graph && <ModelTree />}
        {s.graph && <ReviewBar />}
        {s.graph && <ReviewPanel />}
        <Inspector />
        <Castor />

        {s.graph && entry?.drawing && !s.reviewOpen && (
          <div className="minimap">
            <div className="mm-h"><span>P&amp;ID</span><small>{entry.drawing.sheet_id}</small>
              <button className="icon-btn sm" onClick={() => s.set({ drawingOpen: true })} title="Enlarge"><Icon name="expand" size={14} /></button>
            </div>
            <div className="mm-body"><DrawingView entry={entry} mini /></div>
          </div>
        )}
        {s.drawingOpen && s.graph && (
          <div className="modal" onPointerDown={(e) => { if (e.target === e.currentTarget) s.set({ drawingOpen: false }); }}>
            <div className="modal-card">
              <div className="modal-h"><b>P&amp;ID</b><small>{entry?.drawing?.sheet_id} · selection is shared with the 3D view</small>
                <button className="icon-btn sm" onClick={() => s.set({ drawingOpen: false })} title="Close (Esc)"><Icon name="close" size={14} /></button>
              </div>
              <div className="modal-body"><DrawingView entry={entry} /></div>
            </div>
          </div>
        )}
        {s.canGoBack && !s.drawingOpen && (
          <button className="back-btn" onClick={() => s.back()} title="Back to the previous view (Esc / F)">
            <Icon name="fit" size={15} /><span>Back to overview</span><kbd>Esc</kbd>
          </button>
        )}
        {hoverText && !s.drawingOpen && mouse[0] >= 0 && (
          <div className="tooltip" style={{ left: mouse[0] + 14, top: mouse[1] + 16 }}><b>{hoverText.title}</b><span>{hoverText.sub}</span></div>
        )}
        {drag && <div className="dropzone"><Icon name="upload" size={28} /><b>Drop a P&amp;ID to load it</b><small>{s.lang === "ar" ? "صورة أو PDF" : "Image or PDF"}</small></div>}
      </main>

      <footer className="status">
        <span className="st-cell">m · NPS in</span>
        {s.graph && <span className="st-cell">{s.graph.nodes.length} items · {s.graph.edges.length} lines{stats ? ` · ${stats.supports} supports · ${stats.pipeLength.toFixed(1)} m pipe` : ""}</span>}
        <span className="st-cell sel">{sel ? <>Selected <b>{sel}</b></> : <span className="muted">Nothing selected</span>}</span>
        {s.isolated && <button className="st-cell chip-iso" onClick={() => s.set({ isolated: null })}>Isolated · show all</button>}
        <span className="st-grow" />
        <span className="st-cell kb"><kbd>Esc</kbd> back <kbd>F</kbd> fit <kbd>L</kbd> labels <kbd>C</kbd> confidence <kbd>M</kbd> tree</span>
        <span className="honesty" tabIndex={0}>
          <span className="dot" />
          <span><b>Schematic layout</b> — positions derived from the P&amp;ID, not a plot plan</span>
          <span className="honesty-pop">
            <span><em className="ok">Exact</em> connections · equipment types · line sizes</span>
            <span><em className="approx">Approximate</em> spacing · elevations · pipe routing · supports</span>
          </span>
        </span>
      </footer>
    </div>
  );
}
