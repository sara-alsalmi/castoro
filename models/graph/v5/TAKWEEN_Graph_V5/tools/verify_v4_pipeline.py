"""Reproduce pooled V4 metrics through the V5 verified evaluator and adapter.

usage: python tools/verify_v4_pipeline.py <v4_export_root> <reference_dir> <out_json>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import v4_adapter as A
import verified_eval as VE

export_root, ref_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
drawings = A.discover_v4_drawings(export_root)
per = {}
kinds = set()
for stem, gdir in drawings.items():
    graph = A.load_v4_drawing(gdir)
    kinds |= {n["kind"] for n in graph["nodes"]}
    per[stem] = VE.evaluate_drawing(graph, A.reference_path(ref_dir, stem))
pooled = VE.pool_report(list(per.values()))
report = {"drawings": sorted(per, key=int), "node_kinds_seen": sorted(kinds),
          "pooled": pooled, "per_drawing": per}
Path(out).write_text(json.dumps(report, indent=2), encoding="utf-8")
for k in ("node", "reachability", "edge_full_orig"):
    p = pooled[k]
    print(f"{k:16s} tp={p['tp']} fp={p['fp']} fn={p['fn']} f1={p['f1']:.4f}")
print("node kinds seen:", sorted(kinds))
print("equipment connectivity:", pooled["equipment_connectivity"]["status"])
