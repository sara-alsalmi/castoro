import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { CameraControls, ContactShadows, Environment, GizmoHelper, GizmoViewcube, PerformanceMonitor, RoundedBox } from "@react-three/drei";
import { BrightnessContrast, EffectComposer, N8AO, SMAA, ToneMapping } from "@react-three/postprocessing";
import { HORIZON, OutdoorSite, PAD_MARGIN, SUN_DIR, padBox } from "./environment";
/** ~50 mm lens on a 24 mm (full-frame height) sensor: vertical FOV = 2*atan(12/50) */
export const LENS_FOV = 27;

import { ControlStations, RunDetails } from "./decorations";
import { outlineResolution } from "./outline";
import { ToneMappingMode } from "postprocessing";
import { Box3, CanvasTexture, Color, Ray, Raycaster, RepeatWrapping, SRGBColorSpace, Vector3 } from "three";
import { LabelProjector } from "./labels";
import { Twin, useHighlights, useTwinObjects } from "./Twin";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import type { Graph } from "../data/types";
import { useApp } from "../store";

export type ViewPreset = "overview" | "top";
export interface Theme3D { background: string; slab: string; plinth: string; ground: string; outline: string; hover: string; cube: string; cubeText: string }

export const THEMES_3D: Record<"dark" | "light", Theme3D> = {
  dark: { background: "#1a1d21", slab: "#b9b5ad", plinth: "#c6c2ba", ground: "#17191c", outline: "#ffb238", hover: "#1c2530", cube: "#1e2329", cubeText: "#c9ced5" },
  light: { background: "#e9e6df", slab: "#c9c5bc", plinth: "#d4d0c7", ground: "#dcd8cf", outline: "#ff8a00", hover: "#1c2530", cube: "#f7f5ef", cubeText: "#3a4552" },
};

// ------------------------------------------------------------------ concrete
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

