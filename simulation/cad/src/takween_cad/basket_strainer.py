"""Simplex basket strainer, flanged ASME B16.5 Class 150 RF, inline (in/out on the pipe axis).

Vertical basket chamber with dished bottom + drain plug, bolted top cover with lifting
eye and vent plug, differential-pressure taps on both nozzles. Face-to-face and chamber
size are typical catalogue values (assumption). Axes as for valves (X = flow).
"""
from __future__ import annotations

import math

from build123d import Box, Compound, Cylinder, Pos, Rot

from . import sizes
from .common import Asset, AssetPart, Port, check, hex_nut, stud
from .valve_family import flanged_body, inline_checks, joint, bolting_parts, ring_bolts
from .vessels import head_2to1

FACE_TO_FACE = {"6": 22.0 * 25.4}     # in -> mm, assumption (typical 6" Class 150 simplex)


def build(nps=6) -> tuple[Asset, list]:
    D = sizes.pipe(nps)["id"]
    L = FACE_TO_FACE.get(sizes.nps_key(nps), 3.6 * D)
    Rc = 1.05 * D                                        # chamber radius
    z_bot, z_top = -1.35 * D, 1.15 * D
    chamber = Pos(0, 0, (z_bot + z_top) / 2) * Cylinder(Rc, z_top - z_bot)
    chamber += head_2to1(Rc, z_bot, False)
    chamber += Pos(0, 0, z_top - 0.06 * D) * Cylinder(Rc + 0.25 * D, 0.12 * D)   # cover flange (body half)
    chamber += Pos(0, 0, z_bot - Rc / 2 - 0.06 * D) * Cylinder(0.16 * D, 0.14 * D)   # drain boss
    body = flanged_body(nps, L, chamber)
    cover = Pos(0, 0, z_top + 0.06 * D) * Cylinder(Rc + 0.25 * D, 0.12 * D)
    cover += Pos(0, 0, z_top + 0.12 * D) * head_2to1(0.85 * Rc, 0, True)          # domed cover
    eye = Pos(0, 0, z_top + 0.12 * D + 0.425 * Rc + 0.06 * D) * Rot(90, 0, 0) * (Cylinder(0.10 * D, 0.04 * D) -
                                                                              Cylinder(0.05 * D, 0.06 * D))
    plugs = Pos(0.45 * Rc, 0, z_top + 0.12 * D + 0.30 * Rc) * Cylinder(0.05 * D, 0.10 * D)    # vent plug
    plugs += Pos(0, 0, z_bot - Rc / 2 - 0.16 * D) * Rot(0, 0, 30) * hex_nut(0.18 * D, 0.08 * D, 0.1 * D, True)
    taps = Compound(children=[Pos(s * 0.36 * L, -sizes.flange(nps)["x_hub_dia"] / 2 - 0.05 * D, 0) * Rot(90, 0, 0) *
                              Cylinder(0.045 * D, 0.12 * D) for s in (-1, 1)])              # DP gauge taps
    cb, cb_lo = ring_bolts(12, Rc + 0.15 * D, (0, 0, z_top), "z", 0.10 * D, 0.24 * D)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", body, "cast_valve_grey", angular_tol=0.2, linear_tol=0.3),
             AssetPart("cover", cover, "cast_valve_grey", angular_tol=0.2, linear_tol=0.3),
             AssetPart("hardware", Compound(children=[eye, plugs, taps]), "steel_machined", angular_tol=0.4),
             bolting_parts("bolting_flanges", fb, fb_lo), bolting_parts("bolting_cover", cb, cb_lo)]
    ports = [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]
    meta = {"type": "strainer", "subtype": "basket_simplex", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 1), "flow_direction": "+X",
            "detail_view": {"target_mm": [0, 0, round(z_top, 1)], "distance_mm": round(4 * D, 1),
                            "direction": [0.8, -1.0, 0.6]},
            "assumptions": "Face-to-face (22 in) and chamber size from typical catalogues."}
    rows = inline_checks(nps, body, L, fb, "catalogue (assumption)")
    bb = body.bounding_box()
    check(rows, "chamber below the pipe (drain clearance > 0)", 1, int(bb.min.Z < -D), 0, "geometry")
    return Asset(f"basket_strainer_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
