import { Suspense, useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useLoader, useThree } from "@react-three/fiber";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import { Box3, CanvasTexture, Group, MathUtils, Mesh, Vector3 } from "three";
import castorUrl from "../assets/agent/castor.glb?url";
import type { AgentState } from "../agent/poses";

/** One-shot motions the button triggers on top of the state animation. */
export interface CastorPulse { hop: number; squash: number }

const draco = new DRACOLoader().setDecoderPath("draco/");
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

/** Soft round shadow under the feet (a radial-gradient texture: no shadow maps). */
function useShadowTexture() {
  return useMemo(() => {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const g = c.getContext("2d")!;
    const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    r.addColorStop(0, "rgba(0,0,0,0.42)");
    r.addColorStop(0.55, "rgba(0,0,0,0.18)");
    r.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, 128, 128);
    return new CanvasTexture(c);
  }, []);
}

const ease = (u: number) => (u < 0.5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2);

function Beaver({ state, pulse }: { state: AgentState; pulse: CastorPulse }) {
  const gltf = useLoader(GLTFLoader, castorUrl, (l) => (l as GLTFLoader).setDRACOLoader(draco));
  const body = useRef<Group>(null!);
  const shadow = useRef<Mesh>(null!);
  const shadowTex = useShadowTexture();
  const reduce = useMemo(reducedMotion, []);
  // feet at y = 0, centred in x / z
  const model = useMemo(() => {
    const m = gltf.scene.clone(true);
    const b = new Box3().setFromObject(m);
    const c = b.getCenter(new Vector3());
    m.position.set(-c.x, -b.min.y, -c.z);
    return m;
  }, [gltf]);

  // motion clocks
  const born = useRef(-1);
  const hopAt = useRef(-10), squashAt = useRef(-10), successAt = useRef(-10);
  const yaw = useRef(0), pitch = useRef(0);
  const mouse = useRef<[number, number] | null>(null);
  const { gl } = useThree();
  useEffect(() => {
    const on = (e: PointerEvent) => {
      const r = gl.domElement.getBoundingClientRect();
      mouse.current = [(e.clientX - (r.left + r.width / 2)) / window.innerWidth, (e.clientY - (r.top + r.height / 2)) / window.innerHeight];
    };
    window.addEventListener("pointermove", on, { passive: true });
    return () => window.removeEventListener("pointermove", on);
  }, [gl]);
  const clock = useRef(0);
  useEffect(() => { hopAt.current = clock.current; }, [pulse.hop]);
  useEffect(() => { squashAt.current = clock.current; }, [pulse.squash]);
  useEffect(() => { if (state === "success") successAt.current = clock.current; }, [state]);

  useFrame((_, dt) => {
    const t = (clock.current += Math.min(dt, 0.25));
    if (born.current < 0) born.current = t;
    const b = body.current;
    let y = 0, sx = 1, sy = 1, rx = 0, rz = 0, spin = 0;

    // pop-in
    const pu = Math.min(1, (t - born.current) / 0.65);
    const pop = reduce ? 1 : pu >= 1 ? 1 : 1 + Math.sin(pu * Math.PI * 1.25) * (1 - pu) * 0.35 - (1 - pu) ** 3;

    if (!reduce) {
      // idle: float + breathing + slow sway
      y += Math.sin(t * 1.8) * 0.035 + 0.035;
      const br = Math.sin(t * 2.3);
      sy *= 1 + br * 0.014; sx *= 1 - br * 0.007;
      rz += Math.sin(t * 0.8) * 0.035;

      if (state === "listening") rx += 0.1;                                    // leans in
      if (state === "thinking") rz += Math.sin(t * 1.7) * 0.13;                  // slow tilt side to side
      if (state === "talking") { const k = Math.abs(Math.sin(t * 10)); y += k * 0.06; sy *= 1 - (1 - k) * 0.03; }

      // hover: little hop + wobble
      const hu = (t - hopAt.current) / 0.5;
      if (hu >= 0 && hu < 1) { y += Math.sin(hu * Math.PI) * 0.18; rz += Math.sin(hu * Math.PI * 4) * 0.09 * (1 - hu); }
      // click: squash-and-bounce
      const su = (t - squashAt.current) / 0.55;
      if (su >= 0 && su < 1) {
        const s = su < 0.25 ? -Math.sin((su / 0.25) * Math.PI / 2) * 0.22 : Math.sin(((su - 0.25) / 0.75) * Math.PI) * 0.14 * (1 - su) * 2;
        sy *= 1 + s; sx *= 1 - s * 0.5;
        if (su > 0.25) y += Math.sin(((su - 0.25) / 0.75) * Math.PI) * 0.22;
      }
      // success: jump + 360 spin
      const cu = (t - successAt.current) / 1.0;
      if (cu >= 0 && cu < 1) { y += Math.sin(cu * Math.PI) * 0.42; spin = ease(cu) * Math.PI * 2; }
    }

    // slowly face the mouse
    const m = mouse.current;
    const ty = m ? MathUtils.clamp(m[0] * 2.2, -0.75, 0.75) : 0;
    const tp = m ? MathUtils.clamp(m[1] * 0.6, -0.12, 0.18) : 0;
    const k = 1 - Math.exp(-dt * (reduce ? 20 : 2.2));
    yaw.current += (ty - yaw.current) * k;
    pitch.current += (tp - pitch.current) * k;

    b.position.y = y;
    b.scale.set(sx * pop, sy * pop, sx * pop);
    b.rotation.set(rx + pitch.current, yaw.current + spin, rz);
    // the shadow shrinks and fades as he leaves the ground
    const a = MathUtils.clamp(1 - y * 1.6, 0.35, 1) * pop;
    shadow.current.scale.setScalar(a);
    (shadow.current.material as { opacity: number }).opacity = a;
  });

  return (
    <>
      <mesh ref={shadow} rotation-x={-Math.PI / 2} position-y={0.002} renderOrder={-1}>
        <planeGeometry args={[1.5, 0.9]} />
        <meshBasicMaterial map={shadowTex} transparent depthWrite={false} />
      </mesh>
      <group ref={body}>
        <primitive object={model} />
      </group>
    </>
  );
}