function CameraRig({ layout, view }: { layout: TwinLayout; view: ViewPreset }) {
  const ref = useRef<CameraControls>(null);
  const selected = useApp((s) => s.selected);
  const focusTick = useApp((s) => s.focusTick);
  const resetTick = useApp((s) => s.resetTick);
  const graph = useApp((s) => s.graph);
  const { camera, size, gl, scene } = useThree();

  const home = (animate: boolean) => {
    const cc = ref.current;
    if (!cc) return;
    // ?cam=px,py,pz,tx,ty,tz : exact camera (QA before/after shots from identical positions)
    const camParam = new URLSearchParams(location.search).get("cam");
    if (camParam && !animate) {
      const v = camParam.split(",").map(Number);
      if (v.length === 6 && v.every(Number.isFinite)) { cc.setLookAt(v[0], v[1], v[2], v[3], v[4], v[5], false); return; }
    }
    const b = layout.bounds, c = b.getCenter(new Vector3()), s = b.getSize(new Vector3());
    const r = Math.max(s.x, s.z) * 0.5;
    const el = (27 * Math.PI) / 180, az = (-38 * Math.PI) / 180;
    const tgt = new Vector3(c.x, 0.6, c.z);
    const dist = (r / Math.tan(((camera as unknown as { fov: number }).fov * Math.PI) / 360)) * 0.78;
    let pos: Vector3;
    if (view === "top") pos = new Vector3(c.x, dist * 1.25, c.z + 0.001);
    else pos = tgt.clone().add(new Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)).multiplyScalar(dist));
    cc.setLookAt(pos.x, pos.y, pos.z, tgt.x, tgt.y, tgt.z, animate);
  };

  // camera rules: target stays above the ground and over the pad, polar angle < 83 deg (never
  // below ground), distance limits, colliders so the camera stops in front of a model
  useEffect(() => {
    const cc = ref.current;
    if (!cc) return;
    const pb = padBox(layout.bounds);
    cc.setBoundary(new Box3(new Vector3(pb.min.x - 1, 0, pb.min.z - 1), new Vector3(pb.max.x + 1, 12, pb.max.z + 1)));
    cc.boundaryFriction = 0;
    cc.maxDistance = pb.getSize(new Vector3()).length() * 1.4;
  }, [layout]);
  // never inside a model: if the camera enters an item's box, pull it back along the line of
  // sight to just outside that box (the target stays put)
  const guardBoxes = useMemo(() => [
    ...Object.entries(layout.nodeBoxes).filter(([id]) => graph?.nodes.find((n) => n.id === id && n.type !== "junction")).map(([, b]) => b.clone().expandByScalar(0.08)),
    ...layout.plinths.map((b) => b.clone().expandByScalar(0.05)),
  ], [layout, graph]);
  const guardRay = useMemo(() => new Ray(), []);
  const tgtBox = useMemo(() => {
    const pb = padBox(layout.bounds);
    return new Box3(new Vector3(pb.min.x - 1, 0, pb.min.z - 1), new Vector3(pb.max.x + 1, 12, pb.max.z + 1));
  }, [layout]);
  useFrame(() => {
    const cc = ref.current;
    if (!cc) return;
    // the orbit target never leaves the pad volume (y >= 0 -> with polar <= 83 deg the camera stays above ground)
    const t0 = cc.getTarget(new Vector3());
    if (!tgtBox.containsPoint(t0)) { const c = tgtBox.clampPoint(t0, new Vector3()); cc.moveTo(c.x, c.y, c.z, false); }
    const cam = camera.position, tgt = cc.getTarget(new Vector3());
    // last line of defence: keep the camera >= 0.3 m above the ground
    if (cam.y < 0.3 && cc.distance > 1e-3) {
      const polar = Math.acos(Math.min(1, Math.max(-1, (0.3 - tgt.y) / cc.distance)));
      cc.rotatePolarTo(Math.min(polar, cc.polarAngle), false);
    }
    if (guardBoxes.some((b) => b.containsPoint(cam))) {
      const dir = cam.clone().sub(tgt).normalize();
      const at = (d: number) => tgt.clone().addScaledVector(dir, d);
      const blocked = (d: number) => guardBoxes.find((b) => b.containsPoint(at(d)));
      const d0 = cc.distance;
      // 1) stop in front of the item (between target and item), if that spot is free
      let best: number | null = null;
      const first = blocked(d0)!;
      if (!first.containsPoint(tgt)) {
        guardRay.set(tgt, dir);
        const entry = guardRay.intersectBox(first, new Vector3());
        if (entry) { const d = entry.distanceTo(tgt) - 0.05; if (d >= cc.minDistance && !blocked(d)) best = d; }
      }
      // 2) otherwise step outwards through every box on the line of sight
      if (best === null) {
        let d = d0;
        for (let k = 0; k < 12; k++) {
          const b = blocked(d);
          if (!b) break;
          guardRay.set(at(d), dir);
          const exit = guardRay.intersectBox(b, new Vector3());
          d = exit ? exit.distanceTo(tgt) + 0.1 : d + 0.5;
        }
        best = d;
      }
      cc.dollyTo(best, false);
    }
  });
  useEffect(() => {
    controlsRef.current = ref.current;
    if (import.meta.env.DEV) Object.assign(window, { __cc: ref.current, __cam: camera, __gl: gl, __scene: scene, __THREE_RC: Raycaster });
    home(false);
  }, [layout, view]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (resetTick) home(true); }, [resetTick]); // eslint-disable-line react-hooks/exhaustive-deps

  // previous camera, restored by "Back to overview" / Esc / F
  const saved = useRef<{ pos: Vector3; tgt: Vector3 } | null>(null);
  const focusPending = useRef(false);
  const prevSel = useRef<typeof selected>(null);
  const retarget = useRef<number | undefined>(undefined);
  useEffect(() => { if (focusTick) { focusPending.current = true; clearTimeout(retarget.current); } }, [focusTick]);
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
  useEffect(() => { saved.current = null; useApp.getState().set({ canGoBack: false }); }, [layout]);
  // the properties panel covers the right side: keep the target centred in the free area
  // orbit around the selected item (pivot moves, view does not jump); otherwise around the
  // scene centre. The minimum distance keeps the camera outside the selected item.
  useEffect(() => {
    const cc = ref.current;
    if (!cc) return;
    const was = prevSel.current;
    prevSel.current = selected;
    if (!selected) {
      cc.minDistance = 1.0;
      if (!was) return;                       // mount / nothing changed: keep the home view
      cc.setFocalOffset(0, 0, 0, true);
      const c = layout.bounds.getCenter(new Vector3());
      cc.setTarget(c.x, 0.6, c.z, true);          // orbit around the scene centre again
      return;
    }
    const b = selected.kind === "node" ? layout.nodeBoxes[selected.id] : layout.edgeBoxes[selected.id];
    if (!b) return;
    const c = b.getCenter(new Vector3());
    cc.minDistance = Math.max(0.6, (b.getSize(new Vector3()).length() / 2) * 1.05);
    // orbit around the item: re-aim after a short delay so a double-click (fly-to) isn't disturbed
    if (!focusPending.current) {
      clearTimeout(retarget.current);
      retarget.current = window.setTimeout(() => { if (!focusPending.current) cc.setTarget(c.x, Math.max(0, c.y), c.z, true); }, 320);
    }
    focusPending.current = false;
  }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps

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
    const W = size.width, H = size.height, panel = W > 900 ? PANEL_PX : 0;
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

  return <CameraControls ref={ref} makeDefault smoothTime={0.3} draggingSmoothTime={0.12} minPolarAngle={0.03} maxPolarAngle={(83 * Math.PI) / 180} minDistance={1} maxDistance={200} />;
}

