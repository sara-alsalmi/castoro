"""Generic pressure transmitter (no brand): dual-compartment electronics housing with
threaded covers (LCD on the front cover, facing -Y), conduit entries with a cable gland,
stainless sensor module, 1/2" NPT process connection on a root needle valve and a 1/2" tap.
Sizes are typical catalogue values (assumption).
"""
from __future__ import annotations

from build123d import Box, Cylinder, Pos, Rot, Solid

from pathlib import Path

from .common import Asset, AssetPart, Port, check
from .instruments import base_stack, stack_checks
from .printed import lcd_png

OUT = Path(__file__).resolve().parents[2] / "out" / "pressure_transmitter"

R_HOUSING = 45.0


def head(z_seat: float) -> dict:
    sensor = Pos(0, 0, z_seat + 27) * Cylinder(36, 54)
    sensor += Pos(0, -36, z_seat + 30) * Box(30, 4, 22)                     # nameplate flat
    z_neck = z_seat + 54
    neck = Pos(0, 0, z_neck + 20) * Cylinder(20, 40)
    zc = z_neck + 40 + R_HOUSING                                            # housing axis (Y)
    housing = Pos(0, 0, zc) * Rot(90, 0, 0) * Cylinder(R_HOUSING, 96)
    for x in (R_HOUSING + 6, -(R_HOUSING + 6)):                             # conduit bosses
        housing += Pos(x, 0, zc) * Rot(0, 90, 0) * Cylinder(13, 16)
    covers = None
    for y in (-48 - 9, 48 + 9):
        c = Pos(0, y, zc) * Rot(90, 0, 0) * Cylinder(R_HOUSING + 3, 18)
        for k in range(12):                                                 # grip ribs
            c += Pos(0, y, zc) * Rot(0, 30 * k, 0) * Pos(R_HOUSING + 3, 0, 0) * Box(4, 16, 6)
        covers = c if covers is None else covers + c
    # front cover face is at y = -66: recess a window down to y = -61 for the LCD
    covers -= Pos(0, -66, zc) * Rot(90, 0, 0) * Cylinder(28.5, 10)
    window_ring = Pos(0, -66 - 1, zc) * Rot(90, 0, 0) * (Cylinder(33, 4) - Cylinder(28.5, 6))
    lcd = Pos(0, -61.5, zc) * Rot(90, 0, 0) * Cylinder(28, 1.0)
    glass = Pos(0, -65.0, zc) * Rot(90, 0, 0) * Cylinder(28.4, 2.0)
    gland = Pos(R_HOUSING + 14 + 12, 0, zc) * Rot(0, 90, 0) * Cylinder(10, 24)
    gland += Pos(R_HOUSING + 14 + 6, 0, zc) * Rot(0, 90, 0) * Cylinder(12.5, 8)
    plug = Pos(-(R_HOUSING + 14 + 3), 0, zc) * Rot(0, 90, 0) * Cylinder(12.5, 6)
    return {"sensor": sensor + neck, "housing": housing, "covers": covers + window_ring,
            "lcd": lcd, "glass": glass, "gland": gland + plug, "zc": zc}


def build(nps=0.5) -> tuple[Asset, list]:
    st = base_stack()
    h = head(st["z_seat"])
    parts = [
        AssetPart("housing", h["housing"], "paint_light_grey", angular_tol=0.3, linear_tol=0.1),
        AssetPart("covers", h["covers"], "paint_light_grey", angular_tol=0.3, linear_tol=0.1),
        AssetPart("lcd", h["lcd"], "lcd_screen", angular_tol=0.4, linear_tol=0.1, zone="display",
                  texture={"file": lcd_png(OUT / "lcd.png", "4.20", "bar").name,
                           "center_mm": [0, -61.5, round(h["zc"], 3)], "size_mm": 56}),
        AssetPart("glass", h["glass"], "glass", angular_tol=0.4, linear_tol=0.1),
        AssetPart("sensor_module", h["sensor"], "steel_stainless", angular_tol=0.3, linear_tol=0.1),
        AssetPart("cable_gland", h["gland"], "steel_machined", angular_tol=0.4, linear_tol=0.1),
        AssetPart("npt_stem", st["npt_stem"], "steel_stainless", angular_tol=0.4, linear_tol=0.1,
                  thread={"pitch_mm": 1.814, "depth_mm": 0.7, "z_from_mm": st["thread"]["z_from"],
                          "z_to_mm": st["thread"]["z_to"]}),
        AssetPart("root_valve", st["valve_body"], "steel_stainless", angular_tol=0.4, linear_tol=0.1),
        AssetPart("root_valve_handle", st["valve_handle"], "steel_machined", angular_tol=0.5, linear_tol=0.1),
        AssetPart("nipple", st["nipple"], "steel_stainless", angular_tol=0.4, linear_tol=0.1),
    ]
    ports = [Port("port_process", [0, 0, 0], [0, 0, -1])]
    meta = {
        "type": "instrument", "subtype": "pressure_transmitter", "nps": 0.5,
        "connection": "1/2\" NPT bottom", "faces": "-Y (LCD)",
        "origin": "process connection (bottom of the tap nipple)",
        "detail_view": {"target_mm": [0, 0, round(h["zc"], 1)], "distance_mm": 330, "direction": [0.55, -1.0, 0.3]},
        "assumptions": "Housing, sensor, valve and nipple sizes are typical catalogue values.",
    }
    rows = []
    bb = h["housing"].bounding_box()
    check(rows, "housing diameter (assump.)", 2 * R_HOUSING, bb.max.Z - bb.min.Z, 0.5, "assumption")
    stack_checks(rows, st["nipple"])
    return Asset("pressure_transmitter", parts, ports, meta), rows
