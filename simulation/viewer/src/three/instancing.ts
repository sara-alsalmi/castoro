/**
 * Draw-call reduction: placements of the same asset (pipes, elbows, flanges, reducers, tees,
 * instruments, off-page markers) are drawn as one InstancedMesh per asset part. Every
 * instance carries its object's material colour (service colour, weathering, heatmap later)
 * as instanceColor. The per-placement objects stay in the scene, invisible, for picking; while
 * an item is selected / hovered / highlighted its real object is shown and its instance hidden.
 */
import { Color, InstancedMesh, Matrix4, Mesh, MeshStandardMaterial, Object3D } from "three";
import type { TwinLayout } from "./layout";

const INSTANCED_KINDS = new Set(["pipe", "fitting", "instrument", "marker"]);

export interface Instances {
  root: Object3D;
  /** placement index -> its slots (InstancedMesh + instance id) */
  slots: Map<number, { mesh: InstancedMesh; id: number; matrix: Matrix4 }[]>;
  setVisible(i: number, visible: boolean): void;
  has(i: number): boolean;
}

const ZERO = new Matrix4().makeScale(0, 0, 0);

export function buildInstances(layout: TwinLayout, objects: Object3D[]): Instances {
  const root = new Object3D();
  root.matrixAutoUpdate = false;
  const slots = new Map<number, { mesh: InstancedMesh; id: number; matrix: Matrix4 }[]>();
  // group placements by asset
  const byAsset = new Map<string, number[]>();
  layout.placements.forEach((p, i) => {
    if (!INSTANCED_KINDS.has(p.kind) || p.support || p.parts) return;
    if (!objects[i] || !objects[i].children.length) return;
    byAsset.set(p.asset, [...(byAsset.get(p.asset) ?? []), i]);
  });
  for (const [, idx] of byAsset) {
    if (idx.length < 2) continue;
    // per placement: its meshes in a stable order (same asset -> same structure after merging)
    const lists = idx.map((i) => {
      const o = objects[i];
      o.updateMatrixWorld(true);
      const inv = new Matrix4().copy(o.matrixWorld).invert();
      const ms: { m: Mesh; local: Matrix4 }[] = [];
      o.traverse((c) => {
        const m = c as Mesh;
        if (!m.isMesh || m.userData.hitProxy || m.userData.outline || Array.isArray(m.material)) return;
        ms.push({ m, local: new Matrix4().multiplyMatrices(inv, m.matrixWorld) });
      });
      return ms;
    });
    const n0 = lists[0].length;
    if (!lists.every((l) => l.length === n0 && l.every((x, k) => x.m.geometry === lists[0][k].m.geometry))) continue;
    for (let k = 0; k < n0; k++) {
      const tmpl = lists[0][k].m;
      const mat = (tmpl.material as MeshStandardMaterial).clone();
      mat.color.set(1, 1, 1);                       // colour comes from instanceColor
      const im = new InstancedMesh(tmpl.geometry, mat, idx.length);
      im.castShadow = im.receiveShadow = true;
      im.frustumCulled = false;                     // instances span the whole site
      idx.forEach((i, j) => {
        const world = new Matrix4().multiplyMatrices(objects[i].matrixWorld, lists[j][k].local);
        im.setMatrixAt(j, world);
        im.setColorAt(j, new Color().copy((lists[j][k].m.material as MeshStandardMaterial).color));
        slots.set(i, [...(slots.get(i) ?? []), { mesh: im, id: j, matrix: world }]);
      });
      im.instanceMatrix.needsUpdate = true;
      if (im.instanceColor) im.instanceColor.needsUpdate = true;
      im.computeBoundingSphere();
      root.add(im);
    }
  }
  // the instanced placements' own objects are only shown on demand
  for (const i of slots.keys()) objects[i].visible = false;
  return {
    root,
    slots,
    has: (i) => slots.has(i),
    setVisible(i, visible) {
      const s = slots.get(i);
      if (!s) return;
      for (const { mesh, id, matrix } of s) {
        mesh.setMatrixAt(id, visible ? matrix : ZERO);
        mesh.instanceMatrix.needsUpdate = true;
      }
    },
  };
}
