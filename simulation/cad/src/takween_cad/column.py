"""Distillation column / tower on a skirt: 2:1 heads, process nozzles on the 0 deg side,
two manways at 180 deg with ring platforms, caged ladder to a top platform over the head.

Nominal ID 1200 x 12000 T/T, skirt 2500 mm (assumption). Origin on the floor at the axis.
Ladder, cage and platforms keep >= 100 mm from every nozzle and manway (checked).
Ports: port_feed, port_reflux, port_reboiler_return (NPS 6/4/6, 0 deg), port_overhead (top, NPS 6),
port_bottoms (NPS 6, bottom head), port_level_low / port_level_high (NPS 2, 30 deg).
"""
from __future__ import annotations

import math
from pathlib import Path

from build123d import Box, Compound, Cylinder, Pos, Rot

from .common import Asset, AssetPart, check, check_min, hex_nut, nozzle_bolting, stud
from .printed import tag_plate_png
from .vessels import (
    MIN_ACCESS_GAP, cage_checks, clearance_checks, connected_check, head_2to1, head_platform, ladder_at, ladder_cage,
    manway,
    nozzle_checks, nozzle_set, ring_platform, tag_plate,
)

OUT = Path(__file__).resolve().parents[2] / "out" / "column"
ID, TT, WALL, SKIRT = 1200.0, 12000.0, 12.0, 2500.0
LADDER_AZ = 225.0             # between the manways (180) and away from the nozzles (0 / 30)
MANWAY_AZ = 180.0


def radial(az_deg: float, r: float, z: float) -> tuple:
    a = math.radians(az_deg)
    return (r * math.cos(a), r * math.sin(a), z)


def skirt(R: float) -> tuple:
    """Cylindrical skirt with access opening, vent holes, base ring and anchor chairs."""
    sk = Pos(0, 0, SKIRT / 2) * (Cylinder(R, SKIRT) - Cylinder(R - 14, SKIRT + 2))
    sk -= Pos(0, -R, 900) * Rot(90, 0, 0) * Cylinder(250, 200)         # access opening (front)
    for k in range(4):                                    # vent holes near the top
        a = 45 + 90 * k
        sk -= Pos(*radial(a, R, SKIRT - 200)) * Rot(0, 0, a) * Rot(0, 90, 0) * Cylinder(40, 60)
    base = Pos(0, 0, 15) * (Cylinder(R + 120, 30) - Cylinder(R - 100, 32))
    chairs, anchors = [], []
    for k in range(8):
        a = 22.5 + 45 * k
        chairs.append(Pos(*radial(a, R + 60, 110)) * Rot(0, 0, a) * Box(120, 140, 160))
        anchors += [Pos(*radial(a, R + 80, 230)) * stud(30, 120), Pos(*radial(a, R + 80, 205)) * hex_nut(50, 30, 30, True)]
    return sk + base + Compound(children=chairs), anchors


