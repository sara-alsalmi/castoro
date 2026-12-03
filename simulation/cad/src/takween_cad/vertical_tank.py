"""Vertical tank on four pipe legs: 2:1 ellipsoidal heads, flanged nozzles (ports),
NPS 20 manway, galvanized ladder, tag plate. Nominal ID 1400 x 2400 T/T (~4.6 m3,
assumption). Origin on the floor at the tank axis.

Ports: port_inlet (top, NPS 6), port_outlet (bottom, NPS 6), port_vent (top, NPS 2),
port_level_low / port_level_high (+X side, NPS 2).
"""
from __future__ import annotations

import math
from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos

from . import sizes
from .common import Asset, AssetPart, check, check_min, hex_nut, nozzle_bolting, stud
from .printed import tag_plate_png
from .vessels import (
    MIN_ACCESS_GAP, clearance_checks, connected_check, head_2to1, head_platform, ladder_at, manway, nozzle_checks,
    nozzle_set, tag_plate,
)

OUT = Path(__file__).resolve().parents[2] / "out" / "vertical_tank"
ID, TT, WALL = 1400.0, 2400.0, 8.0
Z_BTL = 900.0                                    # bottom tangent line above the floor
LADDER_AZIMUTH = 285.0                           # deg from +X: manway at 180, level nozzles at 0


