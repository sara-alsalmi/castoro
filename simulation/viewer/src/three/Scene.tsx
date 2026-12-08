import { Suspense, useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { CameraControls, ContactShadows, Environment, GizmoHelper, GizmoViewcube, RoundedBox } from "@react-three/drei";
import { EffectComposer, N8AO, SMAA, ToneMapping } from "@react-three/postprocessing";
import "./n8aoPatch";
import { outlineResolution } from "./outline";
import { ToneMappingMode } from "postprocessing";
import { Box3, CanvasTexture, Color, PerspectiveCamera, Ray, RepeatWrapping, SRGBColorSpace, Vector3 } from "three";
import { LabelProjector } from "./labels";
import { Twin, useHighlights, useTwinObjects } from "./Twin";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import type { Graph } from "../data/types";
import { useApp } from "../store";

export type ViewPreset = "overview" | "top";

/** Layouts rebuilt in place (after a Review-mode fix): the camera stays where it is. */
export const keepCamera = new WeakSet<object>();
export interface Theme3D { background: string; slab: string; plinth: string; ground: string; outline: string; hover: string; review: string; cube: string; cubeText: string; confNeed: string; current: string; change: string; pass: string; fail: string; needs: string; applied: string }

export const THEMES_3D: Record<"dark" | "light", Theme3D> = {
  dark: { background: "#1a1d21", slab: "#b9b5ad", plinth: "#c6c2ba", ground: "#17191c", outline: "#ffb238", hover: "#1c2530", review: "#f2c14b", cube: "#1e2329", cubeText: "#c9ced5", confNeed: "#5f8fac", current: "#472f26", change: "#a48cf0", pass: "#4cc38a", fail: "#ef5a52", needs: "#f2a93b", applied: "#f2a93b" },
  light: { background: "#e9e6df", slab: "#c9c5bc", plinth: "#d4d0c7", ground: "#dcd8cf", outline: "#ff8a00", hover: "#1c2530", review: "#d99a00", cube: "#f7f5ef", cubeText: "#3a4552", confNeed: "#5f8fac", current: "#472f26", change: "#6f4fd8", pass: "#1d7a50", fail: "#b3302a", needs: "#c56c0f", applied: "#c56c0f" },
};

/** ~50 mm lens on a 24 mm (full-frame height) sensor: vertical FOV = 2*atan(12/50) */
export const LENS_FOV = 27;

// ------------------------------------------------------------------ concrete
const JOINT = 6;  // m between expansion joints
function concreteTexture(): CanvasTexture {
  const n = 1024, c = document.createElement("canvas");
  c.width = c.height = n;
  const g = c.getContext("2d")!;
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, n, n);
  // mottled trowel marks
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < 2600; i++) {
    const x = rnd() * n, y = rnd() * n, r = 6 + rnd() * 60;
    const v = 228 + Math.floor(rnd() * 27);
    g.fillStyle = `rgba(${v},${v},${v - 3},${0.05 + rnd() * 0.08})`;
    g.beginPath(); g.ellipse(x, y, r, r * (0.4 + rnd() * 0.6), rnd() * Math.PI, 0, Math.PI * 2); g.fill();
  }
  for (let i = 0; i < 9000; i++) {               // aggregate speckle
    const v = 150 + Math.floor(rnd() * 90);
    g.fillStyle = `rgba(${v},${v},${v},${0.25 + rnd() * 0.3})`;
    g.fillRect(rnd() * n, rnd() * n, 1 + rnd() * 1.6, 1 + rnd() * 1.6);
  }
  // expansion joint (tile edge): dark saw-cut line + soft bevel
  g.fillStyle = "rgba(70,68,64,0.85)";
  g.fillRect(0, 0, n, 3); g.fillRect(0, 0, 3, n);
  g.fillStyle = "rgba(120,118,112,0.25)";
  g.fillRect(0, 3, n, 4); g.fillRect(3, 0, 4, n);
  const t = new CanvasTexture(c);
  t.wrapS = t.wrapT = RepeatWrapping;
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function Slab({ pad, theme }: { pad: TwinLayout["pad"]; theme: Theme3D }) {
  const tex = useMemo(concreteTexture, []);
  const { w, d } = pad;
  const map = useMemo(() => { const t = tex.clone(); t.repeat.set(w / JOINT, d / JOINT); t.needsUpdate = true; return t; }, [tex, w, d]);
  return (
    <group position={[pad.cx, 0, pad.cz]}>
      <mesh position={[0, -0.1, 0]} receiveShadow>
        <boxGeometry args={[w, 0.2, d]} />
        <meshStandardMaterial color={theme.slab} map={map} roughness={0.88} metalness={0} />
      </mesh>
      <mesh rotation-x={-Math.PI / 2} position={[0, -0.2, 0]} receiveShadow>
        <planeGeometry args={[w * 8, d * 8]} />
        <meshStandardMaterial color={theme.ground} roughness={1} />
      </mesh>
    </group>
  );
}

