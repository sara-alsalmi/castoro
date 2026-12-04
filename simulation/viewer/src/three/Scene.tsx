import { Suspense, useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { CameraControls, ContactShadows, Environment, Html, RoundedBox } from "@react-three/drei";
import { EffectComposer, N8AO, Outline, SMAA, Selection, ToneMapping } from "@react-three/postprocessing";
import { BlendFunction, ToneMappingMode } from "postprocessing";
import { Box3, CanvasTexture, RepeatWrapping, SRGBColorSpace, Vector3 } from "three";
import { Twin } from "./Twin";
import type { TwinLayout } from "./layout";
import type { LoadedLib } from "./assets";
import type { Graph } from "../data/types";
import { useApp } from "../store";

export type ViewPreset = "overview" | "close" | "top" | "side";
export interface Theme3D { background: string; slab: string; plinth: string; ground: string; outline: string; hover: string }

export const THEMES_3D: Record<"dark" | "light", Theme3D> = {
  dark: { background: "#101215", slab: "#b9b5ad", plinth: "#c6c2ba", ground: "#17191c", outline: "#f2a93b", hover: "#7fd6ea" },
  light: { background: "#e9e6df", slab: "#c9c5bc", plinth: "#d4d0c7", ground: "#dcd8cf", outline: "#d9822b", hover: "#2b8fb0" },
};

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

function Slab({ bounds, theme }: { bounds: Box3; theme: Theme3D }) {
  const tex = useMemo(concreteTexture, []);
  const c = bounds.getCenter(new Vector3());
  const s = bounds.getSize(new Vector3());
  const w = Math.ceil((s.x + 5) / JOINT) * JOINT, d = Math.ceil((s.z + 5) / JOINT) * JOINT;
  const map = useMemo(() => { const t = tex.clone(); t.repeat.set(w / JOINT, d / JOINT); t.needsUpdate = true; return t; }, [tex, w, d]);
  return (
    <group position={[c.x, 0, c.z]}>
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

// ------------------------------------------------------------------ labels
function Labels({ layout, graph }: { layout: TwinLayout; graph: Graph }) {
  const on = useApp((s) => s.labels);
  const selected = useApp((s) => s.selected);
  const hovered = useApp((s) => s.hovered);
  const select = useApp((s) => s.select);
  const isolated = useApp((s) => s.isolated);
  const refs = useRef<(HTMLDivElement | null)[]>([]);
  const keep = useMemo(() => {
    if (!isolated) return null;
    const k = new Set([isolated]);
    for (const e of graph.edges) { if (e.from === isolated) k.add(e.to); if (e.to === isolated) k.add(e.from); }
    return k;
  }, [isolated, graph]);
  useFrame(({ camera }) => {
    layout.labels.forEach((l, i) => {
      const el = refs.current[i];
      if (!el) return;
      const d = camera.position.distanceTo(l.pos);
      const sel = selected?.id === l.nodeId;
      const o = sel ? 1 : Math.max(0, Math.min(1, 1 - (d - 9) / 14));
      el.style.opacity = String(o);
      el.style.pointerEvents = o < 0.15 ? "none" : "auto";
    });
  });
  const hoveredEdge = hovered?.kind === "edge" ? graph.edges.find((e) => e.id === hovered.id) : null;
  const eb = hoveredEdge ? layout.edgeBoxes[hoveredEdge.id] : null;
  return (
    <>
      {on && layout.labels.map((l, i) => (keep && !keep.has(l.nodeId) ? null : (
        <Html key={l.nodeId} position={l.pos} center zIndexRange={[20, 0]}>
          <div
            ref={(el) => { refs.current[i] = el; }}
            className={`tag3d k-${l.kind}${selected?.id === l.nodeId ? " is-sel" : ""}${hovered?.id === l.nodeId ? " is-hov" : ""}`}
            onClick={() => select({ kind: "node", id: l.nodeId })}
          >
            <b>{l.text}</b>
            {l.sub !== l.text && (selected?.id === l.nodeId || hovered?.id === l.nodeId) && <span>{l.sub}</span>}
          </div>
        </Html>
      )))}
      {hoveredEdge && eb && (
        <Html position={[eb.getCenter(new Vector3()).x, eb.max.y + 0.15, eb.getCenter(new Vector3()).z]} center zIndexRange={[30, 20]}>
          <div className="tag3d k-line">
            <b>{hoveredEdge.line_no?.value ?? "no line number"}</b>
            <span>NPS {String(hoveredEdge.props.nps?.value ?? "?")} · {hoveredEdge.props.nps?.source ?? ""}</span>
          </div>
        </Html>
      )}
    </>
  );
}

// ------------------------------------------------------------------ camera
function CameraRig({ layout, view }: { layout: TwinLayout; view: ViewPreset }) {
  const ref = useRef<CameraControls>(null);
  const selected = useApp((s) => s.selected);
  const focusTick = useApp((s) => s.focusTick);
  const resetTick = useApp((s) => s.resetTick);
  const { camera } = useThree();

  const home = (animate: boolean) => {
    const cc = ref.current;
    if (!cc) return;
    const b = layout.bounds, c = b.getCenter(new Vector3()), s = b.getSize(new Vector3());
    const r = Math.max(s.x, s.z) * 0.5;
    const el = (35 * Math.PI) / 180, az = (-38 * Math.PI) / 180;
    const tgt = new Vector3(c.x, 0.6, c.z);
    let dist = r / Math.tan(((camera as unknown as { fov: number }).fov * Math.PI) / 360) * 0.82;
    let pos: Vector3;
    switch (view) {
      case "top": pos = new Vector3(c.x, dist * 1.25, c.z + 0.001); break;
      case "side": pos = new Vector3(c.x, 1.7, c.z + dist); break;
      case "close": {
        const eq = new Box3();
        layout.placements.forEach((p) => { if (p.kind === "equipment" && p.nodeId) eq.union(layout.nodeBoxes[p.nodeId]); });
        const ec = eq.isEmpty() ? c : eq.getCenter(new Vector3());
        tgt.set(ec.x + 0.6, 0.9, ec.z);
        dist = Math.max(eq.getSize(new Vector3()).length() * 0.62, 4);
        pos = tgt.clone().add(new Vector3(Math.sin(az) * Math.cos(0.5), Math.sin(0.5), Math.cos(az) * Math.cos(0.5)).multiplyScalar(dist));
        break;
      }
      default:
        pos = tgt.clone().add(new Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)).multiplyScalar(dist));
    }
    cc.setLookAt(pos.x, pos.y, pos.z, tgt.x, tgt.y, tgt.z, animate);
  };

  useEffect(() => home(false), [layout, view]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (resetTick) home(true); }, [resetTick]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const cc = ref.current;
    if (!cc || !selected || !focusTick) return;
    const b = selected.kind === "node" ? layout.nodeBoxes[selected.id] : layout.edgeBoxes[selected.id];
    if (!b) return;
    const box = b.clone().expandByScalar(selected.kind === "node" ? 0.9 : 0.4);
    cc.fitToBox(box, true, { paddingTop: 0.2, paddingBottom: 0.2, paddingLeft: 0.2, paddingRight: 0.2 });
  }, [focusTick]); // eslint-disable-line react-hooks/exhaustive-deps

  return <CameraControls ref={ref} makeDefault smoothTime={0.45} maxPolarAngle={Math.PI * 0.49} minDistance={0.8} maxDistance={80} />;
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
      gl={{ antialias: false, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      camera={{ fov: 32, near: 0.05, far: 400, position: [10, 8, 12] }}
      onPointerMissed={(e) => { if (e.type === "click") select(null); }}
    >
      <color attach="background" args={[theme.background]} />
      <fog attach="fog" args={[theme.background, span * 1.1, span * 2.6]} />
      <Suspense fallback={null}>
        <Environment files="hdri/studio.exr" environmentIntensity={0.7} />
      </Suspense>
      <directionalLight
        position={[centre.x - 7, 13, centre.z + 9]}
        intensity={1.35}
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
      <hemisphereLight args={["#e6ecf2", "#5a5650", 0.25]} />
      <Selection>
        <EffectComposer multisampling={0} autoClear={false}>
          <N8AO aoRadius={0.45} distanceFalloff={0.6} intensity={2.0} quality="high" halfRes />
          <Outline visibleEdgeColor={parseInt(theme.outline.slice(1), 16)} hiddenEdgeColor={parseInt(theme.outline.slice(1), 16)} edgeStrength={6} width={1400} blur xRay={false} blendFunction={BlendFunction.ALPHA} />
          <ToneMapping mode={ToneMappingMode.AGX} />
          <SMAA />
        </EffectComposer>
        <Twin layout={layout} lib={lib} graph={graph} />
      </Selection>
      <Slab bounds={layout.bounds} theme={theme} />
      <Plinths layout={layout} theme={theme} />
      <ContactShadows position={[centre.x, 0.003, centre.z]} scale={span} resolution={1024} blur={2.4} far={2.5} opacity={0.45} frames={1} />
      <Labels layout={layout} graph={graph} />
      <CameraRig layout={layout} view={view} />
    </Canvas>
  );
}
