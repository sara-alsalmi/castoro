"""Convert all 12 OPEN100 sheets to graph.json and print one summary line per sheet.

Usage: python convert_all.py [--src "data/PID2Graph/Complete/PID2Graph OPEN100"] [--out simulation/data/graphs]
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

import yaml

from graphml_to_graph import convert
from validate_graph import dangling_ends, flow_known_ratio, pump_port_problems, schema_errors

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=ROOT / "data/PID2Graph/Complete/PID2Graph OPEN100")
    ap.add_argument("--out", type=Path, default=ROOT / "simulation/data/graphs")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    assumptions = yaml.safe_load((ROOT / "simulation/data/assumptions.yaml").read_text())
    tag_files = {"7": ROOT / "simulation/data/sheet7_tags.json"}

    header = (f"{'sheet':>5} {'nodes':>5} {'pipes':>5} {'taps':>4} {'pump':>4} {'valve':>5} {'instr':>5} "
              f"{'equip':>5} {'tank':>4} {'io':>3} {'junc':>4} {'open':>4} {'flow%':>5} "
              f"{'drop':>4} {'snap':>4} {'split':>5} {'pumpOK':>6} {'schema':>6}")
    print(header)
    for gml in sorted(args.src.glob("*.graphml"), key=lambda p: int(p.stem)):
        tags = json.loads(tag_files[gml.stem].read_text()) if gml.stem in tag_files else None
        graph, st = convert(gml, assumptions, tags, None, f"OPEN100/{gml.stem}", ROOT)
        (args.out / f"open100_{gml.stem}.json").write_text(json.dumps(graph, indent=1))
        t = collections.Counter(n["type"] for n in graph["nodes"])
        roles = collections.Counter(e["props"]["role"]["value"] for e in graph["edges"])
        print(f"{gml.stem:>5} {len(graph['nodes']):>5} {roles['process']:>5} {roles['instrument_tap']:>4} "
              f"{t['pump']:>4} {t['valve']:>5} {t['instrument']:>5} {t['equipment']:>5} {t['tank']:>4} "
              f"{t['inlet_outlet']:>3} {t['junction']:>4} {len(dangling_ends(graph)):>4} "
              f"{flow_known_ratio(graph):>5.0%} {st['dropped']:>4} {st['snapped']:>4} {st['split']:>5} "
              f"{'yes' if not pump_port_problems(graph) else 'NO':>6} {'OK' if not schema_errors(graph) else 'ERR':>6}")


if __name__ == "__main__":
    main()
