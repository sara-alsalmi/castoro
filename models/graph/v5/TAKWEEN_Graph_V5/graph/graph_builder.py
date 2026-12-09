"""Graph Builder entry point.

Single drawing:
  python -m graph.graph_builder --prediction equipment_experiment/7.candidate.json \
      --image 7.png [--mask 7.mask.npy] --out results/

Several drawings (manifest CSV with columns name,prediction,image,mask; image and mask optional):
  python -m graph.graph_builder --manifest drawings.csv --out results/

The builder never reads reference annotations. Ground-truth evaluation is a separate command:
  python -m graph.evaluation --graph-dir results/7 --reference 7.graphml --out results/7.evaluation.json

Output directory (refused if graph.json already exists, so results are never overwritten):
  graph.json (detailed + semantic graph), graph.graphml, nodes.csv, edges.csv, review.json,
  validation.json, overlay.png, interactive.html, prediction.sha256, graph.sha256 (freeze hash), summary.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2

from .config import GraphConfig
from .export import graph_to_dict, write_csv, write_graphml, write_json
from .flow_direction import apply_flow, attach_flow_evidence
from .junctions import assign_endpoints, reconstruct_junctions
from .line_reconstruction import make_evidence, merge_collinear, prune_spurs, reconstruct_lines, repair_gaps
from .ports import attach_tags, eligible_equipment, match_ports
from .schema import CONNECTOR, CROSSING, SchemaError, check_provenance, load_image, load_mask, load_prediction, validate_prediction
from .topology import build_geometric, semantic_graph
from .validation import validate
from .visualization import render_overlay, write_interactive_html


def build_graph(doc, image=None, mask=None, cfg=None, sheet="sheet"):
    cfg = cfg or GraphConfig()
    errors = validate_prediction(doc)
    if errors:
        raise SchemaError("; ".join(errors[:20]))
    pipeline = check_provenance(doc)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if image is not None else None
    review = []

    equipment, arrows, eq_review = eligible_equipment(doc, cfg)
    review.extend(eq_review)
    unassigned_tags = attach_tags(equipment, doc, cfg)
    boxes = [e["box"] for e in equipment]

    segs, line_prov = reconstruct_lines(doc, mask, cfg)
    segs, spurs = prune_spurs(segs, cfg, boxes)
    for s in spurs:
        review.append(dict(kind="spur_removed", points=s["points"], needs_review=True))
    segs, merges = merge_collinear(segs, cfg)
    node_points = [p["xy"] for p in doc["points"] if p["class"] in (CONNECTOR, CROSSING)]
    segs, applied, gap_proposals = repair_gaps(segs, node_points, make_evidence(image, cfg), cfg)

    segs, nodes, junction_review = reconstruct_junctions(segs, doc["points"], cfg)
    review.extend(junction_review)
    node_assign = assign_endpoints(segs, nodes, cfg)
    free = [(i, e) for i in range(len(segs)) for e in (0, 1) if (i, e) not in node_assign]
    ports, port_assign, port_review = match_ports(segs, free, equipment, cfg)
    review.extend(port_review)

    G = build_geometric(segs, equipment, ports, nodes, node_assign, port_assign)
    S = semantic_graph(G, cfg.crossing_straight_cos)

    pipes = [dict(id=f"SG-{i:04d}", points=s["points"], network=s["type"]) for i, s in enumerate(segs)]
    flow = attach_flow_evidence(arrows, pipes, gray, cfg)
    apply_flow(G, flow)

    flow_records = [dict(box=a["box"], score=a["score"], pipe=None, direction=None, method=None, distance_px=None)
                    for a in arrows]
    for pid, f in flow.items():
        for ev in f["evidence"]:
            for rec in flow_records:
                if rec["pipe"] is None and rec["box"] == ev["arrow_box"]:
                    rec.update(pipe=pid, direction=ev["direction"], method=ev["method"],
                               distance_px=ev["distance_px"])
                    break

    val = validate(G, S, cfg)
    review.extend(val["review"])
    isolated = [r["node"] for r in val["review"] if r["kind"] == "isolated_equipment"]

    stats = dict(val["stats"])
    stats.update(
        symbols_in=len(doc["symbols"]),
        equipment_eligible=len(equipment),
        arrows=len(arrows),
        arrows_attached=sum(1 for r in flow_records if r["pipe"] is not None),
        gap_repairs_applied=len(applied),
        gap_proposals=len(gap_proposals),
        line_merges=merges,
        spurs_removed=len(spurs),
        unassigned_tags=len(unassigned_tags),
        line_provenance=line_prov,
    )
    extra = dict(
        sheet=sheet,
        size=list(doc["size"]),
        status="candidate_requires_engineer_review",
        ground_truth_used_for_build=False,
        input_pipeline=pipeline,
        config=cfg.to_dict(),
        stats=stats,
        validation_errors=val["errors"],
        review=review,
        gap_repairs=applied,
        gap_proposals=gap_proposals,
        flow_evidence=flow_records,
        isolated_equipment=isolated,
    )
    graph = graph_to_dict(G, S, extra)
    return dict(G=G, S=S, graph=graph, stats=stats, review=review, proposals=gap_proposals,
                validation=val, isolated=isolated)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_outputs(result, out_dir, image, prediction_path):
    out = Path(out_dir)
    if (out / "graph.json").exists():
        raise FileExistsError(f"{out / 'graph.json'} already exists; refusing to overwrite results")
    out.mkdir(parents=True, exist_ok=True)
    gd = result["graph"]
    (out / "prediction.sha256").write_text(_sha256(prediction_path) + "\n", encoding="utf-8")
    write_graphml(result["G"], out / "graph.graphml")
    write_csv(gd, out / "nodes.csv", out / "edges.csv")
    render_overlay(gd, out / "overlay.png", image=image, isolated=result["isolated"])
    write_interactive_html(gd, out / "interactive.html")
    write_json(dict(status=gd["status"], review=result["review"], gap_repairs=gd["gap_repairs"],
                    gap_proposals=result["proposals"]), out / "review.json")
    write_json(dict(stats=result["stats"], validation_errors=gd["validation_errors"]), out / "validation.json")
    write_json(gd, out / "graph.json")
    (out / "graph.sha256").write_text(_sha256(out / "graph.json") + "\n", encoding="utf-8")
    write_json(dict(sheet=gd["sheet"], stats=result["stats"], config=gd["config"]), out / "summary.json")
    return out


def run_one(name, prediction, image_path, mask_path, out_root, cfg):
    doc = load_prediction(prediction)
    image = load_image(image_path, doc["size"]) if image_path else None
    mask = load_mask(mask_path, doc["size"]) if mask_path else None
    result = build_graph(doc, image=image, mask=mask, cfg=cfg, sheet=name)
    out = write_outputs(result, Path(out_root) / name, image, prediction)
    print(f"[{name}] nodes={result['G'].number_of_nodes()} edges={result['G'].number_of_edges()} "
          f"isolated_equipment={len(result['isolated'])} review_items={len(result['review'])} -> {out}")
    return dict(name=name, **{k: v for k, v in result["stats"].items() if k != "line_provenance"})


def main(argv=None):
    ap = argparse.ArgumentParser(description="TAKWEEN Graph Builder (Stage 03).")
    ap.add_argument("--prediction", help="prediction JSON (e.g. equipment_experiment/7.candidate.json)")
    ap.add_argument("--image", help="original drawing PNG (enables visual gap evidence and overlay)")
    ap.add_argument("--mask", help="optional .npy mask: 0 background, 1 solid, 2 non-solid")
    ap.add_argument("--manifest", help="CSV with columns name,prediction,image,mask for several drawings")
    ap.add_argument("--out", required=True)
    ap.add_argument("--config-json", help="optional JSON file overriding GraphConfig fields")
    a = ap.parse_args(argv)

    cfg = GraphConfig(**json.loads(Path(a.config_json).read_text())) if a.config_json else GraphConfig()
    jobs = []
    if a.manifest:
        with open(a.manifest, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                jobs.append(dict(name=row["name"].strip(), prediction=row["prediction"].strip(),
                                 image=(row.get("image") or "").strip() or None,
                                 mask=(row.get("mask") or "").strip() or None))
    elif a.prediction:
        jobs.append(dict(name=Path(a.prediction).stem, prediction=a.prediction, image=a.image, mask=a.mask))
    else:
        ap.error("give --prediction or --manifest")

    rows = [run_one(j["name"], j["prediction"], j["image"], j["mask"], a.out, cfg) for j in jobs]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    write_json(dict(drawings=rows), Path(a.out) / "multi_drawing_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