function Plinths({ layout, theme }: { layout: TwinLayout; theme: Theme3D }) {
  const tex = useMemo(concreteTexture, []);
  return (
    <>
      {layout.plinths.map((b, i) => {
        const c = b.getCenter(new Vector3()), s = b.getSize(new Vector3());
        return (
          <RoundedBox key={i} args={[s.x, s.y, s.z]} radius={0.012} smoothness={2} position={[c.x, c.y, c.z]} castShadow receiveShadow>
            <meshStandardMaterial color={theme.plinth} map={tex} roughness={0.9} />
          </RoundedBox>
        );
      })}
    </>
  );
}

// ------------------------------------------------------------------ camera
export const controlsRef: { current: CameraControls | null } = { current: null };
const PANEL_PX = 360;     // properties panel (336) + margins
/** Width the open properties panel covers (matches the responsive CSS widths); 0 on very narrow screens. */
const panelPx = (W: number) => (W <= 600 ? 0 : W > 860 ? PANEL_PX : Math.min(300, W - 24) + 24);

/** Overview framing: the PLANT (item models, pipe runs, plinths - not the pad) fills ~88% of the
 *  free viewport (canvas minus an open properties panel), centred in it, and stays clear of the
 *  minimap. Iterates distance (fill) and a pan of the orbit target (centring). */
