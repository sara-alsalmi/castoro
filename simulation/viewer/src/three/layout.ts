/**
 * graph.json -> 3D plant layout.
 *
 *  1. Equipment (pumps, tanks, ...) stands on the floor. Yaw (0/90/180/270) is chosen so the
 *     asset nozzles face the same way as the drawing ports; the first horizontal nozzle is put
 *     exactly on its drawing position (drawing px -> metres, SCALE m/px).
 *  2. Inline items (valves, tees, off-page markers) sit on their network's elevation:
 *     the height of the equipment nozzles they connect to (suction lines at nozzle height,
 *     discharge headers above the equipment after a riser).
 *  3. Straight drawing runs become straight 3D runs: items on one horizontal (vertical)
 *     drawing line share Z (X); a line that ends at an equipment nozzle takes the nozzle's
 *     real coordinate.
 *  4. Pipes run port-to-port, orthogonal, around equipment (A* on a Hanan grid with a turn
 *     penalty), with 1.5D long-radius elbows, weld-neck flanges at flanged ends and
 *     reducers where the nozzle size differs from the line size.
 *  5. Instruments with a tap are mounted on top of their pipe on a 1/2 in nipple.
 */
import { Box3, Matrix4, Quaternion, Vector3 } from "three";
import type { AssetEntry, AssetIndex, GEdge, GNode, Graph } from "../data/types";

export const SCALE = 0.015;              // m per drawing px (pump bank spacing ~2.9 m)
const LINE_NPS_DEFAULT = 6;
const ELBOW_R6 = 0.2286;                 // 1.5D long-radius elbow, NPS 6 (asset)
const FLANGE_LEN6 = 0.0921;              // weld-neck flange, mate face -> weld end (asset)
const GASKET = 0.0032;
const TURN_PENALTY = 1.5;                // m of pipe a bend is "worth" for the router
const CLEARANCE = 0.12;                  // pipe surface to equipment
const TAP_NIPPLE = 0.12;                 // pipe top -> instrument process connection
const UP = new Vector3(0, 1, 0);
export const PLINTH_H = 0.18;            // concrete plinth under pump / compressor skids
const PLINTH_MARGIN = 0.1;               // plinth larger than the baseplate all round
const KEEPOUT = 0.5;                     // motor / driver footprint + 0.5 m, full height (crane access)
const SUPPORT_SPACING = 3.5;             // max span between pipe supports (m)
const SUPPORT_FRAME_ABOVE = 1.2;         // pipe centre above this -> two-post frame
const DRIVER_PARTS = /^(motor|gearbox)/;
export const PAD_MARGIN = 1.5;
const GAP_FACTOR = Number(new URLSearchParams(globalThis.location?.search ?? "").get("gap") ?? 0.45);   // drawing gaps -> real gaps           // m of pad around the plant

// ASME B36.10 outside diameters (mm): visual scale of fittings vs the NPS 6 assets
const OD: Record<number, number> = {
  0.5: 21.3, 0.75: 26.7, 1: 33.4, 1.5: 48.3, 2: 60.3, 2.5: 73.0, 3: 88.9, 4: 114.3,
  5: 141.3, 6: 168.3, 8: 219.1, 10: 273.1, 12: 323.9, 14: 355.6, 16: 406.4, 20: 508, 24: 610,
};
export function npsScale(nps: number): number {
  const keys = Object.keys(OD).map(Number).sort((a, b) => a - b);
  const k = keys.reduce((best, x) => (Math.abs(x - nps) < Math.abs(best - nps) ? x : best), 6);
  return OD[k] / OD[6];
}

export type PlacementKind = "equipment" | "inline" | "instrument" | "fitting" | "pipe" | "marker";

export interface Placement {
  key: string;
  asset: string;
  kind: PlacementKind;
  matrix: Matrix4;
  nodeId?: string;
  edgeId?: string;
  fallback?: boolean;      // asset stands in for a type without its own model
  /** per-child overrides (pipe supports: post height, head position) */
  parts?: Record<string, { scaleY?: number; y?: number }>;
  /** pipe supports: the pipe centreline point and direction it was placed under (for verification) */
  support?: { pipe: Vector3; dir: Vector3; r: number; baseY?: number };
}

export interface LabelAnchor { nodeId: string; text: string; sub: string; pos: Vector3; kind: string }

export interface TwinLayout {
  placements: Placement[];
  bounds: Box3;
  nodeCentres: Record<string, Vector3>;
  nodeBoxes: Record<string, Box3>;
  edgeBoxes: Record<string, Box3>;
  plinths: Box3[];
  keepouts: Box3[];
  labels: LabelAnchor[];
  /** what was drawn for every graph edge (QA: connection audit) */
  /** nozzles added on an item for graph connections beyond its model's ports (world positions) */
  extraNozzles: { nodeId: string; port: string; pos: Vector3 }[];
  connections: { edgeId: string; kind: "run" | "tap"; from: string; fromPort: string; fromAssetPort: string | null; to: string; toPort: string; toAssetPort: string | null; start: Vector3; end: Vector3 }[];
  /** pairs of item models whose boxes intersect (must be empty) */
  overlaps: string[];
  /** runs that leave a nozzle against its outward direction (must be empty) */
  backtracks: string[];
  /** concrete pad: fitted to the content with PAD_MARGIN all round */
  pad: { cx: number; cz: number; w: number; d: number };
  stats: { nodes: number; pipes: number; elbows: number; flanges: number; reducers: number; tees: number; pipeLength: number; supports: number; unsupported: number; nozzleCarried: number };
  warnings: string[];
}

export interface AssetLib {
  index: AssetIndex;
  bounds: Record<string, Box3>;  // local bounds per asset
  parts: Record<string, Record<string, Box3>>;  // local bounds of named child nodes per asset
  floorParts?: Record<string, { name: string; y0: number; y1: number }[]>;  // floor-standing child nodes (legs, saddles, ladder): local y range
}

// ---------------------------------------------------------------- helpers
type V2 = [number, number];
const v3 = (a: number[]) => new Vector3(a[0], a[1], a[2]);
const planDir = (d: V2) => new Vector3(d[0], 0, d[1]).normalize();
const isVertical = (d: Vector3) => Math.abs(d.y) > 0.7;

function basis(x: Vector3, y: Vector3, pos: Vector3, scale: Vector3 = new Vector3(1, 1, 1)): Matrix4 {
  const z = new Vector3().crossVectors(x, y).normalize();
  const rot = new Matrix4().makeBasis(x.clone().normalize(), y.clone().normalize(), z);
  const q = new Quaternion().setFromRotationMatrix(rot);
  return new Matrix4().compose(pos, q, scale);
}

function perpendicularUp(d: Vector3): Vector3 {
  const ref = Math.abs(d.y) < 0.9 ? UP : new Vector3(1, 0, 0);
  return ref.clone().sub(d.clone().multiplyScalar(d.dot(ref))).normalize();
}

function simplify(poly: V2[]): V2[] {
  const out: V2[] = [];
  for (const p of poly) {
    if (out.length && Math.hypot(p[0] - out[out.length - 1][0], p[1] - out[out.length - 1][1]) < 0.5) continue;
    while (out.length >= 2) {
      const a = out[out.length - 2], b = out[out.length - 1];
      const cross = (b[0] - a[0]) * (p[1] - b[1]) - (b[1] - a[1]) * (p[0] - b[0]);
      if (Math.abs(cross) < 2 * Math.hypot(p[0] - a[0], p[1] - a[1])) out.pop(); else break;
    }
    out.push(p);
  }
  return out;
}

class UnionFind {
  private p = new Map<string, string>();
  find(a: string): string {
    if (!this.p.has(a)) this.p.set(a, a);
    let r = a;
    while (this.p.get(r) !== r) r = this.p.get(r)!;
    this.p.set(a, r);
    return r;
  }
  union(a: string, b: string) { this.p.set(this.find(a), this.find(b)); }
  keys() { return [...this.p.keys()]; }
}

function distToSeg2(p: Vector3, a: Vector3, b: Vector3): number {
  const ax = b.x - a.x, az = b.z - a.z;
  const L2 = ax * ax + az * az || 1e-9;
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * ax + (p.z - a.z) * az) / L2));
  return Math.hypot(p.x - (a.x + ax * t), p.z - (a.z + az * t));
}

// ---------------------------------------------------------------- asset choice
const EQUIPMENT = new Set(["pump", "tank", "vessel", "heat_exchanger", "equipment"]);
const FLANGED_TYPES = new Set(["valve", "pump", "compressor", "tank", "vessel", "column", "heat_exchanger"]);

export function assetFor(node: GNode, idx: AssetIndex): { asset: string; fallback: boolean } {
  const st = String(node.subtype?.value ?? "").toLowerCase();
  const has = (a: string) => a in idx.assets;
  const pick = (a: string, fb: string) => (has(a) ? { asset: a, fallback: false } : { asset: fb, fallback: true });
  switch (node.type) {
    case "pump":
      if (/compress/.test(st)) return pick("compressor_centrifugal", "centrifugal_pump_nps6");
      if (/pd|recip|plunger|positive|metering|piston/.test(st)) return pick("pd_pump_nps4", "centrifugal_pump_nps6");
      return pick("centrifugal_pump_nps6", "generic_equipment");
    case "valve": {
      if (/psv|relief|safety|prv/.test(st)) return pick("psv_nps3x4", "unknown_valve_nps6");
      const a = `${st}_valve_nps6`;
      return has(a) ? { asset: a, fallback: false } : { asset: "unknown_valve_nps6", fallback: !!st };
    }
    case "instrument":
      if (/flow_?meter/.test(st)) return pick("flow_meter_nps6", "pressure_transmitter");
      if (/gauge|^pi$/.test(st)) return pick("pressure_gauge", "pressure_transmitter");
      return { asset: "pressure_transmitter", fallback: !/pressure_transmitter|pit|pt/.test(st) };
    case "tank": return pick(/horiz/.test(st) ? "horizontal_tank" : "vertical_tank", "generic_equipment");
    case "vessel": return pick(/column|tower/.test(st) ? "column" : "vessel_drum", "generic_equipment");
    case "heat_exchanger": return pick("heat_exchanger", "generic_equipment");
    case "equipment":
      if (/column|tower/.test(st)) return pick("column", "generic_equipment");
      if (/strainer|filter/.test(st)) return pick("basket_strainer_nps6", "generic_equipment");
      return { asset: "generic_equipment", fallback: true };
    case "inlet_outlet":
    case "boundary": return pick("inlet_outlet_nps6", "flange_wn_nps6");
    case "junction": return pick("tee_nps6", "tee_nps6");
    // an orifice plate is held between a flange pair in the line
    case "fitting": return /orifice/.test(st) ? pick("flange_pair_nps6", "flange_pair_nps6") : { asset: "flange_pair_nps6", fallback: true };
  }
  return { asset: "generic_equipment", fallback: true };
}

// ---------------------------------------------------------------- router (Hanan grid A*)
interface Rect { x0: number; x1: number; z0: number; z1: number }
const HEAD: V2[] = [[1, 0], [0, 1], [-1, 0], [0, -1]];
function headingOf(d: Vector3): number {
  if (Math.abs(d.x) >= Math.abs(d.z)) return d.x >= 0 ? 0 : 2;
  return d.z >= 0 ? 1 : 3;
}

