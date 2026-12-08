import { create } from "zustand";
import type { Graph } from "./data/types";
import type { AreaResult, Decision } from "./agent/agent";
import type { SheetEntry } from "./data/loadGraph";
import { DEFAULT_THRESHOLDS, type Thresholds } from "./ui/confidence";
import { appLang, LANG_KEY, type Lang } from "./ui/lang";

export type Theme = "dark" | "light";
export interface Sel { kind: "node" | "edge"; id: string }

export interface AppState {
  theme: Theme;
  /** interface language of Castor and Review (top bar switch) */
  lang: Lang;
  treeOpen: boolean;
  drawingOpen: boolean;
  infoOpen: boolean;
  sheetId: string | null;
  graph: Graph | null;
  status: "idle" | "loading" | "ready" | "vision" | "error";
  message: string | null;
  uploadName: string | null;
  selected: Sel | null;
  hovered: Sel | null;
  isolated: string | null;          // node id isolated with its neighbours
  /** open change request in Castor: its affected area and changed items (3D highlight) */
  crArea: { cr: string; nodes: string[]; edges: string[]; changedNodes: string[]; changedEdges: string[]; results: AreaResult[] } | null;
  /** Before / After switch: the change request it compares, its two graphs once fetched, and which one is on screen */
  compareCr: string | null;
  compare: { cr: string; before: Graph; after: Graph } | null;
  compareShow: "before" | "after";
  /** the last decision (approved / rejected): the card over the twin; applied items get an amber outline */
  decision: (Decision & { lang: Lang }) | null;
  applied: { nodes: string[]; edges: string[] } | null;
  /** Castor is applying an approved change (working pose in his corner) */
  castorWorking: boolean;
  /** fly the camera to these items (approval sequence) */
  flyTo: { nodes: string[]; edges: string[]; tick: number } | null;
  /** open this change request's report in the Castor panel */
  reportReq: { cr: string; tick: number } | null;
  labels: boolean;
  valve: Record<string, "open" | "closed">;
  pump: Record<string, "running" | "stopped">;
  focusTick: number;
  resetTick: number;
  backTick: number;
  canGoBack: boolean;           // a fly-to saved the previous camera
  flyOnSelect: boolean;
  /** drawing of the sheet on screen (P&ID crops in Review mode) */
  drawing: SheetEntry["drawing"] | null;
  /** thin blue outlines on parts read with low confidence (Confidence toggle) */
  confidence: boolean;
  reviewOpen: boolean;
  /** Review mode limited to these items ("node:id" / "edge:id"), e.g. the ones Castor listed; null = all */
  reviewOnly: string[] | null;
  /** part on the Review card ("node:id" / "edge:id"): solid brown outline in 3D */
  reviewCurrent: string | null;
  /** "Read as" choice previewed in 3D before Confirm (not saved) */
  reviewPreview: { nodeId: string; subtype: string } | null;
  thresholds: Thresholds;
  set: (p: Partial<AppState>) => void;
  select: (s: Sel | null) => void;
  hover: (s: Sel | null) => void;
  focus: () => void;
  reset: () => void;
  fit: () => void;
  back: () => void;
  toggleValve: (id: string) => void;
  togglePump: (id: string) => void;
}

/** Shared with the Castoro site and sign-in pages, so the theme carries over between them. */
const THEME_KEY = "cst-theme10";
const savedTheme = ((localStorage.getItem(THEME_KEY) ?? localStorage.getItem("takween.theme")) as Theme | null) ?? "dark";

export const useApp = create<AppState>((set, get) => ({
  theme: savedTheme,
  lang: appLang(),
  treeOpen: false,
  drawingOpen: false,
  infoOpen: false,
  sheetId: null,
  graph: null,
  status: "idle",
  message: null,
  uploadName: null,
  selected: null,
  hovered: null,
  isolated: null,
  crArea: null,
  compareCr: null,
  compare: null,
  compareShow: "before",
  decision: null,
  applied: null,
  castorWorking: false,
  flyTo: null,
  reportReq: null,
  labels: false,
  valve: {},
  pump: {},
  focusTick: 0,
  resetTick: 0,
  backTick: 0,
  canGoBack: false,
  flyOnSelect: true,
  drawing: null,
  confidence: true,
  reviewOpen: false,
  reviewOnly: null,
  reviewCurrent: null,
  reviewPreview: null,
  thresholds: DEFAULT_THRESHOLDS,
  set: (p) => {
    if (p.theme) localStorage.setItem(THEME_KEY, p.theme);
    if (p.lang) localStorage.setItem(LANG_KEY, p.lang);
    set(p);
  },
  select: (s) => set({ selected: s, focusTick: s && get().flyOnSelect ? get().focusTick + 1 : get().focusTick }),
  hover: (s) => {
    const h = get().hovered;
    if (h?.id === s?.id && h?.kind === s?.kind) return;
    set({ hovered: s });
  },
  focus: () => set({ focusTick: get().focusTick + 1 }),
  reset: () => {
    const s = get();
    // Esc peels one layer at a time: overlays, then the selection, then back to the saved view
    if (s.drawingOpen || s.infoOpen) return set({ drawingOpen: false, infoOpen: false });
    if (s.reviewOpen) return set({ reviewOpen: false, reviewOnly: null, reviewCurrent: null, reviewPreview: null });
    if (s.selected || s.isolated) return set({ selected: null, isolated: null });
    if (s.canGoBack) return set({ backTick: s.backTick + 1 });
    set({ resetTick: s.resetTick + 1 });
  },
  back: () => set({ backTick: get().backTick + 1 }),
  fit: () => set({ resetTick: get().resetTick + 1 }),
  toggleValve: (id) => {
    const cur = get().valve[id] ?? (get().graph?.nodes.find((n) => n.id === id)?.state?.value === "closed" ? "closed" : "open");
    set({ valve: { ...get().valve, [id]: cur === "open" ? "closed" : "open" } });
  },
  togglePump: (id) => {
    const cur = get().pump[id] ?? (get().graph?.nodes.find((n) => n.id === id)?.state?.value === "stopped" ? "stopped" : "running");
    set({ pump: { ...get().pump, [id]: cur === "running" ? "stopped" : "running" } });
  },
}));

export const valveStateOf = (s: AppState, id: string) =>
  s.valve[id] ?? (s.graph?.nodes.find((n) => n.id === id)?.state?.value === "closed" ? "closed" : "open");
export const pumpStateOf = (s: AppState, id: string) =>
  s.pump[id] ?? (s.graph?.nodes.find((n) => n.id === id)?.state?.value === "stopped" ? "stopped" : "running");

if (import.meta.env.DEV) (window as unknown as Record<string, unknown>).__app = useApp;   // QA automation
