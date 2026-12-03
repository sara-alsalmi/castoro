"""Positive-displacement pump package: horizontal triplex plunger pump on a baseplate.

Crankshaft along Y; the 3 plungers point to -X into the fluid end. Suction manifold (NPS 4)
below and discharge manifold (NPS 3) above the fluid end, both ending in B16.5 Class 150 RF
flanges facing -Y; pulsation dampener on the discharge manifold. Drive: parallel-shaft gear
reducer + TEFC motor (same motor model as the centrifugal pump) on the +Y side.
Sizes are typical for a ~30 m3/h triplex (ASSUMPTION). Origin on the floor below the crankcase.
"""
from __future__ import annotations

import math

from build123d import Axis, Box, Compound, Cylinder, Pos, Rot, Sphere, fillet

from . import sizes
from .centrifugal_pump import motor
from .common import (
    Asset, AssetPart, Port, bolting_checks, check, flange_checks, flange_disc, hex_nut, nozzle_bolting, stud,
)

BASE_H = 180.0
Z_C = BASE_H + 600.0                     # crankshaft / plunger axis height
CC = (650.0, 800.0, 800.0)               # crankcase X, Y, Z
X_FE0, FE = -560.0, (300.0, 820.0, 520.0)   # fluid end starts at x = X_FE0 (towards -X)
PLUNGER_Y = (-230.0, 0.0, 230.0)
NPS_S, NPS_D = 4, 3
MOTOR_H = 225.0                          # IEC frame 225 (shaft height)


def bolt_circle(centre, axis: str, n: int, r: float, d: float, grip: float, low=False) -> list:
    """n studs + nuts on a circle around `centre`, studs along `axis` ('x' or 'z')."""
    out = []
    for k in range(n):
        a = 2 * math.pi * (k + 0.5) / n
        u, v = r * math.cos(a), r * math.sin(a)
        if axis == "x":
            p, orient = (centre[0], centre[1] + u, centre[2] + v), Rot(0, 90, 0)
            nut_at = (centre[0] - grip / 2, centre[1] + u, centre[2] + v)
        else:
            p, orient = (centre[0] + u, centre[1] + v, centre[2]), Rot(0, 0, 0)
            nut_at = (centre[0] + u, centre[1] + v, centre[2] + grip / 2)
        out.append(Pos(*p) * orient * stud(d, grip + 1.2 * d))
        out.append(Pos(*nut_at) * orient * Rot(0, 0, 30) * hex_nut(1.5 * d + 3.2, 0.9 * d, d, low))
    return out


def power_end():
    x0 = -CC[0] / 2
    cc = Pos(0, 0, BASE_H + CC[2] / 2) * Box(*CC)
    cc = fillet(cc.edges().filter_by(Axis.Z), 40)
    cc += Pos(0, 0, BASE_H + CC[2] + 15) * Box(CC[0] - 120, CC[1] - 120, 30)         # inspection cover
    cc += Pos(150, 250, BASE_H + CC[2] + 30 + 40) * Cylinder(35, 80)                 # breather
    cc += Pos(150, 250, BASE_H + CC[2] + 30 + 90) * Cylinder(55, 20)
    for y in (-CC[1] / 2 - 10, CC[1] / 2 + 10):                                       # crankshaft bearing caps
        cc += Pos(0, y, Z_C) * Rot(90, 0, 0) * Cylinder(150, 20)
    dist, rods = None, []
    L_dp = x0 - X_FE0                                                                # crankcase face -> fluid end
    for y in PLUNGER_Y:                                                              # distance pieces (open window)
        piece = Pos((x0 + X_FE0) / 2, y, Z_C) * Rot(0, 90, 0) * Cylinder(80, L_dp + 2)
        piece -= Pos((x0 + X_FE0) / 2 - 10, y, Z_C) * Box(L_dp - 80, 200, 90)          # side window shows the rod
        piece += Pos(X_FE0 + 12, y, Z_C) * Rot(0, 90, 0) * Cylinder(95, 25)            # stuffing box flange
        dist = piece if dist is None else dist + piece
        rods.append(Pos((x0 + X_FE0) / 2, y, Z_C) * Rot(0, 90, 0) * Cylinder(32, L_dp - 20))
    feet = Pos(0, 0, BASE_H + 10) * Box(CC[0] + 80, CC[1] + 80, 20)
    return cc + dist + feet, rods


def fluid_end():
    x_c = X_FE0 - FE[0] / 2
    fe = Pos(x_c, 0, Z_C) * Box(*FE)
    fe = fillet(fe.edges().filter_by(Axis.Y), 25)
    covers, bolts_hi, bolts_lo = [], [], []
    x_front = X_FE0 - FE[0]
    for y in PLUNGER_Y:                                                              # plunger covers (front)
        covers.append(Pos(x_front - 20, y, Z_C) * Rot(0, 90, 0) * Cylinder(85, 40))
        bolts_hi += bolt_circle((x_front - 20, y, Z_C), "x", 6, 65, 16, 40)
        bolts_lo += bolt_circle((x_front - 20, y, Z_C), "x", 6, 65, 16, 40, True)
        covers.append(Pos(x_c - 40, y, Z_C + FE[2] / 2 + 20) * Cylinder(80, 40))     # discharge valve covers
        bolts_hi += bolt_circle((x_c - 40, y, Z_C + FE[2] / 2 + 20), "z", 6, 62, 16, 40)
        bolts_lo += bolt_circle((x_c - 40, y, Z_C + FE[2] / 2 + 20), "z", 6, 62, 16, 40, True)
    return fe, covers, bolts_hi, bolts_lo, x_c


