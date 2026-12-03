"""Inline electromagnetic flow meter, flanged ASME B16.5 Class 150 RF, ISO 13359 face-to-face.

Round sensor body between the flanges, grounding rings, flow arrow, integral transmitter
head (same style as the pressure transmitter) with an LCD reading. X = flow.
"""
from __future__ import annotations

from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos, Rot, extrude

from . import sizes
from .common import Asset, AssetPart, Port, check
from .check_valve import arrow_profile
from .printed import lcd_png
from .valve_family import bolting_parts, flanged_body, inline_checks, joint

OUT = Path(__file__).resolve().parents[2] / "out" / "flow_meter_nps6"
ISO13359 = {"2": 200.0, "3": 200.0, "4": 250.0, "6": 300.0, "8": 350.0, "10": 450.0, "12": 500.0}  # mm


def build(nps=6) -> tuple[Asset, list]:
    p, f = sizes.pipe(nps), sizes.flange(nps)
    D = p["id"]
    L = ISO13359[sizes.nps_key(nps)]
    t = f["rf_height"] + f["tf_thickness"]
    hw = L - 2 * t - 30                                       # housing length between the flanges
    S = 0.86 * f["o_outside_dia"]                             # round sensor body, a bit under flange size
    housing = Rot(0, 90, 0) * Cylinder(S / 2, hw)
    housing += Pos(0, -S / 2 + 8, 0) * Box(0.75 * hw, 20, 0.36 * S)   # flat pad for the flow arrow (-Y)
    z_neck = S / 2 - 5
    neck = Pos(0, 0, z_neck + 0.25 * D) * Cylinder(0.22 * D, 0.5 * D)
    body = flanged_body(nps, L, housing + neck)
    rings = Compound(children=[Pos(s * (L / 2 + 1.5), 0, 0) * Rot(0, 90, 0) *
                               (Cylinder(f["r_raised_face_dia"] / 2 - 2, 3) - Cylinder(D / 2, 4)) for s in (-1, 1)])
    arrow = Pos(0, -S / 2 - 2, 0) * Rot(90, 0, 0) * extrude(arrow_profile(0.6 * hw, 0.10 * S), 3)
    # integral transmitter head (housing axis along Y, LCD facing -Y)
    zc = z_neck + 0.5 * D + 45
    head = Pos(0, 0, zc) * Rot(90, 0, 0) * Cylinder(45, 96)
    covers = Pos(0, -57, zc) * Rot(90, 0, 0) * Cylinder(48, 18) + Pos(0, 57, zc) * Rot(90, 0, 0) * Cylinder(48, 18)
    covers -= Pos(0, -66, zc) * Rot(90, 0, 0) * Cylinder(28.5, 10)
    lcd = Pos(0, -61.5, zc) * Rot(90, 0, 0) * Cylinder(28, 1.0)
    glass = Pos(0, -65.0, zc) * Rot(90, 0, 0) * Cylinder(28.4, 2.0)
    gland = Pos(45 + 20, 0, zc) * Rot(0, 90, 0) * Cylinder(11, 30)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", body, "paint_ral5015", angular_tol=0.2, linear_tol=0.3, zone="paint_body"),
             AssetPart("flow_arrow", arrow, "steel_stainless", angular_tol=0.4),
             AssetPart("grounding_rings", rings, "steel_stainless", angular_tol=0.3),
             AssetPart("transmitter", head + covers, "paint_light_grey", angular_tol=0.3, zone="paint_housing"),
             AssetPart("lcd", lcd, "lcd_screen", angular_tol=0.4, zone="display",
                       texture={"file": lcd_png(OUT / "lcd.png", "125.4", "m3/h").name,
                                "center_mm": [0, -61.5, round(zc, 3)], "size_mm": 56}),
             AssetPart("glass", glass, "glass", angular_tol=0.4),
             AssetPart("cable_gland", gland, "steel_machined", angular_tol=0.4),
             bolting_parts("bolting_flanges", fb, fb_lo)]
    ports = [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]
    meta = {"type": "instrument", "subtype": "flow_meter_magnetic", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": L, "flow_direction": "+X (arrow on the -Y face)", "display": "125.4 m3/h",
            "detail_view": {"target_mm": [0, -40, round(zc, 1)], "distance_mm": 700, "direction": [0.5, -1.0, 0.35]},
            "assumptions": "ISO 13359 face-to-face (to verify); housing proportions typical."}
    rows = inline_checks(nps, body, L, fb, "ISO 13359 (to verify)")
    check(rows, "housing fits between the flanges", 1, int(hw > 0), 0, "geometry")
    return Asset(f"flow_meter_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
