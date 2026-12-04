// Evaluated in the page by shoot.mjs: camera limits (ground, zoom, inside models) + FPS.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  for (let i = 0; i < 150 && !(window.__cc && window.__cam); i++) await sleep(100);
  await sleep(1500);
  const cc = window.__cc, cam = window.__cam, L = window.__twin.layout, app = window.__app;
  const V = cam.position.constructor;
  const out = {};
  const settle = async () => { cc.update(1); await frame(); await frame(); cc.update(1); await frame(); };
  const boxes = [];
  for (const [id, b] of Object.entries(L.nodeBoxes)) {
    const n = app.getState().graph.nodes.find((x) => x.id === id);
    if (n && n.type !== "junction") boxes.push({ id, b });
  }
  L.plinths.forEach((b, i) => boxes.push({ id: `plinth${i}`, b }));
  const inside = () => boxes.filter(({ b }) => b.containsPoint(cam.position)).map(({ id }) => id);

  // 1. try to look from below the ground
  cc.rotatePolarTo(Math.PI * 0.99, false); await settle();
  out.belowGround = { polarDeg: +(cc.polarAngle * 180 / Math.PI).toFixed(1), maxPolarDeg: +(cc.maxPolarAngle * 180 / Math.PI).toFixed(1), cameraY: +cam.position.y.toFixed(2) };
  // 2. push the target under the ground / far off the pad
  cc.setTarget(0, -20, 0, false); await settle();
  const t2 = cc.getTarget(new V());
  out.targetBelowGround = { targetY: +t2.y.toFixed(2), cameraY: +cam.position.y.toFixed(2) };
  cc.setTarget(500, 1, 500, false); await settle();
  const t3 = cc.getTarget(new V());
  out.targetOffPad = { target: t3.toArray().map((v) => +v.toFixed(1)) };
  // 3. zoom limits
  cc.dollyTo(1e5, false); await settle();
  out.zoomOut = { distance: +cc.distance.toFixed(1), maxDistance: +cc.maxDistance.toFixed(1) };
  app.getState().select({ kind: "node", id: "pump45" }, { fly: true });
  await sleep(2200);
  cc.dollyTo(0.001, false); await settle();
  out.zoomIntoSelectedPump = { distance: +cc.distance.toFixed(2), minDistance: +cc.minDistance.toFixed(2), insideBoxes: inside() };
  app.getState().select(null);
  await sleep(300);
  // 4. random orbit / pan / zoom: never below ground, never inside a model
  let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  let below = 0, inModel = 0; const where = new Set();
  const N = 300;
  for (let k = 0; k < N; k++) {
    const op = rnd();
    if (op < 0.35) cc.rotate((rnd() - 0.5) * 2.5, (rnd() - 0.3) * 1.5, false);
    else if (op < 0.65) cc.dolly((rnd() - 0.3) * 30, false);
    else if (op < 0.9) cc.truck((rnd() - 0.5) * 12, (rnd() - 0.5) * 8, false);
    else { const bx = boxes[Math.floor(rnd() * boxes.length)].b.getCenter(new V()); cc.setTarget(bx.x + (rnd() - 0.5) * 3, bx.y, bx.z + (rnd() - 0.5) * 3, false); cc.dollyTo(rnd() * 3, false); }
    await settle();
    if (cam.position.y <= 0.02) { below++; if (below <= 3) where.add(`y=${cam.position.y.toFixed(2)} tgtY=${cc.getTarget(new V()).y.toFixed(2)} polar=${(cc.polarAngle * 57.3).toFixed(0)} d=${cc.distance.toFixed(2)} op=${op.toFixed(2)}`); }
    const ins = inside();
    if (ins.length) { inModel++; ins.forEach((i) => where.add(i)); if (inModel <= 3) { const b = boxes.find((x) => x.id === ins[0]).b; where.add(`cam=${cam.position.toArray().map((v) => v.toFixed(2))} tgt=${cc.getTarget(new V()).toArray().map((v) => v.toFixed(2))} d=${cc.distance.toFixed(2)} min=${cc.minDistance} box=${b.min.toArray().map((v) => v.toFixed(2))}..${b.max.toArray().map((v) => v.toFixed(2))} op=${op.toFixed(2)}`); } }
  }
  out.random = { ops: N, belowGround: below, insideModel: inModel, inside: [...where].slice(0, 6) };
  // 5. FPS: home view, auto-orbit for 4 s
  app.getState().fit(); await sleep(1500);
  let frames = 0; const t0 = performance.now(); const dts = []; let last = t0;
  while (performance.now() - t0 < 4000) { cc.rotate(0.004, 0, false); await frame(); const t = performance.now(); dts.push(t - last); last = t; frames++; }
  dts.sort((a, b) => a - b);
  out.fps = { avg: +(frames / ((performance.now() - t0) / 1000)).toFixed(1), p95FrameMs: +dts[Math.floor(dts.length * 0.95)].toFixed(1), drawCalls: null };
  return JSON.stringify(out);
})()
