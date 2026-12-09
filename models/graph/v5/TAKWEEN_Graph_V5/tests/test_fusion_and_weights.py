import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import candidate_reconstruction as CR  # noqa: E402
import independence as IND  # noqa: E402
import fusion_compare as F  # noqa: E402
import weights_manifest as W  # noqa: E402


class FusionTests(unittest.TestCase):
    def test_fuse_fused_and_partial(self):
        p, s = F.fuse(0.8, 0.4, 0.5)
        self.assertAlmostEqual(p, 0.6); self.assertEqual(s, "fused")
        p, s = F.fuse(None, 0.4, 0.5)
        self.assertEqual((p, s), (0.4, "vgg_only_partial"))
        self.assertEqual(F.fuse(None, None, 0.5), (None, "no_source"))

    def test_point_f1_matching_is_one_to_one(self):
        ref = [(10, 10, "crossing"), (50, 50, "crossing")]
        pred = [(11, 10, "crossing"), (11, 11, "crossing"), (200, 200, "crossing")]
        m = F.point_f1(pred, ref, tol_px=5)
        self.assertEqual((m["tp"], m["fp"], m["fn"]), (1, 2, 1))

    def test_unet_point_prob_window(self):
        pm = np.zeros((20, 20)); pm[10, 10] = 0.9
        self.assertAlmostEqual(F.unet_point_prob(pm, 12, 10, window=5), 0.9)
        self.assertIsNone(F.unet_point_prob(pm, 99, 0))

    def test_choose_variant_prefers_better_source_on_oof(self):
        labels = {"d1": [(10, 10, "crossing"), (40, 40, "crossing")], "d2": [(5, 5, "crossing")]}
        good = {"d1": [(10, 10, "crossing", 0.9), (40, 40, "crossing", 0.8)], "d2": [(5, 5, "crossing", 0.9)]}
        bad = {"d1": [(10, 10, "crossing", 0.4), (99, 99, "crossing", 0.9)], "d2": [(77, 77, "crossing", 0.9)]}
        variant, t, table = F.choose_variant({"unet_only": good, "vgg_only": bad}, labels)
        self.assertEqual(variant, "unet_only")
        self.assertEqual(len(table), 2 * 5)

    def test_external_leakage_is_refused(self):
        with self.assertRaises(ValueError):
            F.assert_external_independent(["d1"], ["x9"], {"vgg16": ["x9", "d2"]})
        self.assertTrue(F.assert_external_independent(["d1"], ["x9"], {"vgg16": ["d2"]}))


class WeightsTests(unittest.TestCase):
    def test_missing_and_mismatch(self):
        self.assertEqual(W.verify("yolo", "/nonexistent/yolo.pt")["status"], "MISSING")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "yolo_final_all9.pt"
            p.write_bytes(b"not the real file")
            self.assertEqual(W.verify("yolo", p)["status"], "HASH_MISMATCH")


class CandidateReconstructionTests(unittest.TestCase):
    def test_crossing_and_link_on_synthetic_drawing(self):
        import cv2
        img = np.full((300, 400), 255, np.uint8)
        cv2.line(img, (20, 150), (380, 150), 0, 3)
        cv2.line(img, (200, 30), (200, 270), 0, 3)
        cv2.line(img, (60, 150), (60, 250), 0, 3)
        boxes = [{"box": (10, 130, 30, 170), "cls": "valve", "conf": 0.9},
                 {"box": (370, 130, 390, 170), "cls": "pump", "conf": 0.9}]
        color = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        _, pts_none, rep_none, _ = CR.reconstruct_for_candidate(color, boxes, None, None)
        _, pts_cross, rep_cross, res = CR.reconstruct_for_candidate(color, boxes, None, lambda y, x: 0.9)
        self.assertGreater(rep_none["unverified_junctions"], 0)
        self.assertEqual(rep_cross["unverified_junctions"], 0)
        self.assertIn("crossing", [p["class"] for p in pts_cross])
        self.assertEqual(res["equipment_links"], [(0, 1)])


class IndependenceTests(unittest.TestCase):
    def test_no_open100_drawing_is_unseen_by_all_models(self):
        self.assertEqual(IND.unseen_by_all(), [])
        self.assertIn("NOT POSSIBLE", IND.report()["comparison_status"])

    def test_yolo_and_vgg_unseen_set(self):
        self.assertEqual(IND.unseen_by_all(("yolo", "vgg16")), [])
        self.assertEqual(IND.unseen_by_all(("yolo",)), [3, 8, 10])


if __name__ == "__main__":
    unittest.main()
