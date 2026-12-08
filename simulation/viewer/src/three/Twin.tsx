import { useEffect, useMemo, useRef } from "react";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { Box3, BoxGeometry, Color, Matrix4, Mesh, MeshBasicMaterial, MeshStandardMaterial, Object3D, Quaternion, Vector3 } from "three";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import { useApp, valveStateOf, pumpStateOf } from "../store";
import type { Graph } from "../data/types";
import { verifyTwin } from "./verify";
import { attachOutline } from "./outline";
import { serviceIndex } from "./service";
import { reviewIndex } from "../ui/model";
import { itemLevels, reviewRows } from "../ui/confidence";
import { registerTwin, type SwapObj } from "./swap";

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
}

const proxyMat = new MeshBasicMaterial({ visible: false });
const NEUTRAL = 0.92;     // paint zones are baked at this grey: colour = paint / NEUTRAL

/** One cloned asset per placement. Every placement gets its own materials (state tints, selection
 *  glow); geometry and textures stay shared. Small items get an invisible, larger pick box. */
export function useTwinObjects(layout: TwinLayout, lib: LoadedLib, graph: Graph): TwinObjects {
  return useMemo(() => {
    const anims: Anim[] = [];
    const types = new Map(graph.nodes.map((n) => [n.id, n.type]));
    const meshes: Mesh[][] = [];
    const svc = serviceIndex(graph);
    // supports: one shared galvanized material per original support material
    const galv = new Map<MeshStandardMaterial, MeshStandardMaterial>();
    const galvanized = (m: MeshStandardMaterial) => {
      if (!galv.has(m)) {
        const g = m.clone();
        if (/^paint_support/.test(m.name)) { g.color.setRGB(0.33, 0.345, 0.35).multiplyScalar(1 / NEUTRAL); g.roughness = Math.min(1, m.roughness * 1.1); }
        galv.set(m, g);
      }
      return galv.get(m)!;
    };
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
      const own: Mesh[] = [];
      o.traverse((c) => {
        const m = c as Mesh;
        if (!m.isMesh) return;
        own.push(m);
        if (Array.isArray(m.material)) return;
        if (p.support) { m.material = galvanized(m.material as MeshStandardMaterial); return; }
        m.material = (m.material as MeshStandardMaterial).clone();
      });
      // pipe service colour from the line number (ACW / CW = green) on the pipe paint zone
      const service = (p.edgeId && !p.nodeId ? svc.edge.get(p.edgeId) : undefined) ?? (p.nodeId ? svc.node.get(p.nodeId) : undefined);
      if (service) for (const m of own) {
        const mat = m.material as MeshStandardMaterial;
        if (!Array.isArray(mat) && /^paint_pipe/.test(mat.name)) mat.color.set(service.basic).multiplyScalar(1 / NEUTRAL);
      }
      meshes.push(own);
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
    return { objects, meshes, anims };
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
export function useHighlights(twin: TwinObjects, layout: TwinLayout, graph: Graph, colors: { accent: string; near: string; hover: string; review: string; confNeed: string; current: string; change: string; dim: string; pass: string; fail: string; needs: string; applied: string }) {
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const reviewing = useApp((s) => s.reviewOpen);
  const current = useApp((s) => (s.reviewOpen ? s.reviewCurrent : null));
  const matchOf = (s: { kind: string; id: string } | null) => (i: number) => {
    if (!s) return false;
    const p = layout.placements[i];
    return s.kind === "node" ? p.nodeId === s.id : p.edgeId === s.id && !p.nodeId;
  };
  const keyAt = (i: number) => {
    const p = layout.placements[i];
    return p.nodeId ? `node:${p.nodeId}` : p.edgeId ? `edge:${p.edgeId}` : null;
  };
  // Review mode: no selection accent, glow or connected-run outline; the card's part gets a brown outline
  const sel = useMemo(() => (reviewing ? [] : layout.placements.map((_, i) => i).filter(matchOf(selected))), [selected, layout, reviewing]); // eslint-disable-line react-hooks/exhaustive-deps
  const near = useMemo(() => {
    if (reviewing || selected?.kind !== "node") return [];
    const run = connectedRun(graph, selected.id);
    return layout.placements.map((p, i) => ((p.edgeId && run.edges.has(p.edgeId) && !p.nodeId) || (p.nodeId && run.nodes.has(p.nodeId)) ? i : -1)).filter((i) => i >= 0);
  }, [selected, layout, graph, reviewing]);
  const hov = useMemo(() => (hovered && selected && hovered.id === selected.id ? [] : layout.placements.map((_, i) => i).filter(matchOf(hovered))), [hovered, selected, layout]); // eslint-disable-line react-hooks/exhaustive-deps
  const cur = useMemo(() => (current ? layout.placements.map((_, i) => i).filter((i) => keyAt(i) === current) : []), [current, layout]); // eslint-disable-line react-hooks/exhaustive-deps

  // items a person should check (see reviewReasons): thin outline, under the selection's
  const review = useMemo(() => {
    const ids = reviewIndex(graph);
    return layout.placements.map((p, i) => (p.nodeId && ids.has(p.nodeId) && p.nodeId !== selected?.id ? i : -1)).filter((i) => i >= 0);
  }, [graph, layout, selected]);
  useEffect(() => attachOutline(review.flatMap((i) => twin.meshes[i]), { color: colors.review, px: 1.5 }, 4, 16), [review, twin, colors.review]);

  // drawing-reading confidence (Confidence toggle): one thin blue outline on every part still to confirm;
  // values confirmed or fixed by the engineer are never outlined. No levels, colours or numbers here.
  const showConf = useApp((s) => s.confidence);
  const th = useApp((s) => s.thresholds);
  const need = useMemo(() => {
    if (!showConf) return [];
    const lv = itemLevels(reviewRows(graph, th));
    return layout.placements.map((_, i) => i).filter((i) => {
      const k = keyAt(i);
      return !!k && lv.has(k) && k !== current && !(!reviewing && selected && k === `${selected.kind}:${selected.id}`);
    });
  }, [graph, layout, th, showConf, selected, current, reviewing]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => attachOutline(need.flatMap((i) => twin.meshes[i]), { color: colors.confNeed, px: 1.5 }, 4, 32), [need, twin, colors.confNeed]);
  useEffect(() => attachOutline(cur.flatMap((i) => twin.meshes[i]), { color: colors.current, px: 2.5 }, 7, 64), [cur, twin, colors.current]);
  useEffect(() => attachOutline(near.flatMap((i) => twin.meshes[i]), { color: colors.near, px: 2 }, 5, 1), [near, twin, colors.near]);
  useEffect(() => attachOutline(hov.flatMap((i) => twin.meshes[i]), { color: colors.hover, px: 1.5 }, 6, 2), [hov, twin, colors.hover]);
  useEffect(() => attachOutline(sel.flatMap((i) => twin.meshes[i]), { color: colors.accent, px: 2.5, xray: true, dash: 3 }, 8, 4), [sel, twin, colors.accent]);

  // open change request (Castor): the changed items get an outline, everything outside the affected area is dimmed
  const crArea = useApp((s) => s.crArea);
  const crIdx = useMemo(() => {
    if (!crArea || reviewing) return null;
    const nodes = new Set(crArea.nodes), edges = new Set(crArea.edges);
    const cn = new Set(crArea.changedNodes), ce = new Set(crArea.changedEdges);
    // worst verdict of the checks that read each item: FAIL > NEEDS DATA > PASS (NOT RUN colours nothing)
    const rank: Record<string, number> = { PASS: 1, "NEEDS DATA": 2, FAIL: 3 };
    const worst = new Map<string, string>();
    for (const r of crArea.results ?? []) {
      if (!rank[r.verdict]) continue;
      for (const k of [...r.nodes.map((n) => `node:${n}`), ...r.edges.map((e) => `edge:${e}`)]) {
        const cur = worst.get(k);
        if (!cur || rank[r.verdict] > rank[cur]) worst.set(k, r.verdict);
      }
    }
    const inArea: number[] = [], changed: number[] = [], pass: number[] = [], fail: number[] = [], needs: number[] = [];
    layout.placements.forEach((p, i) => {
      if (p.nodeId ? nodes.has(p.nodeId) : p.edgeId ? edges.has(p.edgeId) : false) inArea.push(i);
      const v = worst.get(p.nodeId ? `node:${p.nodeId}` : `edge:${p.edgeId}`);
      if (v) (v === "FAIL" ? fail : v === "PASS" ? pass : needs).push(i);
      else if (p.nodeId ? cn.has(p.nodeId) : p.edgeId ? ce.has(p.edgeId) : false) changed.push(i);
    });
    return { inArea, changed, pass, fail, needs };
  }, [crArea, layout, reviewing]);
  useEffect(() => attachOutline((crIdx?.changed ?? []).filter((i) => !sel.includes(i)).flatMap((i) => twin.meshes[i]),
    { color: colors.change, px: 2.5 }, 7, 8), [crIdx, sel, twin, colors.change]);
  // verdict colours (same as the chips in the Castor panel); the legend over the twin explains them
  useEffect(() => attachOutline((crIdx?.pass ?? []).filter((i) => !sel.includes(i)).flatMap((i) => twin.meshes[i]),
    { color: colors.pass, px: 3.5 }, 7, 8), [crIdx, sel, twin, colors.pass]);
  useEffect(() => attachOutline((crIdx?.fail ?? []).filter((i) => !sel.includes(i)).flatMap((i) => twin.meshes[i]),
    { color: colors.fail, px: 3.5 }, 7, 8), [crIdx, sel, twin, colors.fail]);
  useEffect(() => attachOutline((crIdx?.needs ?? []).filter((i) => !sel.includes(i)).flatMap((i) => twin.meshes[i]),
    { color: colors.needs, px: 3.5 }, 7, 8), [crIdx, sel, twin, colors.needs]);
  // and a light tint in the same colour, so a green pass still reads on a green pipe (own material copies:
  // materials are shared between parts)
  useEffect(() => {
    if (!crIdx) return;
    const groups: [number[], string][] = [[crIdx.pass, colors.pass], [crIdx.fail, colors.fail], [crIdx.needs, colors.needs]];
    const swapped: { mesh: Mesh; mat: MeshStandardMaterial }[] = [];
    for (const [idx, col] of groups) {
      const c = new Color(col);
      for (const i of idx) for (const m of twin.meshes[i]) {
        const mat = m.material as MeshStandardMaterial;
        if (Array.isArray(mat) || !mat.emissive || m.userData.hitProxy || /glass|dial|display|lcd/.test(mat.name)) continue;
        const own = mat.clone();
        own.emissive.copy(c);
        own.emissiveIntensity = 0.28;
        m.material = own;
        swapped.push({ mesh: m, mat });
      }
    }
    return () => swapped.forEach(({ mesh, mat }) => { (mesh.material as MeshStandardMaterial).dispose(); mesh.material = mat; });
  }, [crIdx, twin, colors.pass, colors.fail, colors.needs]);

  // an approved change: the applied items keep an amber outline until the next change request
  const applied = useApp((s) => s.applied);
  const appliedIdx = useMemo(() => {
    if (!applied || crArea || reviewing) return [];
    const n = new Set(applied.nodes), e = new Set(applied.edges);
    return layout.placements.flatMap((p, i) => ((p.nodeId ? n.has(p.nodeId) : p.edgeId ? e.has(p.edgeId) : false) ? [i] : []));
  }, [applied, crArea, layout, reviewing]);
  useEffect(() => attachOutline(appliedIdx.filter((i) => !sel.includes(i)).flatMap((i) => twin.meshes[i]),
    { color: colors.applied, px: 3.5 }, 7, 8), [appliedIdx, sel, twin, colors.applied]);
  useEffect(() => {
    if (!crIdx) return;
    const dimC = new Color(colors.dim);
    const keep = new Set([...crIdx.inArea, ...crIdx.changed]);
    const seen = new Set<MeshStandardMaterial>();
    const touched: { m: MeshStandardMaterial; c: Color }[] = [];
    // materials are shared between parts: clone the ones outside the area once, so dimming never reaches inside
    const swapped: { mesh: Mesh; mat: MeshStandardMaterial }[] = [];
    const inside = new Set<MeshStandardMaterial>();
    keep.forEach((i) => twin.meshes[i].forEach((m) => inside.add(m.material as MeshStandardMaterial)));
    twin.meshes.forEach((ms, i) => {
      if (keep.has(i)) return;
      for (const m of ms) {
        let mat = m.material as MeshStandardMaterial;
        if (Array.isArray(mat) || !mat.color) continue;
        if (inside.has(mat)) { swapped.push({ mesh: m, mat }); mat = mat.clone(); m.material = mat; }
        if (seen.has(mat)) continue;
        seen.add(mat);
        touched.push({ m: mat, c: mat.color.clone() });
        mat.color.lerp(dimC, 0.6);
      }
    });
    return () => {
      touched.forEach(({ m, c }) => m.color.copy(c));
      swapped.forEach(({ mesh, mat }) => { (mesh.material as MeshStandardMaterial).dispose(); mesh.material = mat; });
    };
  }, [crIdx, twin, colors.dim]);

  // Review mode: everything but the card's part a little darker
  useEffect(() => {
    if (!reviewing) return;
    const keep = new Set(cur);
    const seen = new Set<MeshStandardMaterial>();
    const touched: { m: MeshStandardMaterial; c: Color }[] = [];
    twin.meshes.forEach((ms, i) => {
      if (keep.has(i)) return;
      for (const m of ms) {
        const mat = m.material as MeshStandardMaterial;
        if (Array.isArray(mat) || !mat.color || seen.has(mat)) continue;
        seen.add(mat);
        touched.push({ m: mat, c: mat.color.clone() });
        mat.color.multiplyScalar(0.8);
      }
    });
    return () => touched.forEach(({ m, c }) => m.color.copy(c));
  }, [reviewing, cur, twin]);

  // node placements for the "Read as" swap animation (centre in each object's own frame)
  useEffect(() => {
    const map = new Map<string, SwapObj[]>();
    const inv = new Matrix4(), box = new Box3(), c = new Vector3();
    layout.placements.forEach((p, i) => {
      const key = p.nodeId ?? (p.edgeId ? `edge:${p.edgeId}` : null);
      if (!key) return;
      const o = twin.objects[i];
      o.updateMatrixWorld(true);
      box.setFromObject(o).getCenter(c);
      const base = o.matrix.clone();
      const local = c.clone().applyMatrix4(inv.copy(base).invert());
      map.set(key, [...(map.get(key) ?? []), { o, base, c: local }]);
    });
    registerTwin(map);
  }, [twin, layout]);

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

export function Twin({ twin, layout, lib, graph }: { twin: TwinObjects; layout: TwinLayout; lib: LoadedLib; graph: Graph }) {
  const isolated = useApp((s) => s.isolated);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const set = useApp((s) => s.set);
  const { objects, anims } = twin;

  // isolate: hide everything but the node, its neighbours and the pipes between them
  const visible = useMemo(() => {
    if (!isolated) return null;
    const keep = new Set([isolated, ...graph.edges.flatMap((e) => (e.from === isolated ? [e.to] : e.to === isolated ? [e.from] : []))]);
    const edges = new Set(graph.edges.filter((e) => keep.has(e.from) && keep.has(e.to)).map((e) => e.id));
    return layout.placements.map((p) => (p.nodeId ? keep.has(p.nodeId) : p.edgeId ? edges.has(p.edgeId) : false));
  }, [isolated, graph, layout]);
  useEffect(() => objects.forEach((o, i) => (o.visible = visible ? visible[i] : true)), [objects, visible]);
  useEffect(() => {
    const t = setTimeout(() => {
      const rep = verifyTwin(layout, objects, lib.index);
      (window as unknown as Record<string, unknown>).__verify = rep;
      if (rep.supports.ok !== rep.supports.count || rep.placementsPerNode.duplicates.length || rep.openEnds.length || rep.backtracks.length) console.warn("[verify]", rep);
    }, 300);
    return () => clearTimeout(t);
  }, [layout, objects, lib]);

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
      {objects.map((o, i) => {
        const k = keyOf(i);
        return (
          <primitive
            key={layout.placements[i].key}
            object={o}
            onPointerOver={k ? (e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); hover(k); document.body.style.cursor = "pointer"; } : undefined}
            onPointerOut={k ? () => { hover(null); document.body.style.cursor = ""; } : undefined}
            onClick={k ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); select(k); } : undefined}
            onDoubleClick={k?.kind === "node" ? (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); set({ isolated: k.id }); select(k); } : undefined}
          />
        );
      })}
    </group>
  );
}