const FILL = 0.88;
export function framePlant(layout: TwinLayout, dir: Vector3, cam: PerspectiveCamera, size: { width: number; height: number }, panelOpen: boolean): { target: Vector3; dist: number; fill: number } {
  const W = size.width, H = size.height;
  const panel = panelOpen ? panelPx(W) : 0;
  const free = { x0: 0, x1: W - panel, y0: 0, y1: H };
  // minimap (bottom-left overlay) in canvas pixels
  const canvas = document.querySelector<HTMLCanvasElement>(".stage canvas");
  const mmEl = document.querySelector<HTMLElement>(".minimap");
  let mm: { x0: number; x1: number; y0: number; y1: number } | null = null;
  if (canvas && mmEl) {
    const cr = canvas.getBoundingClientRect(), r = mmEl.getBoundingClientRect();
    if (r.width > 0) mm = { x0: r.left - cr.left - 8, x1: r.right - cr.left + 8, y0: r.top - cr.top - 8, y1: r.bottom - cr.top + 8 };
  }
  const pts: Vector3[] = [];
  const boxes = [...Object.values(layout.nodeBoxes), ...Object.values(layout.edgeBoxes), ...layout.plinths];
  for (const b of boxes) for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) pts.push(new Vector3(x, y, z));
  const probe = new PerspectiveCamera(cam.fov, W / Math.max(1, H), 0.05, 5000);
  const c = layout.bounds.getCenter(new Vector3());
  const target = new Vector3(c.x, 0.6, c.z);
  const s = layout.bounds.getSize(new Vector3());
  let dist = Math.max(s.x, s.z) / Math.tan((cam.fov * Math.PI) / 360);
  const v = new Vector3();
  const rectAt = () => {
    probe.position.copy(target).addScaledVector(dir, dist);
    probe.lookAt(target);
    probe.updateMatrixWorld();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, inMm = false;
    for (const q of pts) {
      v.copy(q).project(probe);
      const px = (v.x * 0.5 + 0.5) * W, py = (-v.y * 0.5 + 0.5) * H;
      x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
      if (mm && px > mm.x0 && px < mm.x1 && py > mm.y0 && py < mm.y1) inMm = true;
    }
    return { x0, x1, y0, y1, inMm };
  };
  const solve = (fill: number) => {
    for (let k = 0; k < 40; k++) {
      const r = rectAt();
      const f = Math.max((r.x1 - r.x0) / (fill * (free.x1 - free.x0)), (r.y1 - r.y0) / (fill * (free.y1 - free.y0)));
      // pan: move the rect centre to the free-area centre (world units per px at the target depth)
      const wpp = (2 * dist * Math.tan((cam.fov * Math.PI) / 360)) / H;
      const dx = (r.x0 + r.x1) / 2 - (free.x0 + free.x1) / 2, dy = (r.y0 + r.y1) / 2 - (free.y0 + free.y1) / 2;
      // pan in the ground plane (the target stays at its height, above the ground): sideways along
      // the view's right, and along the view's "up" projected on the ground (moves 1/sin(el) faster)
      const right = new Vector3(1, 0, 0).applyQuaternion(probe.quaternion).setY(0).normalize();
      const up = new Vector3(0, 1, 0).applyQuaternion(probe.quaternion);
      const sinEl = Math.max(0.15, Math.hypot(up.x, up.z));
      const fwd = up.clone().setY(0).normalize();
      target.addScaledVector(right, dx * wpp).addScaledVector(fwd, (-dy * wpp) / sinEl);
      dist *= 1 + (f - 1) * 0.8;
      if (Math.abs(f - 1) < 0.002 && Math.abs(dx) < 1 && Math.abs(dy) < 1) break;
    }
  };
  let fill = FILL;
  solve(fill);
  for (let k = 0; k < 12 && rectAt().inMm; k++) { fill *= 0.97; solve(fill); }
  const r = rectAt();
  return { target, dist, fill: ((r.x1 - r.x0) * (r.y1 - r.y0)) / ((free.x1 - free.x0) * (free.y1 - free.y0)) };
}

