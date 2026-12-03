"""Centrifugal compressor package: horizontally split casing with bolted split line and
centreline supports, upward suction (NPS 12) / discharge (NPS 10) nozzles with B16.5
Class 150 RF flanges, speed-increasing gearbox, IEC 400 motor, coupling guards, lube-oil
console, fabricated baseplate. Shaft train along +X. Sizes are typical (ASSUMPTION).
Origin on the floor below the compressor casing centre.
"""
from __future__ import annotations

import math

from build123d import Axis, Box, Compound, Cylinder, Pos, Rot, fillet

from . import sizes
from .centrifugal_pump import motor
from .common import (
    Asset, AssetPart, Port, bolting_checks, check, flange_checks, flange_disc, hex_nut, nozzle_bolting, stud,
)

BASE_H = 300.0
ZA = BASE_H + 900.0                 # compressor shaft height
R_C, L_C = 500.0, 1500.0             # casing radius / length
NPS_S, NPS_D = 12, 10
MOTOR_H = 400.0                      # IEC 400 frame
Z_M = BASE_H + 150.0 + MOTOR_H        # motor shaft (gearbox input) height


def casing() -> tuple:
    body = Rot(0, 90, 0) * Cylinder(R_C, L_C)
    for s in (-1, 1):
        body += Pos(s * (L_C / 2 + 110), 0, 0) * Rot(0, 90, 0) * Cylinder(230, 220)      # bearing housings
        body += Pos(0, s * (R_C + 55), 0) * Box(L_C - 60, 130, 90)                       # split-line flanges
        for x in (-L_C / 2 + 200, L_C / 2 - 200):                                         # centreline supports
            body += Pos(x, s * (R_C + 90), -(ZA - BASE_H) / 2) * Box(220, 120, ZA - BASE_H)   # down to the baseplate
    body += Pos(L_C / 2 + 260, 0, 0) * Rot(0, 90, 0) * Cylinder(70, 120)                  # shaft end seal housing
    bolts_hi, bolts_lo = [], []
    for s in (-1, 1):
        for k in range(10):
            x = -L_C / 2 + 100 + k * (L_C - 200) / 9
            p = (x, s * (R_C + 75), 0)
            bolts_hi.append(Pos(*p) * stud(30, 150))
            for low, lst in ((False, bolts_hi), (True, bolts_lo)):
                lst.append(Pos(p[0], p[1], 45 + 14) * Rot(0, 0, 30) * hex_nut(48, 27, 30, low))
            bolts_lo.append(bolts_hi[-2])
    return body, bolts_hi, bolts_lo


def nozzle_up(nps, x: float, top_z: float):
    """Vertical nozzle from inside the casing up to a raised-face flange at top_z."""
    p, f = sizes.pipe(nps), sizes.flange(nps)
    t = f["rf_height"] + f["tf_thickness"]
    neck_h = top_z - t
    neck = Pos(x, 0, neck_h / 2) * Cylinder(p["od"] / 2 + 15, neck_h)
    neck += Pos(x, 0, top_z) * flange_disc(nps, p["id"])
    neck -= Pos(x, 0, (R_C * 0.5 + top_z) / 2) * Cylinder(p["id"] / 2, top_z - R_C * 0.5 + 2)
    return neck


