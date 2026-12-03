"""Shell-and-tube heat exchanger (TEMA BEM-style, removable bonnets) on two saddles.

Shell OD 610 (NPS 24 pipe), tube length 4800 mm (assumption). Front bonnet (channel) at -X
with the tube-side nozzles, rear bonnet at +X; bolted girth flanges at both tubesheets.
Origin on the floor below the shell centre. Ports:
  port_shell_in (top, rear, NPS 6), port_shell_out (bottom, front, NPS 6),
  port_tube_in (channel bottom, NPS 4), port_tube_out (channel top, NPS 4).
"""
from __future__ import annotations

import math
from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos, Rot

from .common import Asset, AssetPart, check, hex_nut, stud
from .printed import tag_plate_png
from .vessels import connected_check, head_2to1, nozzle_checks, nozzle_set, saddle, tag_plate

OUT = Path(__file__).resolve().parents[2] / "out" / "heat_exchanger"
SHELL_OD, TUBE_L, ZA = 609.6, 4800.0, 900.0
CH_L = 500.0                                 # channel (bonnet barrel) length
GF_OD, GF_T, GF_BC, GF_N, GF_BOLT = 815.0, 75.0, 749.0, 24, 30.0   # girth flanges (assumption)


def girth_joint(x: float) -> tuple:
    """Two body flanges + tubesheet rim between them, with studs and nuts (along X)."""
    pair = Pos(x - GF_T / 2 - 25, 0, ZA) * Rot(0, 90, 0) * Cylinder(GF_OD / 2, GF_T)
    pair += Pos(x + GF_T / 2 + 25, 0, ZA) * Rot(0, 90, 0) * Cylinder(GF_OD / 2, GF_T)
    pair += Pos(x, 0, ZA) * Rot(0, 90, 0) * Cylinder(GF_OD / 2 - 20, 50)          # tubesheet rim
    hi, lo = [], []
    grip = 2 * GF_T + 50
    for k in range(GF_N):
        a = 2 * math.pi * (k + 0.5) / GF_N
        y, z = GF_BC / 2 * math.cos(a), ZA + GF_BC / 2 * math.sin(a)
        s = Pos(x, y, z) * Rot(0, 90, 0) * stud(GF_BOLT, grip + 2 * 0.9 * GF_BOLT + 15)
        hi.append(s)
        lo.append(s)
        for side in (-1, 1):
            xn = x + side * (grip / 2 + 0.45 * GF_BOLT)
            hi.append(Pos(xn, y, z) * Rot(0, 90, 0) * Rot(0, 0, 30) * hex_nut(1.5 * GF_BOLT + 3.2, 0.9 * GF_BOLT, GF_BOLT))
            lo.append(Pos(xn, y, z) * Rot(0, 90, 0) * Rot(0, 0, 30) * hex_nut(1.5 * GF_BOLT + 3.2, 0.9 * GF_BOLT, GF_BOLT, True))
    return pair, hi, lo


def build(nps=6) -> tuple[Asset, list]:
    R = SHELL_OD / 2
    xs = TUBE_L / 2                                       # tubesheet planes at +-xs
    shell = Pos(0, 0, ZA) * Rot(0, 90, 0) * Cylinder(R, TUBE_L)
    # front channel + bonnet (-X), rear bonnet (+X)
    x_ch0 = -xs - 100
    channel = Pos(x_ch0 - CH_L / 2, 0, ZA) * Rot(0, 90, 0) * Cylinder(R, CH_L)
    front_head = Pos(x_ch0 - CH_L, 0, ZA) * Rot(0, -90, 0) * head_2to1(R, 0, True)
    rear = Pos(xs + 100 + 150, 0, ZA) * Rot(0, 90, 0) * Cylinder(R, 300)
    rear_head = Pos(xs + 100 + 300, 0, ZA) * Rot(0, 90, 0) * head_2to1(R, 0, True)
    body = shell + channel + front_head + rear + rear_head
    gj_f, bf_hi, bf_lo = girth_joint(-xs - 50)
    gj_r, br_hi, br_lo = girth_joint(xs + 50)
    body += gj_f + gj_r
    top, bot = ZA + R, ZA - R
    x_ch = x_ch0 - CH_L / 2
    defs = [
        {"name": "port_shell_in", "nps": nps, "out": (0, 0, 1), "neck": 300, "face": (xs - 600, 0, top + 250)},
        {"name": "port_shell_out", "nps": nps, "out": (0, 0, -1), "neck": 300, "face": (-xs + 600, 0, bot - 250)},
        {"name": "port_tube_out", "nps": 4, "out": (0, 0, 1), "neck": 280, "face": (x_ch, 0, top + 230)},
        {"name": "port_tube_in", "nps": 4, "out": (0, 0, -1), "neck": 280, "face": (x_ch, 0, bot - 230)},
    ]
    noz, ports, bolts, bolts_lo = nozzle_set(defs)
    for n in noz:
        body += n
    saddles, anchors = None, []
    for x_s in (-xs + 900, xs - 900):
        s, a = saddle(x_s, R, ZA)
        saddles = s if saddles is None else saddles + s
        anchors += a
    lugs = Compound(children=[Pos(x, 0, top + 40) * Rot(90, 0, 0) * (Cylinder(55, 25) - Cylinder(25, 30))
                              for x in (x_ch0 - CH_L - 0.25 * R, xs + 100 + 300 + 0.25 * R)])  # bonnet lifting lugs
    plate_c = (0, -(R + 40), ZA)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("shell", body, "paint_light_grey", angular_tol=0.15, linear_tol=0.5, zone="paint_body"),
        AssetPart("saddles", saddles, "paint_light_grey", angular_tol=0.25, linear_tol=0.5, zone="paint_support"),
        AssetPart("lifting_lugs", lugs, "paint_safety_yellow", angular_tol=0.4, zone="paint_guard"),
        AssetPart("bolting", Compound(children=bolts + bf_hi + br_hi + anchors), "steel_bolting", angular_tol=0.75,
                  linear_tol=0.6, low_shape=Compound(children=bolts_lo + bf_lo + br_lo + anchors)),
        AssetPart("tag_plate", Compound(children=[tag_plate(plate_c, 380, 150)]), "steel_stainless", zone="tag_plate",
                  texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
    ]
    meta = {"type": "heat_exchanger", "subtype": "shell_and_tube", "tema": "BEM-style (removable bonnets)",
            "nps": nps, "shell_od_mm": SHELL_OD, "tube_length_mm": TUBE_L,
            "ports_nps": {d["name"]: d["nps"] for d in defs}, "origin": "floor, below the shell centre",
            "detail_view": {"target_mm": [round(x_ch, 1), 0, ZA], "distance_mm": 2600, "direction": [-0.5, -1.0, 0.4]},
            "assumptions": "Shell/tube sizes, girth flange size (24 x M30) and layout are nominal."}
    rows = []
    nozzle_checks(rows, body, defs)
    check(rows, "shell OD (NPS 24 pipe, B36.10)", 609.6, 2 * R, 0.05, "B36.10")
    check(rows, "girth flange studs per joint", GF_N, len(bf_hi) // 3, 0, "assumption")
    check(rows, "two saddles, each one connected solid", 2, len(saddles.solids()), 0, "geometry")
    connected_check(rows, "shell + channel + bonnets + nozzles", body)
    return Asset("heat_exchanger", parts, ports, meta), rows
