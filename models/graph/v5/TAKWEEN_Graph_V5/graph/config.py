"""Tunable thresholds for the Graph Builder. All distances are in original image pixels."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class GraphConfig:
    # --- line reconstruction ---------------------------------------------
    solid_min_pixels: int = 3            # drop solid specks smaller than this (mask input)
    nonsolid_min_pixels: int = 1
    segment_fallback_thickness: int = 3  # raster thickness when no U-Net mask is available
    simplify_epsilon: float = 0.7        # Douglas-Peucker tolerance for skeleton polylines
    spur_length_px: float = 4.0          # dead-end stubs shorter than this are pruned
    collinear_angle_deg: float = 6.0     # max turn allowed when merging two pieces
    # --- gap repair --------------------------------------------------------
    gap_max_px: float = 14.0
    gap_direction_cos_min: float = 0.85  # candidate pair: both ends must face each other
    gap_direction_cos_auto: float = 0.95 # automatic repair needs stricter alignment
    gap_ink_min: float = 0.6             # fraction of bridge samples on dark image pixels
    gap_auto_score: float = 0.55         # ink support * direction cosine
    parallel_clearance_px: float = 3.0   # another pipe this close to a bridge blocks it
    dark_threshold: int = 150            # grayscale below this counts as ink
    ink_window: int = 5
    # --- junctions and crossings -------------------------------------------
    junction_snap_px: float = 6.0
    junction_min_score: float = 0.5
    crossing_clearance_px: float = 6.0
    crossing_straight_cos: float = -0.9  # pass-through needs opposite arms (cos <= this)
    # --- equipment and ports -------------------------------------------------
    equipment_min_score: float = 0.30
    duplicate_iou: float = 0.70
    vgg_veto_conf: float = 0.90
    vgg_veto_margin: float = 0.20
    tag_max_px: float = 65.0
    tag_margin_px: float = 12.0
    port_tol_px: float = 10.0
    port_approach_cos: float = 0.5
    port_ambiguity_margin_px: float = 4.0
    port_merge_px: float = 4.0
    # --- flow evidence ---------------------------------------------------------
    arrow_min_score: float = 0.30
    arrow_pipe_px: float = 12.0
    arrow_centroid_frac: float = 0.15

    def to_dict(self):
        return asdict(self)