function CameraRig({ layout, view }: { layout: TwinLayout; view: ViewPreset }) {
  const ref = useRef<CameraControls>(null);
  const selected = useApp((s) => s.selected);
  const focusTick = useApp((s) => s.focusTick);
  const resetTick = useApp((s) => s.resetTick);
  const graph = useApp((s) => s.graph);
  const { camera, size, gl } = useThree();

  const home = (animate: boolean) => {
    const cc = ref.current;
    if (!cc) return;
    const b = layout.bounds, c = b.getCenter(new Vector3()), s = b.getSize(new Vector3());
    const r = Math.max(s.x, s.z) * 0.5;
    const el = (27 * Math.PI) / 180, az = (-38 * Math.PI) / 180;
    const tgt = new Vector3(c.x, 0.6, c.z);
    let dist = (r / Math.tan(((camera as unknown as { fov: number }).fov * Math.PI) / 360)) * 0.78;
    const dir = new Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
    if (view !== "top") {
      // pick the view (27-36 deg elevation, azimuth around -38 deg) in which the plant fills the
      // free viewport best - a wide plant at 27 deg would leave empty bands above and below it
      let best: { target: Vector3; dist: number; fill: number; dir: Vector3; score: number } | null = null;
      for (const elD of [27, 30, 33, 36]) for (const azD of [-30, -38, -46]) {
        const e = (elD * Math.PI) / 180, a = (azD * Math.PI) / 180;
        const d = new Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
        const f = framePlant(layout, d, camera as unknown as PerspectiveCamera, size, !!useApp.getState().selected);
        const score = f.fill - 0.004 * (elD - 27) - 0.002 * Math.abs(azD + 38);
        if (!best || score > best.score) best = { ...f, dir: d, score };
      }
      tgt.copy(best!.target);
      dist = best!.dist;
      dir.copy(best!.dir);
    }
    let pos: Vector3;
    if (view === "top") pos = new Vector3(c.x, dist * 1.25, c.z + 0.001);
    else pos = tgt.clone().addScaledVector(dir, dist);
    cc.setLookAt(pos.x, pos.y, pos.z, tgt.x, tgt.y, tgt.z, animate);
  };

  // camera limits: the orbit target stays over the pad and above the ground; with the polar
  // limit (83 deg) the camera never goes below ground; zoom limited to the pad size
  const tgtBox = useMemo(() => {
    const { cx, cz, w, d } = layout.pad;
    return new Box3(new Vector3(cx - w / 2 - 1, 0, cz - d / 2 - 1), new Vector3(cx + w / 2 + 1, 12, cz + d / 2 + 1));
  }, [layout]);
  useEffect(() => {
    const cc = ref.current;
    if (cc) cc.maxDistance = Math.hypot(layout.pad.w, layout.pad.d) * 1.4;
  }, [layout]);
  useFrame(() => {
    const cc = ref.current;
    if (!cc) return;
    const t0 = cc.getTarget(new Vector3());
    if (!tgtBox.containsPoint(t0)) { const c = tgtBox.clampPoint(t0, new Vector3()); cc.moveTo(c.x, c.y, c.z, false); }
    const cam = camera.position, tgt = cc.getTarget(new Vector3());
    if (cam.y < 0.3 && cc.distance > 1e-3) {
      const polar = Math.acos(Math.min(1, Math.max(-1, (0.3 - tgt.y) / cc.distance)));
      cc.rotatePolarTo(Math.min(polar, cc.polarAngle), false);
    }
  });

  useEffect(() => {
    controlsRef.current = ref.current;
    if (import.meta.env.DEV) Object.assign(window, { __cc: ref.current, __cam: camera, __gl: gl });
    if (!keepCamera.has(layout)) home(false);
  }, [layout, view]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (resetTick) home(true); }, [resetTick]); // eslint-disable-line react-hooks/exhaustive-deps

  // previous camera, restored by "Back to overview" / Esc / F
  const saved = useRef<{ pos: Vector3; tgt: Vector3 } | null>(null);
  const backTick = useApp((s) => s.backTick);
  useEffect(() => {
    const cc = ref.current;
    if (!backTick || !cc) return;
    cc.setFocalOffset(0, 0, 0, true);
    if (saved.current) {
      const { pos, tgt } = saved.current;
      cc.setLookAt(pos.x, pos.y, pos.z, tgt.x, tgt.y, tgt.z, true);
    } else home(true);
    saved.current = null;
    useApp.getState().set({ canGoBack: false });
  }, [backTick]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!keepCamera.has(layout)) { saved.current = null; useApp.getState().set({ canGoBack: false }); } }, [layout]);
  // the properties panel covers the right side: keep the target centred in the free area
  useEffect(() => {
    const cc = ref.current;
    if (!cc) return;
    if (!selected) cc.setFocalOffset(0, 0, 0, true);
  }, [selected]);

  // fly-to: pick a viewing direction from which no other model blocks the selection, frame the
  // whole object in the free viewport (left of the properties panel) and centre it there
  useEffect(() => {
    const cc = ref.current;
    if (!cc || !selected || !focusTick || !graph) return;
    const b = selected.kind === "node" ? layout.nodeBoxes[selected.id] : layout.edgeBoxes[selected.id];
    if (!b) return;
    if (!saved.current) {
      saved.current = { pos: cc.getPosition(new Vector3()), tgt: cc.getTarget(new Vector3()) };
      useApp.getState().set({ canGoBack: true });
    }
    const target = b.getCenter(new Vector3());
    const radius = Math.max(b.getSize(new Vector3()).length() / 2, 0.3);
    const W = size.width, H = size.height, panel = panelPx(W);
    const vfov = ((camera as unknown as { fov: number }).fov * Math.PI) / 180;
    const hHalf = Math.atan(Math.tan(vfov / 2) * ((W - panel) / H));
    const dist = Math.max((radius / Math.sin(Math.min(vfov / 2, hHalf))) * 1.2, 1.6);
    const own = new Set<string>([selected.id]);
    if (selected.kind === "node") for (const e of graph.edges) if (e.from === selected.id || e.to === selected.id) own.add(e.id);
    const blockers: Box3[] = [];
    const unitPipe = new Box3(new Vector3(-0.5, -0.085, -0.085), new Vector3(0.5, 0.085, 0.085));
    for (const p of layout.placements) {
      if ((p.nodeId && own.has(p.nodeId)) || (p.edgeId && own.has(p.edgeId))) continue;
      if (p.nodeId && layout.nodeBoxes[p.nodeId]) blockers.push(layout.nodeBoxes[p.nodeId]);
      else if (p.kind === "pipe") blockers.push(unitPipe.clone().applyMatrix4(p.matrix));
      else if (p.support) {
        const c = new Vector3().setFromMatrixPosition(p.matrix);
        blockers.push(new Box3(new Vector3(c.x - 0.15, 0, c.z - 0.15), new Vector3(c.x + 0.15, p.support.pipe.y, c.z + 0.15)));
      }
    }
    const cur = camera.position.clone().sub(target);
    const az0 = Math.atan2(cur.x, cur.z);
    let best: Vector3 | null = null, bestHits = Infinity;
    const ray = new Ray();
    const hitP = new Vector3();
    const cands: [number, number][] = [];
    for (const elev of [0.5, 0.8, 0.3]) for (const dAz of [0, 0.45, -0.45, 0.9, -0.9, 1.4, -1.4, 2.0, -2.0, Math.PI]) cands.push([elev, dAz]);
    cands.sort((a, b) => Math.abs(a[1]) + Math.abs(a[0] - 0.5) * 1.5 - (Math.abs(b[1]) + Math.abs(b[0] - 0.5) * 1.5));
    for (const [elev, dAz] of cands) {
      const az = az0 + dAz;
      const dir = new Vector3(Math.sin(az) * Math.cos(elev), Math.sin(elev), Math.cos(az) * Math.cos(elev));
      ray.set(target, dir);
      let hits = 0;
      for (const bb of blockers) if (ray.intersectBox(bb, hitP) && hitP.distanceTo(target) < dist && hitP.distanceTo(target) > radius * 0.6) hits++;
      if (hits < bestHits) { bestHits = hits; best = dir; }
      if (hits === 0) break;
    }
    const pos = target.clone().addScaledVector(best!, dist);
    cc.setLookAt(pos.x, pos.y, pos.z, target.x, target.y, target.z, true);
    // shift the view so the target sits in the middle of the area left of the panel
    const worldPerPx = (2 * dist * Math.tan(vfov / 2)) / H;
    cc.setFocalOffset((panel / 2) * worldPerPx, 0, 0, true);
  }, [focusTick]); // eslint-disable-line react-hooks/exhaustive-deps

  // a new change request in Castor: fly once to the changed items, with some of their surroundings
  // ("Back to overview" returns to the view before)
  const crArea = useApp((s) => s.crArea);
  const flyReq = useApp((s) => s.flyTo);
  const flownCr = useRef<string | null>(null);
  useEffect(() => {
    if (!crArea || flownCr.current === crArea.cr) return;
    flownCr.current = crArea.cr;
    flyToItems(crArea.changedNodes, crArea.changedEdges);
  }, [crArea, layout]); // eslint-disable-line react-hooks/exhaustive-deps
  // approval sequence: fly to the change before it is swapped in
  useEffect(() => { if (flyReq) flyToItems(flyReq.nodes, flyReq.edges); }, [flyReq?.tick]); // eslint-disable-line react-hooks/exhaustive-deps

  function flyToItems(nodes: string[], edges: string[]) {
    const cc = ref.current;
    if (!cc) return;
    const box = new Box3();
    for (const id of nodes) if (layout.nodeBoxes[id]) box.union(layout.nodeBoxes[id]);
    for (const id of edges) if (layout.edgeBoxes[id]) box.union(layout.edgeBoxes[id]);
    if (box.isEmpty()) return;
    if (!saved.current) {
      saved.current = { pos: cc.getPosition(new Vector3()), tgt: cc.getTarget(new Vector3()) };
      useApp.getState().set({ canGoBack: true });
    }
    const target = box.getCenter(new Vector3());
    const radius = Math.max(box.getSize(new Vector3()).length() / 2, 1.5) * 1.3;
    const vfov = ((camera as unknown as { fov: number }).fov * Math.PI) / 180;
    const hHalf = Math.atan(Math.tan(vfov / 2) * (size.width / size.height));
    const dist = Math.max(radius / Math.sin(Math.min(vfov / 2, hHalf)), 3);
    const dir = camera.position.clone().sub(cc.getTarget(new Vector3())).normalize();
    if (dir.y < 0.35) { dir.y = 0.35; dir.normalize(); }
    const pos = target.clone().addScaledVector(dir, dist);
    cc.setFocalOffset(0, 0, 0, true);
    cc.setLookAt(pos.x, pos.y, pos.z, target.x, target.y, target.z, true);
  }

  return <CameraControls ref={ref} makeDefault smoothTime={0.45} minPolarAngle={0.03} maxPolarAngle={(83 * Math.PI) / 180} minDistance={1} maxDistance={200} />;
}

