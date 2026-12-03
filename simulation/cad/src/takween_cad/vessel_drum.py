"""Horizontal process drum (separator / knock-out drum) with a water boot, insulated with an
aluminium jacket, on two saddles. Level bridle connections on the right head, PSV nozzle
and vapour outlet on top, manway on the left head.

Nominal ID 1200 x 3600 T/T, 75 mm insulation, boot ID 400 (assumption).
Origin on the floor below the drum centre. Ports:
  port_inlet (top, NPS 6), port_vapour_out (top, NPS 6), port_outlet (bottom liquid, NPS 6),
  port_psv (top, NPS 3), port_drain (boot bottom, NPS 2), port_level_low / port_level_high (head, NPS 2).
"""
from __future__ import annotations

import math
from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos, Rot

from .common import Asset, AssetPart, check
from .printed import tag_plate_png
from .vessels import (
    connected_check, head_2to1, manway, nozzle_checks, nozzle_set, saddle, seam_bands, tag_plate,
)

OUT = Path(__file__).resolve().parents[2] / "out" / "vessel_drum"
ID, TT, WALL, INSUL = 1200.0, 3600.0, 10.0, 75.0
ZA = 1900.0
BOOT_ID, BOOT_LEN, BOOT_X = 400.0, 600.0, 1100.0


def build(nps=6) -> tuple[Asset, list]:
    R = ID / 2 + WALL
    Rc = R + INSUL                                  # cladding (outer) radius
    hc = Rc / 2
    xt = TT / 2
    shell = Pos(0, 0, ZA) * Rot(0, 90, 0) * Cylinder(Rc, TT)
    shell = seam_bands(shell, "x", [-xt + 900 * k for k in range(1, 4)], Rc, ZA)
    right = Pos(xt, 0, ZA) * Rot(0, 90, 0) * head_2to1(Rc, 0, True)
    body = shell + right + Pos(-xt, 0, ZA) * Rot(0, -90, 0) * head_2to1(Rc, 0, True)
    # water boot (clad) below the right end
    rb = BOOT_ID / 2 + WALL + INSUL
    z_boot_bot = ZA - Rc - BOOT_LEN
    boot = Pos(BOOT_X, 0, z_boot_bot + (BOOT_LEN + Rc * 0.5) / 2) * Cylinder(rb, BOOT_LEN + Rc * 0.5)
    boot += Pos(BOOT_X, 0, 0) * head_2to1(rb, z_boot_bot, False)
    body += boot
    zl = 0.45 * Rc
    x_lv = xt + hc * math.sqrt(1 - (zl / Rc) ** 2)
    top = ZA + Rc
    defs = [
        {"name": "port_inlet", "nps": nps, "out": (0, 0, 1), "neck": 300, "face": (-1200, 0, top + 250)},
        {"name": "port_vapour_out", "nps": nps, "out": (0, 0, 1), "neck": 300, "face": (1250, 0, top + 250)},
        {"name": "port_psv", "nps": 3, "out": (0, 0, 1), "neck": 260, "face": (300, 0, top + 220)},
        {"name": "port_outlet", "nps": nps, "out": (0, 0, -1), "neck": 300, "face": (-500, 0, ZA - Rc - 250)},
        {"name": "port_drain", "nps": 2, "out": (0, 0, -1), "neck": 220, "face": (BOOT_X, 0, z_boot_bot - rb / 2 - 160)},
        {"name": "port_level_low", "nps": 2, "out": (1, 0, 0), "neck": 300, "face": (x_lv + 220, 0, ZA - zl)},
        {"name": "port_level_high", "nps": 2, "out": (1, 0, 0), "neck": 300, "face": (x_lv + 220, 0, ZA + zl)},
    ]
    noz, ports, bolts, bolts_lo = nozzle_set(defs)
    for n in noz:
        body += n
    mw_face = (-(xt + hc + 280), 0, ZA)
    mw_body, mw_cover, mw_bolts = manway(mw_face, (-1, 0, 0), 380)
    _, _, mw_bolts_lo = manway(mw_face, (-1, 0, 0), 380, low=True)
    body += mw_body
    saddles, anchors = None, []
    for x_s in (-(xt - 0.2 * TT), xt - 0.2 * TT - 250):     # right saddle clear of the boot
        s, a = saddle(x_s, Rc, ZA)
        saddles = s if saddles is None else saddles + s
        anchors += a
    plate_c = (-300, -(Rc + 40), ZA)
    plate_bracket = Pos(-300, -(Rc + 18), ZA) * Box(200, 40, 12)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("shell", body, "paint_cladding", angular_tol=0.18, linear_tol=0.5),
        AssetPart("saddles", saddles, "paint_white", angular_tol=0.25, linear_tol=0.5, zone="paint_support"),
        AssetPart("manway_cover", mw_cover, "paint_cladding", angular_tol=0.2, linear_tol=0.4),
        AssetPart("bolting", Compound(children=bolts + mw_bolts + anchors), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=bolts_lo + mw_bolts_lo + anchors)),
        AssetPart("tag_plate", Compound(children=[tag_plate(plate_c, 380, 150)]), "steel_stainless",
                  zone="tag_plate", texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
        AssetPart("tag_bracket", plate_bracket, "steel_galvanized", angular_tol=0.5),
    ]
    meta = {"type": "vessel", "subtype": "horizontal_drum", "nps": nps, "id_mm": ID, "tt_mm": TT,
            "insulation_mm": INSUL, "boot_id_mm": BOOT_ID, "ports_nps": {d["name"]: d["nps"] for d in defs},
            "heads": "2:1 ellipsoidal", "supports": "2 saddles", "origin": "floor, below the drum centre",
            "manway": "NPS 20 Class 150 on the left head (assumption, to verify)",
            "tag_plate": {"part": "tag_plate", "texture_replaceable": True},
            "detail_view": {"target_mm": [BOOT_X, 0, round(z_boot_bot + 300, 1)], "distance_mm": 2800,
                            "direction": [0.6, -1.0, 0.25]},
            "assumptions": "Sizes, nozzle layout, insulation thickness and boot are nominal."}
    rows = []
    nozzle_checks(rows, body, defs)
    check(rows, "head depth = R/2 (2:1, over cladding)", hc, right.bounding_box().max.X - xt, 0.5, "ASME VIII (2:1)")
    check(rows, "two saddles, each one connected solid", 2, len(saddles.solids()), 0, "geometry")
    check(rows, "saddles stand on the floor (min z)", 0.0, saddles.bounding_box().min.Z, 0.01, "geometry")
    check(rows, "drain nozzle above the floor (z > 150)", 1, int(defs[4]["face"][2] - 100 > 150), 0, "geometry")
    connected_check(rows, "shell + heads + boot + nozzles", body)
    return Asset("vessel_drum", parts, ports, meta), rows
