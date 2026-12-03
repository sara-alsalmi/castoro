"""Bourdon-tube pressure gauge, nominal size 100 (EN 837-1 style), bottom connection 1/2" NPT,
on a root needle valve and a 1/2" tap nipple. Dial faces -Y. Sizes are typical catalogue
values (assumption) except the connection (B36.10 NPS 1/2).
"""
from __future__ import annotations

import math

from build123d import Box, Compound, Cylinder, Pos, Rot, Solid

from pathlib import Path

from .common import Asset, AssetPart, Port, check
from .instruments import base_stack, stack_checks
from .printed import dial_png

OUT = Path(__file__).resolve().parents[2] / "out" / "pressure_gauge"

NS = 100.0          # nominal size = dial/case diameter (mm)
DEPTH = 48.0        # case depth


def gauge_head(z_seat: float) -> dict:
    r = NS / 2
    zc = z_seat + 22 + r                       # dial centre height
    socket = Pos(0, 0, z_seat + 11) * Box(22, 22, 22)
    case = Pos(0, DEPTH / 2, zc) * Rot(90, 0, 0) * Cylinder(r + 1.5, DEPTH)
    case -= Pos(0, 2, zc) * Rot(90, 0, 0) * Cylinder(r - 4, 6)        # window recess (y -1 .. 5)
    back = Pos(0, DEPTH + 2, zc) * Rot(90, 0, 0) * Cylinder(r - 4, 4)
    bezel = Pos(0, -2, zc) * Rot(90, 0, 0) * (Cylinder(r + 3.5, 8) - Cylinder(r - 4, 10))
    dial = Pos(0, 5.25, zc) * Rot(90, 0, 0) * Cylinder(r - 4, 1.5)    # face at y = 4.5 (0.5 mm proud of the recess floor)
    glass = Pos(0, -1.5, zc) * Rot(90, 0, 0) * Cylinder(r - 3.8, 2.0)
    # pointer at 60 % of the 270 degree scale (0 at bottom-left, clockwise seen from the front)
    ang = math.radians(-135 + 0.6 * 270)       # from 12 o'clock, positive = clockwise
    length = r - 12
    needle = Pos(0, 3.5, zc) * Rot(0, math.degrees(ang), 0) * Pos(0, 0, length / 2 - 6) * Box(2.2, 0.8, length)
    hub = Pos(0, 3.4, zc) * Rot(90, 0, 0) * Cylinder(4.0, 2.0)
    return {"case": case + back + socket, "bezel": bezel, "dial": dial, "glass": glass,
            "pointer": needle + hub, "zc": zc}


def build(nps=0.5) -> tuple[Asset, list]:
    st = base_stack()
    g = gauge_head(st["z_seat"])
    zc = g["zc"]
    parts = [
        AssetPart("case", g["case"], "steel_stainless", angular_tol=0.3, linear_tol=0.1),
        AssetPart("bezel", g["bezel"], "steel_stainless", angular_tol=0.3, linear_tol=0.1),
        AssetPart("dial", g["dial"], "gauge_dial", angular_tol=0.3, linear_tol=0.1,
                  texture={"file": dial_png(OUT / "dial.png").name, "center_mm": [0, 5.25, round(zc, 3)],
                           "size_mm": NS - 8}),
        AssetPart("pointer", g["pointer"], "paint_black", angular_tol=0.4, linear_tol=0.1),
        AssetPart("glass", g["glass"], "glass", angular_tol=0.3, linear_tol=0.1),
        AssetPart("npt_stem", st["npt_stem"], "steel_stainless", angular_tol=0.4, linear_tol=0.1,
                  thread={"pitch_mm": 1.814, "depth_mm": 0.7, "z_from_mm": st["thread"]["z_from"],
                          "z_to_mm": st["thread"]["z_to"]}),
        AssetPart("root_valve", st["valve_body"], "steel_stainless", angular_tol=0.4, linear_tol=0.1),
        AssetPart("root_valve_handle", st["valve_handle"], "steel_machined", angular_tol=0.5, linear_tol=0.1),
        AssetPart("nipple", st["nipple"], "steel_stainless", angular_tol=0.4, linear_tol=0.1),
    ]
    ports = [Port("port_process", [0, 0, 0], [0, 0, -1])]
    meta = {
        "type": "instrument", "subtype": "pressure_gauge", "nps": 0.5,
        "nominal_size_mm": NS, "connection": "1/2\" NPT bottom", "faces": "-Y",
        "origin": "process connection (bottom of the tap nipple)",
        "dial": {"center_mm": [0, 5.25, round(zc, 2)], "radius_mm": NS / 2 - 4},
        "detail_view": {"target_mm": [0, 0, round(zc, 1)], "distance_mm": 260, "direction": [0.35, -1.0, 0.25]},
        "assumptions": "Case depth, valve and nipple sizes are typical catalogue values.",
    }
    rows = []
    bb = g["case"].bounding_box()
    check(rows, "case diameter (EN 837-1 NS 100)", NS + 3, bb.max.X - bb.min.X, 0.5, "EN 837-1 (assump.)")
    stack_checks(rows, st["nipple"])
    return Asset("pressure_gauge", parts, ports, meta), rows
