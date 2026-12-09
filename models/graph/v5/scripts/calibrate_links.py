"""Calibrate equipment-link confidences with the project's own calibration.py (isotonic regression).

Honest check: leave-one-drawing-out. For each drawing, isotonic is fitted on the other 11 drawings'
out-of-fold scores and applied to this one, so no drawing is scored by a calibrator that saw it.
Reported: expected calibration error (ECE) and Brier score, before and after, over all candidate pairs
and over the links the graph exports (score >= the uncertain floor). Link decisions are not changed:
only the confidence attached to each exported link is replaced; the raw model score is kept.

Writes: evaluation/calibration_report.json, graphs/*/ updated (confidence = calibrated, model_score = raw),
models/link_calibrator.json (isotonic fitted on all 12 drawings, for new drawings).
Usage: python calibrate_links.py <V5 output dir>
"""
import csv
import json
import pickle
import sys
from pathlib import Path

import networkx as nx
import numpy as np


def main(out):
    out = Path(out)
    sys.path.insert(0, str(out))
    import calibration as CAL
    recs = pickle.load(open(out / "checkpoints" / "dev_records.pkl", "rb"))
    saved = pickle.load(open(out / "checkpoints" / "oof_chosen.pkl", "rb"))
    scores = [np.asarray(s, float) for s in saved["scores"]]
    floor = 0.30

    cal = []
    for i in range(len(recs)):
        xs = np.concatenate([scores[j] for j in range(len(recs)) if j != i])
        ys = np.concatenate([recs[j]["y"] for j in range(len(recs)) if j != i])
        iso = CAL.fit_isotonic(xs, ys)
        cal.append(iso.predict(scores[i]))

    raw, calp = np.concatenate(scores), np.concatenate(cal)
    y = np.concatenate([r["y"] for r in recs])
    shown = raw >= floor

    def block(p, mask):
        ece, rows = CAL.expected_calibration_error(p[mask], y[mask])
        return {"n": int(mask.sum()), "ece": round(ece, 4), "brier": round(float(np.mean((p[mask] - y[mask]) ** 2)), 4),
                "reliability": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in rows if r["n"]]}

    report = {
        "method": "isotonic (calibration.py), leave-one-drawing-out over 12 OPEN100 development drawings",
        "all_candidate_pairs": {"before": block(raw, np.ones_like(y, bool)), "after": block(calp, np.ones_like(y, bool))},
        "exported_links_score_ge_floor": {"before": block(raw, shown), "after": block(calp, shown)},
        "note": "Decisions (connected / uncertain) are unchanged. Development data: every model saw these drawings.",
    }
    (out / "evaluation" / "calibration_report.json").write_text(json.dumps(report, indent=2))

    # calibrator for new drawings: fitted on all 12
    iso_all = CAL.fit_isotonic(raw, y)
    (out / "models").mkdir(exist_ok=True)
    (out / "models" / "link_calibrator.json").write_text(json.dumps(
        {"type": "isotonic_step", "x": [float(v) for v in iso_all.X_thresholds_],
         "y": [float(v) for v in iso_all.y_thresholds_], "fitted_on": "12 OPEN100 development drawings (out-of-fold scores)"}, indent=2))

    # rewrite exported graphs with calibrated confidence (LODO value for each drawing)
    gdir = out / "graphs"
    for rec, s, c in zip(recs, scores, cal):
        lookup = {}
        for (a, b), sv, cv in zip(rec["pair_ids"], s, c):
            lookup[(a, b)] = lookup[(b, a)] = (float(sv), float(cv))
        gp = gdir / "graph_json" / f"{rec['stem']}.json"
        g = json.loads(gp.read_text())
        for l in g["equipment_links"]:
            hit = lookup.get((l["source"], l["target"]))
            if hit:
                l["model_score"], l["confidence"] = round(hit[0], 4), round(hit[1], 4)
                l["confidence_type"] = "calibrated probability (isotonic, leave-one-drawing-out)"
        g["provenance"]["confidence_calibration"] = "isotonic on out-of-fold scores of the other 11 drawings"
        gp.write_text(json.dumps(g, indent=2))
        G = nx.read_graphml(gdir / "graphml" / f"{rec['stem']}.graphml")
        for l in g["equipment_links"]:
            if G.has_edge(l["source"], l["target"]):
                G[l["source"]][l["target"]]["confidence"] = -1.0 if l["confidence"] is None else float(l["confidence"])
                G[l["source"]][l["target"]]["model_score"] = float(l.get("model_score", -1.0))
        nx.write_graphml(G, gdir / "graphml" / f"{rec['stem']}.graphml")
        with open(gdir / "edges_csv" / f"{rec['stem']}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["source", "target", "status", "confidence", "model_score"])
            w.writeheader()
            for l in g["equipment_links"]:
                w.writerow({k: l.get(k) for k in w.fieldnames})
    print(json.dumps({k: {kk: {x: v[kk][x] for x in ("n", "ece", "brier")} for kk in ("before", "after")}
                      for k, v in report.items() if isinstance(v, dict)}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
