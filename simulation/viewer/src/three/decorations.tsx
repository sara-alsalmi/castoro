/**
 * Plant details generated from the layout (all procedural, own materials -> recolourable):
 *  - service colour bands and white flow-direction labels on process pipes (every ~3.5 m),
 *  - small drain valves at low points and vents at high points of each run,
 *  - a local control station (Start/Stop push-button box on a post) next to every pump with a
 *    cable conduit to the motor terminal box,
 *  - an optional 1.75 m human scale figure.
 */
import { useMemo } from "react";
import { BoxGeometry, CanvasTexture, CapsuleGeometry, Color, CurvePath, CylinderGeometry, DoubleSide, LineCurve3, Matrix4, MeshStandardMaterial, PlaneGeometry, Quaternion, SphereGeometry, SRGBColorSpace, TubeGeometry, Vector3 } from "three";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import type { Graph } from "../data/types";
import { serviceIndex, type Service } from "./service";
import { nameIndex } from "../ui/model";
import { useApp } from "../store";

const UP = new Vector3(0, 1, 0);
const OD6 = 0.1683;
const ARROW_EVERY = 3.5;      // m between flow labels
const BAND_W = 0.1;           // m

function basisQuat(x: Vector3, y: Vector3): Quaternion {
  const z = new Vector3().crossVectors(x, y).normalize();
  return new Quaternion().setFromRotationMatrix(new Matrix4().makeBasis(x.clone().normalize(), y.clone().normalize(), z));
}

function labelTexture(s: Service, arrow: boolean): CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 160;
  const g = c.getContext("2d")!;
  g.fillStyle = "#f4f3ee";
  g.beginPath(); g.roundRect(4, 14, 504, 132, 18); g.fill();
  g.fillStyle = s.text;
  g.font = "700 74px Instrument Sans, Arial, sans-serif";
  g.textBaseline = "middle";
  g.fillText(s.code, 34, 82);
  if (arrow) {
    g.beginPath();
    g.moveTo(250, 64); g.lineTo(410, 64); g.lineTo(410, 34); g.lineTo(486, 80); g.lineTo(410, 126); g.lineTo(410, 96); g.lineTo(250, 96);
    g.closePath(); g.fill();
  }
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

interface Item { key: string; pos: Vector3; quat: Quaternion; kind: "band" | "label" | "vent" | "drain"; service?: Service; r: number; len?: number; arrow?: boolean }

