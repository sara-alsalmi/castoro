// Evaluated in the page by shoot.mjs (QA): connection audit of the rendered twin against graph.json.
// For every graph edge: the rendered pieces (pipes, elbows, flanges, reducers) are rebuilt from their
// world-space ports and must form ONE chain that meets the right port of each of the two items.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 100 && !(window.__twin && window.__app?.getState().graph); i++) await sleep(100);
  const L = window.__twin.layout, g = window.__app.getState().graph;
  const idx = await (await fetch("assets-opt/index.json")).json();
  const V = L.bounds.min.constructor;
  const TOL = 0.006;
  const portsOf = (p) => Object.entries(idx.assets[p.asset]?.ports ?? {}).map(([name, q]) => ({ name, p: new V(...q.pos_m).applyMatrix4(p.matrix) }));
  const nodePl = new Map();
  for (const p of L.placements) if (p.nodeId) nodePl.set(p.nodeId, [...(nodePl.get(p.nodeId) ?? []), p]);
  const nodeType = new Map(g.nodes.map((n) => [n.id, n.type]));
  const edgeIds = new Set(g.edges.map((e) => e.id));
  const rows = [];
  const problems = [];
  for (const e of g.edges) {
    const drawn = L.connections.filter((c) => c.edgeId === e.id);
    const row = { edge: e.id, from: e.from, to: e.to, kind: e.props.role?.value === "instrument_tap" ? "tap" : "run", drawn: drawn.length };
    if (drawn.length !== 1) { problems.push(`${e.id}: drawn ${drawn.length} times`); rows.push(row); continue; }
    const c = drawn[0];
    if (!((c.from === e.from && c.to === e.to) || (c.from === e.to && c.to === e.from))) problems.push(`${e.id}: drawn between ${c.from} and ${c.to}`);
    if (c.kind === "tap") {
      // one nipple per mounted instrument; parallel edges between the same pair share it
      const nip = L.placements.filter((p) => p.key === `${c.from}:nipple`);
      row.pieces = nip.length; row.chain = nip.length === 1 ? "nipple" : "missing";
      if (nip.length !== 1) problems.push(`${e.id}: tap nipple x${nip.length}`);
      rows.push(row); continue;
    }
    // ports at each end: asset port of the item (world), or the point itself for a pass-through point
    const endPoint = (id, assetPort, own) => {
      const pl = (nodePl.get(id) ?? [])[0];
      // extra nozzle (more graph connections than model ports): the run's own end, on the item's shell
      if (assetPort?.startsWith("extra:")) return L.nodeBoxes[id] && L.nodeBoxes[id].distanceToPoint(own) < 0.3 ? own : null;
      if (pl && assetPort) return portsOf(pl).find((q) => q.name === assetPort)?.p ?? null;
      return L.nodeCentres[id] ?? null;
    };
    const pa = endPoint(c.from, c.fromAssetPort, c.start), pb = endPoint(c.to, c.toAssetPort, c.end);
    const pieces = L.placements.filter((p) => p.edgeId === e.id && !p.key.endsWith(":nipple"));
    const P = pieces.map(portsOf);
    // union pieces whose ports meet
    const parent = pieces.map((_, i) => i);
    const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++)
      if (P[i].some((a) => P[j].some((b) => a.p.distanceTo(b.p) < TOL))) parent[find(i)] = find(j);
    const comps = new Set(pieces.map((_, i) => find(i))).size;
    const touches = (pt) => !!pt && P.some((ports) => ports.some((q) => q.p.distanceTo(pt) < TOL));
    // a direct flange-to-flange joint with no pipe between (both ends flanged and touching)
    const direct = pieces.length === 0 && pa && pb && pa.distanceTo(pb) < TOL;
    row.pieces = pieces.length; row.components = comps;
    row.atFrom = direct || touches(pa); row.atTo = direct || touches(pb);
    // port roles: the asset port used must carry the graph port's role (suction/discharge/in/out)
    const roleOk = (id, pid, assetPort) => {
      const n = g.nodes.find((x) => x.id === id);
      const role = n?.ports.find((q) => q.id === pid)?.role?.value;
      const pl = (nodePl.get(id) ?? [])[0];
      const list = pl ? idx.assets[pl.asset]?.roles?.[role] : null;
      // tees (junctions) have no flow direction: any of their ports may take any graph port
      if (!role || n?.type === "junction" || !list || !list.length || !assetPort) return { role: role ?? null, ok: null };
      return { role, port: assetPort, ok: list.includes(assetPort) };
    };
    row.fromRole = roleOk(c.from, c.fromPort, c.fromAssetPort); row.toRole = roleOk(c.to, c.toPort, c.toAssetPort);
    if (!direct && comps !== 1) problems.push(`${e.id}: ${comps} separate pieces groups`);
    if (!row.atFrom) problems.push(`${e.id}: does not reach ${c.from}${c.fromAssetPort ? "." + c.fromAssetPort : ""}`);
    if (!row.atTo) problems.push(`${e.id}: does not reach ${c.to}${c.toAssetPort ? "." + c.toAssetPort : ""}`);
    if (row.fromRole.ok === false) problems.push(`${e.id}: ${c.from} ${row.fromRole.role} on ${c.fromAssetPort}`);
    if (row.toRole.ok === false) problems.push(`${e.id}: ${c.to} ${row.toRole.role} on ${c.toAssetPort}`);
    rows.push(row);
  }
  // rendered pieces that belong to no graph edge; items placed twice; unconnected items
  // (":stand" = the floor stand of an instrument that is unconnected in the graph)
  const strayPieces = L.placements.filter((p) => !p.nodeId && !p.support && !p.key.endsWith(":stand") && (!p.edgeId || !edgeIds.has(p.edgeId))).map((p) => p.key);
  const placedTwice = [...nodePl.entries()].filter(([, l]) => l.length > 1).map(([id, l]) => `${id} x${l.length}`);
  const deg = new Map(g.nodes.map((n) => [n.id, 0]));
  for (const e of g.edges) { deg.set(e.from, deg.get(e.from) + 1); deg.set(e.to, deg.get(e.to) + 1); }
  const drawnDeg = new Map(g.nodes.map((n) => [n.id, 0]));
  for (const c of L.connections) { drawnDeg.set(c.from, drawnDeg.get(c.from) + 1); drawnDeg.set(c.to, drawnDeg.get(c.to) + 1); }
  const unconnectedInGraph = g.nodes.filter((n) => deg.get(n.id) === 0).map((n) => n.id);
  const degreeMismatch = g.nodes.filter((n) => deg.get(n.id) !== drawnDeg.get(n.id)).map((n) => `${n.id} graph ${deg.get(n.id)} drawn ${drawnDeg.get(n.id)}`);
  // two runs must never land on the same asset port of an item
  const portUse = new Map();
  for (const c of L.connections) for (const [id, ap] of [[c.from, c.fromAssetPort], [c.to, c.toAssetPort]]) if (ap && nodeType.get(id) !== "junction") portUse.set(`${id}.${ap}`, (portUse.get(`${id}.${ap}`) ?? 0) + 1);
  const sharedPorts = [...portUse.entries()].filter(([, n]) => n > 1).map(([k, n]) => `${k} x${n}`);
  const notPlaced = g.nodes.filter((n) => !nodePl.has(n.id) && !L.nodeCentres[n.id]).map((n) => n.id);
  return JSON.stringify({
    sheet: g.sheet?.id,
    graphEdges: g.edges.length, processEdges: g.edges.filter((e) => e.props.role?.value !== "instrument_tap").length, tapEdges: g.edges.filter((e) => e.props.role?.value === "instrument_tap").length,
    drawnRuns: L.connections.filter((c) => c.kind === "run").length, drawnTaps: L.connections.filter((c) => c.kind === "tap").length,
    edgesOneChainBothEnds: rows.filter((r) => r.kind === "run" && r.components === 1 && r.atFrom && r.atTo).length,
    roleChecks: rows.flatMap((r) => [r.fromRole, r.toRole]).filter((x) => x && x.ok !== null).length,
    roleFails: rows.flatMap((r) => [r.fromRole, r.toRole]).filter((x) => x && x.ok === false).length,
    strayPieces, placedTwice, sharedPorts, unconnectedInGraph, degreeMismatch, notPlaced, problems,
    pumpPorts: rows.filter((r) => nodeType.get(r.from) === "pump" || nodeType.get(r.to) === "pump").map((r) => ({ edge: r.edge, from: r.from, fromRole: r.fromRole, to: r.to, toRole: r.toRole, ok: r.components === 1 && r.atFrom && r.atTo })),
    rows,
  });
})()
