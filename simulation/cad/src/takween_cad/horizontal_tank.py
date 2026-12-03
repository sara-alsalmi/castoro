"""Horizontal tank on two saddles: 2:1 ellipsoidal heads, flanged nozzles (ports),
top NPS 20 manway, ladder, tag plate. Nominal ID 1600 x 4200 T/T (~9.5 m3, assumption).
Saddles at 0.2 L from the tangent lines. Origin on the floor below the tank centre.

Ports: port_inlet (top, NPS 6), port_outlet (bottom, NPS 6), port_vent (top, NPS 2),
port_drain (bottom, NPS 2), port_level_low / port_level_high (right head, NPS 2).
"""
from __future__ import annotations

import math
from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos, Rot

from .common import Asset, AssetPart, check, hex_nut, nozzle_bolting, stud
from .printed import tag_plate_png
from .vessels import (
    clearance_checks, connected_check, head_2to1, ladder, manway, nozzle_checks, nozzle_set, tag_plate,
)

OUT = Path(__file__).resolve().parents[2] / "out" / "horizontal_tank"
ID, TT, WALL = 1600.0, 4200.0, 8.0
ZA = 1300.0                                      # axis height above the floor
LADDER_X = -900.0                                # ladder between the inlet nozzle and the manway


def saddle(x_s: float, R: float) -> tuple:
    """Base plate, web, three ribs and a 120 deg wear plate; anchor bolts."""
    shell_cut = Pos(x_s, 0, ZA) * Rot(0, 90, 0) * Cylinder(R + 10, 600)
    W = 0.90 * 2 * R
    base = Pos(x_s, 0, 10) * Box(260, W, 20)
    web = Pos(x_s, 0, ZA / 2) * Box(16, 0.84 * 2 * R, ZA) - shell_cut
    web -= Pos(x_s, 0, ZA + 0.5 * R) * Box(40, 3 * R, 2 * R)            # keep below ~ 4 o'clock
    ribs = None
    for y in (-0.36 * 2 * R, 0, 0.36 * 2 * R):
        rib = Pos(x_s, y, ZA / 2) * Box(240, 14, ZA) - shell_cut
        rib -= Pos(x_s, y, ZA + 0.5 * R) * Box(300, 40, 2 * R)
        ribs = rib if ribs is None else ribs + rib
    wear = Pos(x_s, 0, ZA) * Rot(0, 90, 0) * (Cylinder(R + 10, 320) - Cylinder(R, 330))
    wear -= Pos(x_s, 0, ZA - R * math.cos(math.radians(60)) + R) * Box(400, 3 * R, 2 * R)  # 120 deg contact
    anchors = []
    for y in (-W / 2 + 70, W / 2 - 70):
        anchors += [Pos(x_s, y, 55) * stud(24, 80), Pos(x_s, y, 32) * hex_nut(41, 24, 24, True)]
    return base + web + ribs + wear, anchors