/** Bands, flow labels, drains and vents along the routed runs. */
function useRunDetails(layout: TwinLayout, graph: Graph): Item[] {
  return useMemo(() => {
    const svc = serviceIndex(graph);
    const items: Item[] = [];
    for (const run of layout.runs) {
      if (run.nps < 1) continue;
      const e = graph.edges.find((x) => x.id === run.edgeId);
      const s = svc.edge.get(run.edgeId);
      const flow = e?.props.flow?.value;
      const sign = flow === "forward" ? 1 : flow === "reverse" ? -1 : 0;
      const r = (OD6 / 2) * (run.nps / 6 > 0 ? Math.min(1.6, Math.max(0.3, run.nps / 6)) : 1);
      const pts = run.pts;
      for (let i = 1; i < pts.length; i++) {
        const a = pts[i - 1], b = pts[i];
        const d = b.clone().sub(a); const L = d.length(); d.normalize();
        const horiz = Math.abs(d.y) < 0.01;
        if (!s || !horiz || L < 1.6) continue;
        // bands near both ends of the segment, labels in between every ~3.5 m
        for (const t of [0.55, L - 0.55]) {
          items.push({ key: `${run.edgeId}:b${i}:${t.toFixed(2)}`, pos: a.clone().addScaledVector(d, t), quat: basisQuat(UP, d), kind: "band", service: s, r });
        }
        const n = Math.max(1, Math.floor((L - 1.4) / ARROW_EVERY));
        for (let k = 1; k <= n; k++) {
          const t = 0.7 + ((L - 1.4) * k) / (n + 1);
          const dir = sign >= 0 ? d.clone() : d.clone().negate();
          const pos = a.clone().addScaledVector(d, t).add(new Vector3(0, r + 0.003, 0));
          items.push({ key: `${run.edgeId}:l${i}:${k}`, pos, quat: basisQuat(dir, new Vector3().crossVectors(UP, dir).normalize().negate()), kind: "label", service: s, r, arrow: sign !== 0 });
        }
      }
    }
    // vents at the high point and drains at the low point of each connected line group
    // (runs joined through valves / tees, split at equipment), when the group changes level
    const EQUIP = new Set(["pump", "tank", "vessel", "heat_exchanger", "equipment"]);
    const typeOf = new Map(graph.nodes.map((n) => [n.id, n.type]));
    const parent = new Map<string, string>();
    const find = (a: string): string => { let r = a; while (parent.has(r) && parent.get(r) !== r) r = parent.get(r)!; return r; };
    for (const e of graph.edges) {
      if (e.kind !== "pipe" || e.props.role?.value === "instrument_tap") continue;
      if (!parent.has(e.id)) parent.set(e.id, e.id);
      for (const n of [e.from, e.to]) {
        if (EQUIP.has(typeOf.get(n) ?? "")) continue;
        const key = `n:${n}`;
        if (!parent.has(key)) parent.set(key, key);
        parent.set(find(e.id), find(key));
      }
    }
    const groups = new Map<string, { pts: Vector3[]; seg: { a: Vector3; b: Vector3; r: number; id: string }[] }>();
    for (const run of layout.runs) {
      if (run.nps < 1 || !parent.has(run.edgeId)) continue;
      const g = groups.get(find(run.edgeId)) ?? { pts: [], seg: [] };
      const r = (OD6 / 2) * Math.min(1.6, Math.max(0.3, run.nps / 6));
      for (let i = 1; i < run.pts.length; i++) {
        const a = run.pts[i - 1], b = run.pts[i];
        if (Math.abs(a.y - b.y) < 0.01 && a.distanceTo(b) > 0.9) g.seg.push({ a, b, r, id: `${run.edgeId}:${i}` });
      }
      g.pts.push(...run.pts);
      groups.set(find(run.edgeId), g);
    }
    for (const [key, g] of groups) {
      if (!g.seg.length) continue;
      const ys = g.pts.map((p) => p.y);
      if (Math.max(...ys) - Math.min(...ys) < 0.3) continue;
      const hi = g.seg.reduce((m, s) => (s.a.y > m.a.y || (s.a.y === m.a.y && s.a.distanceTo(s.b) > m.a.distanceTo(m.b)) ? s : m));
      const lo = g.seg.reduce((m, s) => (s.a.y < m.a.y || (s.a.y === m.a.y && s.a.distanceTo(s.b) > m.a.distanceTo(m.b)) ? s : m));
      const place = (s: typeof hi, kind: "vent" | "drain") => {
        const d = s.b.clone().sub(s.a).normalize();
        const pos = s.a.clone().addScaledVector(d, Math.min(0.6, s.a.distanceTo(s.b) / 2));
        if (kind === "drain" && pos.y - s.r < 0.32) return;
        items.push({ key: `${key}:${kind}`, pos, quat: basisQuat(d, UP), kind, r: s.r });
      };
      if (hi.a.y > Math.min(...ys) + 0.29) place(hi, "vent");
      if (lo.a.y < Math.max(...ys) - 0.29) place(lo, "drain");
    }
    return items;
  }, [layout, graph]);
}

function SmallValve({ item }: { item: Item }) {
  // 3/4 in nipple + ball valve + lever + cap, vertical (vent up, drain down)
  const up = item.kind === "vent" ? 1 : -1;
  const y0 = up * item.r;
  const steel = useMemo(() => new MeshStandardMaterial({ color: "#8d9398", metalness: 0.7, roughness: 0.4 }), []);
  const lever = useMemo(() => new MeshStandardMaterial({ color: item.kind === "vent" ? "#2f6fb5" : "#c0392b", roughness: 0.5 }), [item.kind]);
  return (
    <group position={item.pos} quaternion={item.quat}>
      <mesh position={[0, y0 + up * 0.04, 0]} material={steel} castShadow><cylinderGeometry args={[0.014, 0.014, 0.08, 12]} /></mesh>
      <mesh position={[0, y0 + up * 0.105, 0]} material={steel} castShadow><boxGeometry args={[0.05, 0.05, 0.05]} /></mesh>
      <mesh position={[0.06, y0 + up * 0.13, 0]} material={lever} castShadow><boxGeometry args={[0.12, 0.008, 0.02]} /></mesh>
      <mesh position={[0, y0 + up * 0.15, 0]} material={steel} castShadow><cylinderGeometry args={[0.017, 0.017, 0.03, 12]} /></mesh>
    </group>
  );
}

