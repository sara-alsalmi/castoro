/**
 * Outdoor plant setting (same in both UI themes): physical sky + outdoor HDRI lighting, a bounded
 * concrete pad with expansion joints, a kerb and a grated drain channel, surrounding gravel,
 * a soft fogged horizon and distant, low-contrast background silhouettes (pipe rack, building).
 */
import { useMemo } from "react";
import { Sky } from "@react-three/drei";
import { Box3, CanvasTexture, Color, RepeatWrapping, SRGBColorSpace, Vector3 } from "three";

export const SUN_DIR = new Vector3(-0.55, 0.62, 0.56).normalize();   // ~38 deg elevation, from the south-west
export const HORIZON = "#c3cdd6";                                     // fog = sky near the horizon
export const PAD_MARGIN = 3.0;                                        // m of pad around the plant
const KERB_W = 0.2, KERB_H = 0.15, DRAIN_W = 0.3, JOINT = 6;

let seed = 11;
const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

function canvasTex(size: number, draw: (g: CanvasRenderingContext2D, n: number) => void, repeat = true): CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  draw(c.getContext("2d")!, size);
  const t = new CanvasTexture(c);
  if (repeat) t.wrapS = t.wrapT = RepeatWrapping;
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

/** Broom-finished concrete with an expansion joint on two tile edges (one tile = JOINT m). */
export function concreteTexture(joints = true): CanvasTexture {
  return canvasTex(1024, (g, n) => {
    g.fillStyle = "#ffffff"; g.fillRect(0, 0, n, n);
    for (let i = 0; i < 2600; i++) {
      const v = 226 + Math.floor(rnd() * 29);
      g.fillStyle = `rgba(${v},${v},${v - 4},${0.05 + rnd() * 0.09})`;
      const r = 6 + rnd() * 60;
      g.beginPath(); g.ellipse(rnd() * n, rnd() * n, r, r * (0.4 + rnd() * 0.6), rnd() * Math.PI, 0, Math.PI * 2); g.fill();
    }
    for (let i = 0; i < 9000; i++) {
      const v = 145 + Math.floor(rnd() * 95);
      g.fillStyle = `rgba(${v},${v},${v},${0.25 + rnd() * 0.3})`;
      g.fillRect(rnd() * n, rnd() * n, 1 + rnd() * 1.6, 1 + rnd() * 1.6);
    }
    for (let i = 0; i < 40; i++) {             // faint stains / weathering
      g.fillStyle = `rgba(120,112,98,${0.025 + rnd() * 0.04})`;
      g.beginPath(); g.ellipse(rnd() * n, rnd() * n, 30 + rnd() * 120, 20 + rnd() * 80, rnd() * 3, 0, 7); g.fill();
    }
    if (joints) {
      g.fillStyle = "rgba(70,68,64,0.85)"; g.fillRect(0, 0, n, 3); g.fillRect(0, 0, 3, n);
      g.fillStyle = "rgba(120,118,112,0.25)"; g.fillRect(0, 3, n, 4); g.fillRect(3, 0, 4, n);
    }
  });
}

function gravelTexture(): CanvasTexture {
  return canvasTex(512, (g, n) => {
    g.fillStyle = "#8c867a"; g.fillRect(0, 0, n, n);
    for (let i = 0; i < 14000; i++) {
      const v = 95 + Math.floor(rnd() * 90);
      g.fillStyle = `rgba(${v},${v - 4},${v - 12},${0.5 + rnd() * 0.5})`;
      const r = 0.8 + rnd() * 2.4;
      g.beginPath(); g.arc(rnd() * n, rnd() * n, r, 0, 7); g.fill();
    }
  });
}

function gratingTexture(): CanvasTexture {
  return canvasTex(256, (g, n) => {
    g.fillStyle = "#1c1d1f"; g.fillRect(0, 0, n, n);
    g.fillStyle = "#8d9296";
    for (let x = 0; x < n; x += 16) g.fillRect(x, 0, 5, n);         // bearing bars
    for (let y = 0; y < n; y += 64) g.fillRect(0, y, n, 4);          // cross rods
  });
}

/** Bounded pad = plant bounds + margin, rounded to whole joint tiles. */
export function padBox(bounds: Box3): Box3 {
  const c = bounds.getCenter(new Vector3()), s = bounds.getSize(new Vector3());
  const w = Math.ceil((s.x + 2 * PAD_MARGIN) / 1) * 1, d = Math.ceil((s.z + 2 * PAD_MARGIN) / 1) * 1;
  return new Box3(new Vector3(c.x - w / 2, 0, c.z - d / 2), new Vector3(c.x + w / 2, 0, c.z + d / 2));
}

