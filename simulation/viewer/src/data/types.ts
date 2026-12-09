/** graph.json types (simulation/schema/graph.schema.json). Every property carries its source. */
export type Source = "drawing" | "ocr" | "model" | "datasheet" | "assumption" | "reference";

export interface Prop<T> {
  value: T;
  source: Source | string;
  unit?: string;
  method?: string;
  confidence?: number;
  note?: string;
}

export interface GPort {
  id: string;
  pos_px: [number, number];
  dir: [number, number];
  role?: Prop<string | null>;
}

export type NodeType =
  | "pump" | "valve" | "instrument" | "tank" | "vessel" | "heat_exchanger"
  | "equipment" | "inlet_outlet" | "junction" | "boundary" | "fitting";

export interface GNode {
  id: string;
  type: NodeType;
  subtype?: Prop<string | null>;
  tag?: Prop<string | null>;
  bbox_px: [number, number, number, number];
  ports: GPort[];
  state?: Prop<string | null>;
  props?: Record<string, Prop<unknown>>;
}

export interface GEdge {
  id: string;
  from: string;
  from_port: string;
  to: string;
  to_port: string;
  kind: "pipe" | "signal";
  line_no?: Prop<string | null>;
  props: {
    polyline_px?: Prop<[number, number][]>;
    nps?: Prop<number>;
    role?: Prop<string>;
    flow?: Prop<string>;
    schedule?: Prop<string>;
    [k: string]: Prop<unknown> | undefined;
  };
}

export interface Graph {
  schema_version: string;
  source: unknown;
  sheet: unknown;
  assumptions: (Prop<unknown> & { key: string })[];
  nodes: GNode[];
  edges: GEdge[];
  repairs: unknown[];
  recognition?: { text?: unknown; [k: string]: unknown };   // predicted graphs only (recognition/)
}

export interface AssetPort {
  pos_m: [number, number, number];
  dir: [number, number, number];
  nps: number | null;
}

export interface AssetEntry {
  type: string;
  subtype: string;
  url: string;
  ports: Record<string, AssetPort>;
  roles: Record<string, string[]>;
}

export interface AssetIndex {
  roles: string[];
  assets: Record<string, AssetEntry>;
}
