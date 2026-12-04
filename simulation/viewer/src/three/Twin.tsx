import { useEffect, useMemo, useRef } from "react";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { Box3, BoxGeometry, Color, Matrix4, Mesh, MeshBasicMaterial, MeshStandardMaterial, Object3D, Quaternion, Vector3 } from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { Graph } from "../data/types";
import { verifyTwin } from "./verify";
import { attachOutline } from "./outline";
import { serviceIndex } from "./service";
import { buildInstances, type Instances } from "./instancing";

const RED = new Color(0.62, 0.035, 0.03);
const VISUAL_TURNS = 5;          // real handwheels need ~30 turns; show 5 so the motion stays readable
const HIT_PAD = 0.12;            // m added around small items for picking
const HIT_MIN = 0.42;            // m minimum pick box edge

interface Anim {
  nodeId: string;
  kind: "valve" | "pump";
  rotors: { o: Object3D; q0: Quaternion; axis: Vector3 }[];
  stems: { o: Object3D; p0: Vector3; axis: Vector3; stroke: number }[];
  tint: { m: MeshStandardMaterial; c0: Color }[];
  f: number;          // valve: 0 open .. 1 closed;  pump: speed 0..1
  angle: number;
}

export interface TwinObjects {
  objects: Object3D[];
  meshes: Mesh[][];               // visible meshes per placement (outline selections)
  anims: Anim[];
  merged: Object3D;               // all pipe supports, merged per material (not selectable)
  instances: Instances;           // pipes / fittings / instruments / markers drawn instanced
  report: ReturnType<typeof verifyTwin>;
}

const proxyMat = new MeshBasicMaterial({ visible: false });

const ANIMATED = /^(handwheel|yoke_nut|lock_nut|stem|impeller|disc|actuator_stem|shafts)$/;

/** Merge the non-animated meshes under `root` that share a material into one mesh each. */
function mergeStatic(root: Object3D) {
  root.updateMatrixWorld(true);
  const inv = new Matrix4().copy(root.matrixWorld).invert();
  const groups = new Map<MeshStandardMaterial, Mesh[]>();
  root.traverse((c) => {
    const m = c as Mesh;
    if (!m.isMesh || Array.isArray(m.material)) return;
    for (let q: Object3D | null = m; q && q !== root; q = q.parent) if (ANIMATED.test(q.name) || q.userData.anim_axis) return;
    const mat = m.material as MeshStandardMaterial;
    groups.set(mat, [...(groups.get(mat) ?? []), m]);
  });
  for (const [mat, list] of groups) {
    if (list.length < 2) continue;
    const keys = Object.keys(list[0].geometry.attributes).sort().join(",");
    if (!list.every((m) => Object.keys(m.geometry.attributes).sort().join(",") === keys && !!m.geometry.index === !!list[0].geometry.index)) continue;
    const geos = list.map((m) => m.geometry.clone().applyMatrix4(new Matrix4().multiplyMatrices(inv, m.matrixWorld)));
    const merged = mergeGeometries(geos, false);
    if (!merged) continue;
    const mm = new Mesh(merged, mat);
    mm.name = `merged_${mat.name}`;
    mm.castShadow = mm.receiveShadow = true;
    mm.userData.zone = list[0].userData.zone;
    for (const m of list) m.removeFromParent();
    root.add(mm);
  }
}

/** Stable pseudo-random 0..1 from a string (per-placement weathering). */
function hash01(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return ((h >>> 0) % 10000) / 10000;
}

/** One cloned asset per placement. Every placement gets its own materials (state tints, selection
 *  glow); geometry and textures stay shared. Small items get an invisible, larger pick box. */