def build(nps=12) -> tuple[Asset, list]:
    body, split_hi, split_lo = casing()
    z_s = R_C + 420.0
    body += nozzle_up(NPS_S, -L_C / 2 + 400, z_s)
    body += nozzle_up(NPS_D, L_C / 2 - 400, z_s - 30)
    body = Pos(0, 0, ZA) * body
    split_hi = [Pos(0, 0, ZA) * b for b in split_hi]
    split_lo = [Pos(0, 0, ZA) * b for b in split_lo]
    noz = {"suction": (-L_C / 2 + 400, 0, ZA + z_s), "discharge": (L_C / 2 - 400, 0, ZA + z_s - 30)}
    # gearbox: high-speed output at ZA (compressor side), low-speed input at Z_M (motor side)
    x_g0 = L_C / 2 + 700
    gb_w, gb_d = 900.0, 1100.0
    gb_top = ZA + 350
    gb = Pos(x_g0 + gb_w / 2, 0, (BASE_H + gb_top) / 2) * Box(gb_w, gb_d, gb_top - BASE_H)
    gb = fillet(gb.edges().filter_by(Axis.X), 60)
    gb += Pos(x_g0 + gb_w / 2, 0, gb_top + 30) * Box(gb_w - 150, gb_d - 250, 60)          # inspection cover
    gb += Pos(x_g0 - 20, 0, ZA) * Rot(0, 90, 0) * Cylinder(120, 40)                        # HS output cap
    gb += Pos(x_g0 + gb_w + 20, 0, Z_M) * Rot(0, 90, 0) * Cylinder(160, 40)                # LS input cap
    # couplings + guards
    def guard(x0, x1, z, r):
        g = Pos((x0 + x1) / 2, 0, z) * Rot(0, 90, 0) * (Cylinder(r, x1 - x0) - Cylinder(r - 4, x1 - x0 + 2))
        return g - Pos((x0 + x1) / 2, 0, z - r / 2 - 1) * Box(x1 - x0 + 4, 2 * r + 4, r)  # open below (inspection)
    g1 = guard(L_C / 2 + 330, x_g0 - 40, ZA, 220)
    x_m0 = x_g0 + gb_w + 380
    g2 = guard(x_g0 + gb_w + 40, x_m0 - 60, Z_M, 300)
    shafts = Pos((L_C / 2 + 320 + x_g0) / 2, 0, ZA) * Rot(0, 90, 0) * Cylinder(60, x_g0 - L_C / 2 - 320)
    shafts += Pos((x_g0 + gb_w + x_m0) / 2, 0, Z_M) * Rot(0, 90, 0) * Cylinder(90, x_m0 - x_g0 - gb_w)
    p_m = {"motor_H": MOTOR_H, "z_axis": Z_M}
    mot, mot_det, x_end = motor(p_m, x_m0)
    ped = Pos((x_m0 + x_end) / 2, 0, BASE_H + 75) * Box(0.8 * (x_end - x_m0), 1.65 * MOTOR_H, 150)
    # lube-oil console on the -Y side
    y_lo = -(R_C + 1150)
    console = Pos(0, y_lo, BASE_H + 350) * Box(1500, 700, 700)
    console = fillet(console.edges().filter_by(Axis.Z), 30)
    console_det = []
    for k, x in enumerate((-350, 350)):                                                  # pump + motor units
        console_det.append(Pos(x, y_lo, BASE_H + 700 + 160) * Cylinder(120, 320))
        console_det.append(Pos(x + 230, y_lo + 150, BASE_H + 700 + 250) * Cylinder(70, 500))   # filters
    lube = []
    for x in (-L_C / 2 - 110, L_C / 2 + 110):                                              # supply lines to bearings
        lube.append(Pos(x, (y_lo + 350 - R_C) / 2 - 100, ZA - 200) * Rot(90, 0, 0) * Cylinder(22, abs(y_lo) - R_C - 150))
        lube.append(Pos(x, y_lo + 350 + 30, (BASE_H + 700 + ZA - 200) / 2) * Cylinder(22, ZA - 200 - BASE_H - 700))
    # baseplate
    x0, x1 = -L_C / 2 - 600, x_end + 250
    y0, y1 = y_lo - 450, R_C + 600
    base = Pos((x0 + x1) / 2, (y0 + y1) / 2, BASE_H / 2) * Box(x1 - x0, y1 - y0, BASE_H)
    for s in (-1, 1):
        base -= Pos((x0 + x1) / 2, (y0 + y1) / 2 + s * ((y1 - y0) / 2 - 20), BASE_H / 2) * Box(x1 - x0 - 60, 40, BASE_H - 50)
    base += ped
    anchors = []
    for x in (x0 + 120, (x0 + x1) / 2, x1 - 120):
        for y in (y0 + 120, y1 - 120):
            anchors += [Pos(x, y, BASE_H + 50) * stud(36, 120), Pos(x, y, BASE_H + 18) * hex_nut(60, 36, 36, True)]
    s_b = nozzle_bolting(NPS_S, noz["suction"], (0, 0, 1))
    d_b = nozzle_bolting(NPS_D, noz["discharge"], (0, 0, 1))
    s_lo = nozzle_bolting(NPS_S, noz["suction"], (0, 0, 1), True)
    d_lo = nozzle_bolting(NPS_D, noz["discharge"], (0, 0, 1), True)
    parts = [
        AssetPart("casing", body, "paint_light_grey", angular_tol=0.18, linear_tol=0.4, zone="paint_compressor"),
        AssetPart("gearbox", gb, "paint_light_grey", angular_tol=0.3, linear_tol=0.4, zone="paint_compressor"),
        AssetPart("shafts", shafts, "steel_machined", angular_tol=0.4, pivot=[0, 0, ZA], axis=[1, 0, 0]),
        AssetPart("coupling_guards", g1 + g2, "paint_safety_yellow", angular_tol=0.3, zone="paint_guard"),
        AssetPart("motor", mot, "paint_ral5015", angular_tol=0.3, linear_tol=0.5, zone="paint_motor"),
        AssetPart("motor_details", mot_det, "steel_machined", angular_tol=0.4),
        AssetPart("lube_console", console, "paint_ral5015", angular_tol=0.3, zone="paint_console"),
        AssetPart("lube_details", Compound(children=console_det + lube), "steel_stainless", angular_tol=0.4),
        AssetPart("baseplate", base, "paint_dark_grey", angular_tol=0.4),
        AssetPart("bolting", Compound(children=split_hi + s_b + d_b + anchors), "steel_bolting", angular_tol=0.75,
                  linear_tol=0.6, low_shape=Compound(children=split_lo + s_lo + d_lo + anchors)),
    ]
    ports = [Port("port_suction", list(noz["suction"]), [0, 0, 1]),
             Port("port_discharge", list(noz["discharge"]), [0, 0, 1])]
    meta = {"type": "compressor", "subtype": "centrifugal", "nps": NPS_S,
            "ports_nps": {"port_suction": NPS_S, "port_discharge": NPS_D},
            "casing": "horizontally split, 20 split-line studs", "driver": "IEC 400 motor via gearbox (assumption)",
            "origin": "floor, below the casing centre", "animation": {"shafts": {"rotate_axis": [1, 0, 0]}},
            "detail_view": {"target_mm": [0, 0, ZA + R_C], "distance_mm": 3800, "direction": [0.6, -1.0, 0.5]},
            "assumptions": "Package sizes typical for a mid-size process compressor; Class 150 nozzles."}
    rows = []
    flange_checks(rows, "suction", body, noz["suction"], (0, 0, 1), NPS_S, sizes.pipe(NPS_S)["id"])
    flange_checks(rows, "discharge", body, noz["discharge"], (0, 0, 1), NPS_D, sizes.pipe(NPS_D)["id"])
    bolting_checks(rows, "suction joint", s_b, NPS_S, 1)
    bolting_checks(rows, "discharge joint", d_b, NPS_D, 1)
    check(rows, "split-line studs", 20, sum(1 for b in split_hi if b.bounding_box().size.Z > 100), 0, "design")
    check(rows, "motor shaft height = gearbox input (mm)", Z_M, mot.bounding_box().min.Z + MOTOR_H, 1.0, "alignment")
    check(rows, "casing one connected solid", 1, len(body.solids()), 0, "geometry")
    check(rows, "supports reach the baseplate (min z)", BASE_H, body.bounding_box().min.Z, 1.0, "geometry")
    return Asset("compressor_centrifugal", parts, ports, meta), rows