export function RunDetails({ layout, graph }: { layout: TwinLayout; graph: Graph }) {
  const on = useApp((s) => s.markings);
  const items = useRunDetails(layout, graph);
  if (import.meta.env.DEV) (window as unknown as Record<string, unknown>).__details = { vents: items.filter((i) => i.kind === "vent").length, drains: items.filter((i) => i.kind === "drain").length, bands: items.filter((i) => i.kind === "band").length, labels: items.filter((i) => i.kind === "label").length };
  const bandGeo = useMemo(() => new CylinderGeometry(1, 1, BAND_W, 40, 1, true), []);
  const labelGeo = useMemo(() => new PlaneGeometry(0.36, 0.113), []);
  const mats = useMemo(() => {
    const m = new Map<string, MeshStandardMaterial>();
    for (const it of items) {
      if (!it.service) continue;
      const kb = `band:${it.service.code}`;
      if (!m.has(kb)) m.set(kb, new MeshStandardMaterial({ color: new Color(it.service.band), roughness: 0.5 }));
      const kl = `label:${it.service.code}:${it.arrow ? 1 : 0}`;
      if (!m.has(kl)) m.set(kl, new MeshStandardMaterial({ map: labelTexture(it.service, !!it.arrow), roughness: 0.55, side: DoubleSide, polygonOffset: true, polygonOffsetFactor: -2 }));
    }
    return m;
  }, [items]);
  return (
    <group>
      {items.map((it) => {
        if (it.kind === "vent" || it.kind === "drain") return <SmallValve key={it.key} item={it} />;
        if (!on) return null;
        if (it.kind === "band") return <mesh key={it.key} geometry={bandGeo} material={mats.get(`band:${it.service!.code}`)} position={it.pos} quaternion={it.quat} scale={[it.r * 1.035, 1, it.r * 1.035]} />;
        return (
          <mesh key={it.key} geometry={labelGeo} material={mats.get(`label:${it.service!.code}:${it.arrow ? 1 : 0}`)} position={it.pos}
            quaternion={it.quat.clone().multiply(new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), -Math.PI / 2))} />
        );
      })}
    </group>
  );
}

// ------------------------------------------------------------------ local control stations
interface Station { key: string; pos: Vector3; face: Vector3; tag: string; conduit: Vector3[] }

function useStations(layout: TwinLayout, lib: LoadedLib, graph: Graph): Station[] {
  return useMemo(() => {
    const names = nameIndex(graph);
    const out: Station[] = [];
    for (const p of layout.placements) {
      if (p.kind !== "equipment" || !p.nodeId || graph.nodes.find((n) => n.id === p.nodeId)?.type !== "pump") continue;
      const parts = lib.parts[p.asset] ?? {};
      if (!parts.motor) continue;
      const motor = parts.motor.clone().applyMatrix4(p.matrix);
      const base = (parts.baseplate ?? lib.bounds[p.asset]).clone().applyMatrix4(p.matrix);
      const mc = motor.getCenter(new Vector3());
      // side opposite to the discharge nozzle (which sits on local -Z of the asset)
      const side = new Vector3(0, 0, 1).transformDirection(p.matrix).setY(0).normalize();
      const plinthEdge = side.z !== 0 ? (side.z > 0 ? base.max.z : base.min.z) + side.z * 0.1 : (side.x > 0 ? base.max.x : base.min.x) + side.x * 0.1;
      const edgeOff = (side.z !== 0 ? plinthEdge - mc.z : plinthEdge - mc.x) * (side.z !== 0 ? side.z : side.x);
      const pos = mc.clone().setY(0).addScaledVector(side, edgeOff + 0.75);
      const tb = new Vector3(mc.x, motor.max.y - 0.03, mc.z).addScaledVector(side, 0.11);   // terminal box side
      const edge = mc.clone().setY(0).addScaledVector(side, edgeOff + 0.06);
      const conduit = [
        pos.clone().setY(1.04).addScaledVector(side, 0.0),
        pos.clone().setY(0.06),
        new Vector3(edge.x, 0.06, edge.z).add(side.clone().multiplyScalar(0)),
        new Vector3(edge.x, tb.y, edge.z),
        tb.clone(),
      ];
      // conduit runs along the floor from the post to the plinth edge below the terminal box
      conduit[2] = new Vector3(edge.x, 0.06, edge.z);
      out.push({ key: p.nodeId, pos, face: side.clone().negate(), tag: names.get(p.nodeId)?.name ?? "", conduit });
    }
    return out;
  }, [layout, lib, graph]);
}

function tagTexture(text: string): CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 256; c.height = 64;
  const g = c.getContext("2d")!;
  g.fillStyle = "#f2f1ec"; g.fillRect(0, 0, 256, 64);
  g.strokeStyle = "#333"; g.lineWidth = 3; g.strokeRect(2, 2, 252, 60);
  g.fillStyle = "#1a1a1a"; g.font = "700 30px JetBrains Mono, monospace"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, 128, 34);
  const t = new CanvasTexture(c); t.colorSpace = SRGBColorSpace;
  return t;
}