export function useTwinObjects(layout: TwinLayout, lib: LoadedLib, graph: Graph): TwinObjects {
  return useMemo(() => {
    const anims: Anim[] = [];
    const types = new Map(graph.nodes.map((n) => [n.id, n.type]));
    const meshes: Mesh[][] = [];
    const svc = serviceIndex(graph);
    const NEUTRAL = 0.92;     // paint zones are baked at this grey; colour = paint / NEUTRAL
    const objects = layout.placements.map((p) => {
      const o: Object3D = lib.scenes[p.asset].clone(true);
      o.matrixAutoUpdate = false;
      o.userData.kindKey = p.support ? "support" : `${p.kind}:${p.asset}`;
      o.matrix.copy(p.matrix);
      o.matrixWorldNeedsUpdate = true;
      if (p.parts) {
        for (const [name, ov] of Object.entries(p.parts)) {
          const c = o.getObjectByName(name);
          if (!c) continue;
          if (ov.scaleY !== undefined) c.scale.y = ov.scaleY;
          if (ov.y !== undefined) c.position.y = ov.y;
        }
      }
      // one material clone per original material (per object) -> state tints / glow stay per item
      const cloneOf = new Map<string, MeshStandardMaterial>();
      o.traverse((c) => {
        const m = c as Mesh;
        if (!m.isMesh || Array.isArray(m.material) || p.support) return;
        const orig = m.material as MeshStandardMaterial;
        if (!cloneOf.has(orig.uuid)) cloneOf.set(orig.uuid, orig.clone());
        m.material = cloneOf.get(orig.uuid)!;
      });
      // fewer draw calls: merge the static meshes of this item that share a material
      // (animated parts - handwheel, stem, nuts, impeller, supports' height parts - stay separate)
      if (!p.support) mergeStatic(o);
      const own: Mesh[] = [];
      o.traverse((c) => { if ((c as Mesh).isMesh) own.push(c as Mesh); });
      meshes.push(own);
      // service colour on the pipe paint zone (pipes, elbows, flanges, tees, reducers) + weathering
      const service = (p.edgeId && !p.nodeId ? svc.edge.get(p.edgeId) : undefined) ?? (p.nodeId ? svc.node.get(p.nodeId) : undefined);
      const rnd = hash01(p.key);
      for (const m of own) {
        const mat = m.material as MeshStandardMaterial;
        if (!mat || p.support) continue;
        if (/^paint_pipe/.test(mat.name)) {
          if (service) mat.color.set(service.basic).multiplyScalar(1 / NEUTRAL);
          mat.color.multiplyScalar(0.96 + rnd * 0.08);                 // slight shade variation per spool
          mat.roughness = Math.min(1, mat.roughness * (0.9 + rnd * 0.25));
        }
        mat.userData.baseColor = mat.color.clone();
      }
      const t = p.nodeId ? types.get(p.nodeId) : undefined;
      // generous pick box for small items (valves, instruments, fittings at nodes)
      if (p.nodeId) {
        const b: Box3 = lib.bounds[p.asset].clone();
        const sz = b.getSize(new Vector3());
        if (Math.max(sz.x, sz.y, sz.z) < 1.2) {
          const c = b.getCenter(new Vector3());
          const g = new BoxGeometry(Math.max(sz.x + 2 * HIT_PAD, HIT_MIN), Math.max(sz.y + 2 * HIT_PAD, HIT_MIN), Math.max(sz.z + 2 * HIT_PAD, HIT_MIN));
          const hit = new Mesh(g, proxyMat);
          hit.position.copy(c);
          hit.userData.hitProxy = true;
          hit.castShadow = hit.receiveShadow = false;
          o.add(hit);
        }
      }
      if (p.nodeId && (t === "valve" || t === "pump")) {
        const a: Anim = { nodeId: p.nodeId, kind: t, rotors: [], stems: [], tint: [], f: 0, angle: 0 };
        let stroke = 0.15;
        try {
          const meta = JSON.parse(String(o.userData.takween ?? "{}"));
          stroke = (meta.animation?.stem?.stroke_mm ?? 150) / 1000;
        } catch { /* keep default */ }
        o.traverse((c) => {
          const ax = c.userData.anim_axis as number[] | undefined;
          if (ax && (c.name === "handwheel" || c.name === "yoke_nut" || c.name === "lock_nut" || c.name === "impeller"))
            a.rotors.push({ o: c, q0: c.quaternion.clone(), axis: new Vector3(...ax).normalize() });
          if (ax && c.name === "stem") a.stems.push({ o: c, p0: c.position.clone(), axis: new Vector3(...ax).normalize().negate(), stroke });
          const m = c as Mesh;
          if (t === "valve" && m.isMesh && !m.userData.hitProxy && /^paint_body/.test((m.material as MeshStandardMaterial).name))
            a.tint.push({ m: m.material as MeshStandardMaterial, c0: (m.material as MeshStandardMaterial).color.clone() });
        });
        anims.push(a);
      }
      return o;
    });
    // verify the rendered geometry (supports seated, no ghosts) BEFORE the supports get merged
    const report = verifyTwin(layout, objects, lib.index);
    // supports are not selectable: merge all of them into one mesh per material
    const supportIdx = layout.placements.map((p, i) => (p.support ? i : -1)).filter((i) => i >= 0);
    const merged = new Object3D();
    if (supportIdx.length) {
      const groups = new Map<string, { mat: MeshStandardMaterial; geos: import("three").BufferGeometry[] }>();
      for (const i of supportIdx) {
        const o = objects[i];
        o.updateMatrixWorld(true);
        o.traverse((c) => {
          const m = c as Mesh;
          if (!m.isMesh || Array.isArray(m.material)) return;
          const mat = m.material as MeshStandardMaterial;
          const g = groups.get(mat.uuid) ?? { mat, geos: [] };
          g.geos.push(m.geometry.clone().applyMatrix4(m.matrixWorld));
          groups.set(mat.uuid, g);
        });
        objects[i] = new Object3D();          // placeholder keeps the placement index
        meshes[i] = [];
      }
      for (const { mat, geos } of groups.values()) {
        const keys = Object.keys(geos[0].attributes).sort().join(",");
        const ok = geos.filter((g) => Object.keys(g.attributes).sort().join(",") === keys);
        const geo = mergeGeometries(ok, false);
        if (!geo) continue;
        const mm = new Mesh(geo, mat);
        mm.castShadow = mm.receiveShadow = true;
        merged.add(mm);
      }
      merged.matrixAutoUpdate = false;
      merged.updateMatrix();
    }
    const instances = buildInstances(layout, objects);
    return { objects, meshes, anims, merged, report, instances };
  }, [layout, lib, graph]);
}