def manifolds(x_c: float):
    """Suction (below) and discharge (above) manifolds along Y, flanges at the -Y end, dampener."""
    ps, pd = sizes.pipe(NPS_S), sizes.pipe(NPS_D)
    y_end = -(FE[1] / 2 + 350)
    z_s = Z_C - FE[2] / 2 - 130
    z_d = Z_C + FE[2] / 2 + 140
    x_s, x_d = x_c + 40, x_c + 60
    def run(nps, x, z, y0, y1):
        p = sizes.pipe(nps)
        L = y1 - y0
        return Pos(x, (y0 + y1) / 2, z) * Rot(90, 0, 0) * Cylinder(p["od"] / 2, L)
    f_s, f_d = sizes.flange(NPS_S), sizes.flange(NPS_D)
    t_s, t_d = f_s["rf_height"] + f_s["tf_thickness"], f_d["rf_height"] + f_d["tf_thickness"]
    suction = run(NPS_S, x_s, z_s, y_end + t_s - 1, FE[1] / 2 - 60)
    suction += Pos(x_s, y_end, z_s) * Rot(90, 0, 0) * flange_disc(NPS_S, ps["id"])
    suction += Pos(x_s, FE[1] / 2 - 60, z_s) * Rot(90, 0, 0) * Cylinder(ps["od"] / 2 + 8, 12)   # end cap
    discharge = run(NPS_D, x_d, z_d, y_end + t_d - 1, FE[1] / 2 + 150)
    discharge += Pos(x_d, y_end, z_d) * Rot(90, 0, 0) * flange_disc(NPS_D, pd["id"])
    for y in PLUNGER_Y:                                                              # risers to the fluid end
        suction += Pos(x_s, y, (z_s + Z_C - FE[2] / 2) / 2) * Cylinder(ps["od"] / 2 - 10, Z_C - FE[2] / 2 - z_s + 2)
        discharge += Pos(x_d, y + 115, (z_d + Z_C + FE[2] / 2) / 2) * Cylinder(pd["od"] / 2 - 6, z_d - Z_C - FE[2] / 2 + 2)
    damp = Pos(x_d, FE[1] / 2 + 150, z_d + 60) * Cylinder(pd["od"] / 2, 140)
    damp += Pos(x_d, FE[1] / 2 + 150, z_d + 130 + 170) * Sphere(180)
    damp += Pos(x_d, FE[1] / 2 + 150, z_d + 130 + 350 + 30) * Cylinder(20, 60)       # charging valve
    ports = {"suction": (x_s, y_end, z_s), "discharge": (x_d, y_end, z_d)}
    return suction + discharge, damp, ports


def drive():
    """Parallel-shaft reducer on the +Y side (output = crankshaft at Z_C, input lower) + motor along +Y."""
    y_g0 = CC[1] / 2 + 60
    gb_size = (520.0, 420.0, Z_C - BASE_H + 160)
    gb = Pos(60, y_g0 + gb_size[1] / 2, BASE_H + gb_size[2] / 2) * Box(*gb_size)
    gb = fillet(gb.edges().filter_by(Axis.Y), 30)
    z_in = BASE_H + 150 + MOTOR_H                       # motor shaft height on a 150 mm pedestal
    x_in = 150.0
    gb += Pos(x_in, y_g0 + gb_size[1] + 10, z_in) * Rot(90, 0, 0) * Cylinder(70, 20)   # input bearing cap
    gb += Pos(0, y_g0 - 10, Z_C) * Rot(90, 0, 0) * Cylinder(110, 20)                    # output to crankshaft
    y_m0 = y_g0 + gb_size[1] + 260
    p = {"motor_H": MOTOR_H, "z_axis": z_in}
    painted, det, y_end_local = motor(p, 0.0)          # built along +X from x = 0 -> turn to +Y
    to_y = lambda s: Pos(x_in, y_m0, 0) * Rot(0, 0, 90) * s
    motor_p, motor_d = to_y(painted), to_y(det)
    ped_len = 0.8 * y_end_local
    pedestal = Pos(x_in, y_m0 + y_end_local / 2, BASE_H + 75) * Box(1.65 * MOTOR_H, ped_len, 150)
    guard_y = (y_g0 + gb_size[1] + 20, y_m0 - 10)
    guard = Pos(x_in, (guard_y[0] + guard_y[1]) / 2, z_in) * Box(260, guard_y[1] - guard_y[0], 260)
    guard -= Pos(x_in, (guard_y[0] + guard_y[1]) / 2, z_in) * Box(240, guard_y[1] - guard_y[0] + 2, 240)
    return gb, motor_p, motor_d, pedestal, guard, y_m0 + y_end_local, z_in