function ControlStation({ s }: { s: Station }) {
  const mats = useMemo(() => ({
    post: new MeshStandardMaterial({ color: "#8f969b", metalness: 0.55, roughness: 0.5 }),
    box: new MeshStandardMaterial({ color: "#c9cbc6", roughness: 0.45 }),
    green: new MeshStandardMaterial({ color: "#1f9d55", roughness: 0.35 }),
    red: new MeshStandardMaterial({ color: "#c62f26", roughness: 0.35 }),
    yellow: new MeshStandardMaterial({ color: "#f2c230", roughness: 0.4 }),
    tag: new MeshStandardMaterial({ map: tagTexture(s.tag), roughness: 0.6 }),
    conduit: new MeshStandardMaterial({ color: "#7d8489", metalness: 0.6, roughness: 0.45 }),
  }), [s.tag]);
  const yaw = Math.atan2(s.face.x, s.face.z);
  const tube = useMemo(() => {
    const path = new CurvePath<Vector3>();
    for (let i = 1; i < s.conduit.length; i++) path.add(new LineCurve3(s.conduit[i - 1], s.conduit[i]));
    return new TubeGeometry(path, 96, 0.013, 10, false);
  }, [s.conduit]);
  return (
    <group>
      <group position={s.pos} rotation-y={yaw}>
        <mesh position={[0, 0.005, 0]} material={mats.post} receiveShadow><boxGeometry args={[0.2, 0.01, 0.2]} /></mesh>
        <mesh position={[0, 0.55, -0.04]} material={mats.post} castShadow><boxGeometry args={[0.06, 1.1, 0.06]} /></mesh>
        <mesh position={[0, 1.17, 0.025]} material={mats.box} castShadow><boxGeometry args={[0.2, 0.27, 0.13]} /></mesh>
        <mesh position={[-0.045, 1.21, 0.095]} rotation-x={Math.PI / 2} material={mats.green}><cylinderGeometry args={[0.018, 0.018, 0.012, 20]} /></mesh>
        <mesh position={[0.045, 1.21, 0.095]} rotation-x={Math.PI / 2} material={mats.red}><cylinderGeometry args={[0.018, 0.018, 0.012, 20]} /></mesh>
        <mesh position={[0, 1.12, 0.093]} rotation-x={Math.PI / 2} material={mats.yellow}><cylinderGeometry args={[0.034, 0.034, 0.006, 24]} /></mesh>
        <mesh position={[0, 1.12, 0.106]} rotation-x={Math.PI / 2} material={mats.red}><cylinderGeometry args={[0.024, 0.02, 0.02, 20]} /></mesh>
        <mesh position={[0, 1.335, 0.0915]} material={mats.tag}><planeGeometry args={[0.18, 0.045]} /></mesh>
      </group>
      <mesh geometry={tube} material={mats.conduit} castShadow />
    </group>
  );
}

export function ControlStations({ layout, lib, graph }: { layout: TwinLayout; lib: LoadedLib; graph: Graph }) {
  const stations = useStations(layout, lib, graph);
  const human = useApp((s) => s.human);
  return (
    <group>
      {stations.map((s) => <ControlStation key={s.key} s={s} />)}
      {human && stations.length > 0 && <HumanFigure at={stations[Math.min(1, stations.length - 1)]} />}
    </group>
  );
}

/** Neutral 1.75 m mannequin standing at a control station, facing it. */
function HumanFigure({ at }: { at: Station }) {
  const mat = useMemo(() => new MeshStandardMaterial({ color: "#8a9096", roughness: 0.85 }), []);
  const geo = useMemo(() => ({
    leg: new CapsuleGeometry(0.075, 0.72, 6, 12),
    torso: new CapsuleGeometry(0.17, 0.36, 6, 16),
    arm: new CapsuleGeometry(0.05, 0.56, 6, 10),
    head: new SphereGeometry(0.105, 20, 16),
    neck: new CylinderGeometry(0.05, 0.055, 0.08, 12),
    hat: new SphereGeometry(0.125, 20, 10, 0, Math.PI * 2, 0, Math.PI / 2),
    box: new BoxGeometry(1, 1, 1),
  }), []);
  const pos = at.pos.clone().addScaledVector(at.face, -0.55);
  const yaw = Math.atan2(at.face.x, at.face.z);
  // heights: feet 0, legs to 0.87, torso to 1.48, head top 1.75
  return (
    <group position={[pos.x, 0, pos.z]} rotation-y={yaw}>
      <mesh geometry={geo.leg} material={mat} position={[-0.1, 0.435, 0]} castShadow />
      <mesh geometry={geo.leg} material={mat} position={[0.1, 0.435, 0]} castShadow />
      <mesh geometry={geo.torso} material={mat} position={[0, 1.18, 0]} scale={[1.15, 1, 0.75]} castShadow />
      <mesh geometry={geo.arm} material={mat} position={[-0.27, 1.12, 0.02]} rotation-z={0.06} castShadow />
      <mesh geometry={geo.arm} material={mat} position={[0.27, 1.12, 0.02]} rotation-z={-0.06} castShadow />
      <mesh geometry={geo.neck} material={mat} position={[0, 1.56, 0]} />
      <mesh geometry={geo.head} material={mat} position={[0, 1.645, 0]} castShadow />
    </group>
  );
}
