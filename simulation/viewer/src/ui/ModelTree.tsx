import { useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "../store";
import type { GNode } from "../data/types";
import { baseName, nameIndex } from "./model";
import { TypeIcon } from "./icons";
import { Icon } from "./chrome";

const GROUPS: { key: string; label: string; types: string[] }[] = [
  { key: "equipment", label: "Equipment", types: ["pump", "tank", "vessel", "heat_exchanger", "equipment"] },
  { key: "valves", label: "Valves", types: ["valve"] },
  { key: "instruments", label: "Instruments", types: ["instrument"] },
  { key: "offpage", label: "Off-page / cuts", types: ["inlet_outlet", "boundary"] },
  { key: "junctions", label: "Junctions", types: ["junction"] },
];

export function ModelTree() {
  const graph = useApp((s) => s.graph);
  const open = useApp((s) => s.treeOpen);
  const selected = useApp((s) => s.selected);
  const select = useApp((s) => s.select);
  const hover = useApp((s) => s.hover);
  const set = useApp((s) => s.set);
  const [q, setQ] = useState("");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({ equipment: true });
  const names = useMemo(() => (graph ? nameIndex(graph) : new Map()), [graph]);
  const body = useRef<HTMLDivElement>(null);
  // the selected item's group opens and its row scrolls into view
  useEffect(() => {
    if (!graph || !selected) return;
    const key = selected.kind === "edge" ? "lines" : GROUPS.find((g) => g.types.includes(graph.nodes.find((n) => n.id === selected.id)?.type ?? ""))?.key;
    if (key && !expanded[key]) setExpanded((e) => ({ ...e, [key]: true }));
  }, [selected, graph]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open || !selected) return;
    const id = setTimeout(() => body.current?.querySelector(".leaf.on")?.scrollIntoView({ block: "center" }), 60);
    return () => clearTimeout(id);
  }, [selected, expanded, open]);
  if (!graph) return null;
  const needle = q.trim().toLowerCase();
  const match = (s: string) => !needle || s.toLowerCase().includes(needle);
  const lines = graph.edges.filter((e) => e.kind === "pipe" && e.line_no?.value);
  const lineGroups = new Map<string, string[]>();
  for (const e of lines) lineGroups.set(e.line_no!.value!, [...(lineGroups.get(e.line_no!.value!) ?? []), e.id]);
  return (
    <>
      <button className={`tree-tab${open ? " on" : ""}`} onClick={() => set({ treeOpen: !open })} title="Model tree">
        <Icon name="tree" /><span>Model</span>
      </button>
      <aside className={`tree${open ? " open" : ""}`} aria-hidden={!open}>
        <div className="tree-head">
          <b>Model tree</b>
          <span className="cnt">{graph.nodes.length}</span>
          <button className="icon-btn sm" onClick={() => set({ treeOpen: false })} title="Collapse"><Icon name="close" size={14} /></button>
        </div>
        <label className="search"><Icon name="search" size={15} /><input placeholder="Search tag, type, line…" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <div className="tree-body" ref={body}>
          {GROUPS.map((g) => {
            const items = graph.nodes.filter((n) => g.types.includes(n.type)).filter((n) => match(`${names.get(n.id)?.full} ${baseName(n)} ${n.type}`));
            if (!items.length) return null;
            const isOpen = expanded[g.key] || !!needle;
            return (
              <div key={g.key} className="grp">
                <button className={`grp-h${isOpen ? " open" : ""}`} onClick={() => setExpanded({ ...expanded, [g.key]: !expanded[g.key] })}>
                  <Icon name="chevron" size={14} /><span>{g.label}</span><span className="cnt">{items.length}</span>
                </button>
                {isOpen && items.map((n: GNode) => (
                  <button key={n.id} className={`leaf${selected?.id === n.id ? " on" : ""}`} onClick={() => select({ kind: "node", id: n.id })}
                    onPointerEnter={() => hover({ kind: "node", id: n.id })} onPointerLeave={() => hover(null)}>
                    <TypeIcon n={n} size={15} />
                    <span>{names.get(n.id)?.name}</span>
                    <small>{names.get(n.id)?.qualifier ?? (names.get(n.id)?.tagged ? baseName(n).toLowerCase() : "")}</small>
                  </button>
                ))}
              </div>
            );
          })}
          {[...lineGroups.entries()].some(([ln]) => match(ln)) && (
            <div className="grp">
              <button className={`grp-h${expanded.lines || needle ? " open" : ""}`} onClick={() => setExpanded({ ...expanded, lines: !expanded.lines })}>
                <Icon name="chevron" size={14} /><span>Lines</span><span className="cnt">{lineGroups.size}</span>
              </button>
              {(expanded.lines || needle) && [...lineGroups.entries()].filter(([ln]) => match(ln)).map(([ln, ids]) => (
                <button key={ln} className={`leaf mono${selected?.kind === "edge" && ids.includes(selected.id) ? " on" : ""}`} onClick={() => select({ kind: "edge", id: ids[0] })}>
                  <span className="line-ic" /><span>{ln}</span><small>{ids.length} seg</small>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