/** Edges and junction nodes from a node to the next real items (through tees / tap points). */
export function connectedRun(graph: Graph, id: string): { edges: Set<string>; nodes: Set<string> } {
  const edges = new Set<string>(), nodes = new Set<string>();
  const type = new Map(graph.nodes.map((n) => [n.id, n.type]));
  const walk = (from: string) => {
    for (const e of graph.edges) {
      if (e.from !== from && e.to !== from) continue;
      if (edges.has(e.id)) continue;
      edges.add(e.id);
      const other = e.from === from ? e.to : e.from;
      if (other === id) continue;
      if (type.get(other) === "junction" && !nodes.has(other)) { nodes.add(other); walk(other); }
    }
  };
  walk(id);
  return { edges, nodes };
}

/** Selected: accent outline (constant px) + dashed x-ray where hidden + subtle emissive glow.
 *  Connected pipes to the next equipment: softer outline. Hover: thin neutral outline. */
export function useHighlights(twin: TwinObjects, layout: TwinLayout, graph: Graph, colors: { accent: string; near: string; hover: string }) {
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const matchOf = (s: { kind: string; id: string } | null) => (i: number) => {
    if (!s) return false;
    const p = layout.placements[i];
    return s.kind === "node" ? p.nodeId === s.id : p.edgeId === s.id && !p.nodeId;
  };
  const sel = useMemo(() => layout.placements.map((_, i) => i).filter(matchOf(selected)), [selected, layout]); // eslint-disable-line react-hooks/exhaustive-deps
  const near = useMemo(() => {
    if (selected?.kind !== "node") return [];
    const run = connectedRun(graph, selected.id);
    return layout.placements.map((p, i) => ((p.edgeId && run.edges.has(p.edgeId) && !p.nodeId) || (p.nodeId && run.nodes.has(p.nodeId)) ? i : -1)).filter((i) => i >= 0);
  }, [selected, layout, graph]);
  const hov = useMemo(() => (hovered && selected && hovered.id === selected.id ? [] : layout.placements.map((_, i) => i).filter(matchOf(hovered))), [hovered, selected, layout]); // eslint-disable-line react-hooks/exhaustive-deps

  // instanced items: while highlighted, draw the real object instead of the instance
  useEffect(() => {
    const ids = [...new Set([...sel, ...near, ...hov])].filter((i) => twin.instances.has(i));
    for (const i of ids) { twin.instances.setVisible(i, false); twin.objects[i].visible = true; }
    return () => { for (const i of ids) { twin.objects[i].visible = false; twin.instances.setVisible(i, true); } };
  }, [sel, near, hov, twin]);
  useEffect(() => attachOutline(near.flatMap((i) => twin.meshes[i]), { color: colors.near, px: 2 }, 5, 1), [near, twin, colors.near]);
  useEffect(() => attachOutline(hov.flatMap((i) => twin.meshes[i]), { color: colors.hover, px: 1.5 }, 6, 2), [hov, twin, colors.hover]);
  useEffect(() => attachOutline(sel.flatMap((i) => twin.meshes[i]), { color: colors.accent, px: 2.5, xray: true, dash: 3 }, 8, 4), [sel, twin, colors.accent]);

  // subtle emissive glow on the selected item's own materials
  useEffect(() => {
    const c = new Color(colors.accent);
    const touched: MeshStandardMaterial[] = [];
    for (const i of sel) for (const m of twin.meshes[i]) {
      const mat = m.material as MeshStandardMaterial;
      if (!mat.emissive || /glass|dial|display|lcd/.test(mat.name)) continue;
      mat.emissive.copy(c);
      mat.emissiveIntensity = 0.035;
      touched.push(mat);
    }
    return () => touched.forEach((mat) => { mat.emissive.setRGB(0, 0, 0); mat.emissiveIntensity = 1; });
  }, [sel, twin, colors.accent]);
}

