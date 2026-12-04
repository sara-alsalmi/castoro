import { create } from "zustand";
import type { Graph } from "./data/types";

export type Tab = "drawing" | "graph" | "twin";
export type Theme = "dark" | "light";
export interface Sel { kind: "node" | "edge"; id: string }

export interface AppState {
  theme: Theme;
  tab: Tab;
  sheetId: string | null;
  graph: Graph | null;
  status: "idle" | "loading" | "ready" | "vision" | "error";
  message: string | null;
  uploadName: string | null;
  selected: Sel | null;
  hovered: Sel | null;
  isolated: string | null;          // node id isolated with its neighbours
  labels: boolean;
  signals: boolean;
  valve: Record<string, "open" | "closed">;
  pump: Record<string, "running" | "stopped">;
  focusTick: number;
  resetTick: number;
  set: (p: Partial<AppState>) => void;
  select: (s: Sel | null) => void;
  hover: (s: Sel | null) => void;
  focus: () => void;
  reset: () => void;
  toggleValve: (id: string) => void;
  togglePump: (id: string) => void;
}

const savedTheme = (localStorage.getItem("takween.theme") as Theme | null) ?? "dark";

export const useApp = create<AppState>((set, get) => ({
  theme: savedTheme,
  tab: "twin",
  sheetId: null,
  graph: null,
  status: "idle",
  message: null,
  uploadName: null,
  selected: null,
  hovered: null,
  isolated: null,
  labels: true,
  signals: true,
  valve: {},
  pump: {},
  focusTick: 0,
  resetTick: 0,
  set: (p) => {
    if (p.theme) localStorage.setItem("takween.theme", p.theme);
    set(p);
  },
  select: (s) => set({ selected: s, focusTick: s ? get().focusTick + 1 : get().focusTick }),
  hover: (s) => {
    const h = get().hovered;
    if (h?.id === s?.id && h?.kind === s?.kind) return;
    set({ hovered: s });
  },
  focus: () => set({ focusTick: get().focusTick + 1 }),
  reset: () => set({ selected: null, isolated: null, resetTick: get().resetTick + 1 }),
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
