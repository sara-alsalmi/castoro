/**
 * Review mode "Read as" preview: when the engineer picks another type, the part on screen fades and
 * shrinks a little, the twin is rebuilt with the new type, and the new part grows back in (about 350 ms
 * in all, ease-out, no bounce). The camera does not move. Reduced motion: the swap is instant.
 */
import { Matrix4, Mesh, MeshStandardMaterial, Object3D, Vector3 } from "three";

export const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

export interface SwapObj { o: Object3D; base: Matrix4; c: Vector3 }

const live = new Map<string, SwapObj[]>();       // node id (or "edge:" + edge id) -> its placements on screen
const pendingIn = new Set<string>();
const OUT_MS = 160, IN_MS = 190;

function apply(objs: SwapObj[], s: number, op: number) {
  const t = new Matrix4(), k = new Matrix4(), b = new Matrix4();
  for (const { o, base, c } of objs) {
    t.makeTranslation(c.x, c.y, c.z).multiply(k.makeScale(s, s, s)).multiply(b.makeTranslation(-c.x, -c.y, -c.z));
    o.matrix.copy(base).multiply(t);
    o.matrixWorldNeedsUpdate = true;
    o.traverse((x) => {
      const m = x as Mesh;
      if (!m.isMesh || m.userData.outline || Array.isArray(m.material)) return;
      const mat = m.material as MeshStandardMaterial;
      if (!mat.visible) return;                       // invisible pick boxes
      const tr = op < 0.999;
      if (mat.transparent !== tr) { mat.transparent = tr; mat.needsUpdate = true; }
      mat.opacity = op;
    });
  }
}

function play(objs: SwapObj[], dir: "in" | "out", ms: number): Promise<void> {
  return new Promise((done) => {
    const t0 = performance.now();
    const step = (now: number) => {
      const u = Math.min(1, (now - t0) / ms);
      const e = 1 - Math.pow(1 - u, 3);              // ease-out cubic, no overshoot
      if (dir === "out") apply(objs, 1 - 0.35 * e, 1 - e);
      else apply(objs, 0.65 + 0.35 * e, e);
      if (u < 1) requestAnimationFrame(step);
      else done();
    };
    requestAnimationFrame(step);
  });
}

/** The twin on screen registers its node placements (called on every mount). */
export function registerTwin(map: Map<string, SwapObj[]>): void {
  live.clear();
  map.forEach((v, k) => live.set(k, v));
  const objs = [...pendingIn].flatMap((k) => live.get(k) ?? []);
  pendingIn.clear();
  if (!objs.length) return;
  apply(objs, 0.65, 0);
  void play(objs, "in", IN_MS);
}

/** Fade the part out; the next twin that registers grows it back in. */
export async function swapOut(nodeId: string): Promise<void> {
  return swapOutMany([nodeId]);
}

/** Approval: the changed parts and pipes fade out together; the next twin grows them back in. */
export async function swapOutMany(keys: string[], ms = OUT_MS): Promise<void> {
  const have = keys.filter((k) => live.has(k));
  const objs = have.flatMap((k) => live.get(k)!);
  if (!objs.length || reducedMotion()) return;
  await play(objs, "out", ms);
  have.forEach((k) => pendingIn.add(k));
}
