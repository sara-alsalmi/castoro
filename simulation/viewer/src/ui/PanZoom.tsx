import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

type Box = [number, number, number, number];
interface VB { x: number; y: number; w: number; h: number }

function fitBox(b: Box, aspect: number): VB {
  const [x0, y0, x1, y1] = b;
  let w = x1 - x0, h = y1 - y0;
  if (w / h > aspect) h = w / aspect; else w = h * aspect;
  return { x: (x0 + x1) / 2 - w / 2, y: (y0 + y1) / 2 - h / 2, w, h };
}

/** SVG canvas in drawing pixels. Opens with the whole `fit` box contained (never cropped) and keeps it
 *  contained on resize until the user zooms or pans; wheel zooms at the cursor, drag pans, double-click
 *  on the background or a change of `fitSignal` fits again. A new `focus` pans to the item (keeping
 *  the zoom) only when it is not already in view. */
export function PanZoom({ fit, focus, children, className, onBackground, fitSignal = 0 }: {
  fit: Box; focus: Box | null; children: ReactNode; className?: string; onBackground?: () => void; fitSignal?: number;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [vb, setVb] = useState<VB>({ x: fit[0], y: fit[1], w: fit[2] - fit[0], h: fit[3] - fit[1] });
  const target = useRef<VB | null>(null);
  const fitted = useRef(true);
  const cur = useRef(vb);
  cur.current = vb;
  const aspect = () => {
    const r = ref.current?.getBoundingClientRect();
    return r && r.height > 0 && r.width > 0 ? r.width / r.height : null;
  };
  const animateTo = useCallback((v: VB) => {
    target.current = v;
    const step = () => {
      const t = target.current;
      if (!t) return;
      const c = cur.current, k = 0.2;
      const n = { x: c.x + (t.x - c.x) * k, y: c.y + (t.y - c.y) * k, w: c.w + (t.w - c.w) * k, h: c.h + (t.h - c.h) * k };
      if (Math.abs(n.w - t.w) < t.w * 0.002 && Math.abs(n.x - t.x) < t.w * 0.002 && Math.abs(n.y - t.y) < t.h * 0.002) { setVb(t); target.current = null; return; }
      setVb(n);
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, []);
  const fitNow = useCallback((animate: boolean) => {
    const a = aspect();
    if (!a) return;
    fitted.current = true;
    const v = fitBox(fit, a);
    if (animate) animateTo(v); else { target.current = null; setVb(v); }
  }, [fit.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { fitNow(false); }, [fitNow]);
  useEffect(() => { if (fitSignal) fitNow(true); }, [fitSignal]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!focus) return;
    const a = aspect();
    if (!a) return;
    const c = cur.current;
    const m = 0.06;
    const inView = focus[0] >= c.x + c.w * m && focus[2] <= c.x + c.w * (1 - m) && focus[1] >= c.y + c.h * m && focus[3] <= c.y + c.h * (1 - m);
    if (inView) return;
    // pan to it, keeping the zoom; zoom out only if the item is bigger than the view
    const fw = (focus[2] - focus[0]) * 1.6, fh = (focus[3] - focus[1]) * 1.6;
    let w = c.w, h = c.h;
    if (fw > w || fh > h) { w = Math.max(fw, fh * a); h = w / a; }
    fitted.current = false;
    animateTo({ x: (focus[0] + focus[2]) / 2 - w / 2, y: (focus[1] + focus[3]) / 2 - h / 2, w, h });
  }, [focus?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const a = aspect();
      if (!a) return;
      if (fitted.current) { target.current = null; setVb(fitBox(fit, a)); return; }
      setVb((v) => { const h = v.w / a; return { ...v, y: v.y + (v.h - h) / 2, h }; });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [fit.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  const drag = useRef<{ x: number; y: number; vb: VB; moved: boolean } | null>(null);
  const onWheel = (e: React.WheelEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
    const k = Math.exp(e.deltaY * 0.0015);
    target.current = null;
    fitted.current = false;
    setVb((v) => {
      const w = Math.min(Math.max(v.w * k, 40), (fit[2] - fit[0]) * 4), h = (w / v.w) * v.h;
      return { x: v.x + (v.w - w) * fx, y: v.y + (v.h - h) * fy, w, h };
    });
  };
  return (
    <svg
      ref={ref}
      className={className}
      viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`}
      preserveAspectRatio="xMidYMid meet"
      onWheel={onWheel}
      onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, vb, moved: false }; (e.target as Element).setPointerCapture?.(e.pointerId); }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        const r = ref.current!.getBoundingClientRect();
        const dx = ((e.clientX - d.x) / r.width) * d.vb.w, dy = ((e.clientY - d.y) / r.height) * d.vb.h;
        if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) d.moved = true;
        if (d.moved) { target.current = null; fitted.current = false; setVb({ ...d.vb, x: d.vb.x - dx, y: d.vb.y - dy }); }
      }}
      onPointerUp={(e) => {
        const d = drag.current;
        drag.current = null;
        if (d && !d.moved && (e.target as Element).classList.contains("pz-bg")) onBackground?.();
      }}
      onDoubleClick={(e) => { if ((e.target as Element).classList.contains("pz-bg")) fitNow(true); }}
    >
      <rect className="pz-bg" x={vb.x - vb.w} y={vb.y - vb.h} width={vb.w * 3} height={vb.h * 3} />
      {children}
    </svg>
  );
}
