import { useEffect, useMemo, useRef } from "react";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { Select } from "@react-three/postprocessing";
import { Color, Mesh, MeshStandardMaterial, Object3D, Quaternion, Vector3 } from "three";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { Graph } from "../data/types";
import { verifyTwin } from "./verify";

const RED = new Color(0.62, 0.035, 0.03);
const VISUAL_TURNS = 5;          // real handwheels need ~30 turns; show 5 so the motion stays readable

interface Anim {
  nodeId: string;
  kind: "valve" | "pump";
  rotors: { o: Object3D; q0: Quaternion; axis: Vector3 }[];
  stems: { o: Object3D; p0: Vector3; axis: Vector3; stroke: number }[];
  tint: { m: MeshStandardMaterial; c0: Color }[];
  f: number;          // valve: 0 open .. 1 closed;  pump: speed 0..1
  angle: number;
}

function neighbours(graph: Graph, id: string): Set<string> {
  const s = new Set([id]);
  for (const e of graph.edges) {
    if (e.from === id) s.add(e.to);
    if (e.to === id) s.add(e.from);
  }
  return s;
}

/** One cloned asset per placement; valves and pumps get their own materials for state tints. */
export function Twin({ layout, lib, graph }: { layout: TwinLayout; lib: LoadedLib; graph: Graph }) {
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const isolated = useApp((s) => s.isolated);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const set = useApp((s) => s.set);

  const { objects, anims } = useMemo(() => {
    const anims: Anim[] = [];
    const types = new Map(graph.nodes.map((n) => [n.id, n.type]));
    const objects = layout.placements.map((p) => {
      const o: Object3D = lib.scenes[p.asset].clone(true);
      o.matrixAutoUpdate = false;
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
      const t = p.nodeId ? types.get(p.nodeId) : undefined;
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
          if (t === "valve" && m.isMesh && !Array.isArray(m.material)) {
            const mat = (m.material as MeshStandardMaterial).clone();
            m.material = mat;
            if (/^paint_body/.test(mat.name)) a.tint.push({ m: mat, c0: mat.color.clone() });
          }
        });
        anims.push(a);
      }
      return o;
    });
    return { objects, anims };
  }, [layout, lib, graph]);

  // isolate: hide everything but the node, its neighbours and the pipes between them
  const visible = useMemo(() => {
    if (!isolated) return null;
    const keep = neighbours(graph, isolated);
    const edges = new Set(graph.edges.filter((e) => keep.has(e.from) && keep.has(e.to)).map((e) => e.id));
    return layout.placements.map((p) => (p.nodeId ? keep.has(p.nodeId) : p.edgeId ? edges.has(p.edgeId) : false));
  }, [isolated, graph, layout]);
  useEffect(() => objects.forEach((o, i) => (o.visible = visible ? visible[i] : true)), [objects, visible]);
  useEffect(() => {
    const t = setTimeout(() => {
      const rep = verifyTwin(layout, objects);
      (window as unknown as Record<string, unknown>).__verify = rep;
      if (rep.supports.ok !== rep.supports.count || rep.placementsPerNode.duplicates.length || rep.coincident.length) console.warn("[verify]", rep);
    }, 300);
    return () => clearTimeout(t);
  }, [layout, objects]);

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
  const isOn = (i: number, s: { kind: string; id: string } | null) => {
    if (!s) return false;
    const p = layout.placements[i];
    return s.kind === "node" ? p.nodeId === s.id : p.edgeId === s.id && !p.nodeId;
  };

  return (
    <group>
      {objects.map((o, i) => {
        const k = keyOf(i);
        const p = layout.placements[i];
        return (
          <Select key={p.key} enabled={isOn(i, selected) || isOn(i, hovered)}>
            <primitive
              object={o}
              onPointerOver={k ? (e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); hover(k); document.body.style.cursor = "pointer"; } : undefined}
              onPointerOut={k ? () => { hover(null); document.body.style.cursor = ""; } : undefined}
              onClick={k ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); select(k); } : undefined}
              onDoubleClick={k?.kind === "node" ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); set({ isolated: k.id }); select(k); } : undefined}
            />
          </Select>
        );
      })}
    </group>
  );
}
