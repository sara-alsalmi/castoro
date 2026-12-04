import type { GNode } from "../data/types";

/** P&ID-style glyphs, drawn in a unit box centred on (0,0), size s. */
export function NodeGlyph({ n, s, label }: { n: GNode; s: number; label?: boolean }) {
  const st = String(n.subtype?.value ?? "");
  const h = s / 2;
  switch (n.type) {
    case "pump":
      return (
        <g className="g-pump">
          <path fill="none" d={`M ${-h * 0.62} ${h * 0.78} L ${-h * 0.85} ${h * 1.18} L ${h * 0.85} ${h * 1.18} L ${h * 0.62} ${h * 0.78}`} />
          <circle r={h} />
          <path fill="none" d={`M 0 ${-h} L ${h} ${-h} M ${h} ${-h} L ${h} ${-h * 0.45}`} />
          <circle r={h * 0.18} className="eye" />
        </g>
      );
    case "valve":
      return (
        <g className={`g-valve${/check/.test(st) ? " is-check" : ""}`}>
          <path d={`M ${-h} ${-h * 0.6} L ${h} ${h * 0.6} L ${h} ${-h * 0.6} L ${-h} ${h * 0.6} Z`} />
          {/check/.test(st) ? <path d={`M ${-h * 0.15} ${-h} L ${h * 0.15} ${h}`} /> : <path d={`M 0 0 L 0 ${-h} M ${-h * 0.45} ${-h} L ${h * 0.45} ${-h}`} />}
        </g>
      );
    case "instrument": {
      const tag = String(n.tag?.value ?? "").split(" ");
      return (
        <g className="g-instr">
          <circle r={h} />
          <line x1={-h} x2={h} y1={0} y2={0} />
          {label && <text y={-h * 0.18} fontSize={h * 0.5}>{tag[0] ?? ""}</text>}
          {label && <text y={h * 0.58} fontSize={h * 0.36}>{tag[1] ?? ""}</text>}
        </g>
      );
    }
    case "tank":
    case "vessel":
      return <g className="g-vessel"><rect x={-h * 0.7} y={-h} width={h * 1.4} height={s} rx={h * 0.5} /></g>;
    case "heat_exchanger":
      return <g className="g-vessel"><circle r={h} /><path d={`M ${-h} 0 L ${-h * 0.4} ${-h * 0.4} L ${h * 0.4} ${h * 0.4} L ${h} 0`} /></g>;
    case "junction":
      return <g className="g-junction"><circle r={Math.max(3, h * 0.35)} /></g>;
    case "boundary":
    case "inlet_outlet":
      return <g className="g-io"><path d={`M ${-h} ${-h * 0.5} L ${h * 0.4} ${-h * 0.5} L ${h} 0 L ${h * 0.4} ${h * 0.5} L ${-h} ${h * 0.5} Z`} /></g>;
    default:
      return <g className="g-equip"><rect x={-h} y={-h * 0.7} width={s} height={s * 0.7} rx={2} /></g>;
  }
}

/** Small inline icon (16 px) for lists and the inspector. */
export function TypeIcon({ n, size = 16 }: { n: GNode; size?: number }) {
  return (
    <svg className="type-icon" width={size} height={size} viewBox="-10 -10 20 20" aria-hidden>
      <NodeGlyph n={n} s={14} />
    </svg>
  );
}