function ViewCube({ theme }: { theme: Theme3D }) {
  const propsOpen = useApp((s) => !!s.selected);
  const W = useThree((s) => s.size.width);
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    const cc = controlsRef.current;
    if (!cc) return null;
    const o = e.object;
    const dir = o.position.lengthSq() > 1e-6 ? o.position.clone().normalize() : (e.face?.normal.clone() ?? new Vector3(0, 1, 0));
    const t = cc.getTarget(new Vector3());
    const pos = t.clone().addScaledVector(dir, cc.distance);
    if (dir.y > 0.99) pos.z += 0.001;
    cc.setLookAt(pos.x, pos.y, pos.z, t.x, t.y, t.z, true);
    return null;
  };
  return (
    // beside the open panel; on narrow windows dropped below the centred "Back to overview" button
    <GizmoHelper alignment="top-right" margin={[propsOpen ? 54 + panelPx(W) : 64, propsOpen && W <= 1100 ? 112 : 64]}>
      <GizmoViewcube onClick={onClick} color={theme.cube} hoverColor={theme.outline} textColor={theme.cubeText} strokeColor={theme.cubeText} opacity={0.95} font="600 18px IBM Plex Sans, sans-serif" />
    </GizmoHelper>
  );
}

// ------------------------------------------------------------------ twin + outlines

