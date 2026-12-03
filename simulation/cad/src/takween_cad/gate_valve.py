"""Flanged OS&Y gate valve (rising stem), ASME B16.10 face-to-face, B16.5 Class 150 ends.

Standard dimensions come from asme_sizes.json. Everything else (body shape,
bonnet, yoke, handwheel) is proportional to the bore D: an ASSUMPTION tuned to
look like a typical cast-steel 150# gate valve (6": ~0.95 m tall when open,
14" handwheel). Modelled OPEN: the stem is raised by one stroke (= D).
"""
from __future__ import annotations

import math

from build123d import (
    Axis, Circle, Compound, Cylinder, Part, Ellipse, GeomType, Plane, Polyline, Pos, Rectangle, Rot, Solid,
    extrude, fillet, loft, make_face, revolve,
)

from . import sizes
from .common import (
    Asset, AssetPart, Port, check, circle_edges, flange_disc, hex_nut, joint_bolting, stud,
)


def proportions(nps) -> dict:
    """Non-standard dimensions in mm (assumption), scaled from the bore."""
    D = sizes.pipe(nps)["id"]
    f = sizes.flange(nps)
    p = {"D": D}
    p["tube_r"] = f["x_hub_dia"] / 2                 # flow tube = flange hub diameter
    p["ch_ax"], p["ch_ay"] = 0.55 * D, 0.80 * D        # wedge chamber (ellipse) semi-axes
    p["ch_bottom"] = -0.55 * D
    p["z_bf"] = 0.78 * D                               # body/bonnet flange joint plane
    p["bf_t"] = max(0.13 * D, 10)                      # each half of the bonnet flange
    p["bf_ax"], p["bf_ay"] = p["ch_ax"] + 0.17 * D, p["ch_ay"] + 0.17 * D
    p["bb_d"] = min(max(0.10 * D, 12.0), 22.0)          # bonnet bolt diameter
    p["dome_h"], p["dome_r"] = 0.55 * D, 0.33 * D
    p["sbox_r"], p["sbox_h"] = 0.26 * D, 0.45 * D        # stuffing box
    p["gland_t"] = 0.10 * D
    p["stem_d"] = 0.20 * D
    p["pitch"] = max(0.033 * D, 3.0)
    p["leg_w"], p["leg_t"] = 0.18 * D, 0.11 * D
    p["yoke_h"] = 1.75 * D                              # bonnet flange top -> yoke head centre
    p["boss_r"], p["boss_h"] = 0.36 * D, 0.30 * D
    p["wheel_d"] = 2.3 * D                              # 6": 356 mm (14 in)
    p["rim_r"] = 0.075 * D
    p["spoke_r"] = 0.045 * D
    p["hub_r"], p["hub_h"] = 0.20 * D, 0.25 * D
    p["stroke"] = D
    return p


def safe_fillet(shape, edges, r):
    try:
        return fillet(edges, r)
    except Exception:  # OCC fillets can fail on complex booleans; keep the sharp edge
        return shape


def body(nps, p) -> Solid:
    f = sizes.flange(nps)
    L = sizes.face_to_face(nps, "gate")
    D = p["D"]
    x_back = L / 2 - f["rf_height"] - f["tf_thickness"]
    # flow tube with a short hub cone behind each flange
    tube = Rot(0, 90, 0) * Cylinder(p["tube_r"], 2 * x_back)
    cone = Solid.make_cone(p["tube_r"] + 0.08 * D, p["tube_r"], 0.14 * D)  # wide end at z=0
    tube += Pos(x_back, 0, 0) * Rot(0, -90, 0) * cone   # narrows towards the centre
    tube += Pos(-x_back, 0, 0) * Rot(0, 90, 0) * cone
    # wedge chamber: vertical elliptical shell, rounded bottom
    ch_h = p["z_bf"] - p["ch_bottom"]
    chamber = Pos(0, 0, p["ch_bottom"]) * extrude(Ellipse(p["ch_ax"], p["ch_ay"]), ch_h)
    chamber = safe_fillet(chamber, chamber.edges().group_by(Axis.Z)[0], 0.18 * D)
    flange_half = Pos(0, 0, p["z_bf"] - p["bf_t"]) * extrude(Ellipse(p["bf_ax"], p["bf_ay"]), p["bf_t"])
    shell = chamber + tube + flange_half
    # end flanges, raised face pointing outwards
    right = Pos(L / 2, 0, 0) * Rot(0, 90, 0) * flange_disc(nps, D)
    left = Pos(-L / 2, 0, 0) * Rot(0, -90, 0) * flange_disc(nps, D)
    shell = shell + right + left
    # bore and chamber cavity
    shell -= Rot(0, 90, 0) * Cylinder(D / 2, L * 2)
    cavity = Pos(0, 0, p["ch_bottom"] + 0.12 * D) * extrude(
        Ellipse(p["ch_ax"] - 0.08 * D, p["ch_ay"] - 0.08 * D), ch_h)
    return shell - cavity


