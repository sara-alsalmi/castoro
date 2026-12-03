"""Flanged swing check valve, ASME B16.10 face-to-face, B16.5 Class 150 RF ends.

Body: long elliptical chamber with a bolted top cover, hinge-pin plugs on the
sides and a cast flow arrow (+X = flow direction) on a pad on both sides.
Body/cover shapes are proportional to the bore D (assumption).
"""
from __future__ import annotations

import math

from build123d import Box, Compound, Cylinder, Ellipse, Polygon, Pos, Rot, Solid, extrude, loft

from . import sizes
from .common import (
    Asset, AssetPart, Port, bolting_checks, check, flange_checks, flanged_tube, hex_nut, joint_bolting, stud,
)


def proportions(nps) -> dict:
    D = sizes.pipe(nps)["id"]
    p = {"D": D, "tube_r": sizes.flange(nps)["x_hub_dia"] / 2}
    p["ax"], p["ay"] = 0.74 * D, 0.66 * D          # chamber ellipse
    p["z_bot"], p["z_cf"] = -0.45 * D, 0.62 * D    # chamber bottom, cover joint plane
    p["cf_t"] = max(0.12 * D, 8.0)                  # each half of the cover flange
    p["cf_ax"], p["cf_ay"] = p["ax"] + 0.12 * D, p["ay"] + 0.12 * D
    p["bb_d"] = min(max(0.10 * D, 12.0), 22.0)
    return p


def arrow_profile(length: float, width: float) -> Polygon:
    """Flow arrow pointing +X, centred at the origin (in the XY plane)."""
    h, s = 0.35 * length, width / 2
    pts = [(-length / 2, -s), (length / 2 - h, -s), (length / 2 - h, -2.2 * s), (length / 2, 0),
           (length / 2 - h, 2.2 * s), (length / 2 - h, s), (-length / 2, s)]
    return Polygon(*pts, align=None)


def body(nps, p) -> Solid:
    D = p["D"]
    L = sizes.face_to_face(nps, "check_swing")
    shell = flanged_tube(nps, L, p["tube_r"], 0.12 * D)
    h = p["z_cf"] - p["z_bot"]
    chamber = Pos(0, 0, p["z_bot"]) * extrude(Ellipse(p["ax"], p["ay"]), h)
    try:
        from build123d import Axis, fillet
        chamber = fillet(chamber.edges().group_by(Axis.Z)[0], 0.2 * D)
    except Exception:
        pass
    flange_half = Pos(0, 0, p["z_cf"] - p["cf_t"]) * extrude(Ellipse(p["cf_ax"], p["cf_ay"]), p["cf_t"])
    shell = shell + chamber + flange_half
    # hinge-pin bosses (both sides, upstream end, near the top)
    xb, zb = -0.45 * D, 0.30 * D
    y_wall = p["ay"] * math.sqrt(max(1 - (xb / p["ax"]) ** 2, 0.05))
    for s in (1, -1):
        shell += Pos(xb, s * (y_wall / 2 + 0.03 * D), zb) * Rot(90, 0, 0) * Cylinder(0.11 * D, y_wall + 0.06 * D)
    # cast pads with raised flow arrows on both sides
    for s in (1, -1):
        y_pad = p["ay"] + 0.02 * D
        pad = Pos(0, s * y_pad / 2, -0.02 * D) * Box(0.95 * D, y_pad, 0.34 * D)
        arrow = extrude(arrow_profile(0.75 * D, 0.10 * D), 0.035 * D)
        arrow = Pos(0, s * y_pad, -0.02 * D) * Rot(-s * 90, 0, 0) * arrow
        shell += pad + arrow
    shell -= Rot(0, 90, 0) * Cylinder(D / 2, L * 2)
    cavity = Pos(0, 0, p["z_bot"] + 0.1 * D) * extrude(Ellipse(p["ax"] - 0.08 * D, p["ay"] - 0.08 * D), h)
    return shell - cavity