function OutlineSize() {
  const { size, viewport } = useThree();
  useEffect(() => { outlineResolution.value.set(size.width, size.height); }, [size, viewport.dpr]);
  return null;
}

function TwinWithEffects({ layout, lib, graph, theme }: { layout: TwinLayout; lib: LoadedLib; graph: Graph; theme: Theme3D }) {
  const twin = useTwinObjects(layout, lib, graph);
  const colors = useMemo(() => ({ accent: theme.outline, near: "#" + new Color(theme.outline).lerp(new Color(theme.background), 0.45).getHexString(), hover: theme.hover, review: theme.review, confNeed: theme.confNeed, current: theme.current, change: theme.change, dim: theme.background, pass: theme.pass, fail: theme.fail, needs: theme.needs, applied: theme.applied }), [theme]);
  useHighlights(twin, layout, graph, colors);
  return (
    <>
      <OutlineSize />
      <EffectComposer multisampling={0} autoClear={false}>
        <N8AO aoRadius={0.45} distanceFalloff={0.6} intensity={2.0} quality="high" halfRes />
        <ToneMapping mode={ToneMappingMode.AGX} />
        <SMAA />
      </EffectComposer>
      <Twin twin={twin} layout={layout} lib={lib} graph={graph} />
    </>
  );
}