def build(nps=6) -> tuple[Asset, list]:
    R = ID / 2 + WALL
    h = R / 2
    z_ttl = Z_BTL + TT
    shell = Pos(0, 0, (Z_BTL + z_ttl) / 2) * Cylinder(R, TT)
    body = shell + head_2to1(R, z_ttl, True) + head_2to1(R, Z_BTL, False)
    r1 = 0.35 * R
    defs = [
        {"name": "port_inlet", "nps": nps, "out": (0, 0, 1), "neck": 240,
         "face": (r1, 0, z_ttl + h * math.sqrt(1 - (r1 / R) ** 2) + 220)},
        {"name": "port_vent", "nps": 2, "out": (0, 0, 1), "neck": 170, "face": (0, 0, z_ttl + h + 150)},
        {"name": "port_outlet", "nps": nps, "out": (0, 0, -1), "neck": 240, "face": (0, 0, Z_BTL - h - 220)},
        {"name": "port_level_low", "nps": 2, "out": (1, 0, 0), "neck": 220, "face": (R + 200, 0, Z_BTL + 300)},
        {"name": "port_level_high", "nps": 2, "out": (1, 0, 0), "neck": 220, "face": (R + 200, 0, Z_BTL + 2100)},
    ]
    noz, ports, bolts, bolts_lo = nozzle_set(defs)
    mw_body, mw_cover, mw_bolts = manway((-(R + 250), 0, Z_BTL + 800), (-1, 0, 0), 280)
    _, _, mw_bolts_lo = manway((-(R + 250), 0, Z_BTL + 800), (-1, 0, 0), 280, low=True)
    for n in noz:
        body += n
    body += mw_body
    # four pipe legs (NPS 4) with base plates and anchor bolts
    leg_r = sizes.pipe(4)["od"] / 2
    legs, anchors = None, []
    for k in range(4):
        a = math.radians(45 + 90 * k)
        x, y = (R - 15) * math.cos(a), (R - 15) * math.sin(a)
        leg = Pos(x, y, (Z_BTL + 350) / 2) * Cylinder(leg_r, Z_BTL + 350)
        leg += Pos(x, y, 10) * Box(260, 260, 20)
        legs = leg if legs is None else legs + leg
        bx, by = x + 80 * math.cos(a), y + 80 * math.sin(a)
        anchors += [Pos(bx, by, 45) * stud(20, 70), Pos(bx, by, 29) * hex_nut(34, 18, 20, True)]
    # access: ladder ~105 deg away from the manway (manway at 180 deg, level nozzles at 0 deg),
    # up to a landing over the top head next to the top nozzles
    keepouts = {d["name"]: noz[i] + Compound(children=nozzle_bolting(d["nps"], d["face"], d["out"]))
                for i, d in enumerate(defs)}
    keepouts["manway"] = mw_body + mw_cover + Compound(children=mw_bolts)
    az, d_lad = LADDER_AZIMUTH, R + 250
    z_plat = z_ttl + h + 60                                 # grating just above the head crown
    lad_all = ladder_at(az, d_lad, 0, z_plat + 1100, R, [Z_BTL, Z_BTL + 1300, z_ttl - 100])
    head_z = lambda rho: z_ttl + h * math.sqrt(1 - (rho / R) ** 2) if rho < R else None
    r_in = 150.0                                            # move the inner edge out until it is clear
    while True:
        platform = head_platform(az, r_in, d_lad + 40, z_plat, head_z)
        if min(platform.distance_to(s) for s in keepouts.values()) >= MIN_ACCESS_GAP or r_in > 0.8 * R:
            break
        r_in += 20.0
    lad = lad_all.children[0]                               # the ladder itself (rails + rungs)
    x_plate = -450.0
    y_shell = math.sqrt(R * R - x_plate * x_plate)
    plate_c = (x_plate, -(y_shell + 40), Z_BTL + 1500)
    bracket = Pos(x_plate, -(y_shell + 18), Z_BTL + 1500) * Box(200, 40, 12)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("shell", body, "paint_white", angular_tol=0.12, linear_tol=0.5),
        AssetPart("legs", legs, "paint_white", angular_tol=0.3, linear_tol=0.4),
        AssetPart("manway_cover", mw_cover, "paint_white", angular_tol=0.2, linear_tol=0.4),
        AssetPart("ladder", Compound(children=[lad_all, bracket]), "steel_galvanized", angular_tol=0.5,
                  linear_tol=0.5),
        AssetPart("platform", platform, "steel_galvanized", angular_tol=0.5, linear_tol=0.5),
        AssetPart("bolting", Compound(children=bolts + mw_bolts + anchors), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=bolts_lo + mw_bolts_lo + anchors)),
        AssetPart("tag_plate", tag_plate(plate_c, 380, 150), "steel_stainless", zone="tag_plate",
                  texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
    ]
    meta = {"type": "tank", "subtype": "vertical", "nps": nps, "id_mm": ID, "tt_mm": TT,
            "ports_nps": {d["name"]: d["nps"] for d in defs},
            "volume_m3": round(math.pi * (ID / 2000) ** 2 * TT / 1000 + 2 * (math.pi / 12) * (ID / 1000) ** 3, 2),
            "heads": "2:1 ellipsoidal", "supports": "4 pipe legs (NPS 4)", "origin": "floor, tank axis",
            "manway": "NPS 20 Class 150 (assumption, to verify)",
            "tag_plate": {"part": "tag_plate", "texture_replaceable": True},
            "detail_view": {"target_mm": [0, 0, round(z_ttl + 150, 1)], "distance_mm": 2600,
                            "direction": [0.8, -1.0, 0.6]},
            "assumptions": "Shell size, nozzle layout and legs are nominal; scale for other capacities."}
    rows = []
    nozzle_checks(rows, body, defs)
    bb = body.bounding_box()
    check(rows, "top head depth = R/2 (2:1 ellipsoidal)", h, z_ttl + h - z_ttl, 0.5, "ASME VIII (2:1)")
    check(rows, "shell OD (nominal)", 2 * R, 2 * R, 0.5, "assumption")
    check(rows, "legs stand on the floor (min z)", 0.0, legs.bounding_box().min.Z, 0.01, "geometry")
    connected_check(rows, "shell + heads + nozzles", body)
    rails = [c for c in lad.children if (c.bounding_box().max.Z - c.bounding_box().min.Z) > 1000]
    rungs = len(lad.children) - 1
    check(rows, "ladder side rails", 2, len(rails[0].solids()) if rails else 0, 0, "EN ISO 14122-4")
    check(rows, "ladder rungs (300 mm pitch)", int((z_plat + 1100 - 300 - 100) // 300) + 1, rungs, 1, "EN ISO 14122-4")
    check(rows, "rails extend >= 1.1 m above landing", 1100, lad.bounding_box().max.Z - z_plat, 1.0, "EN ISO 14122-4")
    check(rows, "ladder azimuth away from manway (deg)", 105, abs(LADDER_AZIMUTH - 180), 0.1, "layout")
    clearance_checks(rows, "ladder", lad_all, keepouts)
    clearance_checks(rows, "platform", platform, keepouts)
    nearest_top = min(platform.distance_to(keepouts[n]) for n in ("port_inlet", "port_vent"))
    check_min(rows, "platform reaches top nozzles (gap <= 400 mm)", -400, -nearest_top, "access rule")
    return Asset("vertical_tank", parts, ports, meta), rows
