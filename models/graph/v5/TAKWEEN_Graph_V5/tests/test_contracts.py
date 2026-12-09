"""Offline contract tests. They check behaviour on constructed inputs and on the real V4 exports
when those are present. They are not accuracy tests."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "integration"))

import numpy as np  # noqa: E402

import calibration  # noqa: E402
import fixes_castoro_report as fix  # noqa: E402
import generate_candidate as gc  # noqa: E402
import v4_adapter as A  # noqa: E402
import v4_config  # noqa: E402
import verified_eval as VE  # noqa: E402
from cnn_crossing import CrossingClassifier  # noqa: E402
from graph.config import GraphConfig  # noqa: E402

V4_EXPORT = Path("/home/claude/newup/gf")
REF_DIR = Path("/home/claude/p2g/ext/PID2Graph/Complete/PID2Graph OPEN100")


def synthetic_takween(gt_used=False):
    return dict(
        image="x.png", size=[200, 200],
        symbols=[dict(**{"class": "pump"}, box=[20, 20, 60, 60], score=0.9, class_yolo="pump",
                      needs_review=False),
                 dict(**{"class": "valve"}, box=[120, 20, 150, 50], score=0.8, class_yolo="valve",
                      needs_review=False)],
        raw_yolo_symbols=[], lines=[], points=[], text=[],
        pipeline=dict(scale_xy=[1.0, 1.0], ground_truth_used=gt_used),
    )


class ContractTests(unittest.TestCase):
    def test_candidate_is_written_gt_free_and_schema_valid(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "7.takween.json"
            src.write_text(json.dumps(synthetic_takween()))
            path = gc.make_candidate(src, Path(d) / "out", dict(source="test"))
            doc = json.loads(path.read_text())
            self.assertIs(doc["pipeline"]["ground_truth_used"], False)
            self.assertTrue((Path(d) / "out" / "7.provenance.json").exists())

    def test_candidate_refuses_when_ground_truth_flag_is_set(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "7.takween.json"
            src.write_text(json.dumps(synthetic_takween(gt_used=True)))
            with self.assertRaises(RuntimeError):
                gc.make_candidate(src, Path(d) / "out", dict(source="test"))

    def test_cnn_returns_unknown_when_checkpoint_absent(self):
        c = CrossingClassifier(None)
        self.assertFalse(c.available)
        self.assertEqual(c.predict(None, [(1, 1)]), [None])
        self.assertIsNone(c.as_callable(None))

    def test_cnn_missing_path_is_reported(self):
        c = CrossingClassifier("/nonexistent/cnn.pt")
        self.assertTrue(c.status.startswith("MISSING"))
        with self.assertRaises(FileNotFoundError):
            c.register_loader(lambda p: None)

    def test_v4_config_matches_frozen_file(self):
        frozen = V4_EXPORT / "frozen_config.json"
        if frozen.exists():
            self.assertTrue(v4_config.check_against_frozen(frozen))
        self.assertIsInstance(v4_config.v4_graph_config(), GraphConfig)
        self.assertEqual(v4_config.v4_graph_config().port_tol_px, 15.0)

    def test_adapter_rejects_ground_truth_flag(self):
        errs = A.validate_v4_graph(dict(nodes=[], edges=[], semantic_edges=[],
                                        ground_truth_used_for_build=True))
        self.assertTrue(any("ground_truth" in e for e in errs))

    def test_adapter_rejects_unknown_node_kind(self):
        errs = A.validate_v4_graph(dict(nodes=[dict(kind="pipe")], edges=[], semantic_edges=[],
                                        ground_truth_used_for_build=False))
        self.assertTrue(any("unknown node kinds" in e for e in errs))

    def test_builder_smoke_on_constructed_candidate(self):
        from graph.graph_builder import build_graph
        from graph.schema import validate_prediction
        doc = synthetic_takween()
        doc["symbols"] = [dict(s, score=0.9) for s in doc["symbols"]]
        self.assertEqual(validate_prediction(doc), [])
        result = build_graph(doc, image=None, mask=None, sheet="synthetic")
        self.assertIs(result["graph"]["ground_truth_used_for_build"], False)
        self.assertEqual(result["graph"]["status"], "candidate_requires_engineer_review")

    def test_castoro_status_collision_is_resolved(self):
        flat = {"status": "candidate_requires_engineer_review", "nodes": 5}
        row = fix.merge_row(dict(stem="7", status="development_unverified", variant="v3b"), flat)
        self.assertEqual(row["status"], "development_unverified")
        self.assertEqual(row["graph_status"], "candidate_requires_engineer_review")
        self.assertEqual(row["nodes"], 5)

    def test_calibration_is_monotone_and_bounded(self):
        scores = [i / 40 for i in range(40)]
        labels = [1 if s > 0.5 else 0 for s in scores]
        iso = calibration.fit_isotonic(scores, labels)
        out = iso.predict([0.0, 0.3, 0.6, 1.0])
        self.assertTrue(all(0 <= v <= 1 for v in out))
        self.assertTrue(all(out[i] <= out[i + 1] for i in range(len(out) - 1)))

    @unittest.skipUnless(V4_EXPORT.exists() and REF_DIR.exists(), "V4 exports not present")
    def test_verified_metrics_reproduce_recorded_v4_pooled(self):
        per = []
        for stem, gdir in A.discover_v4_drawings(V4_EXPORT).items():
            g = A.load_v4_drawing(gdir)
            per.append(VE.evaluate_drawing(g, A.reference_path(REF_DIR, stem)))
        pooled = VE.pool_report(per)
        self.assertEqual((pooled["node"]["tp"], pooled["node"]["fp"], pooled["node"]["fn"]), (1754, 1081, 2394))
        self.assertEqual((pooled["reachability"]["tp"], pooled["reachability"]["fp"], pooled["reachability"]["fn"]),
                         (418, 75, 656))
        self.assertEqual((pooled["edge_full_orig"]["tp"], pooled["edge_full_orig"]["fp"],
                          pooled["edge_full_orig"]["fn"]), (5, 435, 2240))
        self.assertEqual(pooled["equipment_connectivity"]["status"], "PENDING")


if __name__ == "__main__":
    unittest.main()