def bonnet(p) -> Solid:
    D, z0 = p["D"], p["z_bf"]
    flange_top = Pos(0, 0, z0) * extrude(Ellipse(p["bf_ax"], p["bf_ay"]), p["bf_t"])
    z1 = z0 + p["bf_t"]
    dome = loft([Pos(0, 0, z1) * Ellipse(p["ch_ax"], p["ch_ay"] * 0.92),
                 Pos(0, 0, z1 + p["dome_h"]) * Ellipse(p["dome_r"], p["dome_r"])])
    z2 = z1 + p["dome_h"]
    sbox = Pos(0, 0, z2 + p["sbox_h"] / 2) * Cylinder(p["sbox_r"], p["sbox_h"])
    part = flange_top + dome + sbox
    part = safe_fillet(part, part.edges().filter_by(GeomType.CIRCLE).group_by(Axis.Z)[-1], 0.03 * D)
    # gland flange with two stud lugs
    z3 = z2 + p["sbox_h"]
    gland = Pos(0, 0, z3) * extrude(Ellipse(0.58 * D, 0.30 * D), p["gland_t"])  # lugs along X
    gland += Pos(0, 0, z3 + p["gland_t"]) * extrude(Ellipse(0.22 * D, 0.22 * D), 0.06 * D)
    part += gland
    return part - Cylinder(p["stem_d"] / 2 + 1.0, 10 * D)


def bonnet_top(p) -> float:
    return p["z_bf"] + p["bf_t"] + p["dome_h"] + p["sbox_h"] + p["gland_t"] + 0.06 * p["D"]


def yoke(p) -> tuple[Solid, float]:
    """Two legs from the bonnet flange to a boss carrying the yoke nut."""
    D = p["D"]
    z_base = p["z_bf"] + p["bf_t"]
    z_head = z_base + p["yoke_h"]
    legs = None
    for s in (1, -1):
        bottom = Pos(0, s * 0.78 * D, z_base) * Rectangle(p["leg_w"], p["leg_t"] * 1.3)
        top = Pos(0, s * 0.42 * D, z_head) * Rectangle(p["leg_w"] * 0.8, p["leg_t"])
        leg = loft([bottom, top], ruled=True)
        legs = leg if legs is None else legs + leg
    foot = Pos(0, 0, z_base + 0.03 * D) * extrude(Ellipse(0.16 * D, 0.86 * D), 0.06 * D) - \
        Pos(0, 0, z_base) * Cylinder(p["sbox_r"] * 1.6, D)  # ring the legs stand on
    boss = Pos(0, 0, z_head) * Cylinder(p["boss_r"], p["boss_h"])
    bar = Pos(0, 0, z_head) * extrude(Rectangle(p["leg_w"] * 0.8, 0.96 * D), p["boss_h"] * 0.5, both=True)
    part = legs + boss + bar + foot
    part = safe_fillet(part, part.edges().filter_by(GeomType.CIRCLE).group_by(Axis.Z)[-1], 0.03 * D)
    part -= Cylinder(p["stem_d"] / 2 + 2.0, 20 * D)
    return part, z_head + p["boss_h"] / 2


