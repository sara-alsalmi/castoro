import sys, json, pathlib
PKG = sys.argv[1]            # directory containing the graph package
GF = pathlib.Path(sys.argv[2])  # extracted graph_final directory
REF = pathlib.Path(sys.argv[3]) # OPEN100 directory
sys.path.insert(0, PKG)
import graph.evaluation as E
tot = dict(tp=0, npred=0, nref=0)
rows = []
for d in sorted(GF.iterdir(), key=lambda p: int(p.name) if p.name.isdigit() else 999):
    if not d.name.isdigit():
        continue
    gdir = d / "graph"
    ref = REF / f"{d.name}.graphml"
    if not ref.exists():
        continue
    try:
        E.verify_frozen(gdir)
        frozen = "ok"
    except Exception as e:
        frozen = str(e)[:60]
    graph = json.loads((gdir / "graph.json").read_text())
    res = E.evaluate_graph(graph, ref, "development_unverified")
    e2e = res["semantic_hydraulic"]["end_to_end"]
    cond = res["semantic_hydraulic"]["conditional"]
    rows.append((d.name, frozen, e2e["tp"], e2e["fp"], e2e["fn"], round(e2e["f1"], 3),
                 cond["tp"], cond["fp"], cond["fn"], res["node_detection"]["micro"]["f1"]))
    tot["tp"] += e2e["tp"]; tot["npred"] += e2e["tp"] + e2e["fp"]; tot["nref"] += e2e["tp"] + e2e["fn"]
for r in rows:
    print("drawing", r[0], "freeze", r[1], "e2e tp/fp/fn", r[2], r[3], r[4], "f1", r[5],
          "| cond tp/fp/fn", r[6], r[7], r[8], "| node F1", round(r[9], 3))
print("POOLED e2e tp", tot["tp"], "fp", tot["npred"] - tot["tp"], "fn", tot["nref"] - tot["tp"])
