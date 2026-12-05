// @ts-expect-error n8ao (a dependency of @react-three/postprocessing) ships no type declarations
import { N8AOPostPass } from "n8ao";
import type { ShaderMaterial } from "three";

/** N8AO's Poisson denoise samples its (non-mipmapped) inputs with texture2D() inside a loop; the
 *  D3D11 shader compiler (ANGLE on Windows) warns about implicit-gradient sampling in a loop
 *  (X3595). On render targets without mipmaps textureLod(.., 0.0) reads exactly the same texel,
 *  so the denoise shaders are rewritten to use it - same image, no compiler warning. */
const LOOP_READS = [/texture2D\(tDiffuse, uv \+ offset\)/g, /texture2D\(sceneDepth, uv \+ offset\)/g];
type Patched = { configureDenoisePass: (...a: unknown[]) => void; standardDenoiseMaterial?: ShaderMaterial; neuralDenoiseMaterial?: ShaderMaterial | null };
const proto = N8AOPostPass.prototype as unknown as Patched & { __lodPatched?: boolean };
if (!proto.__lodPatched) {
  const original = proto.configureDenoisePass;
  proto.configureDenoisePass = function (this: Patched, ...args: unknown[]) {
    original.apply(this, args);
    for (const m of [this.standardDenoiseMaterial, this.neuralDenoiseMaterial]) {
      if (!m) continue;
      m.fragmentShader = LOOP_READS.reduce((s, re) => s.replace(re, (call) => call.replace("texture2D(", "textureLod(").replace(/\)$/, ", 0.0)")), m.fragmentShader);
      m.needsUpdate = true;
    }
  };
  proto.__lodPatched = true;
}