function planRoute(S: V2, hS: number | null, T: V2, hT: number | null, obs: Rect[], minRun = 0, bendAtS = false, bendAtT = false): V2[] | null {
  const uniq = (a: number[]) => [...new Set(a.map((v) => Math.round(v * 1e4) / 1e4))].sort((p, q) => p - q);
  // extra lines 1.5 x minRun around both ends let the router approach a nozzle from any side
  const m = Math.max(minRun * 1.5, 0.3);
  const xs = uniq([S[0], T[0], (S[0] + T[0]) / 2, S[0] - m, S[0] + m, T[0] - m, T[0] + m, ...obs.flatMap((o) => [o.x0, o.x1])]);
  const zs = uniq([S[1], T[1], (S[1] + T[1]) / 2, S[1] - m, S[1] + m, T[1] - m, T[1] + m, ...obs.flatMap((o) => [o.z0, o.z1])]);
  const ix = (v: number) => xs.indexOf(Math.round(v * 1e4) / 1e4);
  const iz = (v: number) => zs.indexOf(Math.round(v * 1e4) / 1e4);
  const inside = (x: number, z: number) => obs.some((o) => x > o.x0 + 1e-6 && x < o.x1 - 1e-6 && z > o.z0 + 1e-6 && z < o.z1 - 1e-6);
  const crosses = (x0: number, z0: number, x1: number, z1: number) =>
    obs.some((o) => {
      if (z0 === z1) return z0 > o.z0 + 1e-6 && z0 < o.z1 - 1e-6 && Math.max(x0, x1) > o.x0 + 1e-6 && Math.min(x0, x1) < o.x1 - 1e-6;
      return x0 > o.x0 + 1e-6 && x0 < o.x1 - 1e-6 && Math.max(z0, z1) > o.z0 + 1e-6 && Math.min(z0, z1) < o.z1 - 1e-6;
    });
  const nx = xs.length, nz = zs.length;
  // state = (cell, heading, may-bend flag): a cheaper arrival that may not bend yet must not prune one that may
  const key = (i: number, j: number, h: number, ok = 1) => ((i * nz + j) * 4 + h) * 2 + ok;
  const si = ix(S[0]), sj = iz(S[1]), ti = ix(T[0]), tj = iz(T[1]);
  const dist = new Map<number, number>();
  const prev = new Map<number, number>();
  const run = new Map<number, number>();      // straight length since the last bend (>= minRun before bending again)
  const open: { k: number; f: number; g: number }[] = [];
  const h0 = (i: number, j: number) => Math.abs(xs[i] - xs[ti]) + Math.abs(zs[j] - zs[tj]);
  for (const h of hS === null ? [0, 1, 2, 3] : [hS]) {
    const k = key(si, sj, h, bendAtS && hS === null ? (minRun <= 0 ? 1 : 0) : 1);
    dist.set(k, 0);
    run.set(k, bendAtS && hS === null ? 0 : Infinity);
    open.push({ k, f: h0(si, sj), g: 0 });
  }
  while (open.length) {
    open.sort((a, b) => b.f - a.f);
    const { k, g } = open.pop()!;
    if (g > (dist.get(k) ?? Infinity)) continue;
    const k4 = k >> 1, h = k4 % 4, cell = (k4 - h) / 4, i = Math.floor(cell / nz), j = cell % nz;
    if (i === ti && j === tj && (hT === null || h === hT) && (!bendAtT || (run.get(k) ?? 0) >= minRun - 1e-6)) {
      const path: V2[] = [];
      let c: number | undefined = k;
      while (c !== undefined) {
        const c4 = c >> 1, cc = (c4 - (c4 % 4)) / 4;
        path.push([xs[Math.floor(cc / nz)], zs[cc % nz]]);
        c = prev.get(c);
      }
      path.reverse();
      return path;
    }
    for (let d = 0; d < 4; d++) {
      if (d === (h + 2) % 4) continue;
      const ni = i + Math.sign(HEAD[d][0]), nj = j + Math.sign(HEAD[d][1]);
      if (ni < 0 || nj < 0 || ni >= nx || nj >= nz) continue;
      if (inside(xs[ni], zs[nj]) && !(ni === ti && nj === tj)) continue;
      if (crosses(xs[i], zs[j], xs[ni], zs[nj])) continue;
      const step = Math.abs(xs[ni] - xs[i]) + Math.abs(zs[nj] - zs[j]);
      if (d !== h && (run.get(k) ?? 0) < minRun - 1e-6) continue;      // bends too close for two elbows
      const ng = g + step + (d !== h ? TURN_PENALTY : 0);
      const nrun = d === h ? (run.get(k) ?? 0) + step : step;
      const nk = key(ni, nj, d, nrun >= minRun - 1e-6 ? 1 : 0);
      if (ng < (dist.get(nk) ?? Infinity)) {
        dist.set(nk, ng);
        prev.set(nk, k);
        run.set(nk, nrun);
        open.push({ k: nk, g: ng, f: ng + h0(ni, nj) });
      }
    }
  }
  return null;
}

// ---------------------------------------------------------------- main
interface End { pos: Vector3; dir: Vector3; owner: string; }
interface NodeState {
  node: GNode;
  asset: string | null;          // null: tap point / pass-through junction (no model)
  fallback: boolean;
  kind: "equipment" | "inline" | "tap_instrument" | "tap_point" | "corner";
  matrix?: Matrix4;
  portMap: Record<string, string>;      // graph port id -> asset port name
  centre?: Vector3;
}