export function OutdoorSite({ bounds }: { bounds: Box3 }) {
  const pad = useMemo(() => padBox(bounds), [bounds]);
  const c = pad.getCenter(new Vector3()), s = pad.getSize(new Vector3());
  const tex = useMemo(() => {
    const t = concreteTexture();
    t.repeat.set(s.x / JOINT, s.z / JOINT);
    return t;
  }, [s.x, s.z]);
  const kerbTex = useMemo(() => concreteTexture(false), []);
  const gravel = useMemo(() => { const t = gravelTexture(); t.repeat.set(160, 160); return t; }, []);
  const grating = useMemo(() => { const t = gratingTexture(); t.repeat.set(s.x / 0.5, 1); return t; }, [s.x]);
  const R = Math.max(s.x, s.z);
  // drain channel along the long +Z edge, inside the kerb
  const drainZ = pad.max.z - KERB_W - DRAIN_W / 2 - 0.05;
  return (
    <group>
      <Sky distance={4500} sunPosition={SUN_DIR.clone().multiplyScalar(100).toArray()} turbidity={9} rayleigh={0.55} mieCoefficient={0.006} mieDirectionalG={0.8} />
      {/* gravel yard to the horizon (fog hides the edge) */}
      <mesh rotation-x={-Math.PI / 2} position={[c.x, -0.17, c.z]} receiveShadow>
        <circleGeometry args={[R * 12, 64]} />
        <meshStandardMaterial map={gravel} color="#9a958a" roughness={1} />
      </mesh>
      {/* concrete pad (top at y = 0) */}
      <mesh position={[c.x, -0.1, c.z]} receiveShadow castShadow>
        <boxGeometry args={[s.x, 0.2, s.z]} />
        <meshStandardMaterial color="#aaa69d" map={tex} roughness={0.88} />
      </mesh>
      {/* kerb */}
      {[
        [c.x, pad.min.z + KERB_W / 2, s.x, KERB_W],
        [c.x, pad.max.z - KERB_W / 2, s.x, KERB_W],
        [pad.min.x + KERB_W / 2, c.z, KERB_W, s.z - 2 * KERB_W],
        [pad.max.x - KERB_W / 2, c.z, KERB_W, s.z - 2 * KERB_W],
      ].map(([x, z, w, d], i) => (
        <mesh key={i} position={[x, KERB_H / 2, z]} castShadow receiveShadow>
          <boxGeometry args={[w, KERB_H, d]} />
          <meshStandardMaterial color="#bdb9b0" map={kerbTex} roughness={0.9} />
        </mesh>
      ))}
      {/* drain channel: dark trench edges + galvanized grating, flush with the pad */}
      <mesh position={[c.x, 0.002, drainZ]} rotation-x={-Math.PI / 2} receiveShadow>
        <planeGeometry args={[s.x - 2 * KERB_W - 0.2, DRAIN_W]} />
        <meshStandardMaterial map={grating} color="#b8bdc0" metalness={0.6} roughness={0.5} />
      </mesh>
      {[drainZ - DRAIN_W / 2 - 0.02, drainZ + DRAIN_W / 2 + 0.02].map((z, i) => (
        <mesh key={i} position={[c.x, 0.003, z]} rotation-x={-Math.PI / 2}>
          <planeGeometry args={[s.x - 2 * KERB_W - 0.2, 0.04]} />
          <meshStandardMaterial color="#5f5d58" roughness={0.9} />
        </mesh>
      ))}
      <Background centre={c} radius={R} />
    </group>
  );
}

/** Distant, muted silhouettes: a pipe rack and a building wall (no shadows, fogged). */
function Background({ centre, radius }: { centre: Vector3; radius: number }) {
  const d = radius * 2.2 + 50;
  const steel = useMemo(() => new Color("#8a929a"), []);
  const posts: number[] = [];
  for (let x = -30; x <= 30; x += 6) posts.push(x);
  return (
    <group position={[centre.x, 0, centre.z]}>
      {/* pipe rack behind the plant (-Z) */}
      <group position={[0, 0, -d]}>
        {posts.map((x) => (
          <group key={x} position={[x, 0, 0]}>
            <mesh position={[0, 3.5, -2]}><boxGeometry args={[0.3, 7, 0.3]} /><meshStandardMaterial color={steel} roughness={0.8} /></mesh>
            <mesh position={[0, 3.5, 2]}><boxGeometry args={[0.3, 7, 0.3]} /><meshStandardMaterial color={steel} roughness={0.8} /></mesh>
            <mesh position={[0, 4.5, 0]}><boxGeometry args={[0.25, 0.3, 4.4]} /><meshStandardMaterial color={steel} roughness={0.8} /></mesh>
            <mesh position={[0, 6.8, 0]}><boxGeometry args={[0.25, 0.3, 4.4]} /><meshStandardMaterial color={steel} roughness={0.8} /></mesh>
          </group>
        ))}
        {[-1.4, -0.5, 0.5, 1.5].map((z, i) => (
          <mesh key={i} position={[0, 4.8 + (i % 2) * 2.3, z]} rotation-z={Math.PI / 2}>
            <cylinderGeometry args={[0.18 + (i % 3) * 0.06, 0.18 + (i % 3) * 0.06, 64, 12]} />
            <meshStandardMaterial color={i === 1 ? "#5e7f62" : "#8c949a"} roughness={0.6} />
          </mesh>
        ))}
      </group>
      {/* building wall to the side (+X) */}
      <group position={[d * 0.95, 0, -d * 0.25]}>
        <mesh position={[0, 6, 0]}><boxGeometry args={[14, 12, 36]} /><meshStandardMaterial color="#b4b9bd" roughness={0.95} /></mesh>
        {[-12, -4, 4, 12].map((z) => (
          <mesh key={z} position={[-7.05, 3.5, z]} rotation-y={-Math.PI / 2}><planeGeometry args={[3.2, 4]} /><meshStandardMaterial color="#9aa1a6" roughness={0.8} /></mesh>
        ))}
        <mesh position={[0, 12.3, 0]}><boxGeometry args={[14.6, 0.6, 36.6]} /><meshStandardMaterial color="#8d9398" roughness={0.9} /></mesh>
      </group>
    </group>
  );
}
