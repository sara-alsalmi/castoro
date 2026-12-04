// Full-resolution screenshots of the running dev server through headless Chrome (DevTools protocol).
// Usage: node scripts/shoot.mjs <outDir> <name>=<query> [<name>=<query> ...]
//   e.g. node scripts/shoot.mjs ../../outputs/viewer/stepB twin="tab=twin&sel=node:pump45"
// Env: TAKWEEN_URL (default http://localhost:5173/), CHROME (path), SHOT_W/SHOT_H (1600x1000), SHOT_DPR (1.5)
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";

const [outDir, ...jobs] = process.argv.slice(2);
if (!outDir || !jobs.length) { console.error("usage: node scripts/shoot.mjs <outDir> name=query ..."); process.exit(1); }
const base = process.env.TAKWEEN_URL ?? "http://localhost:5173/";
const chrome = process.env.CHROME ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const W = Number(process.env.SHOT_W ?? 1600), H = Number(process.env.SHOT_H ?? 1000), DPR = Number(process.env.SHOT_DPR ?? 1.5);
const port = 9333;
mkdirSync(resolve(outDir), { recursive: true });

const proc = spawn(chrome, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${join(tmpdir(), "takween-shoot")}`,
  "--use-angle=d3d11", "--ignore-gpu-blocklist", "--hide-scrollbars", `--window-size=${W},${H}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function target() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(200);
  }
  throw new Error("chrome did not start");
}

const ws = new WebSocket(await target());
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener("message", (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
});
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const evaluate = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result?.result?.value;

await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: DPR, mobile: false });
for (const job of jobs) {
  const eq = job.indexOf("=");
  const name = job.slice(0, eq);
  const [query, js] = job.slice(eq + 1).split("||");   // optional JS run after load, e.g. a simulated drop
  await send("Page.navigate", { url: `${base}?${query}` });
  const wantTwin = /tab=twin/.test(query) || !/tab=/.test(query);
  const t0 = Date.now();
  for (;;) {
    const ok = await evaluate(wantTwin ? "!!(window.__twin && document.querySelector('canvas'))" : "!!document.querySelector('.pz')");
    if (ok || Date.now() - t0 > 60000) break;
    await sleep(250);
  }
  if (js) { await evaluate(js); await sleep(1500); }
  await sleep(wantTwin ? 4500 : 1500);     // camera fly-in, shadows, label fade
  const shot = await send("Page.captureScreenshot", { format: "png" });
  const file = resolve(outDir, `${name}.png`);
  writeFileSync(file, Buffer.from(shot.result.data, "base64"));
  const info = await evaluate("JSON.stringify(window.__twin ? {ms: Math.round(window.__twin.ms), stats: window.__twin.layout.stats, warnings: window.__twin.layout.warnings} : null)");
  console.log(`${name}: ${file}${info && info !== "null" ? "  " + info : ""}`);
  if (process.env.VERIFY) {
    const rep = await evaluate(`JSON.stringify({
      verify: window.__verify ?? null,
      names: (window.__names ?? []).filter(([, n]) => n.qualifier).map(([id, n]) => ({ id, full: n.full })),
      labels: (() => {
        const els = [...document.querySelectorAll('.tag3d')].filter((e) => getComputedStyle(e).opacity === '1');
        const r = els.map((e) => e.getBoundingClientRect());
        let overlaps = 0;
        for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++)
          if (r[i].left < r[j].right && r[i].right > r[j].left && r[i].top < r[j].bottom && r[i].bottom > r[j].top) overlaps++;
        return { visible: els.length, total: document.querySelectorAll('.tag3d').length, overlaps, texts: els.map((e) => e.innerText.split(String.fromCharCode(10)).join(' · ')) };
      })(),
      valveMeshes: (() => window.__twin ? window.__twin.layout.placements.filter((p) => p.nodeId === 'valve50').length : null)(),
    })`);
    writeFileSync(resolve(outDir, `${name}.verify.json`), JSON.stringify(JSON.parse(rep), null, 1));
  }
}
ws.close();
proc.kill();