export function buildLayout(graph: Graph, lib: AssetLib): TwinLayout {
  const { index } = lib;
  const warnings: string[] = [];
  const placements: Placement[] = [];
  const stats = { nodes: 0, pipes: 0, elbows: 0, flanges: 0, reducers: 0, tees: 0, pipeLength: 0, supports: 0, unsupported: 0, nozzleCarried: 0 };
  const plinths: Box3[] = [];
  const backtracks: string[] = [];
  const keepouts: Box3[] = [];
  const lineNpsDefault = Number(graph.assumptions?.find((a) => a.key === "pipe_nps")?.value ?? LINE_NPS_DEFAULT);

  // drawing frame: px -> metres through a monotone map per axis (set by the compaction below;
  // until then the plain drawing scale)
  const allPx = graph.nodes.flatMap((n) => [[n.bbox_px[0], n.bbox_px[1]], [n.bbox_px[2], n.bbox_px[3]]]);
  const cx = (Math.min(...allPx.map((p) => p[0])) + Math.max(...allPx.map((p) => p[0]))) / 2;
  const cy = (Math.min(...allPx.map((p) => p[1])) + Math.max(...allPx.map((p) => p[1]))) / 2;
  let mapX: (px: number) => number = (px) => (px - cx) * SCALE;
  let mapZ: (px: number) => number = (px) => (px - cy) * SCALE;
  const W = (p: V2): V2 => [mapX(p[0]), mapZ(p[1])];

  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const pipeEdges = graph.edges.filter((e) => e.kind === "pipe");
  const edgeNps = (e: GEdge) => Number(e.props.nps?.value ?? lineNpsDefault);
  const isTapEdge = (e: GEdge) => e.props.role?.value === "instrument_tap";
  const portOf = (n: GNode, pid: string) => n.ports.find((p) => p.id === pid)!;
  const edgesAt = (id: string) => pipeEdges.filter((e) => e.from === id || e.to === id);
  const drawingCentre = (n: GNode): V2 => {
    if (!n.ports.length) return [(n.bbox_px[0] + n.bbox_px[2]) / 2, (n.bbox_px[1] + n.bbox_px[3]) / 2];
    return [n.ports.reduce((s, p) => s + p.pos_px[0], 0) / n.ports.length, n.ports.reduce((s, p) => s + p.pos_px[1], 0) / n.ports.length];
  };

  // ---- classify
  const st = new Map<string, NodeState>();
  for (const n of graph.nodes) {
    const { asset, fallback } = assetFor(n, index);
    let kind: NodeState["kind"] = EQUIPMENT.has(n.type) ? "equipment" : "inline";
    let a: string | null = asset;
    if (n.type === "instrument" && !/flow_?meter/.test(String(n.subtype?.value ?? ""))) kind = "tap_instrument";
    if (n.type === "junction") {
      const tapPorts = n.ports.filter((p) => p.role?.value === "tap");
      const others = n.ports.filter((p) => p.role?.value !== "tap");
      const opposite = others.length === 2 && planDir(others[0].dir).dot(planDir(others[1].dir)) < -0.9;
      if (others.length === 2 && opposite) { kind = "tap_point"; a = null; }
      else if (others.length === 2 && tapPorts.length === 0) kind = "corner", a = "elbow_90_nps6";
      else if (others.length === 2) { kind = "tap_point"; a = null; }
      // a process line that ends where instruments are tapped: the pipe end is closed by a blind flange
      else if (others.length === 1) a = "flange_pair_nps6";
      // no process line left at all (lines missing from the drawing): nothing to draw here
      else if (others.length === 0) { kind = "tap_point"; a = null; }
    }
    st.set(n.id, { node: n, asset: a, fallback, kind, portMap: {} });
  }

  const assetPortWorld = (s: NodeState, name: string): End => {
    const p = index.assets[s.asset!].ports[name];
    const pos = v3(p.pos_m).applyMatrix4(s.matrix!);
    const dir = v3(p.dir).transformDirection(s.matrix!);
    return { pos, dir, owner: s.node.id };
  };

  function matchPorts(s: NodeState, entry: AssetEntry, dirWorld: (name: string) => Vector3, useRoles: boolean) {
    const used = new Set<string>();
    const map: Record<string, string> = {};
    // in-line items: ports whose role the model knows go first, so they get the model port made for
    // that role (equipment keeps the committed order, which its yaw search was tuned on)
    const known = (gp: GNode["ports"][number]) => (s.kind !== "equipment" && entry.roles[String(gp.role?.value ?? "")]?.length ? 0 : gp.role?.value ? 1 : 2);
    const ports = [...s.node.ports].sort((a, b) => known(a) - known(b));
    for (const gp of ports) {
      const role = String(gp.role?.value ?? "");
      const want = planDir(gp.dir);
      let best: string | null = null;
      if (useRoles && role && entry.roles[role]) best = entry.roles[role].find((n) => !used.has(n)) ?? null;
      if (!best) {
        let score = -Infinity;
        for (const name of Object.keys(entry.ports)) {
          if (used.has(name)) continue;
          const sc = dirWorld(name).dot(want);
          if (sc > score) { score = sc; best = name; }
        }
      }
      if (best) { used.add(best); map[gp.id] = best; }
    }
    return map;
  }

  // ---- 1. equipment on the floor
  const yawOf = new Map<string, number>();
  for (const s of st.values()) {
    if (s.kind !== "equipment") continue;
    const entry = index.assets[s.asset!];
    let bestYaw = 0, bestScore = -Infinity, bestMap: Record<string, string> = {};
    for (const yaw of [0, Math.PI / 2, Math.PI, -Math.PI / 2]) {
      const q = new Quaternion().setFromAxisAngle(UP, yaw);
      const dw = (name: string) => v3(entry.ports[name].dir).applyQuaternion(q);
      const map = matchPorts(s, entry, dw, true);
      let score = 0;
      for (const gp of s.node.ports) {
        const name = map[gp.id];
        if (!name) continue;
        const d = dw(name);
        if (!isVertical(d)) score += d.dot(planDir(gp.dir));
      }
      if (score > bestScore + 1e-6) { bestScore = score; bestYaw = yaw; bestMap = map; }
    }
    yawOf.set(s.node.id, bestYaw);
    s.portMap = bestMap;
  }

  // ---- 1b. compaction: P&IDs spread items for readability, not real distance. Keep the drawing's
  // arrangement (order along each axis, aligned items stay aligned) and shrink the empty gaps so
  // neighbours sit at realistic clearances (equipment 1.5 m + driver keep-out, inline items 0.5 m).
  const anchorOf = (s: NodeState) => {
    const entry = index.assets[s.asset!];
    return s.node.ports.find((gp) => s.portMap[gp.id] && !isVertical(v3(entry.ports[s.portMap[gp.id]].dir)));
  };
  {
    interface Item { id: string; ref: V2; lo: V2; hi: V2; klo: V2; khi: V2; eq: boolean }
    const items: Item[] = [];
    for (const s of st.values()) {
      if (s.kind === "tap_instrument") continue;
      const n = s.node;
      if (s.kind === "equipment") {
        const q = new Quaternion().setFromAxisAngle(UP, yawOf.get(n.id)!);
        const m = new Matrix4().makeRotationFromQuaternion(q);
        const fp = lib.bounds[s.asset!].clone().applyMatrix4(m).expandByVector(new Vector3(PLINTH_MARGIN, 0, PLINTH_MARGIN));
        const kp = fp.clone();          // + driver keep-out (maintenance / crane access)
        const parts = lib.parts[s.asset!] ?? {};
        for (const [nm, b] of Object.entries(parts)) if (DRIVER_PARTS.test(nm)) kp.union(b.clone().applyMatrix4(m).expandByVector(new Vector3(KEEPOUT, 0, KEEPOUT)));
        const a = anchorOf(s);
        let ref: V2, o: Vector3;
        if (a) { ref = a.pos_px; o = v3(index.assets[s.asset!].ports[s.portMap[a.id]].pos_m).applyQuaternion(q); }
        else { const b = n.bbox_px; ref = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; o = lib.bounds[s.asset!].getCenter(new Vector3()).applyQuaternion(q); }
        // stand-in boxes for small unidentified symbols are spaced like inline items
        items.push({ id: n.id, ref, lo: [fp.min.x - o.x, fp.min.z - o.z], hi: [fp.max.x - o.x, fp.max.z - o.z],
          klo: [kp.min.x - o.x, kp.min.z - o.z], khi: [kp.max.x - o.x, kp.max.z - o.z], eq: !s.fallback });
      } else {
        let h = 0.15;     // tap point / pass-through junction
        if (s.asset) { const b = lib.bounds[s.asset]; h = Math.max(0.2, ...[b.min.x, b.max.x, b.min.z, b.max.z].map(Math.abs)); }
        items.push({ id: n.id, ref: drawingCentre(n), lo: [-h, -h], hi: [h, h], klo: [-h, -h], khi: [h, h], eq: false });
      }
    }
    const clr = (a: Item, b: Item) => (a.eq && b.eq ? 1.5 : a.eq || b.eq ? 0.6 : 0.35);
    // every pair keeps its clearance along ONE axis: the one along which the drawing separates
    // them most (relative to the clearance needed there) - like a 2-D compaction
    const sepAxis = new Map<string, 0 | 1>();
    // clearance i -> j (j after i on the axis): footprints + clearance, keep-outs must not overlap
    const gapOf = (i: Item, j: Item, ax: 0 | 1) => Math.max(i.hi[ax] - j.lo[ax] + clr(i, j), i.khi[ax] - j.klo[ax]);
    const need = (i: Item, j: Item, ax: 0 | 1) => (j.ref[ax] >= i.ref[ax] ? gapOf(i, j, ax) : gapOf(j, i, ax));
    for (let a = 0; a < items.length; a++) for (let b = a + 1; b < items.length; b++) {
      const i = items[a], j = items[b];
      const r0 = (Math.abs(j.ref[0] - i.ref[0]) * SCALE) / need(i, j, 0), r1 = (Math.abs(j.ref[1] - i.ref[1]) * SCALE) / need(i, j, 1);
      sepAxis.set(`${i.id}|${j.id}`, r0 >= r1 ? 0 : 1);
      sepAxis.set(`${j.id}|${i.id}`, r0 >= r1 ? 0 : 1);
    }
    const TOL = 4;   // px: items closer than this on an axis are aligned on the drawing
    const solveAxis = (ax: 0 | 1): ((px: number) => number) => {
      const sorted = [...items].sort((a, b) => a.ref[ax] - b.ref[ax]);
      // clusters of aligned items
      const reps: number[] = [];
      const cl = new Map<Item, number>();
      let members: number[] = [];
      for (const it of sorted) {
        if (members.length && it.ref[ax] - members[members.length - 1] > TOL) { reps.push(members.reduce((x, y) => x + y, 0) / members.length); members = []; }
        members.push(it.ref[ax]);
        cl.set(it, reps.length);
      }
      if (members.length) reps.push(members.reduce((x, y) => x + y, 0) / members.length);
      const P: number[] = reps.map(() => 0);
      const why: string[] = reps.map(() => "");
      for (let k = 1; k < reps.length; k++) {
        const orig = (reps[k] - reps[k - 1]) * SCALE;
        let p = P[k - 1] + Math.min(orig, Math.max(0.3, GAP_FACTOR * orig));   // shrink the gap; clearances below win
        for (const j of sorted) {
          if (cl.get(j) !== k) continue;
          for (const i of sorted) {
            const ci = cl.get(i)!;
            if (ci >= k) break;
            if (sepAxis.get(`${i.id}|${j.id}`) !== ax) continue;
            // equipment pairs get their real clearance (may open a gap the drawing squeezed);
            // pairs with an inline item only ever close up (the drawing spacing already fits)
            const full = gapOf(i, j, ax);
            // ...but footprints never overlap, even where the drawing symbols do
            const req = P[ci] + (i.eq && j.eq ? full : Math.max(Math.min(full, (j.ref[ax] - i.ref[ax]) * SCALE), i.hi[ax] - j.lo[ax] + 0.05));
            if (req > p) { p = req; why[k] = `${i.id}->${j.id} ${full.toFixed(2)} orig ${((reps[k] - reps[ci]) * SCALE).toFixed(2)}`; }
          }
        }
        P[k] = p;
      }
      if (import.meta.env?.DEV) {   // QA: which clearance set each step of the map
        const g = globalThis as unknown as { __compact?: Record<string, unknown> };
        (g.__compact ??= {})[ax ? "z" : "x"] = reps.map((r, k) => ({ px: Math.round(r), P: +P[k].toFixed(2), orig: +((r - reps[0]) * SCALE).toFixed(2), why: why[k] }));
      }
      const mid = (P[0] + P[P.length - 1]) / 2;
      const Q = P.map((p) => p - mid);
      return (px: number) => {
        if (!reps.length) return 0;
        if (px <= reps[0]) return Q[0] + (px - reps[0]) * SCALE;
        if (px >= reps[reps.length - 1]) return Q[Q.length - 1] + (px - reps[reps.length - 1]) * SCALE;
        let k = 1;
        while (reps[k] < px) k++;
        const t = (px - reps[k - 1]) / (reps[k] - reps[k - 1]);
        return Q[k - 1] + t * (Q[k] - Q[k - 1]);
      };
    };
    if (items.length && !/[?&]compact=0/.test(globalThis.location?.search ?? "")) {
      mapX = solveAxis(0);
      mapZ = solveAxis(1);
    }
  }

  for (const s of st.values()) {
    if (s.kind !== "equipment") continue;
    const entry = index.assets[s.asset!];
    const bestYaw = yawOf.get(s.node.id)!, bestMap = s.portMap;
    const q = new Quaternion().setFromAxisAngle(UP, bestYaw);
    // anchor: first horizontal nozzle with a role, else bbox centre
    const anchor = s.node.ports.find((gp) => bestMap[gp.id] && !isVertical(v3(entry.ports[bestMap[gp.id]].dir)));
    let pos: Vector3;
    if (anchor) {
      const local = v3(entry.ports[bestMap[anchor.id]].pos_m).applyQuaternion(q);
      const w = W(anchor.pos_px);
      pos = new Vector3(w[0] - local.x, 0, w[1] - local.z);
    } else {
      const b = s.node.bbox_px, w = W([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]);
      const c = lib.bounds[s.asset!].getCenter(new Vector3()).applyQuaternion(q);
      pos = new Vector3(w[0] - c.x, 0, w[1] - c.z);
    }
    const parts = lib.parts[s.asset!] ?? {};
    // a connected bottom nozzle needs room under it for flange + elbow above the slab: lift the
    // equipment onto a concrete plinth
    let lift = 0;
    for (const gp of s.node.ports) {
      const nm = bestMap[gp.id];
      if (!nm || !edgesAt(s.node.id).some((e) => (e.from === s.node.id && e.from_port === gp.id) || (e.to === s.node.id && e.to_port === gp.id))) continue;
      const pp = entry.ports[nm];
      if (pp.dir[1] < -0.7) lift = Math.max(lift, FLANGE_LEN6 + 0.14 + ELBOW_R6 + OD[6] / 2000 + 0.12 - pp.pos_m[1]);
    }
    if (lift > 0 && !parts.baseplate) {
      pos.y = Math.ceil(lift * 20) / 20;
      // legs / saddles / ladder are stretched down to the slab (step 5); assets without
      // floor-standing parts get four corner piers
      if (!lib.floorParts?.[s.asset!]?.length) {
        const fb = lib.bounds[s.asset!].clone().applyMatrix4(new Matrix4().compose(pos, q, new Vector3(1, 1, 1)));
        const P = Math.min(0.35, (fb.max.x - fb.min.x) / 3, (fb.max.z - fb.min.z) / 3);
        for (const [x0, z0] of [[fb.min.x, fb.min.z], [fb.max.x - P, fb.min.z], [fb.min.x, fb.max.z - P], [fb.max.x - P, fb.max.z - P]])
          plinths.push(new Box3(new Vector3(x0, 0, z0), new Vector3(x0 + P, pos.y, z0 + P)));
      }
    }
    if (parts.baseplate) {
      pos.y = PLINTH_H;
      const bp = parts.baseplate.clone().applyMatrix4(new Matrix4().compose(pos, q, new Vector3(1, 1, 1)));
      plinths.push(new Box3(new Vector3(bp.min.x - PLINTH_MARGIN, 0, bp.min.z - PLINTH_MARGIN), new Vector3(bp.max.x + PLINTH_MARGIN, PLINTH_H, bp.max.z + PLINTH_MARGIN)));
    }
    s.matrix = new Matrix4().compose(pos, q, new Vector3(1, 1, 1));
    s.centre = lib.bounds[s.asset!].clone().applyMatrix4(s.matrix).getCenter(new Vector3());
    const driver = new Box3();
    for (const [nm, b] of Object.entries(parts)) if (DRIVER_PARTS.test(nm)) driver.union(b.clone().applyMatrix4(s.matrix));
    if (!driver.isEmpty()) keepouts.push(new Box3(new Vector3(driver.min.x - KEEPOUT, 0, driver.min.z - KEEPOUT), new Vector3(driver.max.x + KEEPOUT, 100, driver.max.z + KEEPOUT)));
  }

  // ---- 2. networks + elevations
  const net = new UnionFind();
  for (const s of st.values()) if (s.kind === "inline" || s.kind === "tap_point" || s.kind === "corner") net.find(s.node.id);
  const inNet = (id: string) => { const k = st.get(id)!.kind; return k === "inline" || k === "tap_point" || k === "corner"; };
  for (const e of pipeEdges) if (!isTapEdge(e) && inNet(e.from) && inNet(e.to)) net.union(e.from, e.to);
  const elevCandidates = new Map<string, number[]>();
  const equipTop = (s: NodeState) => lib.bounds[s.asset!].clone().applyMatrix4(s.matrix!).max.y;
  const topFed = new Set<string>(), otherFed = new Set<string>();   // networks reaching a top nozzle / any other nozzle
  for (const e of pipeEdges) {
    if (isTapEdge(e)) continue;
    for (const [a, ap, b] of [[e.from, e.from_port, e.to], [e.to, e.to_port, e.from]] as const) {
      const sa = st.get(a)!;
      if (sa.kind !== "equipment" || !inNet(b)) continue;
      const name = sa.portMap[ap];
      if (!name) continue;
      const end = assetPortWorld(sa, name);
      const root = net.find(b);
      const list = elevCandidates.get(root) ?? [];
      // (only a tall item's top nozzle: a low one is simply crossed over at its level)
      if (!(isVertical(end.dir) && end.dir.y > 0 && end.pos.y > 2.5)) otherFed.add(root);
      if (!isVertical(end.dir)) list.unshift(end.pos.y);
      else if (end.dir.y > 0) { list.push(Math.max(end.pos.y + 0.75, equipTop(sa) + 0.5)); topFed.add(root); }   // flange + reducer + 2 elbows
      else list.push(Math.max(0.3, end.pos.y - GASKET - FLANGE_LEN6 - ELBOW_R6));              // one elbow below a bottom outlet, never below grade
      elevCandidates.set(root, list);
    }
  }
  const topOnly = new Set([...topFed].filter((r) => !otherFed.has(r)));
  const elevation = (id: string) => {
    const l = elevCandidates.get(net.find(id));
    if (!l?.length) return 0.9;
    // a line whose only fixed level is a top nozzle runs low (valves within reach) and rises beside
    // the item to its nozzle (route()), instead of crossing the plant at the item's top level
    if (topOnly.has(net.find(id))) return 0.9;
    return Math.round(l[0] * 1000) / 1000;
  };

  // ---- 3. straight-run alignment groups
  const keyOf = (id: string, pid: string) => (st.get(id)!.kind === "equipment" ? `${id}:${pid}` : id);
  const gx = new UnionFind(), gz = new UnionFind();
  for (const e of pipeEdges) {
    if (isTapEdge(e)) continue;
    const pl = e.props.polyline_px?.value;
    const a = portOf(byId.get(e.from)!, e.from_port).pos_px, b = portOf(byId.get(e.to)!, e.to_port).pos_px;
    const poly = simplify(pl && pl.length >= 2 ? pl : [a, b]);
    if (poly.length !== 2) continue;
    const ka = keyOf(e.from, e.from_port), kb = keyOf(e.to, e.to_port);
    if (Math.abs(poly[0][1] - poly[1][1]) <= 3) gz.union(ka, kb);
    else if (Math.abs(poly[0][0] - poly[1][0]) <= 3) gx.union(ka, kb);
  }
  const groupCache = new Map<string, number>();
  function groupValue(uf: UnionFind, key: string, axis: 0 | 1): number {
    const root = uf.find(key);
    const ck = `${axis}:${root}`;
    if (!groupCache.has(ck)) groupCache.set(ck, clearKeepouts(uf, root, axis, rawGroupValue(uf, root, axis)));
    return groupCache.get(ck)!;
  }
  const shiftedTo: [number[], number[]] = [[], []];
  /** A straight run must not pass over a motor keep-out: shift it sideways (drawing side). */
  function clearKeepouts(uf: UnionFind, root: string, axis: 0 | 1, v: number): number {
    const members = uf.keys().filter((k) => uf.find(k) === root);
    const along: number[] = [];
    for (const m of members) {
      if (m.includes(":")) {
        const [id, pid] = m.split(":");
        const s = st.get(id)!;
        if (s.portMap[pid]) { const e = assetPortWorld(s, s.portMap[pid]); along.push(axis === 1 ? e.pos.x : e.pos.z); }
      } else along.push(W(drawingCentre(byId.get(m)!))[axis === 1 ? 0 : 1]);
    }
    if (!along.length) return v;
    const lo = Math.min(...along), hi = Math.max(...along);
    const pad = OD[6] / 2000 + 0.06;
    for (let iter = 0; iter < 4; iter++) {
      let moved = false;
      for (const k of keepouts) {
        const [a0, a1] = axis === 1 ? [k.min.x, k.max.x] : [k.min.z, k.max.z];
        const [c0, c1] = axis === 1 ? [k.min.z, k.max.z] : [k.min.x, k.max.x];
        if (hi <= a0 || lo >= a1 || v <= c0 - pad || v >= c1 + pad) continue;
        const out = v < (c0 + c1) / 2 ? -1 : 1;
        v = out < 0 ? c0 - pad : c1 + pad;
        // another line already moved to this side of the keep-out: run parallel to it, 0.5 m further out
        while (shiftedTo[axis].some((u) => Math.abs(u - v) < 0.45)) v += out * 0.5;
        moved = true;
      }
      if (!moved) break;
      shiftedTo[axis].push(v);
    }
    return v;
  }
  function rawGroupValue(uf: UnionFind, root: string, axis: 0 | 1): number {
    const members = uf.keys().filter((k) => uf.find(k) === root);
    for (const m of members) {
      if (!m.includes(":")) continue;
      const [id, pid] = m.split(":");
      const s = st.get(id)!;
      const name = s.portMap[pid];
      if (!name) continue;
      const end = assetPortWorld(s, name);
      const along = axis === 1 ? Math.abs(end.dir.z) : Math.abs(end.dir.x); // port pointing across the line: no anchor
      if (along > 0.7) continue;
      // a top / bottom nozzle or a generic face anchor does not say where the drawn line runs
      if (Math.abs(end.dir.y) > 0.7 || name.startsWith("port_anchor")) continue;
      return axis === 0 ? end.pos.x : end.pos.z;
    }
    const vals = members.filter((m) => !m.includes(":")).map((m) => W(drawingCentre(byId.get(m)!))[axis]);
    return vals.reduce((a, b) => a + b, 0) / Math.max(1, vals.length);
  }

  // ---- 4. inline items: position + orientation
  for (const s of st.values()) {
    if (s.kind === "equipment" || s.kind === "tap_instrument") continue;
    const n = s.node;
    const w = W(drawingCentre(n));
    const x = gx.keys().includes(n.id) ? groupValue(gx, n.id, 0) : w[0];
    const z = gz.keys().includes(n.id) ? groupValue(gz, n.id, 1) : w[1];
    const pos = new Vector3(x, elevation(n.id), z);
    s.centre = pos;
    if (!s.asset) { s.matrix = new Matrix4().setPosition(pos); continue; }
    const entry = index.assets[s.asset];
    const ports = n.ports;
    let X: Vector3, Y: Vector3 = UP.clone();
    if (s.kind === "corner") {
      const [a, b] = ports;
      X = planDir(a.dir).negate(); Y = planDir(b.dir);
      s.portMap = { [a.id]: "port_in", [b.id]: "port_out" };
    } else if (n.type === "junction" && s.asset === "flange_pair_nps6") {
      const pr = ports.find((p) => p.role?.value !== "tap")!;
      X = planDir(pr.dir).negate();
      s.portMap = { [pr.id]: "port_in" };
    } else if (n.type === "junction") {
      // tee: run axis = the opposite pair, branch = the third port
      let pair: [number, number] | null = null;
      for (let i = 0; i < ports.length; i++) for (let j = i + 1; j < ports.length; j++)
        if (!pair && planDir(ports[i].dir).dot(planDir(ports[j].dir)) < -0.9) pair = [i, j];
      if (!pair) pair = [0, 1];
      const br = ports.find((_, i) => i !== pair![0] && i !== pair![1]);
      X = planDir(ports[pair[1]].dir); Y = br ? planDir(br.dir) : UP.clone();
      s.portMap = { [ports[pair[0]].id]: "port_in", [ports[pair[1]].id]: "port_out" };
      if (br) s.portMap[br.id] = "port_branch";
      stats.tees++;
    } else if (ports.length === 1) {
      // off-page marker / section cut: its port points along the drawing port
      X = planDir(ports[0].dir).negate();
      s.portMap = { [ports[0].id]: Object.keys(entry.ports)[0] };
    } else if (ports.length === 0) {
      X = new Vector3(1, 0, 0);                 // unconnected in the graph: drawn as-is, flow axis along +X
    } else {
      const inP = ports.find((p) => p.role?.value === "in") ?? ports.find((p) => p.role?.value !== "out") ?? ports[0];
      X = planDir(inP.dir).negate();
    }
    if (ports.length === 1) {
      // put the asset port exactly on the cut point
      const m0 = basis(X, Y, new Vector3());
      const local = v3(entry.ports[s.portMap[ports[0].id]].pos_m).applyMatrix4(m0);
      s.matrix = basis(X, Y, pos.clone().sub(local));
    } else s.matrix = basis(X, Y, pos);
    if (n.type !== "junction" && s.kind !== "corner") s.portMap = matchPorts(s, entry, (nm) => v3(entry.ports[nm].dir).transformDirection(s.matrix!), true);
  }

  // ---- 4b. an off-page / open-end marker drawn on top of another item (two lines ending at one spot)
  // steps back along its own pipe until it is clear
  {
    const linkedIds = new Set(pipeEdges.flatMap((e) => [`${e.from}|${e.to}`, `${e.to}|${e.from}`]));
    const boxOf = (o: NodeState) => lib.bounds[o.asset!].clone().applyMatrix4(o.matrix!).expandByScalar(-0.02);
    const placed = () => [...st.values()].filter((o) => o.asset && o.matrix && lib.bounds[o.asset] && o.kind !== "tap_instrument");
    for (const s of st.values()) {
      if (s.kind !== "inline" || s.node.ports.length !== 1 || !s.asset || !s.matrix || !lib.bounds[s.asset]) continue;
      const step = planDir(s.node.ports[0].dir).multiplyScalar(0.25);
      for (let k = 0; k < 6; k++) {
        const b = boxOf(s);
        if (!placed().some((o) => o !== s && !linkedIds.has(`${s.node.id}|${o.node.id}`) && boxOf(o).intersectsBox(b))) break;
        s.matrix.premultiply(new Matrix4().makeTranslation(step.x, 0, step.z));
        s.centre?.add(step);
      }
    }
  }

  // ---- 5. model placements for nodes
  for (const s of st.values()) {
    if (s.kind === "tap_instrument") continue;
    if (!s.asset || !s.matrix) continue;
    const kind: PlacementKind = s.kind === "equipment" ? "equipment" : s.node.type === "junction" ? "fitting" : s.node.type === "boundary" || s.node.type === "inlet_outlet" ? "marker" : "inline";
    // lifted equipment: floor-standing parts reach down to the slab (no separate pedestals)
    const lift = s.kind === "equipment" ? new Vector3().setFromMatrixPosition(s.matrix).y : 0;
    let parts: Placement["parts"];
    if (lift > 0.01 && !lib.parts[s.asset]?.baseplate)
      for (const fp of lib.floorParts?.[s.asset] ?? []) {
        const k = (fp.y1 - fp.y0 + lift) / (fp.y1 - fp.y0);
        (parts ??= {})[fp.name] = { scaleY: k, y: fp.y1 - k * fp.y1 };
      }
    placements.push({ key: s.node.id, nodeId: s.node.id, asset: s.asset, kind, matrix: s.matrix, fallback: s.fallback, parts });
    stats.nodes++;
  }

  // ---- 6. pipe ends (with flanges / reducers)
  const flanged = (s: NodeState) => !!s.asset && FLANGED_TYPES.has(s.node.type === "instrument" ? "valve" : s.kind === "equipment" ? index.assets[s.asset].type : s.node.type);
  // The asset port a graph port lands on; null for points and tap instruments. A graph port left
  // over after every model port is taken (an item drawn with more connections than its model has
  // nozzles, e.g. a 6-connection tank on a 5-nozzle model, or an in-line off-page connector) gets
  // its own "extra:<port>" nozzle instead of sharing one with another run.
  const extraNozzles: TwinLayout["extraNozzles"] = [];
  const assetPortName = (id: string, pid: string): string | null => {
    const s = st.get(id)!;
    if (!s.asset || s.kind === "tap_instrument") return null;
    if (s.portMap[pid]) return s.portMap[pid];
    const first = Object.keys(index.assets[s.asset].ports)[0] ?? null;
    return first && Object.values(s.portMap).includes(first) ? `extra:${pid}` : first;
  };
  // extra nozzle: on the model's side facing the drawn direction, shifted along that side as drawn;
  // on equipment at the height read from the drawing (vessels are drawn in elevation), otherwise level
  // with the model's own port. One nozzle per graph port, kept clear of the model's ports and of
  // the item's other extra nozzles.
  const extraCache = new Map<string, End>();
  const extraNozzle = (s: NodeState, pid: string): End => {
    const key = `${s.node.id}|${pid}`;
    const hit = extraCache.get(key);
    if (hit) return { pos: hit.pos.clone(), dir: hit.dir.clone(), owner: hit.owner };
    const gp = portOf(s.node, pid);
    const dir = planDir(gp.dir), perp = new Vector3(-dir.z, 0, dir.x);
    const box = lib.bounds[s.asset!].clone().applyMatrix4(s.matrix!);
    const c = box.getCenter(new Vector3()), half = box.getSize(new Vector3()).multiplyScalar(0.5);
    const hd = Math.abs(dir.x) * half.x + Math.abs(dir.z) * half.z, hp = Math.abs(perp.x) * half.x + Math.abs(perp.z) * half.z;
    const b = s.node.bbox_px;
    const cpx = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], hpx = (Math.abs(perp.x) * (b[2] - b[0]) + Math.abs(perp.z) * (b[3] - b[1])) / 2;
    const fl = hpx > 0 ? ((gp.pos_px[0] - cpx[0]) * perp.x + (gp.pos_px[1] - cpx[1]) * perp.z) / hpx : 0;
    const y = s.kind === "equipment"
      ? box.min.y + (0.15 + 0.7 * (b[3] > b[1] ? Math.min(1, Math.max(0, (b[3] - gp.pos_px[1]) / (b[3] - b[1]))) : 0.5)) * (box.max.y - box.min.y)
      : assetPortWorld(s, Object.keys(index.assets[s.asset!].ports)[0]).pos.y;
    const taken = [...Object.keys(index.assets[s.asset!].ports).map((n) => assetPortWorld(s, n).pos),
      ...extraNozzles.filter((x) => x.nodeId === s.node.id).map((x) => x.pos)];
    const at = (f: number) => {
      const g = Math.max(-0.8, Math.min(0.8, f));
      // round shells: the nozzle sits back on the curve when shifted sideways
      const p = c.clone().addScaledVector(dir, hd * Math.sqrt(Math.max(0.2, 1 - g * g))).addScaledVector(perp, g * hp);
      p.y = y;
      return p;
    };
    let pos = at(fl);
    for (let k = 1; k <= 8 && taken.some((q) => q.distanceTo(pos) < 0.25); k++) pos = at(fl + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * (0.3 / Math.max(hp, 0.3)));
    const end = { pos, dir, owner: s.node.id };
    extraCache.set(key, end);
    extraNozzles.push({ nodeId: s.node.id, port: pid, pos: pos.clone() });
    return { pos: pos.clone(), dir: dir.clone(), owner: end.owner };
  };
  function endOf(id: string, pid: string, lineNps: number, edgeId: string): End {
    const s = st.get(id)!;
    if (!s.asset || s.kind === "tap_instrument") {
      return { pos: s.centre!.clone(), dir: planDir(portOf(s.node, pid).dir), owner: id };
    }
    const name = assetPortName(id, pid)!;
    const extra = name.startsWith("extra:");
    const end = extra ? extraNozzle(s, pid) : assetPortWorld(s, name);
    const portNps = extra ? lineNps : index.assets[s.asset].ports[name].nps ?? lineNps;
    if (flanged(s)) {
      const k = npsScale(portNps);
      const at = end.pos.clone().addScaledVector(end.dir, GASKET);
      placements.push({ key: `${edgeId}:fl:${id}`, edgeId, asset: "flange_wn_nps6", kind: "fitting", matrix: basis(end.dir.clone().negate(), perpendicularUp(end.dir), at, new Vector3(k, k, k)) });
      stats.flanges++;
      end.pos = at.addScaledVector(end.dir, FLANGE_LEN6 * k);
    }
    if (Math.abs(portNps - lineNps) > 0.01 && lineNps >= 1) {
      const big = Math.max(portNps, lineNps), k = npsScale(big);
      const len = 0.1397 * k;
      // reducer asset: port_in (large) at -X, port_out (small) at +X
      const smallTowardsOwner = portNps < lineNps;
      const X = smallTowardsOwner ? end.dir.clone().negate() : end.dir.clone();
      const centre = end.pos.clone().addScaledVector(end.dir, len / 2);
      placements.push({ key: `${edgeId}:red:${id}`, edgeId, asset: "reducer_nps6x5", kind: "fitting", matrix: basis(X, perpendicularUp(X), centre, new Vector3(k, k, k)) });
      stats.reducers++;
      end.pos = end.pos.addScaledVector(end.dir, len);
    }
    return end;
  }

  // equipment obstacles in plan
  const equipBoxes = [...st.values()].filter((s) => s.kind === "equipment").map((s) => ({ id: s.node.id, box: lib.bounds[s.asset!].clone().applyMatrix4(s.matrix!) }));

  const runs: { pts: Vector3[]; nps: number; edgeId: string; ends: [string, string]; endKinds: [string, string] }[] = [];
  function addRun(points: Vector3[], nps: number, edgeId: string, ends: [string, string] = ["", ""], endKinds: [string, string] = ["", ""]) {
    const k = npsScale(nps), R = ELBOW_R6 * k;
    const pts = points.filter((p, i) => i === 0 || p.distanceTo(points[i - 1]) > 1e-4);
    for (let i = 1; i < pts.length - 1;) {   // drop colinear
      const u = pts[i].clone().sub(pts[i - 1]).normalize(), v = pts[i + 1].clone().sub(pts[i]).normalize();
      if (u.dot(v) > 0.999) pts.splice(i, 1); else i++;
    }
    runs.push({ pts, nps, edgeId, ends, endKinds });
    const trimStart: number[] = pts.map(() => 0), trimEnd: number[] = pts.map(() => 0);
    for (let i = 1; i < pts.length - 1; i++) {
      const u = pts[i].clone().sub(pts[i - 1]).normalize(), v = pts[i + 1].clone().sub(pts[i]).normalize();
      if (Math.abs(u.dot(v)) > 0.05) warnings.push(`${edgeId}: non-orthogonal bend`);
      placements.push({ key: `${edgeId}:el${i}`, edgeId, asset: "elbow_90_nps6", kind: "fitting", matrix: basis(u, v, pts[i], new Vector3(k, k, k)) });
      stats.elbows++;
      trimEnd[i - 1] = R; trimStart[i] = R;
    }
    for (let i = 0; i < pts.length - 1; i++) {
      const d = pts[i + 1].clone().sub(pts[i]);
      const L = d.length() - trimStart[i] - trimEnd[i];
      d.normalize();
      if (L < -0.005) warnings.push(`${edgeId}: bends closer than 2R (${(L * 1000).toFixed(0)} mm)`);
      if (L < 0.003) continue;
      const a = pts[i].clone().addScaledVector(d, trimStart[i]);
      const mid = a.addScaledVector(d, L / 2);
      placements.push({ key: `${edgeId}:p${i}`, edgeId, asset: "pipe_nps6", kind: "pipe", matrix: basis(d, perpendicularUp(d), mid, new Vector3(L, k, k)) });
      stats.pipes++;
      stats.pipeLength += L;
    }
  }

  const carriedAt = new Map<string, number>();   // edge -> level of its crossover above a top nozzle (no floor post)
  const isCarried = (edgeId: string, a: Vector3, b: Vector3) => { const y = carriedAt.get(edgeId); return y !== undefined && Math.abs(a.y - y) < 0.02 && Math.abs(b.y - y) < 0.02; };
  function route(A: End, B: End, yPlan: number, nps: number, edgeId: string): Vector3[] {
    const R = ELBOW_R6 * npsScale(nps);
    const AB = B.pos.clone().sub(A.pos);
    // straight shot
    if (A.dir.dot(B.dir) < -0.999 && AB.clone().normalize().dot(A.dir) > 0.999) return [A.pos, B.pos];
    // a bottom outlet to a top nozzle: leave the outlet sideways under its item (towards the other
    // end), rise beside the item, cross over above the top nozzle and drop into it
    if (isVertical(A.dir) && isVertical(B.dir) && A.dir.y * B.dir.y < 0) {
      const D = A.dir.y < 0 ? A : B, U = D === A ? B : A;
      const box = equipBoxes.find((b) => b.id === D.owner)?.box;
      const dx = U.pos.x - D.pos.x, dz = U.pos.z - D.pos.z;
      const alongX = Math.abs(dx) >= Math.abs(dz);
      const sgn = Math.sign(alongX ? dx : dz) || 1;
      const pad = CLEARANCE + 0.5 * OD[nps >= 1 ? 6 : 0.5] * npsScale(nps) / 1000 + R;
      const edge = box ? (alongX ? (sgn > 0 ? box.max.x : box.min.x) : (sgn > 0 ? box.max.z : box.min.z)) : (alongX ? D.pos.x : D.pos.z);
      const yLow = D.pos.y - R, yHigh = Math.max(U.pos.y, box?.max.y ?? 0) + 2 * R;
      const P = alongX ? new Vector3(edge + sgn * pad, yLow, D.pos.z) : new Vector3(D.pos.x, yLow, edge + sgn * pad);
      const obs: Rect[] = equipBoxes.filter((b) => b.box.max.y > yHigh - R)
        .map((b) => ({ x0: b.box.min.x - pad, x1: b.box.max.x + pad, z0: b.box.min.z - pad, z1: b.box.max.z + pad }));
      const S: V2 = [P.x, P.z], T: V2 = [U.pos.x, U.pos.z];
      const plan = planRoute(S, null, T, null, obs, 2 * R, true, true) ?? planRoute(S, null, T, null, [], 2 * R, true, true) ?? [S, [T[0], S[1]], T];
      const out = [D.pos.clone(), new Vector3(D.pos.x, yLow, D.pos.z), P, ...plan.map((q) => new Vector3(q[0], yHigh, q[1])), U.pos.clone()];
      return D === A ? out : out.reverse();
    }
    // a low line to a top nozzle: run at its level to beside the item, rise there, cross over above
    // the nozzle and drop into it (no plant-wide run at the item's top level)
    const up = [A, B].find((E) => isVertical(E.dir) && E.dir.y > 0);
    const other = up === A ? B : A;
    const upBox = up ? equipBoxes.find((b) => b.id === up.owner)?.box : undefined;
    if (up && upBox && !isVertical(other.dir) && yPlan < up.pos.y - 4 * R) {
      const dx = other.pos.x - up.pos.x, dz = other.pos.z - up.pos.z;
      const pad = CLEARANCE + 0.5 * OD[nps >= 1 ? 6 : 0.5] * npsScale(nps) / 1000 + R;
      // riser on a side of the item (the side facing the other end first), crossing over just above
      // the nozzle (two elbows) when riser and crossover clear the item's platform / ladder /
      // handrail; otherwise over the whole item from the facing side
      const us = st.get(up.owner)!;
      const rp = OD[6] / 2000 * npsScale(nps);
      const fittings = Object.entries(lib.parts[us.asset!] ?? {}).filter(([nm]) => /platform|ladder|rail|davit/i.test(nm)).map(([, b]) => b.clone().applyMatrix4(us.matrix!).expandByScalar(-0.03));
      const yLowX = up.pos.y + 2 * R;
      const sides = ([[true, 1], [true, -1], [false, 1], [false, -1]] as [boolean, number][])
        .sort((p1, p2) => (p2[0] ? dx : dz) * p2[1] - (p1[0] ? dx : dz) * p1[1]);   // facing the other end first
      const at = (alongX: boolean, sgn: number) => {
        const edge = alongX ? (sgn > 0 ? upBox.max.x : upBox.min.x) : (sgn > 0 ? upBox.max.z : upBox.min.z);
        return alongX ? new Vector3(edge + sgn * pad, yPlan + R, up.pos.z) : new Vector3(up.pos.x, yPlan + R, edge + sgn * pad);
      };
      const clear = (Q: Vector3) => !fittings.some((b) =>
        b.intersectsBox(new Box3(new Vector3(Math.min(Q.x, up.pos.x) - rp, yLowX - rp, Math.min(Q.z, up.pos.z) - rp), new Vector3(Math.max(Q.x, up.pos.x) + rp, yLowX + rp, Math.max(Q.z, up.pos.z) + rp)))
        || b.intersectsBox(new Box3(new Vector3(Q.x - rp, yPlan, Q.z - rp), new Vector3(Q.x + rp, yLowX, Q.z + rp))));
      const side = sides.find(([ax, sg]) => clear(at(ax, sg)));
      const P = side ? at(side[0], side[1]) : at(sides[0][0], sides[0][1]);
      const alongX = side ? side[0] : sides[0][0];
      const yHigh = side ? yLowX : Math.max(up.pos.y, upBox.max.y) + 2 * R;
      const S2: V2 = [P.x, P.z], T2: V2 = [up.pos.x, up.pos.z];
      const low = route(other, { pos: P, dir: new Vector3(0, -1, 0), owner: up.owner }, yPlan, nps, edgeId);
      low.pop();
      const obs: Rect[] = equipBoxes.filter((b) => b.id !== up.owner && b.box.max.y > yHigh - R)
        .map((b) => ({ x0: b.box.min.x - pad, x1: b.box.max.x + pad, z0: b.box.min.z - pad, z1: b.box.max.z + pad }));
      const plan = planRoute(S2, null, T2, null, obs, 2 * R, true, true) ?? planRoute(S2, null, T2, null, [], 2 * R, true, true) ?? [S2, alongX ? [T2[0], S2[1]] as V2 : [S2[0], T2[1]] as V2, T2];
      const over = plan.map((q) => new Vector3(q[0], yHigh, q[1]));
      carriedAt.set(edgeId, yHigh);   // the crossover is carried by the nozzle + riser
      const out = [...low, ...over, up.pos.clone()];
      return up === A ? out.reverse() : out;
    }
    const pts: Vector3[] = [A.pos.clone()];
    let S: V2, hS: number | null;
    // a vertical nozzle must be left in its own direction (never back through its flange):
    // the plan level is at least two elbow radii beyond an up/down nozzle at either end
    const clearOf = (E: End) => (isVertical(E.dir) ? (E.dir.y > 0 ? (y: number) => Math.max(y, E.pos.y + R) : (y: number) => Math.min(y, E.pos.y - R)) : (y: number) => y);
    yPlan = clearOf(B)(clearOf(A)(yPlan));
    // a level change next to a horizontal end needs >= 2R of vertical pipe (two elbows)
    if (!isVertical(A.dir) && !isVertical(B.dir) && Math.abs(A.pos.y - B.pos.y) > 1e-3 && Math.abs(A.pos.y - B.pos.y) < 2 * R)
      yPlan = Math.max(A.pos.y, B.pos.y) + 2 * R;
    else for (const E of [A, B]) {
      if (isVertical(E.dir)) continue;
      const d = yPlan - E.pos.y;
      if (Math.abs(d) < 1e-3 || Math.abs(d) >= 2 * R) continue;
      const flat = clearOf(B)(clearOf(A)(E.pos.y));
      yPlan = Math.abs(flat - E.pos.y) < 1e-3 ? E.pos.y : E.pos.y + Math.sign(d) * 2 * R;
    }
    if (isVertical(A.dir)) {
      const y = isVertical(B.dir) ? (A.dir.y > 0 || B.dir.y > 0 ? Math.max(A.pos.y, B.pos.y) + 2 * R : Math.min(A.pos.y, B.pos.y) - R) : yPlan;
      pts.push(new Vector3(A.pos.x, y, A.pos.z)); S = [A.pos.x, A.pos.z]; hS = null;
      yPlan = y;
    } else {
      const s0 = A.pos.clone().addScaledVector(A.dir, R);
      if (Math.abs(A.pos.y - yPlan) > 1e-3) {
        s0.addScaledVector(A.dir, R);
        pts.push(s0.clone(), new Vector3(s0.x, yPlan, s0.z)); hS = null;
      } else hS = headingOf(A.dir);
      S = [s0.x, s0.z];
    }
    const tail: Vector3[] = [];
    let T: V2, hT: number | null;
    if (isVertical(B.dir)) { T = [B.pos.x, B.pos.z]; hT = null; tail.push(new Vector3(B.pos.x, yPlan, B.pos.z)); }
    else {
      const t0 = B.pos.clone().addScaledVector(B.dir, R);
      if (Math.abs(B.pos.y - yPlan) > 1e-3) { t0.addScaledVector(B.dir, R); tail.push(new Vector3(t0.x, yPlan, t0.z), t0.clone()); hT = null; }
      else hT = headingOf(B.dir.clone().negate());
      T = [t0.x, t0.z];
    }
    tail.push(B.pos.clone());
    const pad = CLEARANCE + 0.5 * OD[nps >= 1 ? 6 : 0.5] * npsScale(nps) / 1000 + R;
    const obs: Rect[] = equipBoxes
      // its own items too: a run must not cut through the item it leaves from (the ends themselves
      // sit outside the shell, and an obstacle holding an end is dropped below)
      .filter((b) => b.box.min.y < yPlan + R && b.box.max.y > yPlan - R)
      .map((b) => ({ x0: b.box.min.x - pad, x1: b.box.max.x + pad, z0: b.box.min.z - pad, z1: b.box.max.z + pad }));
    const rp = OD[6] / 2000 * npsScale(nps);
    for (const k of keepouts) obs.push({ x0: k.min.x - rp, x1: k.max.x + rp, z0: k.min.z - rp, z1: k.max.z + rp });
    // a riser that starts inside a keep-out leaves sideways first: across the driver's shaft axis,
    // to the nearer side, far enough for two elbows (>= 2R)
    const escape = (P: V2): { p: V2; h: number } | null => {
      const o = obs.find((r) => P[0] > r.x0 && P[0] < r.x1 && P[1] > r.z0 && P[1] < r.z1);
      if (!o) return null;
      const alongX = o.x1 - o.x0 >= o.z1 - o.z0;              // shaft along X -> leave in +-Z
      const opts: { p: V2; h: number }[] = alongX
        ? [{ p: [P[0], Math.min(o.z0 - 0.01, P[1] - 2 * R - 0.05)], h: 3 }, { p: [P[0], Math.max(o.z1 + 0.01, P[1] + 2 * R + 0.05)], h: 1 }]
        : [{ p: [Math.min(o.x0 - 0.01, P[0] - 2 * R - 0.05), P[1]], h: 2 }, { p: [Math.max(o.x1 + 0.01, P[0] + 2 * R + 0.05), P[1]], h: 0 }];
      opts.sort((a, b) => Math.hypot(a.p[0] - P[0], a.p[1] - P[1]) - Math.hypot(b.p[0] - P[0], b.p[1] - P[1]));
      return opts[0];
    };
    const eS = hS === null ? escape(S) : null;
    if (eS) { pts.push(new Vector3(S[0], yPlan, S[1])); S = eS.p; hS = eS.h; }
    const eT = hT === null ? escape(T) : null;
    if (eT) tail.unshift(new Vector3(T[0], yPlan, T[1]));
    const Tt: V2 = eT ? eT.p : T;
    // grid lines every 2R near the ends give the router room to keep bends >= 2R apart
    const free = obs.filter((o) => ![S, Tt].some((P) => P[0] > o.x0 && P[0] < o.x1 && P[1] > o.z0 && P[1] < o.z1));
    const bS = hS === null && pts.length > 1, bT = (eT ? null : hT) === null && tail.length > 1;
    let plan = planRoute(S, hS, Tt, eT ? null : hT, free, 2 * R, bS, bT) ?? planRoute(S, hS, Tt, eT ? null : hT, [], 2 * R, bS, bT) ?? planRoute(S, hS, Tt, eT ? null : hT, free);
    if (!plan) {
      warnings.push(`${edgeId}: no clear route, going straight through`);
      plan = planRoute(S, hS, Tt, hT, [], 2 * R) ?? planRoute(S, hS, Tt, hT, []) ?? [S, [Tt[0], S[1]], Tt];
    }
    for (const p of plan) pts.push(new Vector3(p[0], yPlan, p[1]));
    return [...pts, ...tail];
  }

  // ---- 7. pipes
  const connections: TwinLayout["connections"] = [];
  for (const e of pipeEdges) {
    if (isTapEdge(e)) continue;
    const nps = edgeNps(e);
    const A = endOf(e.from, e.from_port, nps, e.id);
    const B = endOf(e.to, e.to_port, nps, e.id);
    const yPlan = inNet(e.from) ? elevation(e.from) : inNet(e.to) ? elevation(e.to) : Math.max(A.pos.y, B.pos.y);
    const pts = route(A, B, yPlan, nps, e.id);
    // checks: the run leaves each nozzle along the nozzle's outward direction
    const first = pts.find((q) => q.distanceTo(A.pos) > 1e-3), last = [...pts].reverse().find((q) => q.distanceTo(B.pos) > 1e-3);
    if (first && first.clone().sub(A.pos).normalize().dot(A.dir) < 0.99) backtracks.push(`${e.id} @ ${e.from}`);
    if (last && last.clone().sub(B.pos).normalize().dot(B.dir) < 0.99) backtracks.push(`${e.id} @ ${e.to}`);
    addRun(pts, nps, e.id, [st.get(e.from)!.node.type, st.get(e.to)!.node.type], [st.get(e.from)!.kind, st.get(e.to)!.kind]);
    connections.push({ edgeId: e.id, kind: "run", from: e.from, fromPort: e.from_port, fromAssetPort: assetPortName(e.from, e.from_port),
      to: e.to, toPort: e.to_port, toAssetPort: assetPortName(e.to, e.to_port), start: A.pos.clone(), end: B.pos.clone() });
  }

  // ---- 8. tap instruments on top of their pipe (or on top of the instrument they are tapped from).
  // The host is the tap's other end, preferring a process item over another instrument; parallel graph
  // edges between the same instrument and host (e.g. two impulse lines) share the one mounting nipple.
  const otherEnd = (e: GEdge, id: string) => (e.from === id ? e.to : e.from);
  // a junction left with no process line cannot carry an instrument (it would hang in the air)
  const canHost = (hid: string) => st.get(hid)?.node.type !== "junction" || edgesAt(hid).some((e) => !isTapEdge(e));
  const tapHost = (id: string) => {
    const es = edgesAt(id).filter((e) => canHost(otherEnd(e, id)));
    const pick = es.find((e) => isTapEdge(e) && st.get(otherEnd(e, id))?.kind !== "tap_instrument")
      ?? es.find((e) => st.get(otherEnd(e, id))?.kind !== "tap_instrument")
      ?? es.find(isTapEdge) ?? es[0];
    return pick ? { edge: pick, hostId: otherEnd(pick, id) } : null;
  };
  const tapList = [...st.values()].filter((s) => s.kind === "tap_instrument");
  // instruments mounted on another instrument go after their host
  tapList.sort((a, b) => Number(st.get(tapHost(a.node.id)?.hostId ?? "")?.kind === "tap_instrument") - Number(st.get(tapHost(b.node.id)?.hostId ?? "")?.kind === "tap_instrument"));
  // item boxes already standing (equipment, in-line items) + instruments as they are mounted
  const occupied: { id: string; box: Box3 }[] = placements.filter((p) => p.nodeId && lib.bounds[p.asset]).map((p) => ({ id: p.nodeId!, box: lib.bounds[p.asset].clone().applyMatrix4(p.matrix).expandByScalar(-0.02) }));
  for (const s of tapList) {
    const th = tapHost(s.node.id);
    const tapEdge = th?.edge;
    const host = th ? st.get(th.hostId) : undefined;
    const onInstrument = host?.kind === "tap_instrument" && !!host.centre;
    const hostNps = host && !onInstrument ? Math.max(...edgesAt(host.node.id).filter((e) => !isTapEdge(e)).map(edgeNps), 1) : lineNpsDefault;
    const onEquipment = host?.kind === "equipment" && !!host.matrix && !!host.asset && !!lib.bounds[host.asset];
    const r = onInstrument || onEquipment ? 0 : (OD[6] / 2000) * npsScale(hostNps);
    const hostTop = onInstrument && host!.asset && lib.bounds[host!.asset] ? lib.bounds[host!.asset].max.y : 0;
    // on equipment: on its top (an instrument connection on the shell / head), not inside it
    const eqTop = onEquipment ? lib.bounds[host!.asset!].clone().applyMatrix4(host!.matrix!) : null;
    const base = eqTop ? new Vector3(host!.centre!.x, eqTop.max.y, host!.centre!.z) : host?.centre?.clone().add(new Vector3(0, hostTop, 0)) ?? new Vector3(...W(drawingCentre(s.node)).flatMap((v, i) => (i === 0 ? [v, 1.2] : [v])) as [number, number, number]);
    // several instruments on one host (or crowding a neighbour): spread them along the host's pipe,
    // never off its end (a dead end only has pipe on one side)
    if (host && !onInstrument && !onEquipment && s.asset && lib.bounds[s.asset]) {
      const legs = host.node.ports.filter((p) => p.role?.value !== "tap").map((p) => planDir(p.dir));
      const axis = legs[0]?.clone() ?? new Vector3(1, 0, 0);
      const both = legs.length !== 1;
      const sb = lib.bounds[s.asset];
      const boxAt = (b: Vector3) => sb.clone().translate(b.clone().add(new Vector3(0, r + TAP_NIPPLE, 0))).expandByScalar(-0.02);
      const clear = (b: Vector3) => { const bx = boxAt(b); return !occupied.some((o) => o.id !== host.node.id && o.box.intersectsBox(bx)); };
      const steps = [0, 0.4, -0.4, 0.8, -0.8, 1.2, -1.2, 1.6, -1.6].filter((t) => both || t >= 0);
      const t = steps.find((t) => clear(base.clone().addScaledVector(axis, t)));
      if (t) base.addScaledVector(axis, t);
    }
    if (eqTop && s.asset && lib.bounds[s.asset]) {
      // several instruments on one equipment top: spread over the top, inside its outline
      const sb = lib.bounds[s.asset];
      const clear = (q: Vector3) => !occupied.some((o) => o.id !== host!.node.id && o.box.intersectsBox(sb.clone().translate(q.clone().add(new Vector3(0, TAP_NIPPLE, 0))).expandByScalar(-0.02)));
      const hx = Math.max(0, (eqTop.max.x - eqTop.min.x) / 2 - 0.15), hz = Math.max(0, (eqTop.max.z - eqTop.min.z) / 2 - 0.15);
      const offs = [[0, 0], ...[0.4, 0.8, 1.2].flatMap((d) => [[d, 0], [-d, 0], [0, d], [0, -d], [d, d], [-d, -d], [d, -d], [-d, d]])].filter(([dx, dz]) => Math.abs(dx) <= hx && Math.abs(dz) <= hz);
      const o = offs.find(([dx, dz]) => clear(base.clone().add(new Vector3(dx, 0, dz))));
      if (o) base.add(new Vector3(o[0], 0, o[1]));
    }
    const pos = base.clone().add(new Vector3(0, r + TAP_NIPPLE, 0));
    if (s.asset && lib.bounds[s.asset]) occupied.push({ id: s.node.id, box: lib.bounds[s.asset].clone().translate(pos).expandByScalar(-0.02) });
    s.matrix = new Matrix4().setPosition(pos);
    s.centre = pos;
    placements.push({ key: s.node.id, nodeId: s.node.id, asset: s.asset!, kind: "instrument", matrix: s.matrix, fallback: s.fallback });
    stats.nodes++;
    if (!tapEdge || !host) {
      // unconnected in the graph (no process connection is drawn). Mount it on top of the nearest
      // horizontal pipe within ~1 m of where it is drawn (short stub, clear of segment ends and other
      // items); otherwise on a short floor stand (<= 1.2 m), nudged off items and pipe runs.
      const sb = lib.bounds[s.asset!] ?? new Box3(new Vector3(-0.1, -0.1, -0.1), new Vector3(0.1, 0.1, 0.1));
      const at = (q: Vector3) => sb.clone().translate(q).expandByScalar(-0.02);
      const free = (q: Vector3, own?: number) => !occupied.some((o) => o.id !== s.node.id && o.box.intersectsBox(at(q)))
        && !runs.some((rr, ri) => rr.pts.some((b2, i) => i > 0 && ri !== own && new Box3().setFromPoints([rr.pts[i - 1], b2]).expandByScalar((OD[6] / 2000) * npsScale(rr.nps) + 0.05).intersectsBox(at(q))));
      const here = pos.clone();
      let mount: { top: Vector3; r: number; nps: number; edgeId: string } | null = null;
      const cands: { d: number; ri: number; a: Vector3; b: Vector3 }[] = [];
      runs.forEach((rr, ri) => rr.pts.forEach((b2, i) => {
        const a2 = rr.pts[i - 1];
        if (i === 0 || Math.abs(a2.y - b2.y) > 0.01 || a2.distanceTo(b2) < 0.8) return;
        const d = distToSeg2(here, a2, b2);
        if (d <= 1.0) cands.push({ d, ri, a: a2, b: b2 });
      }));
      cands.sort((x, y) => x.d - y.d);
      for (const c of cands) {
        const rr = runs[c.ri], rad = (OD[6] / 2000) * npsScale(rr.nps);
        const dir = c.b.clone().sub(c.a), len = dir.length();
        dir.normalize();
        const t0 = Math.max(0.3, Math.min(len - 0.3, here.clone().sub(c.a).dot(dir)));
        for (const dt of [0, 0.4, -0.4, 0.8, -0.8]) {
          const t = t0 + dt;
          if (t < 0.3 || t > len - 0.3) continue;
          const top = c.a.clone().addScaledVector(dir, t);
          const q = top.clone().add(new Vector3(0, rad + TAP_NIPPLE, 0));
          if (free(q, c.ri)) { mount = { top, r: rad, nps: rr.nps, edgeId: rr.edgeId }; break; }
        }
        if (mount) break;
      }
      if (mount) {
        pos.copy(mount.top).add(new Vector3(0, mount.r + TAP_NIPPLE, 0));
        const L = TAP_NIPPLE + mount.r * 0.2, k = npsScale(Math.min(2, mount.nps));
        placements.push({ key: `${s.node.id}:stand`, asset: "pipe_nps6", kind: "pipe", matrix: basis(UP, new Vector3(-1, 0, 0), mount.top.clone().add(new Vector3(0, mount.r * 0.8 + L / 2, 0)), new Vector3(L, k, k)) });
      } else {
        // floor stand: instrument bottom at 1.0 m
        pos.y = 1.0 - sb.min.y;
        const hit = (q: Vector3) => {
          const head = at(q);
          const column = new Box3(new Vector3(q.x - 0.08, 0, q.z - 0.08), new Vector3(q.x + 0.08, head.min.y, q.z + 0.08));
          return occupied.some((o) => o.id !== s.node.id && (o.box.intersectsBox(head) || o.box.intersectsBox(column)))
            || runs.some((r) => r.pts.some((b2, i) => i > 0 && Math.min(r.pts[i - 1].y, b2.y) < head.max.y + 0.1 && distToSeg2(q, r.pts[i - 1], b2) < 0.25 + Math.max(head.max.x - head.min.x, head.max.z - head.min.z) / 2));
        };
        if (hit(pos)) {
          const offs = [0.4, 0.8, 1.2, 1.6, 2.0].flatMap((d) => [[d, 0], [-d, 0], [0, d], [0, -d], [d, d], [-d, -d], [d, -d], [-d, d]]);
          const o = offs.find(([dx, dz]) => !hit(pos.clone().add(new Vector3(dx, 0, dz))));
          if (o) pos.add(new Vector3(o[0], 0, o[1]));
        }
        const bottom = pos.y + sb.min.y;
        const k = npsScale(2);
        placements.push({ key: `${s.node.id}:stand`, asset: "pipe_nps6", kind: "pipe", matrix: basis(UP, new Vector3(-1, 0, 0), new Vector3(pos.x, bottom / 2, pos.z), new Vector3(bottom, k, k)) });
      }
      s.matrix.setPosition(pos);
      if (lib.bounds[s.asset!]) occupied[occupied.length - 1].box = at(pos);
      continue;
    }
    for (const e of edgesAt(s.node.id).filter((e) => otherEnd(e, s.node.id) === host.node.id))
      connections.push({ edgeId: e.id, kind: "tap", from: s.node.id, fromPort: "", fromAssetPort: null, to: host.node.id, toPort: "", toAssetPort: null, start: pos.clone(), end: base.clone() });
    const tapNps = edgeNps(tapEdge);
    const L = TAP_NIPPLE + r * 0.2;
    const k = npsScale(tapNps);
    placements.push({ key: `${s.node.id}:nipple`, edgeId: tapEdge.id, asset: "pipe_nps6", kind: "pipe", matrix: basis(UP, new Vector3(-1, 0, 0), base.clone().add(new Vector3(0, r * 0.8 + L / 2, 0)), new Vector3(L, k, k)) });
    stats.pipes++;
  }

  // ---- 9. pipe supports (every <= 3.5 m, near valves, at elbows that change elevation)
  const supports: { p: Vector3; d: Vector3; nps: number; baseY?: number; frame?: boolean }[] = [];
  const equipFoot = [...equipBoxes.map((b) => b.box), ...plinths];
  const blockedAt = (p: Vector3, m = 0.15) => equipFoot.some((b) => p.x > b.min.x - m && p.x < b.max.x + m && p.z > b.min.z - m && p.z < b.max.z + m && b.max.y < p.y + 0.1);
  const lowerPipeBelow = (p: Vector3) => runs.some((r) => r.pts.some((q, i) => i > 0 && Math.abs(r.pts[i - 1].y - q.y) < 1e-3 && q.y < p.y - 0.3 &&
    distToSeg2(p, r.pts[i - 1], q) < 0.35));
  for (const r of runs) {
    if (r.nps < 1) continue;
    const R = ELBOW_R6 * npsScale(r.nps);
    for (let i = 1; i < r.pts.length; i++) {
      const a = r.pts[i - 1], b = r.pts[i];
      if (Math.abs(a.y - b.y) > 1e-3 || a.y < 0.25 || isCarried(r.edgeId, a, b)) continue;            // horizontal runs only
      const d = b.clone().sub(a); const L = d.length(); d.normalize();
      if (L < 0.6) continue;
      const vertBefore = i >= 2 && Math.abs(r.pts[i - 2].y - a.y) > 1e-3;
      const vertAfter = i + 1 < r.pts.length && Math.abs(r.pts[i + 1].y - b.y) > 1e-3;
      const ts: number[] = [];
      if (vertBefore) ts.push(R + 0.25);
      if (vertAfter) ts.push(L - R - 0.25);
      if (i === 1 && r.ends[0] === "valve") ts.push(0.3);
      if (i === r.pts.length - 1 && r.ends[1] === "valve") ts.push(L - 0.3);
      const t = ts.filter((x) => x > 0.15 && x < L - 0.15).sort((x, y) => x - y);
      // fill the gaps (and give every run >= 1 m at least one support)
      const fixed = [0, ...t, L];
      const out = [...t];
      for (let k = 1; k < fixed.length; k++) {
        const gap = fixed[k] - fixed[k - 1];
        const endsFree = k === 1 || k === fixed.length - 1;
        const n = Math.floor(gap / SUPPORT_SPACING) + (t.length === 0 && L >= 1.0 && endsFree && gap === L ? 1 : 0);
        const m = Math.max(n, gap > SUPPORT_SPACING ? Math.ceil(gap / SUPPORT_SPACING) - 1 : 0);
        for (let j = 1; j <= m; j++) out.push(fixed[k - 1] + (gap * j) / (m + 1));
      }
      for (const tt of out) {
        const p = a.clone().addScaledVector(d, tt);
        if (blockedAt(p) || lowerPipeBelow(p)) continue;
        if (supports.some((s) => Math.hypot(s.p.x - p.x, s.p.z - p.z) < 0.9 && Math.abs(s.p.y - p.y) < 0.5)) continue;
        supports.push({ p, d: d.clone(), nps: r.nps });
      }
    }
  }
  // second pass: a horizontal run >= 1 m still without a support gets one at the first free spot along
  // it; if it runs over equipment the whole way, a short stool stands on the equipment top instead
  const hasSupport = (a: Vector3, b: Vector3) => supports.some((s) => distToSeg2(s.p, a, b) < 0.9 && Math.abs(s.p.y - a.y) < 0.5);
  for (const r of runs) for (let i = 1; i < r.pts.length; i++) {
    const a = r.pts[i - 1], b = r.pts[i];
    if (r.nps < 1 || Math.abs(a.y - b.y) > 1e-3 || a.y < 0.25 || a.distanceTo(b) < 1.0 || hasSupport(a, b) || isCarried(r.edgeId, a, b)) continue;
    const d = b.clone().sub(a); const L = d.length(); d.normalize();
    const cands: number[] = [];
    for (let t = L / 2, k = 0; k < 2 * L / 0.2; k++) { const tt = L / 2 + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * 0.2; if (tt >= 0.3 && tt <= L - 0.3) cands.push(tt); void t; }
    let placed = false;
    for (const tt of cands) {
      const p = a.clone().addScaledVector(d, tt);
      if (blockedAt(p) || lowerPipeBelow(p)) continue;
      supports.push({ p, d: d.clone(), nps: r.nps });
      placed = true;
      break;
    }
    if (placed) continue;
    // over a lower pipe: a two-post frame straddles it (posts may stand close to a plinth)
    for (const tt of cands) {
      const p = a.clone().addScaledVector(d, tt);
      if (blockedAt(p, 0.05)) continue;
      supports.push({ p, d: d.clone(), nps: r.nps, frame: true });
      placed = true;
      break;
    }
    if (placed) continue;
    for (const tt of cands) {
      const p = a.clone().addScaledVector(d, tt);
      // (within a post's half-width of its edge counts: the post then stands on the plinth / equipment edge)
      const m = 0.15;
      const eq = equipFoot.find((bx) => p.x > bx.min.x - m && p.x < bx.max.x + m && p.z > bx.min.z - m && p.z < bx.max.z + m && bx.max.y < p.y - 0.35);
      if (!eq) continue;
      supports.push({ p, d: d.clone(), nps: r.nps, baseY: eq.max.y, frame: lowerPipeBelow(p) });
      break;
    }
  }
  for (const [i, s] of supports.entries()) {
    const frame = !!s.frame || s.p.y - (s.baseY ?? 0) > SUPPORT_FRAME_ABOVE;
    const asset = frame ? "pipe_support_frame" : "pipe_support_tpost";
    if (!index.assets[asset]) continue;
    const top = index.assets[asset].ports.port_pipe.pos_m[1];        // pipe centre with a 1 m post
    const r = OD[6] / 2000 * npsScale(s.nps);
    const base = s.baseY ?? 0;
    const postH = s.p.y - base - (top - 1.0) - (r - OD[6] / 2000);
    const m = basis(s.d, UP, new Vector3(s.p.x, base, s.p.z));
    const parts: Placement["parts"] = frame ? { post_l: { scaleY: postH }, post_r: { scaleY: postH }, head: { y: postH } } : { post: { scaleY: postH }, head: { y: postH } };
    placements.push({ key: `support${i}`, asset, kind: "fitting", matrix: m, parts, support: { pipe: s.p.clone(), dir: s.d.clone(), r, baseY: base } });
    stats.supports++;
  }
  // a horizontal run longer than 1 m with no support under it and not resting on equipment
  for (const r of runs) for (let i = 1; i < r.pts.length; i++) {
    const a = r.pts[i - 1], b = r.pts[i];
    if (r.nps < 1 || Math.abs(a.y - b.y) > 1e-3 || a.distanceTo(b) < 1.0) continue;
    // a spool of <= 1.5 m straight off an equipment nozzle is carried by the nozzle (and the next support)
    // (horizontal length counted from the nozzle: risers off a nozzle are carried by it)
    const hor = (j0: number, j1: number) => { let t = 0; for (let j = j0 + 1; j <= j1; j++) if (Math.abs(r.pts[j - 1].y - r.pts[j].y) < 1e-3) t += r.pts[j - 1].distanceTo(r.pts[j]); return t; };
    const offNozzle = (r.endKinds[0] === "equipment" && hor(0, i) <= 2.0) || (r.endKinds[1] === "equipment" && hor(i - 1, r.pts.length - 1) <= 2.0);
    if (!hasSupport(a, b) && offNozzle) { stats.nozzleCarried++; continue; }
    if (!hasSupport(a, b)) {
      const mid = a.clone().add(b).multiplyScalar(0.5);
      const why = [blockedAt(mid) ? "over equipment" : "", lowerPipeBelow(mid) ? "over a pipe" : "", `y ${mid.y.toFixed(2)}`, `L ${a.distanceTo(b).toFixed(1)}`].filter(Boolean).join(", ");
      stats.unsupported++; warnings.push(`${r.edgeId}: run without support (${why})`);
    }
  }

  const nodeCentres: Record<string, Vector3> = {};
  for (const s of st.values()) if (s.centre) nodeCentres[s.node.id] = s.centre;
  const bounds = new Box3();
  for (const p of placements) {
    const b = lib.bounds[p.asset];
    if (b) bounds.union(b.clone().applyMatrix4(p.matrix));
  }
  const seenKeys = new Map<string, number>();
  for (const p of placements) {
    const n = seenKeys.get(p.key) ?? 0;
    seenKeys.set(p.key, n + 1);
    if (n) { warnings.push(`duplicate placement key ${p.key}`); p.key = `${p.key}#${n}`; }
  }
  const nodeBoxes: Record<string, Box3> = {};
  const edgeBoxes: Record<string, Box3> = {};
  for (const p of placements) {
    const b = lib.bounds[p.asset];
    if (!b) continue;
    const wb = b.clone().applyMatrix4(p.matrix);
    if (p.nodeId) (nodeBoxes[p.nodeId] ??= new Box3()).union(wb);
    else if (p.edgeId && p.kind !== "fitting") (edgeBoxes[p.edgeId] ??= new Box3()).union(wb);
  }
  for (const pl of plinths) bounds.union(pl);
  // overlap check: item models (not directly connected) must not intersect
  const overlaps: string[] = [];
  const linked = new Set(pipeEdges.flatMap((e) => [`${e.from}|${e.to}`, `${e.to}|${e.from}`]));
  const ids = Object.keys(nodeBoxes).filter((id) => st.get(id)?.asset && st.get(id)!.node.type !== "junction");
  for (let a = 0; a < ids.length; a++) for (let b = a + 1; b < ids.length; b++) {
    if (linked.has(`${ids[a]}|${ids[b]}`)) continue;
    const A = nodeBoxes[ids[a]].clone().expandByScalar(-0.02), B = nodeBoxes[ids[b]].clone().expandByScalar(-0.02);
    if (A.intersectsBox(B)) overlaps.push(`${ids[a]} / ${ids[b]}`);
  }
  const labels: LabelAnchor[] = [];
  for (const s of st.values()) {
    const b = nodeBoxes[s.node.id];
    if (!b) continue;
    const tag = s.node.tag?.value ?? null;
    const st2 = String(s.node.subtype?.value ?? s.node.type).replace(/_/g, " ");
    const c = b.getCenter(new Vector3());
    labels.push({ nodeId: s.node.id, text: tag ?? st2, sub: tag ? st2 : s.node.id, pos: new Vector3(c.x, b.max.y + 0.22, c.z), kind: s.node.type });
  }
  const bc = bounds.getCenter(new Vector3()), bs = bounds.getSize(new Vector3());
  const pad = { cx: bc.x, cz: bc.z, w: Math.ceil((bs.x + 2 * PAD_MARGIN) * 2) / 2, d: Math.ceil((bs.z + 2 * PAD_MARGIN) * 2) / 2 };
  return { placements, bounds, nodeCentres, nodeBoxes, edgeBoxes, plinths, keepouts, labels, stats, warnings, backtracks, pad, overlaps, connections, extraNozzles };
}