function ViewCube({ theme }: { theme: Theme3D }) {
  const propsOpen = useApp((s) => !!s.selected);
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
    <GizmoHelper alignment="top-right" margin={[propsOpen ? 64 + 350 : 64, 64]} renderPriority={2}>
      <GizmoViewcube onClick={onClick} color={theme.cube} hoverColor={theme.outline} textColor={theme.cubeText} strokeColor={theme.cubeText} opacity={0.95} font="600 18px Instrument Sans, sans-serif" />
    </GizmoHelper>
  );
}

// ------------------------------------------------------------------ twin + outlines

/** The plant is static: render the shadow map once per scene change instead of every frame. */
function StaticShadows({ deps }: { deps: unknown[] }) {
  const { gl } = useThree();
  const left = useRef(0);
  useEffect(() => { gl.shadowMap.autoUpdate = false; left.current = 4; }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  useFrame(() => {
    if (left.current > 0) {
      gl.shadowMap.needsUpdate = true;
      left.current--;
      // load metric: navigation start -> first complete frame (twin + shadows rendered)
      if (left.current === 0 && !(window as unknown as { __firstFrameMs?: number }).__firstFrameMs) (window as unknown as { __firstFrameMs?: number }).__firstFrameMs = Math.round(performance.now());
    }
  });
  return null;
}

function FirstFrameMark() {
  const done = useRef(false);
  useFrame(() => { if (!done.current) { done.current = true; (window as unknown as Record<string, unknown>).__canvasFirstFrame = Math.round(performance.now()); } });
  return null;
}

function OutlineSize() {
  const { size, viewport } = useThree();
  useEffect(() => { outlineResolution.value.set(size.width, size.height); }, [size, viewport.dpr]);
  return null;
}

function TwinWithEffects({ layout, lib, graph, theme }: { layout: TwinLayout; lib: LoadedLib; graph: Graph; theme: Theme3D }) {
  const twin = useTwinObjects(layout, lib, graph);
  const human = useApp((s) => s.human);
  const markings = useApp((s) => s.markings);
  const colors = useMemo(() => ({ accent: theme.outline, near: "#" + new Color(theme.outline).lerp(new Color(theme.background), 0.45).getHexString(), hover: theme.hover }), [theme]);
  useHighlights(twin, layout, graph, colors);
  return (
    <>
      <OutlineSize />
      <FirstFrameMark />
      <StaticShadows deps={[twin, human, markings]} />
      <EffectComposer multisampling={0} stencilBuffer autoClear={false}>
        {new URLSearchParams(location.search).get("ao") !== "0" ? <N8AO aoRadius={0.45} distanceFalloff={0.6} intensity={2.0} quality="medium" halfRes /> : <></>}
        <ToneMapping mode={ToneMappingMode.AGX} />
        <BrightnessContrast contrast={0.07} brightness={0.0} />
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
  if (best) useApp.getState().select({ kind: "node", id: best }, { fly: false });
  return !!best;
}

// ------------------------------------------------------------------ scene
export function Scene({ layout, lib, graph, view = "overview", theme }: { layout: TwinLayout; lib: LoadedLib; graph: Graph; view?: ViewPreset; theme: Theme3D }) {
  const size = useMemo(() => layout.bounds.getSize(new Vector3()), [layout]);
  const centre = useMemo(() => layout.bounds.getCenter(new Vector3()), [layout]);
  const span = Math.max(size.x, size.z) * 1.6 + 6;
  const pad = Math.max(size.x, size.z) + 2 * PAD_MARGIN;
  const select = useApp((s) => s.select);
  // adaptive resolution: start at up to 1.5x, drop to 1x when the frame rate is low
  const qp = new URLSearchParams(location.search);
  const [dpr, setDpr] = useState(qp.get("dpr") ? Number(qp.get("dpr")) : Math.min(1.25, window.devicePixelRatio || 1));
  return (
    <Canvas
      flat
      shadows="soft"
      dpr={dpr}
      gl={{ antialias: false, stencil: true, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      camera={{ fov: LENS_FOV, near: 0.05, far: 6000, position: [10, 8, 12] }}
      onPointerMissed={(e) => { if (e.type === "click" && !nearPick(e as MouseEvent, layout, graph)) select(null); }}
    >
      {!qp.get("dpr") && <PerformanceMonitor onDecline={() => setDpr(1)} onIncline={() => setDpr(Math.min(1.25, window.devicePixelRatio || 1))} flipflops={3} onFallback={() => setDpr(1)} />}
      <fog attach="fog" args={[HORIZON, pad * 1.3, pad * 4.2]} />
      <Suspense fallback={null}>
        <Environment files="hdri/city.exr" environmentIntensity={0.42} />
      </Suspense>
      <OutdoorSite bounds={layout.bounds} />
      <directionalLight
        position={centre.clone().addScaledVector(SUN_DIR, 60).toArray()}
        target-position={centre.toArray()}
        color="#fff0da"
        intensity={2.4}
        castShadow
        shadow-mapSize={[4096, 4096]}
        shadow-bias={-0.0003}
        shadow-normalBias={0.025}
        shadow-radius={2}
        shadow-camera-left={-pad / 1.6}
        shadow-camera-right={pad / 1.6}
        shadow-camera-top={pad / 1.6}
        shadow-camera-bottom={-pad / 1.6}
        shadow-camera-near={1}
        shadow-camera-far={160}
      />
      <hemisphereLight args={["#cfe0f2", "#7a6f61", 0.28]} />
      <TwinWithEffects layout={layout} lib={lib} graph={graph} theme={theme} />
      <Plinths layout={layout} theme={theme} />
      <RunDetails layout={layout} graph={graph} />
      <ControlStations layout={layout} lib={lib} graph={graph} />
      <ContactShadows position={[centre.x, 0.003, centre.z]} scale={span} resolution={1024} blur={2.4} far={2.5} opacity={0.35} frames={1} />
      <LabelProjector layout={layout} graph={graph} />
      <CameraRig layout={layout} view={view} />
      <ViewCube theme={theme} />
    </Canvas>
  );
}