/** Renders ~30 fps while idle (full rate during one-shot motions); stops while the tab is hidden. */
function Pacer({ fast, kick }: { fast: boolean; kick: number }) {
  const { invalidate } = useThree();
  const fastRef = useRef(fast);
  fastRef.current = fast;
  const until = useRef(performance.now() + 1000);   // pop-in at full rate
  useEffect(() => { until.current = performance.now() + 1200; }, [fast, kick]);
  useEffect(() => {
    let raf = 0, n = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      n++;
      if (fastRef.current || performance.now() < until.current || n % 2 === 0) invalidate();
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [invalidate]);
  return null;
}

/** Castor as a small 3D character in his own transparent canvas: own camera and soft lights, nothing
 *  shared with the plant scene. */
export function Castor3D({ state, pulse, size }: { state: AgentState; pulse: CastorPulse; size: number }) {
  const fast = state === "talking" || state === "success";
  return (
    <Canvas
      className="castor-canvas"
      style={{ width: size, height: size }}
      frameloop="demand"
      dpr={[1, 1.5]}
      gl={{ alpha: true, antialias: true, powerPreference: "low-power" }}
      camera={{ fov: 26, position: [0, 1.05, 5.6], near: 0.1, far: 20 }}
      onCreated={({ camera }) => camera.lookAt(0, 1.0, 0)}
    >
      <hemisphereLight args={["#fff6e8", "#5a5048", 1.6]} />
      <directionalLight position={[2.2, 3.5, 4]} intensity={2.2} />
      <directionalLight position={[-3, 1.5, -2.5]} intensity={1.1} color="#cfe0ff" />
      <Suspense fallback={null}>
        <Beaver state={state} pulse={pulse} />
      </Suspense>
      <Pacer fast={fast} kick={pulse.hop + pulse.squash} />
    </Canvas>
  );
}