/** Click that hit nothing: select the nearest small item (valve, instrument, fitting node)
 *  whose screen-space centre is within NEAR_PX of the cursor - generous picking at any zoom. */
const NEAR_PX = 24;
function nearPick(e: MouseEvent, layout: TwinLayout, graph: Graph): boolean {
  const cc = controlsRef.current;
  const canvas = (e.target as HTMLElement)?.closest?.(".stage")?.querySelector("canvas") ?? document.querySelector(".stage canvas");
  if (!cc || !canvas) return false;
  const cam = cc.camera;
  const r = canvas.getBoundingClientRect();
  const small = new Set(graph.nodes.filter((n) => n.type === "valve" || n.type === "instrument" || n.type === "inlet_outlet" || n.type === "boundary").map((n) => n.id));
  let best: string | null = null, bestD = NEAR_PX;
  const v = new Vector3();
  for (const [id, b] of Object.entries(layout.nodeBoxes)) {
    if (!small.has(id)) continue;
    b.getCenter(v).project(cam);
    if (v.z > 1) continue;
    const d = Math.hypot(r.left + (v.x * 0.5 + 0.5) * r.width - e.clientX, r.top + (-v.y * 0.5 + 0.5) * r.height - e.clientY);
    if (d < bestD) { bestD = d; best = id; }
  }
  if (best) useApp.getState().select({ kind: "node", id: best });
  return !!best;
}

// ------------------------------------------------------------------ scene
export function Scene({ layout, lib, graph, view = "overview", theme }: { layout: TwinLayout; lib: LoadedLib; graph: Graph; view?: ViewPreset; theme: Theme3D }) {
  const size = useMemo(() => layout.bounds.getSize(new Vector3()), [layout]);
  const centre = useMemo(() => layout.bounds.getCenter(new Vector3()), [layout]);
  const span = Math.max(size.x, size.z) * 1.6 + 6;
  const select = useApp((s) => s.select);
  return (
    <Canvas
      flat
      shadows="soft"
      dpr={[1, 2]}
      gl={{ antialias: false, stencil: true, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      camera={{ fov: LENS_FOV, near: 0.05, far: 600, position: [10, 8, 12] }}
      onPointerMissed={(e) => { if (e.type === "click" && !nearPick(e as MouseEvent, layout, graph)) select(null); }}
    >
      <color attach="background" args={[theme.background]} />
      <fog attach="fog" args={[theme.background, span * 1.1, span * 2.6]} />
      <Suspense fallback={null}>
        <Environment files="hdri/studio.exr" environmentIntensity={1.05} />
      </Suspense>
      <directionalLight
        position={[centre.x - 7, 13, centre.z + 9]}
        intensity={2.0}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
        shadow-camera-left={-span / 2}
        shadow-camera-right={span / 2}
        shadow-camera-top={span / 2}
        shadow-camera-bottom={-span / 2}
        shadow-camera-far={60}
      />
      <hemisphereLight args={["#e6ecf2", "#5a5650", 0.4]} />
      <TwinWithEffects layout={layout} lib={lib} graph={graph} theme={theme} />
      <Slab pad={layout.pad} theme={theme} />
      <Plinths layout={layout} theme={theme} />
      <ContactShadows position={[centre.x, 0.003, centre.z]} scale={span} resolution={1024} blur={2.4} far={2.5} opacity={0.45} frames={1} />
      <LabelProjector layout={layout} graph={graph} />
      <CameraRig layout={layout} view={view} />
      <ViewCube theme={theme} />
    </Canvas>
  );
}