def yoke_nut(p, z_boss_top) -> tuple[Solid, float]:
    D = p["D"]
    h = 0.14 * D
    nut = Pos(0, 0, z_boss_top + h / 2) * Cylinder(0.22 * D, h)
    return nut - Cylinder(p["stem_d"] / 2, 10 * D), z_boss_top + h


def handwheel(p, z_seat) -> tuple[Compound, Solid, float]:
    """Dished 5-spoke handwheel: hub on the yoke nut, rim slightly lower."""
    D = p["D"]
    z_hub = z_seat + p["hub_h"] / 2
    z_rim = z_hub - 0.12 * D
    R = p["wheel_d"] / 2 - p["rim_r"]
    hub = Pos(0, 0, z_hub) * Cylinder(p["hub_r"], p["hub_h"])
    hub = safe_fillet(hub, hub.edges(), 0.03 * D)
    # rim = four UNFUSED 90-degree quarters: a full (or fused) toroidal face
    # gets skipped by the OCC mesher ("null triangulation")
    ring = Plane.XZ * Pos(R, 0) * Circle(p["rim_r"])
    quarter = revolve(ring, Axis.Z, 90)
    rim = [Pos(0, 0, z_rim) * Rot(0, 0, 90 * k) * quarter for k in range(4)]
    spokes = []
    for i in range(5):
        a = math.radians(90 + i * 72)
        start = (p["hub_r"] * 0.6 * math.cos(a), p["hub_r"] * 0.6 * math.sin(a), z_hub)
        end = (R * math.cos(a), R * math.sin(a), z_rim)
        v = [e - s for s, e in zip(start, end)]
        length = math.sqrt(sum(c * c for c in v))
        spokes.append(Solid.make_cylinder(p["spoke_r"], length, Plane(origin=start, z_dir=v)))
    lock = Pos(0, 0, z_seat + p["hub_h"] + 0.06 * D) * hex_nut(0.42 * D, 0.12 * D, p["stem_d"])
    # OCC booleans between the toroidal rim and the spokes drop the rim, so the
    # wheel is a compound of touching solids (fine for meshes and STEP).
    hub = hub - Cylinder(p["stem_d"] / 2, 10 * D)
    wheel = Compound(children=[hub, *rim, *spokes])
    lock = lock - Cylinder(p["stem_d"] / 2, 10 * D)
    return wheel, lock, z_seat + p["hub_h"] + 0.12 * D


def threaded_stem(p, z_bottom, z_thread, z_top) -> Solid:
    """Rising stem: plain packing section, then a V-profile thread (axisymmetric rings)."""
    r = p["stem_d"] / 2
    depth, pitch = 0.07 * p["stem_d"], p["pitch"]
    pts = [(0, z_bottom), (r, z_bottom), (r, z_thread)]
    z = z_thread
    while z + pitch < z_top - 2:
        pts += [(r - depth, z + pitch / 2), (r, z + pitch)]
        z += pitch
    pts += [(r, z_top - 1.5), (r - 1.5, z_top), (0, z_top)]
    profile = make_face(Polyline(*pts, close=True).moved(Plane.XZ.location))
    return revolve(profile, Axis.Z)