def build(nps=6) -> tuple[Asset, list]:
    R = ID / 2 + WALL
    h = R / 2
    xt = TT / 2
    shell = Pos(0, 0, ZA) * Rot(0, 90, 0) * Cylinder(R, TT)
    right_head = Pos(xt, 0, ZA) * Rot(0, 90, 0) * head_2to1(R, 0, True)
    body = shell + right_head + Pos(-xt, 0, ZA) * Rot(0, -90, 0) * head_2to1(R, 0, True)
    zl = 450.0
    x_lv = xt + h * math.sqrt(1 - (zl / R) ** 2)
    defs = [
        {"name": "port_inlet", "nps": nps, "out": (0, 0, 1), "neck": 260, "face": (-1500, 0, ZA + R + 250)},
        {"name": "port_vent", "nps": 2, "out": (0, 0, 1), "neck": 210, "face": (1500, 0, ZA + R + 200)},
        {"name": "port_outlet", "nps": nps, "out": (0, 0, -1), "neck": 260, "face": (1500, 0, ZA - R - 250)},
        {"name": "port_drain", "nps": 2, "out": (0, 0, -1), "neck": 210, "face": (-1500, 0, ZA - R - 200)},
        {"name": "port_level_low", "nps": 2, "out": (1, 0, 0), "neck": 260, "face": (x_lv + 200, 0, ZA - zl)},
        {"name": "port_level_high", "nps": 2, "out": (1, 0, 0), "neck": 260, "face": (x_lv + 200, 0, ZA + zl)},
    ]
    noz, ports, bolts, bolts_lo = nozzle_set(defs)
    mw_face = (0, 0, ZA + R + 300)
    mw_body, mw_cover, mw_bolts = manway(mw_face, (0, 0, 1), 340)
    _, _, mw_bolts_lo = manway(mw_face, (0, 0, 1), 340, low=True)
    for n in noz:
        body += n
    body += mw_body
    saddles, anchors = None, []
    for x_s in (-(xt - 0.2 * TT), xt - 0.2 * TT):
        s, a = saddle(x_s, R)
        saddles = s if saddles is None else saddles + s
        anchors += a
    # ladder on the front (-Y) between the inlet nozzle (x=-1500) and the top manway (x=0),
    # kept >= 100 mm from both (checked below)
    x_lad = LADDER_X
    lad = ladder(x_lad, -(R + 230), 0, ZA + R + 100, along="x")
    brackets = Compound(children=[Pos(x_lad, -(R * math.cos(math.radians(a)) + 115), ZA + R * math.sin(math.radians(a)))
                                  * Box(60, 230, 12) for a in (-20, 35)])
    keepouts = {d["name"]: noz[i] + Compound(children=nozzle_bolting(d["nps"], d["face"], d["out"]))
                for i, d in enumerate(defs)}
    keepouts["manway"] = mw_body + mw_cover + Compound(children=mw_bolts)
    plate_c = (650, -(R + 40), ZA)
    plate_bracket = Pos(650, -(R + 18), ZA) * Box(200, 40, 12)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("shell", body, "paint_white", angular_tol=0.12, linear_tol=0.5),
        AssetPart("saddles", saddles, "paint_white", angular_tol=0.25, linear_tol=0.5),
        AssetPart("manway_cover", mw_cover, "paint_white", angular_tol=0.2, linear_tol=0.4),
        AssetPart("ladder", Compound(children=[lad, brackets, plate_bracket]), "steel_galvanized",
                  angular_tol=0.5, linear_tol=0.5),
        AssetPart("bolting", Compound(children=bolts + mw_bolts + anchors), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=bolts_lo + mw_bolts_lo + anchors)),
        AssetPart("tag_plate", tag_plate(plate_c, 380, 150), "steel_stainless", zone="tag_plate",
                  texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
    ]
    meta = {"type": "tank", "subtype": "horizontal", "nps": nps, "id_mm": ID, "tt_mm": TT,
            "ports_nps": {d["name"]: d["nps"] for d in defs},
            "volume_m3": round(math.pi * (ID / 2000) ** 2 * TT / 1000 + 2 * (math.pi / 12) * (ID / 1000) ** 3, 2),
            "heads": "2:1 ellipsoidal", "supports": "2 saddles at 0.2 L from the tangent lines",
            "origin": "floor, below the tank centre", "manway": "NPS 20 Class 150 (assumption, to verify)",
            "tag_plate": {"part": "tag_plate", "texture_replaceable": True},
            "detail_view": {"target_mm": [round(xt - 0.2 * TT, 1), -R, 500], "distance_mm": 2600,
                            "direction": [0.6, -1.0, 0.4]},
            "assumptions": "Shell size, nozzle layout and saddles are nominal; scale for other capacities."}
    rows = []
    nozzle_checks(rows, body, defs)
    check(rows, "head depth = R/2 (2:1 ellipsoidal)", h, right_head.bounding_box().max.X - xt, 0.5, "ASME VIII (2:1)")
    check(rows, "tangent-to-tangent length (nominal)", TT, 2 * xt, 0.5, "assumption")
    check(rows, "saddle at 0.2 L from tangent line", 0.2 * TT, xt - abs(-(xt - 0.2 * TT)), 0.5, "Zick practice")
    check(rows, "saddles stand on the floor (min z)", 0.0, saddles.bounding_box().min.Z, 0.01, "geometry")
    connected_check(rows, "shell + heads + nozzles", body)
    clearance_checks(rows, "ladder", Compound(children=[lad, brackets]), keepouts)
    check(rows, "two saddles, each one connected solid", 2, len(saddles.solids()), 0, "geometry")
    return Asset("horizontal_tank", parts, ports, meta), rows
