/**
 * Screen-space outlines (inverted hull): a back-face copy of the mesh pushed outwards along its
 * smoothed normal by a constant number of screen pixels, so the line width does not change with
 * distance. The x-ray variant draws front faces only where something else is in front
 * (depthFunc GREATER), dashed and translucent, so a hidden selection is still visible.
 */
import { AlwaysStencilFunc, BackSide, BufferGeometry, Color, GreaterDepth, KeepStencilOp, LessEqualDepth, Material, Mesh, NotEqualStencilFunc, ReplaceStencilOp, ShaderMaterial, Vector2 } from "three";
import { mergeVertices, toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";

export const outlineResolution = { value: new Vector2(1920, 1080) };

const vert = /* glsl */ `
uniform vec2 uRes;
uniform float uPx;
uniform float uBias;
void main() {
  vec4 clip = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  vec3 n = normalize(normalMatrix * normal);
  vec2 d = (projectionMatrix * vec4(n, 0.0)).xy;
  float l = length(d);
  if (l > 1e-5) clip.xy += (d / l) * (uPx * 2.0 / uRes) * clip.w;
  clip.z -= uBias * clip.w;     // x-ray: keep the item's own visible surface out of the GREATER test
  gl_Position = clip;
}`;
const frag = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
uniform float uDash;
void main() {
  if (uDash > 0.0 && mod(floor((gl_FragCoord.x + gl_FragCoord.y) / uDash), 2.0) < 1.0) discard;
  gl_FragColor = vec4(uColor, uOpacity);
}`;

export interface OutlineStyle { color: string; px: number; opacity?: number; xray?: boolean; dash?: number }

export function outlineMaterial(s: OutlineStyle, xrayPass = false): ShaderMaterial {
  const m = new ShaderMaterial({
    uniforms: {
      uRes: outlineResolution,
      uPx: { value: s.px },
      uBias: { value: 0 },
      uColor: { value: new Color(s.color) },
      uOpacity: { value: xrayPass ? 0.55 : s.opacity ?? 1 },
      uDash: { value: xrayPass ? s.dash ?? 3 : 0 },
    },
    vertexShader: vert,
    fragmentShader: frag,
    side: BackSide,
    depthWrite: false,
    depthFunc: xrayPass ? GreaterDepth : LessEqualDepth,
    transparent: true,
    toneMapped: false,
    fog: false,
    // draw only outside the item's own pixels (stencil written by the item, see attachOutline)
    stencilWrite: true,
    stencilRef: 0,
    stencilFunc: NotEqualStencilFunc,
    stencilFail: KeepStencilOp,
    stencilZFail: KeepStencilOp,
    stencilZPass: KeepStencilOp,
  });
  return m;
}

// smoothed-normal copy per source geometry (hard CAD edges would otherwise open gaps in the hull)
const hullGeo = new WeakMap<BufferGeometry, BufferGeometry>();
function hullGeometry(g: BufferGeometry): BufferGeometry {
  let h = hullGeo.get(g);
  if (!h) {
    const base = g.clone();
    for (const k of Object.keys(base.attributes)) if (k !== "position" && k !== "normal") base.deleteAttribute(k);
    try {
      h = toCreasedNormals(mergeVertices(base, 1e-4), Math.PI);
    } catch {
      h = base;
      h.computeVertexNormals();
    }
    hullGeo.set(g, h);
  }
  return h;
}

/** Adds outline (and optional x-ray) children to every mesh; returns a function that removes them. */
export function attachOutline(meshes: Mesh[], style: OutlineStyle, renderOrder: number, stencilBit: number): () => void {
  const added: Mesh[] = [];
  const mat = outlineMaterial(style);
  const xmat = style.xray ? outlineMaterial(style, true) : null;
  for (const mm of [mat, xmat]) if (mm) { mm.stencilRef = stencilBit; mm.stencilFuncMask = stencilBit; }
  // the item writes its bit where it is visible
  const restore: { m: Material; w: boolean; ref: number; f: Material["stencilFunc"]; z: Material["stencilZPass"]; wm: number }[] = [];
  for (const m of meshes) {
    if (m.userData.hitProxy || m.userData.outline) continue;
    const mt = m.material as Material;
    restore.push({ m: mt, w: mt.stencilWrite, ref: mt.stencilRef, f: mt.stencilFunc, z: mt.stencilZPass, wm: mt.stencilWriteMask });
    mt.stencilWrite = true;
    mt.stencilRef = 0xff;
    mt.stencilWriteMask = mt.stencilWriteMask | stencilBit;
    mt.stencilFunc = AlwaysStencilFunc;
    mt.stencilZPass = ReplaceStencilOp;
  }
  for (const m of meshes) {
    if (m.userData.hitProxy || m.userData.outline) continue;
    const g = hullGeometry(m.geometry);
    const o = new Mesh(g, mat);
    o.userData.outline = true;
    o.raycast = () => {};
    o.renderOrder = renderOrder;
    m.add(o);
    added.push(o);
    if (xmat) {
      const x = new Mesh(g, xmat);
      x.userData.outline = true;
      x.raycast = () => {};
      x.renderOrder = renderOrder + 1;
      m.add(x);
      added.push(x);
    }
  }
  return () => {
    for (const r of restore) { r.m.stencilWrite = r.w; r.m.stencilRef = r.ref; r.m.stencilFunc = r.f; r.m.stencilZPass = r.z; r.m.stencilWriteMask = r.wm; }
    for (const o of added) o.removeFromParent();
    mat.dispose();
    xmat?.dispose();
  };
}