def build(nps=6) -> tuple[Asset, list]:
    R = ID / 2 + WALL
    h = R / 2
    z_btl, z_ttl = SKIRT, SKIRT + TT
    shell = Pos(0, 0, (z_btl + z_ttl) / 2) * Cylinder(R, TT)
    body = shell + head_2to1(R, z_ttl, True) + head_2to1(R, z_btl, False)
    defs = [
        {"name": "port_overhead", "nps": nps, "out": (0, 0, 1), "neck": 280, "face": (0, 0, z_ttl + h + 250)},
        {"name": "port_reflux", "nps": 4, "out": (1, 0, 0), "neck": 300, "face": (R + 250, 0, z_ttl - 700)},
        {"name": "port_feed", "nps": nps, "out": (1, 0, 0), "neck": 300, "face": (R + 250, 0, z_btl + 6000)},
        {"name": "port_reboiler_return", "nps": nps, "out": (1, 0, 0), "neck": 300, "face": (R + 250, 0, z_btl + 900)},
        {"name": "port_bottoms", "nps": nps, "out": (1, 0, 0), "neck": 300, "face": (R + 250, 0, z_btl + 250)},
    ]
    for name, z in (("port_level_low", z_btl + 500), ("port_level_high", z_btl + 1700)):
        x, y, _ = radial(30, R + 220, z)
        defs.append({"name": name, "nps": 2, "out": None, "neck": 240, "face": (x, y, z), "az": 30})
    noz, ports, bolts, bolts_lo = [], [], [], []
    straight = [d for d in defs if d["out"] is not None]
    s_noz, s_ports, s_b, s_bl = nozzle_set(straight)
    noz += s_noz; ports += s_ports; bolts += s_b; bolts_lo += s_bl
    from .vessels import nozzle as make_nozzle
    from .common import Port
    for d in defs:                                        # 30 deg level nozzles: built on +X then rotated
        if d["out"] is None:
            base = {**d, "out": (1, 0, 0), "face": (R + 220, 0, d["face"][2])}
            n_ = Rot(0, 0, d["az"]) * make_nozzle(base["nps"], base["face"], base["out"], base["neck"])
            noz.append(n_)
            a = math.radians(d["az"])
            d["out"] = (math.cos(a), math.sin(a), 0)
            ports.append(Port(d["name"], list(d["face"]), list(d["out"])))
            bolts += [Rot(0, 0, d["az"]) * b for b in nozzle_bolting(2, base["face"], base["out"])]
            bolts_lo += [Rot(0, 0, d["az"]) * b for b in nozzle_bolting(2, base["face"], base["out"], True)]
    for n_ in noz:
        body += n_
    # manways at 180 deg (lower and upper), platforms just below them
    mws, mw_covers, mw_bolts, mw_bolts_lo, keep_mw = [], [], [], [], {}
    for i, z_m in enumerate((z_btl + 1400, z_btl + 8200)):
        face = radial(MANWAY_AZ, R + 300, z_m)
        mb, mc, mbl = manway(face, (-1, 0, 0), 330)
        _, _, mbl_lo = manway(face, (-1, 0, 0), 330, low=True)
        body += mb
        mw_covers.append(mc)
        mw_bolts += mbl
        mw_bolts_lo += mbl_lo
        keep_mw[f"manway_{i + 1}"] = mb + mc + Compound(children=mbl)
    # keep-outs: each nozzle with its joint bolting, and each manway (noz is in `ordered` order)
    ordered = straight + [d for d in defs if d.get("az")]
    keepouts = {}
    for i, d in enumerate(ordered):
        if d.get("az"):
            nb = [Rot(0, 0, d["az"]) * b for b in nozzle_bolting(2, (R + 220, 0, d["face"][2]), (1, 0, 0))]
        else:
            nb = nozzle_bolting(d["nps"], d["face"], d["out"])
        keepouts[d["name"]] = noz[i] + Compound(children=nb)
    keepouts.update(keep_mw)
    # access: caged ladder at 225 deg; ring platforms 140..217 deg below each manway (open end
    # next to the ladder), top platform over the head
    d_lad = R + 250                                       # ladder 250 mm off the shell
    plat_z = [z_btl + 1400 - 1000, z_btl + 8200 - 1000]
    platforms = [ring_platform(R + 60, R + 1190, 140, 217, z, open_end=True) for z in plat_z]
    z_top_plat = z_ttl + h + 60
    head_z = lambda rho: z_ttl + h * math.sqrt(1 - (rho / R) ** 2) if rho < R else None
    r_in = 200.0
    while True:
        top_plat = head_platform(LADDER_AZ, r_in, d_lad + 40, z_top_plat, head_z, width=1000)
        if min(top_plat.distance_to(s) for s in keepouts.values()) >= MIN_ACCESS_GAP or r_in > 0.85 * R:
            break
        r_in += 20.0
    lad = ladder_at(LADDER_AZ, d_lad, 0, z_top_plat + 1100, R,
                    [z_btl + 300 + 1800 * k for k in range(int((z_ttl - z_btl) / 1800) + 1)])
    landings = [(z - 300, z + 2100) for z in plat_z] + [(z_top_plat - 300, z_top_plat + 1100)]
    cage, hoops = ladder_cage(LADDER_AZ, d_lad, 0, z_top_plat + 1000, skip=landings)   # open at each landing
    access = Compound(children=[lad, cage])
    sk, anchors = skirt(R)
    plate_c = (0, -(R + 40), z_btl + 300)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("shell", body, "paint_white", angular_tol=0.18, linear_tol=0.6),
        AssetPart("skirt", sk, "paint_white", angular_tol=0.25, linear_tol=0.5, zone="paint_support"),
        AssetPart("manway_covers", Compound(children=mw_covers), "paint_white", angular_tol=0.2, linear_tol=0.4),
        AssetPart("ladder", access, "steel_galvanized", angular_tol=0.5, linear_tol=0.6),
        AssetPart("platforms", Compound(children=platforms + [top_plat]), "steel_galvanized", angular_tol=0.4,
                  linear_tol=0.6),
        AssetPart("bolting", Compound(children=bolts + mw_bolts + anchors), "steel_bolting", angular_tol=0.75,
                  linear_tol=0.6, low_shape=Compound(children=bolts_lo + mw_bolts_lo + anchors)),
        AssetPart("tag_plate", Compound(children=[tag_plate(plate_c, 380, 150)]), "steel_stainless",
                  zone="tag_plate", texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
    ]
    meta = {"type": "column", "subtype": "tray_column", "nps": nps, "id_mm": ID, "tt_mm": TT, "skirt_mm": SKIRT,
            "ports_nps": {d["name"]: d["nps"] for d in defs}, "heads": "2:1 ellipsoidal",
            "access": "caged ladder at 225 deg, platforms at both manways, top platform",
            "origin": "floor, column axis", "manway": "2 x NPS 20 Class 150 at 180 deg (assumption)",
            "tag_plate": {"part": "tag_plate", "texture_replaceable": True},
            "detail_view": {"target_mm": [-R, 0, plat_z[1] + 800], "distance_mm": 4200, "direction": [-0.6, -1.0, 0.2]},
            "assumptions": "Size, nozzle elevations and platform layout are nominal."}
    rows = []
    nozzle_checks(rows, body, [d for d in defs if not d.get("az")])
    check(rows, "top head depth = R/2 (2:1 ellipsoidal)", h, head_2to1(R, 0, True).bounding_box().max.Z, 0.5,
          "ASME VIII (2:1)")
    check(rows, "skirt height (nominal)", SKIRT, z_btl, 0.5, "assumption")
    connected_check(rows, "shell + heads + nozzles + manways", body)
    clearance_checks(rows, "ladder + cage", access, keepouts)
    cage_checks(rows, lad, hoops, d_lad)
    for i, p in enumerate(platforms):
        clearance_checks(rows, f"platform {i + 1}", p, keepouts)
    clearance_checks(rows, "top platform", top_plat, keepouts)
    gap_top = top_plat.distance_to(keepouts["port_overhead"])
    check_min(rows, "top platform reaches overhead nozzle (gap <= 400)", -400, -gap_top, "access rule")
    return Asset("column", parts, ports, meta), rows
