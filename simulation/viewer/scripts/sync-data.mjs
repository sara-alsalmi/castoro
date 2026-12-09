// Sync generated data into public/ (all outputs are gitignored, rebuilt from the repo):
//   graphs   ../data/graphs/*.json            -> public/graphs/  (+ index.json)
//   assets   ../assets/*.glb                  -> public/assets-opt/*.glb  (webp textures + draco geometry)
//   index    ../assets/port_roles.json        -> public/assets-opt/index.json
//   hdri     Blender's CC0 studio.exr         -> public/hdri/studio.exr
//   draco    three's draco decoder            -> public/draco/
//   demo     ../demo/*.png                    -> public/demo/  (the "Try the demo" drawing; its reading is on the server)
// Port empties, node names and extras are kept (no prune/join/flatten).
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import sharp from "sharp";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const viewer = resolve(here, "..");
const sim = resolve(viewer, "..");
const pub = join(viewer, "public");
const cli = join(viewer, "node_modules", "@gltf-transform", "cli", "bin", "cli.js");
const log = (...a) => console.log("[sync]", ...a);
const newer = (src, dst) => !existsSync(dst) || statSync(src).mtimeMs > statSync(dst).mtimeMs;

// graphs
const gDir = join(pub, "graphs");
mkdirSync(gDir, { recursive: true });
const graphs = [];
// The public site (Vercel, or CASTORO_NO_SHEETS=1) ships no OPEN100 sheets: visitors upload their own drawings.
const noSheets = !!process.env.VERCEL || process.env.CASTORO_NO_SHEETS === "1";
if (noSheets) for (const f of readdirSync(gDir)) rmSync(join(gDir, f), { force: true });
for (const f of noSheets ? [] : readdirSync(join(sim, "data", "graphs")).filter((f) => f.endsWith(".json")).sort()) {
  const src = join(sim, "data", "graphs", f);
  copyFileSync(src, join(gDir, f));
  const g = JSON.parse(readFileSync(src, "utf8"));
  graphs.push({ file: f, id: f.replace(/\.json$/, ""), sheet: g.sheet ?? null, nodes: g.nodes.length, edges: g.edges.length });
}
// drawings: P&ID images (data/, CC BY-SA 4.0) -> webp + thumbnail; sha256 of the ORIGINAL file for upload matching
const dwDir = join(pub, "drawings");
mkdirSync(dwDir, { recursive: true });
if (noSheets) for (const f of readdirSync(dwDir)) rmSync(join(dwDir, f), { force: true });
const repo = resolve(sim, "..");
for (const g of graphs) {
  const sheet = JSON.parse(readFileSync(join(sim, "data", "graphs", g.file), "utf8")).sheet ?? {};
  const src = sheet.image ? join(repo, sheet.image) : null;
  if (!src || !existsSync(src)) { g.drawing = null; continue; }
  const key = String(sheet.id ?? g.id).replace(/[^\w]+/g, "_");
  const full = join(dwDir, `${key}.webp`), thumb = join(dwDir, `${key}_thumb.webp`);
  if (newer(src, full)) await sharp(src).webp({ quality: 88 }).toFile(full);
  if (newer(src, thumb)) await sharp(src).resize({ width: 360 }).webp({ quality: 80 }).toFile(thumb);
  const sha256 = createHash("sha256").update(readFileSync(src)).digest("hex");
  g.drawing = { url: `drawings/${key}.webp`, thumb: `drawings/${key}_thumb.webp`, sha256, width: sheet.width_px, height: sheet.height_px, section_px: sheet.section_px ?? null, sheet_id: sheet.id ?? null };
}
writeFileSync(join(gDir, "index.json"), JSON.stringify(graphs, null, 1));
log(`graphs: ${graphs.length}, drawings: ${graphs.filter((g) => g.drawing).length}`);

// demo drawings: sent as an upload by "Try the demo"; the server knows them by SHA-256 and opens them at once
const demoSrc = join(sim, "demo");
const demoDir = join(pub, "demo");
mkdirSync(demoDir, { recursive: true });
for (const f of existsSync(demoSrc) ? readdirSync(demoSrc).filter((f) => /\.(png|jpe?g|webp)$/i.test(f)) : []) {
  if (newer(join(demoSrc, f), join(demoDir, f))) copyFileSync(join(demoSrc, f), join(demoDir, f));
}

// assets
const aDir = join(pub, "assets-opt");
mkdirSync(aDir, { recursive: true });
const roles = JSON.parse(readFileSync(join(sim, "assets", "port_roles.json"), "utf8"));
let built = 0;
for (const name of Object.keys(roles.assets)) {
  const src = join(sim, "assets", `${name}.glb`);
  const dst = join(aDir, `${name}.glb`);
  if (!existsSync(src) || !newer(src, dst)) continue;
  const tmp = join(aDir, `${name}.tmp.glb`);
  execFileSync(process.execPath, [cli, "webp", src, tmp, "--quality", "90"], { stdio: "pipe" });
  execFileSync(process.execPath, [cli, "draco", tmp, dst], { stdio: "pipe" });
  rmSync(tmp);
  built++;
  log(`asset ${name}: ${(statSync(src).size / 1e6).toFixed(1)} MB -> ${(statSync(dst).size / 1e6).toFixed(2)} MB`);
}
const index = { roles: roles.roles, selection: roles.selection, assets: {} };
for (const [name, a] of Object.entries(roles.assets)) index.assets[name] = { ...a, url: `assets-opt/${name}.glb` };
writeFileSync(join(aDir, "index.json"), JSON.stringify(index));
log(`assets: ${Object.keys(index.assets).length} (${built} rebuilt)`);

// HDRI (CC0, Poly Haven studio_small, shipped with Blender; a copy is kept in hdri/ so hosted builds have it)
const hdrDir = join(pub, "hdri");
mkdirSync(hdrDir, { recursive: true });
const hdrCandidates = [process.env.TAKWEEN_HDRI, join(viewer, "hdri", "studio.exr"), "C:/Program Files/Blender Foundation/Blender 5.3/5.3/datafiles/studiolights/world/studio.exr"].filter(Boolean);
const hdr = hdrCandidates.find((p) => existsSync(p));
if (hdr && newer(hdr, join(hdrDir, "studio.exr"))) copyFileSync(hdr, join(hdrDir, "studio.exr"));
log(hdr ? "hdri: studio.exr" : "hdri: not found (viewer falls back to a procedural environment)");

// draco decoder
const dDir = join(pub, "draco");
mkdirSync(dDir, { recursive: true });
const dSrc = join(viewer, "node_modules", "three", "examples", "jsm", "libs", "draco", "gltf");
for (const f of readdirSync(dSrc)) copyFileSync(join(dSrc, f), join(dDir, f));
log("done");
