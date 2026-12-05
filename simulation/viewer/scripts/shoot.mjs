// Full-resolution screenshots of the running dev server through headless Chrome (DevTools protocol).
// Usage: node scripts/shoot.mjs <outDir> <name>=<query> [<name>=<query> ...]
//   e.g. node scripts/shoot.mjs ../../outputs/viewer/stepB twin="tab=twin&sel=node:pump45"
// Env: TAKWEEN_URL (default http://localhost:5173/), CHROME (path), SHOT_W/SHOT_H (1600x1000), SHOT_DPR (1.5),
//      CHROME_FLAGS (extra Chrome switches, e.g. --allow-file-access-from-files for a static build)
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
  "--use-angle=d3d11", "--ignore-gpu-blocklist", "--hide-scrollbars", `--window-size=${W},${H}`, ...(process.env.CHROME_FLAGS ?? "").split(" ").filter(Boolean), "about:blank"], { stdio: "ignore" });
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
let logs = [];
ws.addEventListener("message", (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
  // console errors, uncaught exceptions and failed requests of the current page
  if (d.method === "Runtime.consoleAPICalled" && (d.params.type === "error" || d.params.type === "warning"))
    logs.push({ level: d.params.type, text: d.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 400) });
  if (d.method === "Runtime.exceptionThrown") logs.push({ level: "exception", text: (d.params.exceptionDetails.exception?.description ?? d.params.exceptionDetails.text).slice(0, 400) });
  if (d.method === "Log.entryAdded" && d.params.entry.level === "error") logs.push({ level: "log-error", text: `${d.params.entry.text} ${d.params.entry.url ?? ""}`.slice(0, 400) });
});
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const evaluate = async (expr) => {
  const r = (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result;
  if (r?.exceptionDetails) return `EXCEPTION ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`.slice(0, 600);
  return r?.result?.value;
};

await send("Page.enable");
await send("Runtime.enable");
await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: DPR, mobile: false });
for (const job of jobs) {
  const eq = job.indexOf("=");
  const name = job.slice(0, eq);
  const rest = job.slice(eq + 1), cut = rest.indexOf("||");   // optional JS run after load, e.g. a simulated drop
  const query = cut < 0 ? rest : rest.slice(0, cut), js = cut < 0 ? undefined : rest.slice(cut + 2);
  logs = [];
  const tNav = Date.now();
  await send("Page.navigate", { url: `${base}?${query}` });
  const wantTwin = /tab=twin/.test(query) || !/tab=/.test(query);
  const t0 = Date.now();
  for (;;) {
    const ok = await evaluate(wantTwin ? "!!(window.__twin && document.querySelector('canvas'))" : "!!document.querySelector('.pz')");
    if (ok || Date.now() - t0 > 60000) break;
    await sleep(100);
  }
  const loadMs = Date.now() - tNav;
  if (js) { const r = await evaluate(js); if (r !== undefined && r !== 1) console.log("js:", r); await sleep(1500); }
  await sleep(wantTwin ? 4500 : 1500);     // camera fly-in, shadows, label fade
  const shot = await send("Page.captureScreenshot", { format: "png" });
  const file = resolve(outDir, `${name}.png`);
  writeFileSync(file, Buffer.from(shot.result.data, "base64"));
  const info = await evaluate("JSON.stringify(window.__twin ? {ms: Math.round(window.__twin.ms), stats: window.__twin.layout.stats, warnings: window.__twin.layout.warnings} : null)");
  const errs = logs.filter((l) => l.level !== "warning");
  console.log(`${name}: ${file}  load ${loadMs} ms  console errors ${errs.length}, warnings ${logs.length - errs.length}${process.env.QUIET ? "" : (info && info !== "null" ? "  " + info : "")}`);
  writeFileSync(resolve(outDir, `${name}.console.json`), JSON.stringify({ loadMs, logs }, null, 1));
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
      qa: (() => {
        const parse = (c) => { if (c.startsWith('oklab(')) { const v = c.slice(6, -1).replace('/', ' ').split(' ').filter(Boolean).map(Number); const [L, A, B] = v; const l_ = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3, m_ = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3, s_ = (L - 0.0894841775 * A - 1.291485548 * B) ** 3; const lin = [4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_, -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_, -0.0041960863 * l_ - 0.7034186147 * m_ + 1.707614701 * s_]; const g = (x) => 255 * Math.min(1, Math.max(0, x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055)); return { r: g(lin[0]), g: g(lin[1]), b: g(lin[2]), a: v.length > 3 ? v[3] : 1 }; } if (c.startsWith('color(srgb')) { const v = c.slice(11, -1).replace('/', ' ').split(' ').filter(Boolean).map(Number); return { r: v[0] * 255, g: v[1] * 255, b: v[2] * 255, a: v.length > 3 ? v[3] : 1 }; } const m = c.slice(c.indexOf('(') + 1, -1).replace(/ /g, '').replace('/', ',').split(',').map(Number); return { r: m[0], g: m[1], b: m[2], a: m.length > 3 ? m[3] : 1 }; };
        const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
        const bgOf = (el) => {
          const stack = [];
          for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c.a > 0) { stack.push(c); if (c.a >= 0.99) break; } }
          let base = { r: 128, g: 128, b: 128 };
          for (const c of stack.reverse()) base = { r: c.r * c.a + base.r * (1 - c.a), g: c.g * c.a + base.g * (1 - c.a), b: c.b * c.a + base.b * (1 - c.a) };
          return base;
        };
        const rows = [];
        for (const root of document.querySelectorAll('.props.open, .tree.open, .status, .top')) {
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          for (let t = walker.nextNode(); t; t = walker.nextNode()) {
            const el = t.parentElement;
            if (!t.textContent.trim() || !el || el.closest('details:not([open])')) continue;
            const cs = getComputedStyle(el);
            if (cs.visibility === 'hidden' || cs.display === 'none' || el.getClientRects().length === 0) continue;
            const fg = parse(cs.color), bg = bgOf(el);
            const fgb = { r: fg.r * fg.a + bg.r * (1 - fg.a), g: fg.g * fg.a + bg.g * (1 - fg.a), b: fg.b * fg.a + bg.b * (1 - fg.a) };
            const L1 = lum(fgb), L2 = lum(bg);
            const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
            if (Number.isFinite(ratio)) rows.push({ text: t.textContent.trim().slice(0, 30), px: parseFloat(cs.fontSize), ratio: +ratio.toFixed(2), panel: root.className.split(' ')[0], color: cs.color });
            else rows.push({ text: t.textContent.trim().slice(0, 30), px: parseFloat(cs.fontSize), ratio: null, panel: root.className.split(' ')[0], color: cs.color, unparsed: true });
          }
        }
        const panelRows = rows.filter((r) => r.panel === 'props' || r.panel === 'tree');
        const minPx = Math.min(...panelRows.map((r) => r.px));
        const smallest = panelRows.filter((r) => r.px === minPx);
        const vis = [...document.querySelectorAll('.props.open, .tree.open, .status, .label-layer, .tooltip')].map((e) => { const c = e.cloneNode(true); c.querySelectorAll('details.more').forEach((d) => d.remove()); return c.innerText; }).join(' ');
        const ids = [...new Set((vis.match(/(^|[^A-Za-z0-9_])((pump|valve|instrumentation|crossing|general|tank|connector|arrow|cut_pipe)_?[0-9]+|Unknown)(?![A-Za-z0-9_])/gi) ?? []).map((x) => x.trim()))];
        return { texts: rows.length, minPx, minRatioAll: Math.min(...rows.filter((r) => r.ratio).map((r) => r.ratio)), minRatioPanels: Math.min(...panelRows.filter((r) => r.ratio).map((r) => r.ratio)), unparsed: rows.filter((r) => r.unparsed).slice(0, 5),
          smallest: smallest.slice(0, 5), under12: panelRows.filter((r) => r.px < 12).slice(0, 12), below45: rows.filter((r) => r.ratio && r.ratio < 4.5).slice(0, 20), idsVisible: ids };
      })(),
      valveMeshes: (() => window.__twin ? window.__twin.layout.placements.filter((p) => p.nodeId === 'valve50').length : null)(),
    })`);
    writeFileSync(resolve(outDir, `${name}.verify.json`), JSON.stringify(JSON.parse(rep), null, 1));
  }
}
ws.close();
proc.kill();
