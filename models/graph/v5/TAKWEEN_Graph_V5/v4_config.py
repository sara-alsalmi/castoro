"""Recorded Graph Builder V4 configuration (graph_v4_ports), restored from frozen_config.json.

The uploaded builder package (graph/config.py) still has the earlier V3B values for
port_tol_px and port_approach_cos. V4 used the values below. Both are kept on purpose:
the V4 values are used to reproduce V4 outputs; they are not used silently.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from graph.config import GraphConfig

V4_RECORDED = {
    "solid_min_pixels": 3, "nonsolid_min_pixels": 1, "segment_fallback_thickness": 3,
    "simplify_epsilon": 0.7, "spur_length_px": 4.0, "collinear_angle_deg": 6.0,
    "gap_max_px": 14.0, "gap_direction_cos_min": 0.85, "gap_direction_cos_auto": 0.95,
    "gap_ink_min": 0.6, "gap_auto_score": 0.55, "parallel_clearance_px": 3.0,
    "dark_threshold": 150, "ink_window": 5, "junction_snap_px": 6.0, "junction_min_score": 0.5,
    "crossing_clearance_px": 6.0, "crossing_straight_cos": -0.9, "equipment_min_score": 0.3,
    "duplicate_iou": 0.7, "vgg_veto_conf": 0.9, "vgg_veto_margin": 0.2, "tag_max_px": 65.0,
    "tag_margin_px": 12.0, "port_tol_px": 15.0, "port_approach_cos": 0.3,
    "port_ambiguity_margin_px": 4.0, "port_merge_px": 4.0, "arrow_min_score": 0.3,
    "arrow_pipe_px": 12.0, "arrow_centroid_frac": 0.15,
}


def v4_graph_config():
    return GraphConfig(**V4_RECORDED)


def compare_with_builder_default():
    """Field-by-field difference between the recorded V4 config and the uploaded builder default."""
    default = GraphConfig().to_dict()
    return {k: {"v4": V4_RECORDED[k], "builder_default": default[k]}
            for k in V4_RECORDED if V4_RECORDED[k] != default[k]}


def check_against_frozen(frozen_json_path):
    """Compare V4_RECORDED with the config stored in frozen_config.json. Raises on any mismatch."""
    stored = json.loads(Path(frozen_json_path).read_text())["config"]
    fields = {f.name for f in dataclasses.fields(GraphConfig)}
    missing = fields - set(V4_RECORDED)
    extra = set(V4_RECORDED) - fields
    mismatch = {k: (V4_RECORDED[k], stored.get(k)) for k in V4_RECORDED if stored.get(k) != V4_RECORDED[k]}
    if missing or extra or mismatch:
        raise ValueError(f"V4 config mismatch: missing={sorted(missing)} extra={sorted(extra)} diff={mismatch}")
    return True