export function Twin({ twin, layout, graph }: { twin: TwinObjects; layout: TwinLayout; lib?: LoadedLib; graph: Graph }) {
  const isolated = useApp((s) => s.isolated);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const { objects, anims } = twin;

  // isolate: hide everything but the node, its neighbours and the pipes between them
  const visible = useMemo(() => {
    if (!isolated) return null;
    const keep = new Set([isolated, ...graph.edges.flatMap((e) => (e.from === isolated ? [e.to] : e.to === isolated ? [e.from] : []))]);
    const edges = new Set(graph.edges.filter((e) => keep.has(e.from) && keep.has(e.to)).map((e) => e.id));
    return layout.placements.map((p) => (p.nodeId ? keep.has(p.nodeId) : p.edgeId ? edges.has(p.edgeId) : false));
  }, [isolated, graph, layout]);
  useEffect(() => objects.forEach((o, i) => {
    const v = visible ? visible[i] : true;
    if (twin.instances.has(i)) twin.instances.setVisible(i, v);
    else o.visible = v;
  }), [objects, visible, twin]);
  useEffect(() => {
    const rep = twin.report;
    (window as unknown as Record<string, unknown>).__verify = rep;
    if (rep.supports.ok !== rep.supports.count || rep.placementsPerNode.duplicates.length || rep.openEnds.length || rep.backtracks.length) console.warn("[verify]", rep);
  }, [twin]);

  const animRef = useRef(anims);
  animRef.current = anims;
  useFrame((_, dt) => {
    const st = useApp.getState();
    for (const a of animRef.current) {
      if (a.kind === "valve") {
        const target = valveStateOf(st, a.nodeId) === "closed" ? 1 : 0;
        if (Math.abs(a.f - target) < 1e-4 && a.angle === a.f) continue;
        a.f += Math.sign(target - a.f) * Math.min(Math.abs(target - a.f), dt / 1.6);
        a.angle = a.f;
        const q = new Quaternion();
        for (const r of a.rotors) r.o.quaternion.copy(r.q0).multiply(q.setFromAxisAngle(r.axis, -a.f * VISUAL_TURNS * Math.PI * 2));
        for (const s of a.stems) s.o.position.copy(s.p0).addScaledVector(s.axis, s.stroke * a.f);
        for (const t of a.tint) t.m.color.copy(t.c0).lerp(RED, a.f);
      } else {
        const target = pumpStateOf(st, a.nodeId) === "running" ? 1 : 0;
        a.f += (target - a.f) * Math.min(1, dt * 1.2);
        a.angle += a.f * dt * 25;
        const q = new Quaternion();
        for (const r of a.rotors) r.o.quaternion.copy(r.q0).multiply(q.setFromAxisAngle(r.axis, a.angle));
      }
    }
  });

  const keyOf = (i: number) => {
    const p = layout.placements[i];
    return p.nodeId ? { kind: "node" as const, id: p.nodeId } : p.edgeId ? { kind: "edge" as const, id: p.edgeId } : null;
  };
  return (
    <group>
      <primitive object={twin.merged} />
      <primitive object={twin.instances.root} />
      {objects.map((o, i) => {
        const k = keyOf(i);
        return (
          <primitive
            key={layout.placements[i].key}
            object={o}
            onPointerOver={k ? (e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); hover(k); document.body.style.cursor = "pointer"; } : undefined}
            onPointerOut={k ? () => { hover(null); document.body.style.cursor = ""; } : undefined}
            onClick={k ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); select(k, { fly: false }); } : undefined}
            onDoubleClick={k ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); select(k, { fly: true }); } : undefined}
          />
        );
      })}
    </group>
  );
}
