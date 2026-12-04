// Evaluated in the page by shoot.mjs (QA): fly-to centring, Esc / Back, off-mesh picking.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 100 && !(window.__cc && window.__cam); i++) await sleep(100);
  const app = window.__app, cc = window.__cc, cam = window.__cam, L = window.__twin.layout;
  const canvas = document.querySelector(".stage canvas");
  const R = canvas.getBoundingClientRect();
  const out = {};
  await sleep(1500);
  const p0 = cc.getPosition(new cam.position.constructor()), t0 = cc.getTarget(new cam.position.constructor());
  // 1. fly-to centring: select a valve, wait for the camera, project its box centre
  app.getState().select({ kind: "node", id: "valve50" });
  await sleep(2500);
  const box = L.nodeBoxes["valve50"];
  const c = box.getCenter(new cam.position.constructor()).project(cam);
  const sx = (c.x * 0.5 + 0.5) * R.width, sy = (-c.y * 0.5 + 0.5) * R.height;
  const props = document.querySelector(".props").getBoundingClientRect();
  const freeW = props.left - R.left;
  out.flyTo = { screen: [Math.round(sx), Math.round(sy)], freeCentre: [Math.round(freeW / 2), Math.round(R.height / 2)], dx: Math.round(sx - freeW / 2), dy: Math.round(sy - R.height / 2) };
  // whole object in view: all 8 corners inside the free area
  const pts = []; const mn = box.min, mx = box.max;
  for (const x of [mn.x, mx.x]) for (const y of [mn.y, mx.y]) for (const z of [mn.z, mx.z]) {
    const v = new cam.position.constructor(x, y, z).project(cam);
    pts.push([(v.x * 0.5 + 0.5) * R.width, (-v.y * 0.5 + 0.5) * R.height]);
  }
  out.flyTo.wholeVisible = pts.every(([x, y]) => x >= 0 && x <= freeW && y >= 0 && y <= R.height);
  out.flyTo.objectPx = [Math.round(Math.max(...pts.map((p) => p[0])) - Math.min(...pts.map((p) => p[0]))), Math.round(Math.max(...pts.map((p) => p[1])) - Math.min(...pts.map((p) => p[1])))];
  // 2. Esc clears the selection, keeps the camera; Back button visible; second Esc restores the view
  const esc = () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
  esc(); await sleep(300);
  out.esc1 = { selectionCleared: app.getState().selected === null, backButton: !!document.querySelector(".back-btn"), propsClosed: !document.querySelector(".props.open") };
  esc(); await sleep(2200);
  const p1 = cc.getPosition(new cam.position.constructor()), t1 = cc.getTarget(new cam.position.constructor());
  out.esc2 = { restoredPosErr_m: +p1.distanceTo(p0).toFixed(3), restoredTgtErr_m: +t1.distanceTo(t0).toFixed(3), backButtonGone: !document.querySelector(".back-btn") };
  // 3. off-mesh picking: click 18 px beside a small valve's silhouette centre
  const results = [];
  for (const [dx, dy] of [[0, 0], [18, 0], [-18, 0], [0, 14]]) {
    app.getState().set({ flyOnSelect: false });
    app.getState().select(null);
    await sleep(1500);                                    // camera re-aims at the scene centre
    const vc = L.nodeBoxes["valve11"].getCenter(new cam.position.constructor()).project(cam);
    const px = R.left + (vc.x * 0.5 + 0.5) * R.width, py = R.top + (-vc.y * 0.5 + 0.5) * R.height;
    const opts = { clientX: px + dx, clientY: py + dy, bubbles: true, pointerId: 1, pointerType: "mouse", button: 0, isPrimary: true };
    canvas.dispatchEvent(new PointerEvent("pointermove", opts)); await sleep(60);
    canvas.dispatchEvent(new PointerEvent("pointerdown", opts)); await sleep(30);
    canvas.dispatchEvent(new PointerEvent("pointerup", opts));
    canvas.dispatchEvent(new MouseEvent("click", opts)); await sleep(120);
    results.push({ offset: [dx, dy], selected: app.getState().selected?.id ?? null });
  }
  app.getState().set({ flyOnSelect: true });
  out.pick = results;
  return JSON.stringify(out);
})()
