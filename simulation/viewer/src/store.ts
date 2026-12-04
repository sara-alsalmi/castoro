import { create } from "zustand";
import type { Graph } from "./data/types";

export type Theme = "dark" | "light";
export interface Sel { kind: "node" | "edge"; id: string }

export interface AppState {
  theme: Theme;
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
  labels: boolean;
  markings: boolean;            // service bands + flow labels on pipes
  human: boolean;               // 1.75 m scale figure
  valve: Record<string, "open" | "closed">;
  pump: Record<string, "running" | "stopped">;
  focusTick: number;
  resetTick: number;
  backTick: number;
  canGoBack: boolean;           // a fly-to saved the previous camera
  flyOnSelect: boolean;
  set: (p: Partial<AppState>) => void;
  /** fly: move the camera to the item (tree, labels, double-click); 3D single click only selects */
  select: (s: Sel | null, opts?: { fly?: boolean }) => void;
  hover: (s: Sel | null) => void;
  focus: () => void;
  reset: () => void;
  fit: () => void;
  back: () => void;
  toggleValve: (id: string) => void;
  togglePump: (id: string) => void;
}

const savedTheme = (localStorage.getItem("takween.theme") as Theme | null) ?? "dark";

export const useApp = create<AppState>((set, get) => ({
  theme: savedTheme,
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
  labels: false,
  markings: true,
  human: false,
  valve: {},
  pump: {},
  focusTick: 0,
  resetTick: 0,
  backTick: 0,
  canGoBack: false,
  flyOnSelect: true,
  set: (p) => {
    if (p.theme) localStorage.setItem("takween.theme", p.theme);
    set(p);
  },
  select: (s, opts) => {
    const fly = opts?.fly ?? get().flyOnSelect;
    set({ selected: s, focusTick: s && fly ? get().focusTick + 1 : get().focusTick });
  },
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