def cover(p) -> Solid:
    D, z0 = p["D"], p["z_cf"]
    plate = Pos(0, 0, z0) * extrude(Ellipse(p["cf_ax"], p["cf_ay"]), p["cf_t"])
    z1 = z0 + p["cf_t"]
    dome = loft([Pos(0, 0, z1) * Ellipse(p["cf_ax"] - 0.1 * D, p["cf_ay"] - 0.1 * D),
                 Pos(0, 0, z1 + 0.10 * D) * Ellipse(0.62 * p["ax"], 0.62 * p["ay"])])
    lug = Pos(0, 0, z1 + 0.10 * D + 0.04 * D) * Box(0.08 * D, 0.30 * D, 0.08 * D)  # lifting lug
    lug -= Pos(0, 0, z1 + 0.10 * D + 0.05 * D) * Rot(0, 90, 0) * Cylinder(0.022 * D, 0.2 * D)
    return plate + dome + lug


def cover_bolting(p, low=False) -> list[Solid]:
    D, d = p["D"], p["bb_d"]
    ax, ay = p["cf_ax"] - 0.075 * D, p["cf_ay"] - 0.075 * D
    af, nut_h = 1.5 * d + 3.2, 0.95 * d
    length = 2 * p["cf_t"] + 2 * nut_h + 0.5 * d
    out = []
    for k in range(10):
        a = math.radians(18 + 36 * k)
        x, y = ax * math.cos(a), ay * math.sin(a)
        out.append(Pos(x, y, p["z_cf"]) * stud(d, length))
        out.append(Pos(x, y, p["z_cf"] + p["cf_t"] + nut_h / 2) * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
        out.append(Pos(x, y, p["z_cf"] - p["cf_t"] - nut_h / 2) * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
    return out


def build(nps=6) -> tuple[Asset, list]:
    p = proportions(nps)
    D = p["D"]
    L = sizes.face_to_face(nps, "check_swing")
    b = body(nps, p)
    cv = cover(p)
    fb = joint_bolting(nps, L / 2, +1) + joint_bolting(nps, -L / 2, -1)
    fb_lo = joint_bolting(nps, L / 2, +1, low=True) + joint_bolting(nps, -L / 2, -1, low=True)
    cb, cb_lo = cover_bolting(p), cover_bolting(p, low=True)
    parts = [
        AssetPart("body", b, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
        AssetPart("cover", cv, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
        AssetPart("bolting_flanges", Compound(children=fb), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                  low_shape=Compound(children=fb_lo)),
        AssetPart("bolting_cover", Compound(children=cb), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                  low_shape=Compound(children=cb_lo)),
    ]
    ports = [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]
    meta = {
        "type": "valve", "subtype": "check", "nps": nps, "rating": "ASME Class 150 RF",
        "face_to_face_mm": round(L, 2), "flow_direction": "+X (port_in -> port_out, cast arrow)",
        "detail_view": {"target_mm": [0, round(p["ay"], 1), 0], "distance_mm": round(3.2 * D, 1),
                        "direction": [0.5, 1.0, 0.35]},
        "assumptions": "Body/cover proportions scaled from the bore (not standardised).",
        "joint_bolting": "Studs and both nuts of each end joint included.",
    }
    rows = []
    bb = b.bounding_box()
    check(rows, "face-to-face (B16.10 swing check)", L, bb.max.X - bb.min.X, 0.1, "B16.10")
    bore = sizes.pipe(nps)["id"]
    flange_checks(rows, "inlet", b, (-L / 2, 0, 0), (-1, 0, 0), nps, bore)
    flange_checks(rows, "outlet", b, (L / 2, 0, 0), (1, 0, 0), nps, bore)
    bolting_checks(rows, "joint", fb, nps, 2)
    name = f"check_valve_nps{sizes.nps_key(nps).replace('.', 'p')}"
    return Asset(name, parts, ports, meta), rows
