"""Offline checks of the integrated chain: fusion -> reconstruction -> candidate -> converter -> gates.
No model weights are used. The synthetic drawing and feature arrays stand in for the pipeline output."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "integration"))

import candidate_reconstruction as CR  # noqa: E402
import generate_candidate as GC  # noqa: E402
import candidate_to_graph as C  # noqa: E402
import takween_graph_v5 as T  # noqa: E402


class JunctionFusion(unittest.TestCase):
    def setUp(self):
        self.cross = np.zeros((50, 50), np.float32)
        self.cross[10, 10] = 0.9
        self.cross[30, 30] = 0.1

    def test_rejected_crossing_becomes_connector_for_review(self):
        pts = [{"xy": [30.0, 30.0], "class": "crossing", "score": 0.5}]
        out = CR.fuse_junctions(pts, [], None, self.cross, 1.0, 0.5)
        self.assertEqual(out[0]["class"], "connector")
        self.assertTrue(out[0]["needs_review"])
        self.assertIn("rejected", out[0]["fusion"]["decision"])

    def test_accepted_crossing_keeps_its_class(self):
        pts = [{"xy": [10.0, 10.0], "class": "crossing", "score": 0.9}]
        out = CR.fuse_junctions(pts, [], None, self.cross, 1.0, 0.5)
        self.assertEqual(out[0]["class"], "crossing")
        self.assertEqual(out[0]["fusion"]["source"], "unet_only_partial")

    def test_vgg16_only_mode_uses_vgg_and_never_falls_back_to_unet(self):
        vgg = np.full((1, 10), np.nan, np.float32)
        vgg[0, 3] = 0.8
        pts = [{"xy": [10.0, 10.0], "class": "crossing", "score": 0.9}]
        out = CR.fuse_junctions(pts, [(10.0, 10.0, 1, 0.9)], vgg, self.cross, None, 0.5)
        self.assertEqual(out[0]["fusion"]["source"], "vgg_only")
        self.assertAlmostEqual(out[0]["fusion"]["fused"], 0.8)

    def test_fusion_weight_combines_both_sources(self):
        vgg = np.full((1, 10), np.nan, np.float32)
        vgg[0, 3] = 0.2
        pts = [{"xy": [10.0, 10.0], "class": "crossing", "score": 0.9}]
        out = CR.fuse_junctions(pts, [(10.0, 10.0, 1, 0.9)], vgg, self.cross, 0.5, 0.5)
        self.assertAlmostEqual(out[0]["fusion"]["fused"], 0.5 * 0.9 + 0.5 * 0.2)
        self.assertEqual(out[0]["fusion"]["source"], "fused")


class EndToEndCandidate(unittest.TestCase):
    def _drawing(self, d):
        import cv2
        img = np.full((200, 300), 255, np.uint8)
        cv2.line(img, (20, 100), (280, 100), 0, 3)
        cv2.line(img, (150, 20), (150, 180), 0, 3)
        cv2.rectangle(img, (5, 85), (25, 115), 0, 2)
        cv2.rectangle(img, (275, 85), (295, 115), 0, 2)
        path = Path(d) / "7.png"
        cv2.imwrite(str(path), img)
        mask = (img < 128).astype(np.float32)
        line_prob = np.stack([1 - mask, mask, np.zeros_like(mask)])
        feats = Path(d) / "7.features.npz"
        np.savez(feats, line_prob=line_prob, connector=np.zeros_like(mask), crossing=np.zeros_like(mask),
                 symbol_prob=np.zeros_like(mask), points=np.zeros((0, 4), np.float32),
                 point_vgg=np.zeros((0, 10), np.float32), vgg16_crossing_index=np.int32(3),
                 point_window_px=np.int32(32), vgg16_used=np.bool_(False))
        doc = {"size": [300, 200], "symbols": [
                   {"box": [5, 85, 25, 115], "class": "valve", "score": 0.9, "class_yolo": "valve",
                    "class_source": "yolo"},
                   {"box": [275, 85, 295, 115], "class": "pump", "score": 0.9, "class_yolo": "pump",
                    "class_source": "yolo"}],
               "points": [], "lines": [], "text": [],
               "pipeline": {"ground_truth_used": False, "scale_xy": [1.0, 1.0]}}
        tj = Path(d) / "7.takween.json"
        tj.write_text(json.dumps(doc))
        return path, feats, tj

    def test_candidate_is_built_from_reconstruction_and_is_gt_free(self):
        with tempfile.TemporaryDirectory() as d:
            img, feats, tj = self._drawing(d)
            out = Path(d) / "out"
            path = GC.make_candidate(tj, out, {"source": "test"}, features=feats, image=img,
                                     fusion={"weight": 0.5, "threshold": 0.5})
            cand = json.loads(path.read_text())
            self.assertFalse(cand["pipeline"]["ground_truth_used"])
            self.assertTrue(cand["pipeline"]["reconstruction"]["applied"])
            self.assertGreater(len(cand["lines"]), 0)
            prov = json.loads((out / "7.provenance.json").read_text())
            self.assertEqual(prov["candidate_sha256"], __import__("hashlib").sha256(path.read_bytes()).hexdigest())
            self.assertTrue(prov["reconstruction"]["applied"])
            self.assertEqual(prov["reconstruction"]["fusion_weight"], 0.5)

    def test_missing_fusion_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            img, feats, tj = self._drawing(d)
            with self.assertRaises(RuntimeError):
                GC.make_candidate(tj, Path(d) / "out", {}, features=feats, image=img, fusion=None)

    def test_converter_records_sources_and_candidate_flows_to_graph(self):
        with tempfile.TemporaryDirectory() as d:
            img, feats, tj = self._drawing(d)
            path = GC.make_candidate(tj, Path(d) / "out", {}, features=feats, image=img,
                                     fusion={"weight": 0.5, "threshold": 0.5})
            g = C.candidate_to_graph(json.loads(path.read_text()))
            self.assertEqual({n["source"] for n in g["nodes"] if n["id"].startswith("S")}, {"yolo"})
            self.assertGreaterEqual(g["conversion"]["n_lines"], 1)


class CalibrationUsesValidationOnly(unittest.TestCase):
    def test_changing_heldout_labels_does_not_change_the_calibration(self):
        rng = np.random.default_rng(0)
        recs, scores = [], []
        for _ in range(10):
            s = rng.uniform(0, 1, 40)
            y = (s + rng.normal(0, 0.2, 40) > 0.5).astype(float)
            recs.append({"y": y})
            scores.append(s)
        cal_a, info_a = T.calibrate_scores(recs, scores, 0.3)
        recs2 = [dict(r, y=r["y"].copy()) for r in recs]
        for i in range(len(recs2) - 3):  # drawings 0..6 are held out: flip their labels
            recs2[i]["y"] = 1 - recs2[i]["y"]
        cal_b, _ = T.calibrate_scores(recs2, scores, 0.3)
        for a, b in zip(cal_a[-3:], cal_b[-3:]):  # validation drawings: identical calibration
            np.testing.assert_allclose(a, b)
        self.assertEqual(info_a["n_heldout_drawings"], 7)
        self.assertIn("ece_heldout_after", info_a)


class CandidateSearchRule(unittest.TestCase):
    def test_blocked_below_target_with_reasons(self):
        res = [{"radius_mult": 6, "knn": 4, "recall": 0.55, "missed": 90, "pairs": 500},
               {"radius_mult": 8, "knn": 6, "recall": 0.62, "missed": 70, "pairs": 800}]
        best, blocked, reasons = T.choose_candidate_params(res, 0.70)
        self.assertTrue(blocked)
        self.assertEqual(best["knn"], 6)
        self.assertGreaterEqual(len(reasons), 2)

    def test_not_blocked_at_target(self):
        res = [{"radius_mult": 6, "knn": 4, "recall": 0.75, "missed": 40, "pairs": 500}]
        best, blocked, _ = T.choose_candidate_params(res, 0.70)
        self.assertFalse(blocked)

    def test_ties_prefer_fewer_pairs(self):
        res = [{"radius_mult": 6, "knn": 4, "recall": 0.8, "missed": 20, "pairs": 900},
               {"radius_mult": 8, "knn": 6, "recall": 0.8, "missed": 20, "pairs": 500}]
        best, _, _ = T.choose_candidate_params(res, 0.7)
        self.assertEqual(best["pairs"], 500)


class ExternalIsOptional(unittest.TestCase):
    def test_missing_external_set_does_not_block(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "external_tests").mkdir()
            ctx = SimpleNamespace(cfg={}, P={"external_graph_dir": None}, out=out)
            res = T.stage_external(ctx)
            self.assertEqual(res["external_status"], "NOT RUN")


if __name__ == "__main__":
    unittest.main()
