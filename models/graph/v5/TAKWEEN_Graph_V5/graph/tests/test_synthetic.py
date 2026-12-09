"""Synthetic tests for the Graph Builder. They check behaviour on constructed drawings, not
accuracy on real drawings. Run: python -m unittest discover -s graph/tests -t . -v
"""
import json
import os
import tempfile
import unittest

import networkx as nx
import numpy as np

from graph import graph_builder as gb
from graph.config import GraphConfig
from graph.evaluation import evaluate_graph, verify_frozen
from graph.export import write_graphml
from graph.line_reconstruction import repair_gaps
from graph.ports import eligible_equipment
from graph.schema import SchemaError, check_provenance, validate_prediction

CFG = GraphConfig()


def crossing_doc(with_nonsolid=False):
    """Tank (left) -> horizontal pipe -> pump (right); a vertical pipe crosses it without connecting."""
    lines = [
        {"p1": [40, 60], "p2": [160, 60], "type": "solid"},
        {"p1": [100, 10], "p2": [100, 110], "type": "solid"},
    ]
    if with_nonsolid:
        lines.append({"p1": [100, 80], "p2": [100, 110], "type": "non-solid"})
    return {
        "size": [200, 120],
        "symbols": [
            {"class": "tank", "box": [10, 40, 40, 80], "score": 0.95},
            {"class": "pump", "box": [160, 40, 190, 80], "score": 0.95},
        ],
        "lines": lines,
        "points": [{"xy": [100, 60], "class": "crossing", "score": 0.9}],
        "text": [],
        "pipeline": {"ground_truth_used": False},
    }


class SchemaTests(unittest.TestCase):
    def test_provenance_rejects_ground_truth(self):
        doc = crossing_doc()
        doc["pipeline"] = {"ground_truth_used": True}
        with self.assertRaises(SchemaError):
            check_provenance(doc)

    def test_schema_flags_unknown_class(self):
        doc = crossing_doc()
        doc["symbols"][0]["class"] = "valve2"
        self.assertTrue(validate_prediction(doc))


class EligibilityTests(unittest.TestCase):
    def test_arrow_and_background_are_not_equipment(self):
        doc = crossing_doc()
        doc["symbols"] += [
            {"class": "arrow", "box": [60, 50, 70, 70], "score": 0.9},
            {"class": "background", "box": [120, 20, 130, 30], "score": 0.99},
        ]
        equipment, arrows, _ = eligible_equipment(doc, CFG)
        self.assertEqual(len(equipment), 2)
        self.assertEqual(len(arrows), 1)
        self.assertNotIn("arrow", [e["class"] for e in equipment])

    def test_confident_vgg_veto_excludes_equipment(self):
        doc = crossing_doc()
        doc["symbols"][1]["vgg16"] = {"label": "arrow", "confidence": 0.95, "margin": 0.5}
        equipment, _, review = eligible_equipment(doc, CFG)
        self.assertEqual([e["class"] for e in equipment], ["tank"])
        self.assertTrue(any(r["kind"] == "vgg16_veto_non_equipment" for r in review))


class GapRepairTests(unittest.TestCase):
    def _segs(self, extra=()):
        segs = [
            {"type": "solid", "points": [[0, 50], [90, 50]], "origin": "t", "repaired": False, "confidence": 1.0},
            {"type": "solid", "points": [[96, 50], [200, 50]], "origin": "t", "repaired": False, "confidence": 1.0},
        ]
        segs.extend(extra)
        return segs

    def test_bridges_gap_with_visual_support(self):
        segs, applied, _ = repair_gaps(self._segs(), [], lambda p, q: 1.0, CFG)
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["status"], "applied")

    def test_no_bridge_without_visual_evidence(self):
        segs, applied, proposals = repair_gaps(self._segs(), [], None, CFG)
        self.assertEqual(applied, [])
        self.assertEqual(proposals[0]["reason"], "no_visual_evidence")

    def test_parallel_pipe_blocks_bridge(self):
        blocker = {"type": "solid", "points": [[93, 40], [93, 60]], "origin": "t", "repaired": False, "confidence": 1.0}
        segs, applied, _ = repair_gaps(self._segs([blocker]), [], lambda p, q: 1.0, CFG)
        self.assertFalse(any(r["from_segment"] == 0 and r["to_segment"] == 1 for r in applied))


class BuildTests(unittest.TestCase):
    def test_crossing_keeps_paths_independent(self):
        result = gb.build_graph(crossing_doc(), image=None, mask=None, cfg=CFG, sheet="synthetic")
        S = result["S"]
        classes = {tuple(sorted((S.nodes[u]["symbol_class"], S.nodes[v]["symbol_class"])))
                   for u, v, d in S.edges(data=True) if d["network"] == "solid"}
        self.assertEqual(classes, {("pump", "tank")})
        self.assertGreaterEqual(result["stats"]["dangling_endpoints"], 2)

    def test_nonsolid_does_not_change_solid_pipes(self):
        def solid_count(doc):
            g = gb.build_graph(doc, cfg=CFG)["G"]
            return sum(1 for _, _, d in g.edges(data=True) if d["kind"] == "pipe" and d["network"] == "solid")

        self.assertEqual(solid_count(crossing_doc()), solid_count(crossing_doc(with_nonsolid=True)))

    def test_graphml_roundtrip(self):
        result = gb.build_graph(crossing_doc(), cfg=CFG)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "g.graphml")
            write_graphml(result["G"], path)
            back = nx.read_graphml(path)
            self.assertEqual(back.number_of_nodes(), result["G"].number_of_nodes())

    def test_builder_source_does_not_reference_evaluation(self):
        with open(gb.__file__, encoding="utf-8") as f:
            import ast
            for node in ast.walk(ast.parse(f.read())):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [getattr(node, "module", "") or ""] + [a.name for a in node.names]
                    for name in names:
                        self.assertNotIn("evaluation", name.split("."))
                if isinstance(node, ast.Attribute):
                    self.assertNotEqual(node.attr, "read_graphml")


class EvaluationTests(unittest.TestCase):
    def _reference(self, tmp):
        ref = nx.Graph()
        ref.add_node("r_tank", label="tank", xmin=10, ymin=40, xmax=40, ymax=80)
        ref.add_node("r_pump", label="pump", xmin=160, ymin=40, xmax=190, ymax=80)
        ref.add_edge("r_tank", "r_pump")
        path = os.path.join(tmp, "ref.graphml")
        nx.write_graphml(ref, path)
        return path

    def test_conditional_and_end_to_end_are_both_reported(self):
        result = gb.build_graph(crossing_doc(), cfg=CFG)
        with tempfile.TemporaryDirectory() as tmp:
            res = evaluate_graph(result["graph"], self._reference(tmp), exposure="development_unverified")
        self.assertIn("conditional", res["semantic_hydraulic"])
        self.assertIn("end_to_end", res["semantic_hydraulic"])
        for block in (res["semantic_hydraulic"]["conditional"], res["semantic_hydraulic"]["end_to_end"]):
            self.assertGreaterEqual(block["f1"], 0.0)
            self.assertLessEqual(block["f1"], 1.0)
        self.assertFalse(res["ground_truth_used_for_build"])

    def test_frozen_graph_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "graph.json"), "w") as f:
                json.dump({"a": 1}, f)
            with open(os.path.join(tmp, "graph.sha256"), "w") as f:
                f.write("0" * 64 + "\n")
            with self.assertRaises(RuntimeError):
                verify_frozen(tmp)


if __name__ == "__main__":
    unittest.main()
