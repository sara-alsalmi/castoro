import { Box3, Mesh, Object3D, Vector3 } from "three";
import type { TwinLayout } from "./layout";

export interface SupportCheck { key: string; asset: string; pipeY: number; gapMm: number; offsetMm: number; postOffsetMm: number; baseYmm: number; ok: boolean }
export interface VerifyReport {
  placementsPerNode: { duplicates: string[]; nodes: number };
  coincident: string[];
  supports: { count: number; ok: number; maxGapMm: number; maxOffsetMm: number; maxBaseMm: number; rows: SupportCheck[] };
}

const TOL_GAP = 3, TOL_OFF = 2, TOL_BASE = 2;   // mm

/** Measures the rendered objects (world space, after all transforms) - not the layout's intent. */
export function verifyTwin(layout: TwinLayout, objects: Object3D[]): VerifyReport {
  const per = new Map<string, number>();
  for (const p of layout.placements) if (p.nodeId) per.set(p.nodeId, (per.get(p.nodeId) ?? 0) + 1);
  const duplicates = [...per.entries()].filter(([, c]) => c > 1).map(([id, c]) => `${id} x${c}`);

  // two node models of the same asset closer than 5 cm = a ghost copy
  const coincident: string[] = [];
  const nodes = layout.placements.map((p, i) => ({ p, i })).filter(({ p }) => p.nodeId);
  for (let a = 0; a < nodes.length; a++) for (let b = a + 1; b < nodes.length; b++) {
    const A = nodes[a].p, B = nodes[b].p;
    if (A.asset !== B.asset) continue;
    const d = new Vector3().setFromMatrixPosition(A.matrix).distanceTo(new Vector3().setFromMatrixPosition(B.matrix));
    if (d < 0.05) coincident.push(`${A.nodeId} / ${B.nodeId} (${(d * 1000).toFixed(0)} mm)`);
  }

  const rows: SupportCheck[] = [];
  layout.placements.forEach((p, i) => {
    if (!p.support) return;
    const o = objects[i];
    o.updateMatrixWorld(true);
    const { pipe, dir, r } = p.support;
    const across = new Vector3(-dir.z, 0, dir.x).normalize();
    const head = o.getObjectByName("head");
    let minRad = Infinity;
    const v = new Vector3();
    head?.traverse((m) => {
      const g = (m as Mesh).geometry;
      if (!g) return;
      const pos = g.attributes.position;
      for (let k = 0; k < pos.count; k++) {
        v.fromBufferAttribute(pos, k).applyMatrix4(m.matrixWorld);
        const w = v.clone().sub(pipe);
        if (Math.abs(w.dot(dir)) > 0.13 || w.y > 0) continue;       // shoe length, lower half only
        const acr = w.dot(across);
        if (Math.abs(acr) > r) continue;
        minRad = Math.min(minRad, Math.hypot(acr, w.y));
      }
    });
    const hb = head ? new Box3().setFromObject(head).getCenter(new Vector3()) : new Vector3();
    const offset = Math.abs(hb.clone().sub(pipe).dot(across));
    const posts = ["post", "post_l", "post_r"].map((n) => o.getObjectByName(n)).filter(Boolean) as Object3D[];
    const pc = posts.reduce((s, q) => s.add(new Box3().setFromObject(q).getCenter(new Vector3())), new Vector3()).multiplyScalar(1 / Math.max(1, posts.length));
    const postOffset = Math.abs(pc.clone().sub(pipe).dot(across));
    const baseY = new Box3().setFromObject(o.getObjectByName("base") ?? o).min.y;
    const gapMm = (minRad - r) * 1000, offsetMm = offset * 1000, postOffsetMm = postOffset * 1000, baseYmm = baseY * 1000;
    rows.push({ key: p.key, asset: p.asset, pipeY: +pipe.y.toFixed(3), gapMm: +gapMm.toFixed(2), offsetMm: +offsetMm.toFixed(2), postOffsetMm: +postOffsetMm.toFixed(2), baseYmm: +baseYmm.toFixed(2),
      ok: Math.abs(gapMm) <= TOL_GAP && offsetMm <= TOL_OFF && postOffsetMm <= TOL_OFF && Math.abs(baseYmm) <= TOL_BASE });
  });
  const max = (f: (r: SupportCheck) => number) => rows.reduce((m, r) => Math.max(m, Math.abs(f(r))), 0);
  return {
    placementsPerNode: { duplicates, nodes: per.size },
    coincident,
    supports: { count: rows.length, ok: rows.filter((r) => r.ok).length, maxGapMm: +max((r) => r.gapMm).toFixed(2), maxOffsetMm: +Math.max(max((r) => r.offsetMm), max((r) => r.postOffsetMm)).toFixed(2), maxBaseMm: +max((r) => r.baseYmm).toFixed(2), rows },
  };
}
