"""Preflight checks. Runs before any training or evaluation and writes preflight.json.

Blocking problems (stop the run):  missing or unfrozen V4 exports, invalid V4 schema, unreadable
                                   reference GraphML, a V4 config that does not match frozen_config.json.
Non-blocking (recorded, stage runs without them): missing model weights, missing CNN checkpoint,
                                   missing candidate.json, missing exposure CSV.
Each entry says what is missing and where to put it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import networkx as nx  # noqa: E402

import v4_adapter as A  # noqa: E402
import v4_config  # noqa: E402
from cnn_crossing import CrossingClassifier  # noqa: E402
from graph.schema import validate_prediction  # noqa: E402
from verified_eval import load_frozen_graph  # noqa: E402  (imports graph package)

WEIGHTS = {
    "yolo": "yolo_final_all9.pt (repo: vision/weights/yolo_final_all9.pt)",
    "unet": "structure_unet_v3_all12.pt (repo: vision/weights/structure_unet_v3_all12.pt)",
    "vgg16": "best_vgg16.keras (repo: vgg16-model branch, VGG16/best_vgg16.keras)",
}


def check(report, name, status, detail, blocking=False):
    report["checks"].append({"name": name, "status": status, "detail": detail, "blocking": blocking})


def run(v4_root, reference_dir, candidate_dir=None, weights=None, cnn_checkpoint=None,
        frozen_config=None, exposure_csv=None, out_json=None):
    rep = {"checks": [], "blocking_failures": 0}
    weights = weights or {}

    # V4 exports
    drawings = A.discover_v4_drawings(v4_root) if v4_root else {}
    if not drawings:
        check(rep, "v4_exports", "FAIL", f"no <stem>/graph/graph.json under {v4_root}", True)
    for stem, gdir in drawings.items():
        try:
            A.load_v4_drawing(gdir)
            check(rep, f"v4_export[{stem}]", "OK", "freeze hash verified; schema valid")
        except Exception as e:  # noqa: BLE001 - recorded, not hidden
            check(rep, f"v4_export[{stem}]", "FAIL", str(e)[:300], True)

    # V4 config
    if frozen_config and Path(frozen_config).exists():
        try:
            v4_config.check_against_frozen(frozen_config)
            check(rep, "v4_config", "OK", "restored V4 config equals frozen_config.json")
        except ValueError as e:
            check(rep, "v4_config", "FAIL", str(e)[:300], True)
    else:
        check(rep, "v4_config", "MISSING", "frozen_config.json not found", False)

    # Reference GraphML
    for stem in drawings:
        p = Path(reference_dir or "") / f"{stem}.graphml"
        if not p.exists():
            check(rep, f"reference[{stem}]", "MISSING", f"put {stem}.graphml in {reference_dir}", False)
            continue
        try:
            g = nx.read_graphml(p)
            labels = {a.get("label") for _, a in g.nodes(data=True)}
            check(rep, f"reference[{stem}]", "OK", f"{g.number_of_nodes()} nodes, labels {sorted(map(str, labels))}")
        except Exception as e:  # noqa: BLE001
            check(rep, f"reference[{stem}]", "FAIL", str(e)[:300], True)

    # Candidates (V3B / generate_candidate.py output)
    for stem in drawings:
        if candidate_dir is None:
            check(rep, f"candidate[{stem}]", "MISSING", "no candidate directory given", False)
            continue
        p = Path(candidate_dir) / f"{stem}.candidate.json"
        if not p.exists():
            check(rep, f"candidate[{stem}]", "MISSING",
                  f"run generate_candidate.py for {stem}.png with the weights; expected {p}", False)
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        errs = validate_prediction(doc)
        pipeline = doc.get("pipeline") or {}
        if errs or pipeline.get("ground_truth_used") is not False:
            check(rep, f"candidate[{stem}]", "FAIL", "; ".join(errs[:5]) or "ground_truth_used is not false", True)
        else:
            check(rep, f"candidate[{stem}]", "OK", "schema valid, ground_truth_used=false")

    # Weights: located by name when not given; hashes checked against the recorded values.
    import weights_manifest as WM
    for name in WM.WEIGHTS:
        p = weights.get(name) or WM.locate(name)
        if p is None:
            check(rep, f"weights[{name}]", "MISSING",
                  f"attach {WM.WEIGHTS[name]['file']} ({WM.WEIGHTS[name]['role']})", False)
            continue
        st = WM.verify(name, p)
        if st["status"] == "OK":
            check(rep, f"weights[{name}]", "OK", f"{st['path']} sha256 matches the recorded value")
        else:
            check(rep, f"weights[{name}]", "FAIL", f"{st['status']}: {st['path']}", False)
    import independence as IND
    ind = IND.report()
    check(rep, "comparison_independence", "OK" if IND.unseen_by_all() else "MISSING",
          ind["comparison_status"] + " | assumptions: " + "; ".join(ind["assumptions"]), False)
    check(rep, "vgg16_substitute_for_crossing", "INFO",
          "VGG16 crop classifier may stand in for the junction CNN; user-approved for development and "
          "external testing only after the external-independence check (fusion_compare.assert_external_independent)",
          False)
    cnn = CrossingClassifier(cnn_checkpoint)
    check(rep, "cnn_crossing", "OK" if cnn.available or (cnn.checkpoint and cnn.checkpoint.exists()) else "MISSING",
          cnn.status, False)

    # Exposure
    if exposure_csv and Path(exposure_csv).exists():
        check(rep, "exposure", "OK", str(exposure_csv))
    else:
        check(rep, "exposure", "MISSING",
              "no exposure CSV: all drawings are development_unverified; no independent claim possible", False)

    rep["blocking_failures"] = sum(1 for c in rep["checks"] if c["blocking"] and c["status"] == "FAIL")
    rep["summary"] = {s: sum(1 for c in rep["checks"] if c["status"] == s)
                      for s in ("OK", "FAIL", "MISSING")}
    if out_json:
        Path(out_json).write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--v4-root", required=True)
    ap.add_argument("--reference-dir", required=True)
    ap.add_argument("--candidate-dir")
    ap.add_argument("--frozen-config")
    ap.add_argument("--cnn-checkpoint")
    ap.add_argument("--exposure-csv")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = run(a.v4_root, a.reference_dir, a.candidate_dir, None, a.cnn_checkpoint, a.frozen_config,
            a.exposure_csv, a.out)
    print(json.dumps(r["summary"]), "blocking_failures:", r["blocking_failures"])
    sys.exit(1 if r["blocking_failures"] else 0)