def bonnet_bolting(p, low: bool = False) -> list[Solid]:
    """Studs + nuts around the oval bonnet flange, skipping the yoke legs."""
    D, d = p["D"], p["bb_d"]
    ax, ay = p["bf_ax"] - 0.085 * D, p["bf_ay"] - 0.085 * D
    angles = [15 + 30 * k for k in range(12)]
    angles = [a for a in angles if min(abs(a - 90), abs(a - 270)) > 25]
    af, nut_h = 1.5 * d + 3.2, 0.95 * d
    z_bot = p["z_bf"] - p["bf_t"]
    z_top = p["z_bf"] + p["bf_t"]
    length = 2 * p["bf_t"] + 2 * nut_h + 0.5 * d
    out = []
    for a in angles:
        x, y = ax * math.cos(math.radians(a)), ay * math.sin(math.radians(a))
        out.append(Pos(x, y, p["z_bf"]) * stud(d, length))
        out.append(Pos(x, y, z_top + nut_h / 2) * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
        out.append(Pos(x, y, z_bot - nut_h / 2) * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
    # gland studs + nuts
    z_g = bonnet_top(p) - 0.06 * D
    for s in (1, -1):
        x = s * 0.46 * D
        out.append(Pos(x, 0, z_g - 0.04 * D) * stud(0.6 * d, 0.30 * D))
        out.append(Pos(x, 0, z_g + 0.05 * D) * Rot(0, 0, 30) * hex_nut(0.9 * af, 0.6 * d, 0.6 * d, low))
    return out


def build(nps=6) -> tuple[Asset, list]:
    p = proportions(nps)
    D = p["D"]
    L = sizes.face_to_face(nps, "gate")
    b = body(nps, p)
    bn = bonnet(p)
    yk, z_boss_top = yoke(p)
    yn, z_nut_top = yoke_nut(p, z_boss_top)
    hw, lock, z_wheel_top = handwheel(p, z_nut_top)
    z_top = z_wheel_top + p["stroke"] + 0.15 * D
    st = threaded_stem(p, p["z_bf"] - 0.2 * D, bonnet_top(p) + 0.05 * D, z_top)  # thread starts above the gland
    flange_bolts = joint_bolting(nps, L / 2, +1) + joint_bolting(nps, -L / 2, -1)
    flange_bolts_lo = joint_bolting(nps, L / 2, +1, low=True) + joint_bolting(nps, -L / 2, -1, low=True)
    bonnet_bolts = bonnet_bolting(p)
    bonnet_bolts_lo = bonnet_bolting(p, low=True)

    z_stem0 = p["z_bf"] - 0.2 * D
    plain_stem = Pos(0, 0, (z_stem0 + z_top) / 2) * Cylinder(p["stem_d"] / 2, z_top - z_stem0)
    parts = [
        AssetPart("body", b, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
        AssetPart("bonnet", bn, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
        AssetPart("yoke", yk, "cast_valve_grey", angular_tol=0.35, linear_tol=0.3),
        AssetPart("yoke_nut", yn, "steel_machined", angular_tol=0.4,
                  pivot=[0, 0, z_boss_top], axis=[0, 0, 1]),
        AssetPart("stem", st, "steel_machined", angular_tol=0.4, pivot=[0, 0, p["z_bf"]], axis=[0, 0, 1],
                  low_shape=plain_stem,
                  thread={"pitch_mm": round(p["pitch"], 3), "depth_mm": round(0.07 * p["stem_d"], 3),
                          "z_from_mm": round(bonnet_top(p) + 0.05 * D, 2), "z_to_mm": round(z_top - 2, 2)}),
        AssetPart("handwheel", hw, "paint_ral3000", angular_tol=0.5, linear_tol=0.4,
                  pivot=[0, 0, z_nut_top], axis=[0, 0, 1]),
        AssetPart("lock_nut", lock, "steel_machined", angular_tol=0.5,
                  pivot=[0, 0, z_nut_top], axis=[0, 0, 1]),
        AssetPart("bolting_flanges", Compound(children=flange_bolts), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=flange_bolts_lo)),
        AssetPart("bolting_bonnet", Compound(children=bonnet_bolts), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=bonnet_bolts_lo)),
    ]
    ports = [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]
    meta = {
        "type": "valve", "subtype": "gate", "nps": nps, "rating": "ASME Class 150 RF",
        "face_to_face_mm": round(L, 2), "state_modelled": "open",
        "detail_view": {"target_mm": [0, 0, round(z_nut_top - 0.15 * D, 1)], "distance_mm": round(3.4 * D, 1),
                        "direction": [1.0, -1.1, 0.5]},
        "animation": {
            "handwheel": {"rotate_axis": [0, 0, 1], "turns_full_stroke": round(p["stroke"] / p["pitch"], 1)},
            "yoke_nut": {"rotate_axis": [0, 0, 1], "with": "handwheel"},
            "lock_nut": {"rotate_axis": [0, 0, 1], "with": "handwheel"},
            "stem": {"translate_axis": [0, 0, -1], "stroke_mm": round(p["stroke"], 1), "note": "open -> closed moves the stem down"},
        },
        "assumptions": "Body/bonnet/yoke/handwheel proportions are scaled from the bore (not standardised).",
        "joint_bolting": "Studs and both nuts of each end joint are included (mating WN flange + 3.2 mm gasket assumed).",
    }
    asset = Asset(f"gate_valve_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta)
    return asset, dimension_checks(nps, b, flange_bolts)


def dimension_checks(nps, b, flange_bolts) -> list:
    """Measure the generated geometry and compare with asme_sizes.json."""
    f, bt = sizes.flange(nps), sizes.bolting(nps)
    L = sizes.face_to_face(nps, "gate")
    rows = []
    bb = b.bounding_box()
    check(rows, "face-to-face (B16.10)", L, bb.max.X - bb.min.X, 0.1, "B16.10")
    on_axis = [e for e in b.edges().filter_by(GeomType.CIRCLE)
               if abs(e.arc_center.Y) < 0.01 and abs(e.arc_center.Z) < 0.01 and e.arc_center.X > 0]
    x_rf = max(e.arc_center.X for e in on_axis)
    at_rf = [e.radius for e in on_axis if abs(e.arc_center.X - x_rf) < 0.01]
    big = max(e.radius for e in on_axis)
    x_front = max(e.arc_center.X for e in on_axis if abs(e.radius - big) < 0.01)
    x_back = min(e.arc_center.X for e in on_axis if big - 2.0 <= e.radius <= big and e.arc_center.X < x_front)
    check(rows, "flange OD (B16.5 O)", f["o_outside_dia"], 2 * big, 0.1, "B16.5")
    check(rows, "raised face dia (B16.5 R)", f["r_raised_face_dia"], 2 * max(at_rf), 0.1, "B16.5")
    check(rows, "raised face height", f["rf_height"], x_rf - x_front, 0.05, "B16.5")
    check(rows, "flange thickness tf (excl. RF)", f["tf_thickness"], x_front - x_back, 0.1, "B16.5")
    check(rows, "bore (= pipe ID, STD)", sizes.pipe(nps)["id"], 2 * min(at_rf), 0.1, "B36.10")
    holes = [e for e in b.edges().filter_by(GeomType.CIRCLE)
             if math.hypot(e.arc_center.Y, e.arc_center.Z) > f["o_outside_dia"] * 0.3
             and abs(e.arc_center.X - x_front) < 0.01]
    check(rows, "bolt holes per flange", f["n_bolts"], len(holes), 0, "B16.5")
    if holes:
        check(rows, "bolt hole dia", f["hole_dia"], 2 * holes[0].radius, 0.05, "B16.5")
        check(rows, "bolt circle dia (B16.5 W)", f["w_bolt_circle"],
              2 * math.hypot(holes[0].arc_center.Y, holes[0].arc_center.Z), 0.05, "B16.5")
    def length_x(s):
        bb_ = s.bounding_box()
        return bb_.max.X - bb_.min.X
    studs = [s for s in flange_bolts
             if circle_edges(s, bt["bolt_dia"] / 2) and length_x(s) > 3 * bt["nut_height"]]
    check(rows, "joint studs (2 ends)", 2 * f["n_bolts"], len(studs), 0, "B16.5")
    if studs:
        sb = studs[0].bounding_box()
        check(rows, "stud dia", bt["bolt_dia"], sb.max.Y - sb.min.Y, 0.05, "B16.5")
        check(rows, "stud length", bt["stud_length"], sb.max.X - sb.min.X, 0.1, "B16.5 annex")
    nuts = len(flange_bolts) - len(studs)
    check(rows, "joint nuts (2 per stud)", 4 * f["n_bolts"], nuts, 0, "B18.2.2")
    return rows
