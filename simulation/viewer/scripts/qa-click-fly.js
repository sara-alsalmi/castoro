// Evaluated in the page by shoot.mjs (QA): a single mouse click on a pump and on a valve selects it
// and flies to it; Esc twice returns to the starting view. Uses real pointer events on the canvas.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 100 && !(window.__cc && window.__cam && window.__twin); i++) await sleep(100);
  const app = window.__app, cc = window.__cc, cam = window.__cam, L = window.__twin.layout;
  const V = cam.position.constructor;
  const canvas = document.querySelector(".stage canvas");
  const R = canvas.getBoundingClientRect();
  const esc = () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
  const click = async (x, y) => {
    const o = { clientX: x, clientY: y, bubbles: true, pointerId: 1, pointerType: "mouse", button: 0, isPrimary: true };
    canvas.dispatchEvent(new PointerEvent("pointermove", o)); await sleep(80);
    canvas.dispatchEvent(new PointerEvent("pointerdown", o)); await sleep(40);
    canvas.dispatchEvent(new PointerEvent("pointerup", o));
    canvas.dispatchEvent(new MouseEvent("click", o));
  };
  await sleep(1500);
  const out = {};
  for (const id of (window.__clickIds ?? ["pump45", "valve50"])) {
    const p0 = cc.getPosition(new V()), t0 = cc.getTarget(new V());
    // click the visible pixel of the item nearest its box centre (ray test through the scene)
    const box = L.nodeBoxes[id];
    const c = box.getCenter(new V()).project(cam);
    const x = R.left + (c.x * 0.5 + 0.5) * R.width, y = R.top + (-c.y * 0.5 + 0.5) * R.height;
    await click(x, y);
    await sleep(2600);
    const sel = app.getState().selected?.id ?? null;
    const props = document.querySelector(".props")?.getBoundingClientRect();
    const freeW = props ? props.left - R.left : R.width;
    const pts = [];
    for (const xx of [box.min.x, box.max.x]) for (const yy of [box.min.y, box.max.y]) for (const zz of [box.min.z, box.max.z]) {
      const v = new V(xx, yy, zz).project(cam);
      pts.push([(v.x * 0.5 + 0.5) * R.width, (-v.y * 0.5 + 0.5) * R.height]);
    }
    const cx = (Math.min(...pts.map((p) => p[0])) + Math.max(...pts.map((p) => p[0]))) / 2, cy = (Math.min(...pts.map((p) => p[1])) + Math.max(...pts.map((p) => p[1]))) / 2;
    const flew = cc.getPosition(new V()).distanceTo(p0) > 0.5;
    const r = { clickedAt: [Math.round(x), Math.round(y)], selected: sel, flew, wholeVisible: pts.every(([a, b]) => a >= 0 && a <= freeW && b >= 0 && b <= R.height),
      offCentrePx: [Math.round(cx - freeW / 2), Math.round(cy - R.height / 2)], camY: +cam.position.y.toFixed(2) };
    esc(); await sleep(400);
    r.esc1 = { cleared: app.getState().selected === null, back: !!document.querySelector(".back-btn") };
    esc(); await sleep(2400);
    r.esc2 = { posErr_m: +cc.getPosition(new V()).distanceTo(p0).toFixed(3), tgtErr_m: +cc.getTarget(new V()).distanceTo(t0).toFixed(3) };
    out[id] = r;
  }
  // limits: try to orbit below the ground and zoom far out / in
  cc.rotatePolarTo(Math.PI * 0.95, false); cc.update(0); await sleep(200);
  out.limits = { polarDeg: +(cc.polarAngle * 180 / Math.PI).toFixed(1), camYmin: +cam.position.y.toFixed(2) };
  cc.dollyTo(5000, false); cc.update(0); await sleep(200);
  out.limits.maxDist = +cc.distance.toFixed(1);
  cc.dollyTo(0.01, false); cc.update(0); await sleep(200);
  out.limits.minDist = +cc.distance.toFixed(2);
  cc.moveTo(500, -20, 500, false); cc.update(0); await sleep(300);
  const t = cc.getTarget(new V());
  out.limits.targetClamped = [+t.x.toFixed(1), +t.y.toFixed(1), +t.z.toFixed(1)];
  return JSON.stringify(out);
})()
