import { Box3, Mesh, Object3D } from "three";
import { GLTFLoader, type GLTF } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import type { AssetIndex } from "../data/types";
import type { AssetLib } from "./layout";

const draco = new DRACOLoader().setDecoderPath("draco/");
const loader = new GLTFLoader().setDRACOLoader(draco);
const cache = new Map<string, Promise<GLTF>>();
let indexPromise: Promise<AssetIndex> | null = null;

export function loadAssetIndex(): Promise<AssetIndex> {
  indexPromise ??= fetch("assets-opt/index.json").then((r) => r.json());
  return indexPromise;
}

export function loadAsset(index: AssetIndex, name: string): Promise<GLTF> {
  let p = cache.get(name);
  if (!p) {
    p = loader.loadAsync(index.assets[name].url).then((g) => {
      g.scene.traverse((o) => {
        if ((o as Mesh).isMesh) { o.castShadow = true; o.receiveShadow = true; }
      });
      return g;
    });
    cache.set(name, p);
  }
  return p;
}

const FLOOR_PART = /^(legs?|saddles?|ladder|skirt|supports?|stand)$/i;

export interface LoadedLib extends AssetLib {
  scenes: Record<string, Object3D>;
}

/** Load every asset the layout can use (fittings + the node assets) and measure their bounds. */
export async function loadLib(names: string[]): Promise<LoadedLib> {
  const index = await loadAssetIndex();
  const all = [...new Set([...names, "pipe_nps6", "elbow_90_nps6", "flange_wn_nps6", "reducer_nps6x5", "tee_nps6", "pipe_support_tpost", "pipe_support_frame"])];
  const gltfs = await Promise.all(all.map((n) => loadAsset(index, n)));
  const bounds: Record<string, Box3> = {};
  const parts: Record<string, Record<string, Box3>> = {};
  const scenes: Record<string, Object3D> = {};
  const floorParts: Record<string, { name: string; y0: number; y1: number }[]> = {};
  all.forEach((n, i) => {
    const root = gltfs[i].scene;
    scenes[n] = root;
    root.updateMatrixWorld(true);
    bounds[n] = new Box3().setFromObject(root);
    parts[n] = {};
    root.traverse((o) => {
      if (o !== root && o.name && !o.name.startsWith("port_")) {
        const b = new Box3().setFromObject(o);
        if (!b.isEmpty()) parts[n][o.name] = b;
      }
    });
    // legs / saddles / ladder standing on the floor: stretched down when the item is lifted
    const named: Object3D[] = [];
    root.traverse((c) => { if (FLOOR_PART.test(c.name)) named.push(c); });
    const fp = named.map((c) => ({ name: c.name, b: new Box3().setFromObject(c) }))
      .filter(({ b }) => !b.isEmpty() && b.min.y <= bounds[n].min.y + 0.03).map(({ name, b }) => ({ name, y0: b.min.y, y1: b.max.y }));
    if (fp.length) floorParts[n] = fp;
  });
  return { index, bounds, parts, floorParts, scenes };
}
