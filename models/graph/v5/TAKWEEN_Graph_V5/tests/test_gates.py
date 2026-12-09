"""Acceptance gates for the candidate-only training path (no models are run here)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import candidate_to_graph as C  # noqa: E402
import package_sync as PS  # noqa: E402
import weights_manifest as WM  # noqa: E402


def _cand():
    return {
        "symbols": [
            {"box": [0, 0, 20, 20], "class": "pump", "tag": "P-101", "ports": [[20, 10]]},
            {"box": [100, 0, 120, 20], "class": "valve", "tag": None, "pipe_geometry": {"dn": 50}},
        ],
        "points": [{"xy": [60, 10], "class": "crossing", "unverified": False}],
        "lines": [{"p1": [20, 10], "p2": [60, 10]}, {"p1": [60, 10], "p2": [100, 10]},
                  {"p1": [500, 500], "p2": [510, 510]}],
        "text": [{"text": "P-101", "category": "tag", "parsed": {"tag": "P-101"}}],
    }


class CandidateToGraph(unittest.TestCase):
    def test_properties_kept_and_no_null_replacement(self):
        g = C.candidate_to_graph(_cand())
        pump = next(n for n in g["nodes"] if n["class"] == "pump")
        self.assertEqual(pump["properties"]["tag"], "P-101")
        self.assertEqual(pump["properties"]["ports"], [[20, 10]])
        valve = next(n for n in g["nodes"] if n["class"] == "valve")
        self.assertEqual(valve["properties"]["pipe_geometry"], {"dn": 50})
        self.assertIsNone(next(n for n in g["nodes"] if n["class"] == "valve")["properties"].get("tag"))

    def test_lines_attached_and_unattached_are_counted(self):
        g = C.candidate_to_graph(_cand())
        self.assertEqual(g["conversion"]["lines_attached"], 2)
        self.assertEqual(g["conversion"]["lines_unattached"], 1)
        self.assertEqual(len(g["edges"]), 2)

    def test_output_loads_with_the_v5_loader_keys(self):
        g = C.candidate_to_graph(_cand())
        for n in g["nodes"]:
            self.assertTrue(all(k in n for k in ("id", "class", "x", "y")))
        for e in g["edges"]:
            self.assertIn("source", e)
            self.assertIn("target", e)


class NoFallbackGates(unittest.TestCase):
    def test_missing_candidate_dir_refuses(self):
        with self.assertRaises(RuntimeError) as ctx:
            C.require_candidates(None, ["0", "1"])
        self.assertIn("V4 fallback is disabled", str(ctx.exception))

    def test_one_missing_candidate_blocks_training(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0.candidate.json").write_text("{}")
            with self.assertRaises(RuntimeError) as ctx:
                C.require_candidates(d, ["0", "1"])
            self.assertIn("1 drawing(s) have no candidate", str(ctx.exception))

    def test_ground_truth_flag_blocks_training(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0.provenance.json").write_text(json.dumps({"ground_truth_used": True}))
            with self.assertRaises(RuntimeError):
                C.collect_provenance(d, ["0"])

    def test_provenance_required_and_returned(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0.provenance.json").write_text(json.dumps({"ground_truth_used": False,
                                                                   "candidate_sha256": "abc"}))
            prov = C.collect_provenance(d, ["0"])
            self.assertEqual(prov["0"]["candidate_sha256"], "abc")

    def test_stage_prepare_refuses_without_candidates(self):
        import takween_graph_v5 as T
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "ref"
            ref.mkdir()
            (ref / "0.graphml").write_text("<graphml/>")
            fake = SimpleNamespace(P={"reference_dir": str(ref), "candidate_dir": None})
            with self.assertRaises(RuntimeError):
                T.stage_prepare(fake)


class StopOnFailure(unittest.TestCase):
    def test_later_stages_do_not_run_after_a_failure(self):
        import takween_graph_v5 as T

        class State:
            def __init__(self):
                self.marks = {}
                self.errors = []

            def done(self, name):
                return False

            def mark(self, name, status, **kw):
                self.marks[name] = status

            def error(self, name, tb):
                self.errors.append(name)

        ran = []

        def ok(ctx):
            ran.append("ok")

        def boom(ctx):
            raise RuntimeError("candidate generation failed")

        def later(ctx):
            ran.append("later")

        st = State()
        code = T.run_stages([("a", ok), ("b", boom), ("c", later)], SimpleNamespace(state=st))
        self.assertEqual(code, 1)
        self.assertEqual(ran, ["ok"])
        self.assertEqual(st.marks["b"], "FAILED")
        self.assertNotIn("c", st.marks)


class RerunKeepsOutputs(unittest.TestCase):
    def test_sync_does_not_delete_checkpoints(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "src", Path(d) / "dst"
            src.mkdir()
            (src / "takween_graph_v5.py").write_text("x=1")
            PS.sync_package(src, dst)
            ck = dst / "checkpoints"
            ck.mkdir()
            (ck / "state.json").write_text('{"stages": {"prepare": {"status": "done"}}}')
            (src / "takween_graph_v5.py").write_text("x=2")
            PS.sync_package(src, dst)
            self.assertTrue((ck / "state.json").exists())
            self.assertEqual((dst / "takween_graph_v5.py").read_text(), "x=2")

    def test_sync_rejects_a_non_package_source(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                PS.sync_package(d, Path(d) / "out")


class UNetArchive(unittest.TestCase):
    BUNDLE = Path("/home/claude/bundle/-/structure_unet_v3_all12.pt.zip")

    def test_real_archive_is_copied_not_unzipped(self):
        if not self.BUNDLE.exists():
            self.skipTest("bundle archive not present in this environment")
        with tempfile.TemporaryDirectory() as d:
            dst, status = WM.materialize("unet", d, roots=(str(self.BUNDLE.parent),))
            self.assertEqual(status, "OK")
            self.assertEqual(dst.name, "structure_unet_v3_all12.pt")
            self.assertEqual(dst.read_bytes()[:2], b"PK")  # still a zip, i.e. the torch serialization

    def test_non_torch_archive_is_refused(self):
        import zipfile
        import hashlib
        with tempfile.TemporaryDirectory() as d:
            arc = Path(d) / WM.WEIGHTS["unet"]["archive"]
            with zipfile.ZipFile(arc, "w") as z:
                z.writestr("readme.txt", "not a torch file")
            digest = hashlib.sha256(arc.read_bytes()).hexdigest()
            orig = dict(WM.WEIGHTS["unet"])
            WM.WEIGHTS["unet"] = dict(orig, sha256=digest)
            try:
                _, status = WM.materialize("unet", Path(d) / "out", roots=(d,))
                self.assertEqual(status, "NOT_TORCH_ARCHIVE")
            finally:
                WM.WEIGHTS["unet"] = orig


if __name__ == "__main__":
    unittest.main()