def build(nps=4) -> tuple[Asset, list]:
    pe, rods = power_end()
    fe, covers, cb_hi, cb_lo, x_c = fluid_end()
    man, damp, noz = manifolds(x_c)
    gb, mot, mot_det, pedestal, guard, y_end, z_in = drive()
    x0, x1 = X_FE0 - FE[0] - 200, CC[0] / 2 + 250
    y0, y1 = noz["suction"][1] - 150, y_end + 120
    base = Pos((x0 + x1) / 2, (y0 + y1) / 2, BASE_H / 2) * Box(x1 - x0, y1 - y0, BASE_H)
    base -= Pos((x0 + x1) / 2, (y0 + y1) / 2, BASE_H - 12) * Box(x1 - x0 - 60, y1 - y0 - 60, 25)  # drip pan
    base += pedestal
    anchors = []
    for x in (x0 + 80, x1 - 80):
        for y in (y0 + 80, (y0 + y1) / 2, y1 - 80):
            anchors += [Pos(x, y, BASE_H + 40) * stud(24, 90), Pos(x, y, BASE_H + 12) * hex_nut(41, 24, 24, True)]
    s_b = nozzle_bolting(NPS_S, noz["suction"], (0, -1, 0))
    d_b = nozzle_bolting(NPS_D, noz["discharge"], (0, -1, 0))
    s_lo = nozzle_bolting(NPS_S, noz["suction"], (0, -1, 0), True)
    d_lo = nozzle_bolting(NPS_D, noz["discharge"], (0, -1, 0), True)
    frame = pe + fe
    parts = [
        AssetPart("power_end", frame, "paint_ral5015", angular_tol=0.3, linear_tol=0.4, zone="paint_pump"),
        AssetPart("valve_covers", Compound(children=covers), "paint_ral5015", angular_tol=0.3, zone="paint_pump"),
        AssetPart("manifolds", man, "paint_ral5015", angular_tol=0.25, linear_tol=0.3, zone="paint_pump"),
        AssetPart("dampener", damp, "paint_ral5015", angular_tol=0.2, linear_tol=0.3, zone="paint_pump"),
        AssetPart("plungers", Compound(children=rods), "steel_machined", angular_tol=0.4),
        AssetPart("gearbox", gb, "paint_ral5015", angular_tol=0.3, zone="paint_pump"),
        AssetPart("motor", mot, "paint_ral5015", angular_tol=0.3, linear_tol=0.4, zone="paint_motor"),
        AssetPart("motor_details", mot_det, "steel_machined", angular_tol=0.4),
        AssetPart("coupling_guard", guard, "paint_safety_yellow", angular_tol=0.4, zone="paint_guard"),
        AssetPart("baseplate", base, "paint_dark_grey", angular_tol=0.4),
        AssetPart("bolting", Compound(children=cb_hi + s_b + d_b + anchors), "steel_bolting", angular_tol=0.75,
                  linear_tol=0.6, low_shape=Compound(children=cb_lo + s_lo + d_lo + anchors)),
    ]
    ports = [Port("port_suction", list(noz["suction"]), [0, -1, 0]),
             Port("port_discharge", list(noz["discharge"]), [0, -1, 0])]
    meta = {"type": "pump", "subtype": "positive_displacement", "nps": NPS_S, "design": "triplex plunger",
            "ports_nps": {"port_suction": NPS_S, "port_discharge": NPS_D}, "plungers": 3,
            "motor": f"IEC {int(MOTOR_H)} frame (assumption)", "origin": "floor, below the crankcase centre",
            "detail_view": {"target_mm": [round(x_c, 1), 0, Z_C], "distance_mm": 2200, "direction": [-1.0, -0.8, 0.5]},
            "assumptions": "Package sizes typical for a ~30 m3/h triplex; nozzles Class 150 for consistency."}
    rows = []
    flange_checks(rows, "suction", man, noz["suction"], (0, -1, 0), NPS_S, sizes.pipe(NPS_S)["id"])
    flange_checks(rows, "discharge", man, noz["discharge"], (0, -1, 0), NPS_D, sizes.pipe(NPS_D)["id"])
    bolting_checks(rows, "suction joint", s_b, NPS_S, 1)
    bolting_checks(rows, "discharge joint", d_b, NPS_D, 1)
    check(rows, "plungers", 3, len(rods), 0, "triplex")
    check(rows, "motor shaft height = reducer input (mm)", z_in, mot.bounding_box().min.Z + MOTOR_H, 1.0, "alignment")
    check(rows, "power end + fluid end one connected solid", 1, len(frame.solids()), 0, "geometry")
    check(rows, "suction manifold above baseplate (gap > 0)", 1,
          int(noz["suction"][2] - sizes.flange(NPS_S)["o_outside_dia"] / 2 > BASE_H), 0, "geometry")
    return Asset("pd_pump_nps4", parts, ports, meta), rows
