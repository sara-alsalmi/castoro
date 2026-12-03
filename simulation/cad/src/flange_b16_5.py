"""Parametric ASME B16.5 weld-neck raised-face flange (build123d).

Usage:
    python flange_b16_5.py --out-dir simulation/cad/test --name flange_6in_cl150_wn
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from build123d import (
    Axis,
    Cylinder,
    Part,
    Plane,
    Polyline,
    Pos,
    export_step,
    export_stl,
    make_face,
    revolve,
)

log = logging.getLogger("flange")
IN = 25.4  # mm per inch


@dataclass(frozen=True)
class WNFlangeSpec:
    """Dimensions in mm. Symbols follow ASME B16.5 tables (O, C, R, W, X, A, Y, B)."""

    name: str
    o_outside_dia: float      # O
    c_thickness: float        # C (excl. raised face)
    r_raised_face_dia: float  # R
    rf_height: float          # raised-face height (1.6 mm for class 150/300)
    w_bolt_circle: float      # W
    n_bolts: int
    bolt_hole_dia: float
    x_hub_dia: float          # X, hub dia at flange base
    a_weld_dia: float         # A, hub dia at weld bevel (= pipe OD)
    y_length_thru_hub: float  # Y (incl. raised face for class 150/300)
    b_bore: float             # B, = pipe ID (STD wall assumed)


# NPS 6, Class 150, weld neck. Values from ASME B16.5 class 150 tables
# (inch values converted). Bore assumes STD wall (6.625 - 2*0.280 in).
NPS6_CL150_WN = WNFlangeSpec(
    name="NPS6_CL150_WN_RF",
    o_outside_dia=11.00 * IN,
    c_thickness=1.00 * IN,
    r_raised_face_dia=8.50 * IN,
    rf_height=0.06 * IN,
    w_bolt_circle=9.50 * IN,
    n_bolts=8,
    bolt_hole_dia=0.875 * IN,
    x_hub_dia=7.56 * IN,
    a_weld_dia=6.625 * IN,
    y_length_thru_hub=3.50 * IN,
    b_bore=6.065 * IN,
)


def build_wn_flange(s: WNFlangeSpec) -> Part:
    """Revolve the half cross-section about Z, then cut the bolt holes.

    z = 0 is the flange back face (hub side); raised face points +Z.
    """
    hub_len = s.y_length_thru_hub - s.c_thickness - s.rf_height
    rb, ra, rx = s.b_bore / 2, s.a_weld_dia / 2, s.x_hub_dia / 2
    ro, rr = s.o_outside_dia / 2, s.r_raised_face_dia / 2
    top = s.c_thickness + s.rf_height
    pts = [
        (rb, -hub_len), (ra, -hub_len), (rx, 0.0), (ro, 0.0),
        (ro, s.c_thickness), (rr, s.c_thickness), (rr, top), (rb, top),
    ]
    section = make_face(Polyline(*pts, close=True).moved(Plane.XZ.location))
    body = revolve(section, axis=Axis.Z, revolution_arc=360)

    # Bolt holes straddle the centrelines (offset half a pitch).
    pitch = 360.0 / s.n_bolts
    for i in range(s.n_bolts):
        ang = math.radians(pitch / 2 + i * pitch)
        x, y = s.w_bolt_circle / 2 * math.cos(ang), s.w_bolt_circle / 2 * math.sin(ang)
        body -= Pos(x, y, s.c_thickness / 2) * Cylinder(s.bolt_hole_dia / 2, s.c_thickness * 3)
    return body


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--name", default="flange_6in_cl150_wn")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    spec = NPS6_CL150_WN
    part = build_wn_flange(spec)
    bb = part.bounding_box()
    step = args.out_dir / f"{args.name}.step"
    stl = args.out_dir / f"{args.name}.stl"
    export_step(part, str(step))
    export_stl(part, str(stl), tolerance=0.05, angular_tolerance=0.1)

    report = {
        "spec_mm": asdict(spec),
        "is_valid": part.is_valid,
        "volume_mm3": round(part.volume, 1),
        "mass_kg_steel_7850": round(part.volume * 7.85e-6, 2),
        "bbox_mm": {"x": round(bb.size.X, 2), "y": round(bb.size.Y, 2), "z": round(bb.size.Z, 2)},
        "step": str(step),
        "stl": str(stl),
    }
    (args.out_dir / f"{args.name}.json").write_text(json.dumps(report, indent=2))
    log.info(json.dumps({k: report[k] for k in ("is_valid", "volume_mm3", "mass_kg_steel_7850", "bbox_mm")}))


if __name__ == "__main__":
    main()
