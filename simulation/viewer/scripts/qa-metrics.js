// Evaluated in the page by shoot.mjs (QA): per-sheet layout metrics as one JSON line.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 100 && !(window.__twin && window.__verify); i++) await sleep(100);
  const L = window.__twin.layout, v = window.__verify;
  const pad = L.pad ?? null;
  const s = L.bounds.getSize(L.bounds.min.clone());
  return JSON.stringify({
    sheet: new URLSearchParams(location.search).get("sheet"),
    pad: pad ? [+pad.w.toFixed(1), +pad.d.toFixed(1)] : [Math.ceil((s.x + 5) / 6) * 6, Math.ceil((s.z + 5) / 6) * 6],
    content: [+s.x.toFixed(1), +s.z.toFixed(1)],
    pipe_m: +L.stats.pipeLength.toFixed(1),
    supports: L.stats.supports, unsupported: L.stats.unsupported,
    overlaps: (L.overlaps ?? []).length,
    openEnds: v.openEnds.length, backtracks: v.backtracks.length,
    supportsOk: `${v.supports.ok}/${v.supports.count}`,
    warnings: L.warnings.length,
  });
})()
