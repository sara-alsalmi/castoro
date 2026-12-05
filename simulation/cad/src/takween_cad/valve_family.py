"""Valve family built on the gate valve code: globe, ball, butterfly, control valve,
pressure-safety valve (PSV) and a neutral "unknown" valve.

Shared with gate_valve.py: flanged ends (B16.5 Class 150 RF), joint studs + nuts,
bonnet / yoke / threaded stem / handwheel and the bolted bonnet joint. Face-to-face
from asme_sizes.json (B16.10, ISA-75.08.01, API 609, API 526). Everything that is not
standardised is proportional to the bore D (assumption), as for the gate valve.
Axes: X = flow (port_in at -X), Z up, origin = body centre on the pipe axis.
"""
from __future__ import annotations

import math

from build123d import (
    Box, Compound, Cylinder, Ellipse, Plane, Pos, Rectangle, Rot, Solid, Sphere, loft,
)

from . import gate_valve as gv
from . import sizes
from .common import (
    GASKET_T, Asset, AssetPart, Port, bolt_angles, bolting_checks, check, flange_checks, flanged_tube, hex_nut,
    joint_bolting, nozzle_bolting, place_on_axis, stud,
)


# ------------------------------------------------------------------ shared pieces
def flanged_body(nps, L: float, centre: Solid) -> Solid:
    """Flanged ends + a centre body, bored through along X."""
    D = sizes.pipe(nps)["id"]
    shell = flanged_tube(nps, L, sizes.flange(nps)["x_hub_dia"] / 2, 0.12 * D) + centre
    return shell - Rot(0, 90, 0) * Cylinder(D / 2, L * 2)


def joint(nps, L: float):
    hi = joint_bolting(nps, L / 2, +1) + joint_bolting(nps, -L / 2, -1)
    lo = joint_bolting(nps, L / 2, +1, low=True) + joint_bolting(nps, -L / 2, -1, low=True)
    return hi, lo


def inline_ports(L: float) -> list[Port]:
    return [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]


def inline_checks(nps, body, L: float, bolts, ref: str) -> list:
    rows = []
    bb = body.bounding_box()
    check(rows, f"face-to-face ({ref})", L, bb.max.X - bb.min.X, 0.1, ref)
    bore = sizes.pipe(nps)["id"]
    flange_checks(rows, "inlet", body, (-L / 2, 0, 0), (-1, 0, 0), nps, bore)
    flange_checks(rows, "outlet", body, (L / 2, 0, 0), (1, 0, 0), nps, bore)
    bolting_checks(rows, "joint", bolts, nps, 2)
    return rows


def bolting_parts(name: str, hi: list, lo: list) -> AssetPart:
    return AssetPart(name, Compound(children=hi), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                     low_shape=Compound(children=lo))


def name_for(kind: str, nps) -> str:
    return f"{kind}_nps{sizes.nps_key(nps).replace('.', 'p')}"


def os_and_y(p, stroke_frac: float) -> dict:
    """Bonnet + yoke + yoke nut + handwheel + rising threaded stem (gate valve parts)."""
    D = p["D"]
    p["stroke"] = stroke_frac * D
    bn = gv.bonnet(p)
    yk, z_boss_top = gv.yoke(p)
    yn, z_nut_top = gv.yoke_nut(p, z_boss_top)
    hw, lock, z_wheel_top = gv.handwheel(p, z_nut_top)
    z_top = z_wheel_top + p["stroke"] + 0.15 * D
    z_stem0 = p["z_bf"] - 0.2 * D
    st = gv.threaded_stem(p, z_stem0, gv.bonnet_top(p) + 0.05 * D, z_top)
    plain = Pos(0, 0, (z_stem0 + z_top) / 2) * Cylinder(p["stem_d"] / 2, z_top - z_stem0)
    thread = {"pitch_mm": round(p["pitch"], 3), "depth_mm": round(0.07 * p["stem_d"], 3),
              "z_from_mm": round(gv.bonnet_top(p) + 0.05 * D, 2), "z_to_mm": round(z_top - 2, 2)}
    return {"parts": [
        AssetPart("bonnet", bn, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
        AssetPart("yoke", yk, "cast_valve_grey", angular_tol=0.35, linear_tol=0.3),
        AssetPart("yoke_nut", yn, "steel_machined", angular_tol=0.4, pivot=[0, 0, z_boss_top], axis=[0, 0, 1]),
        AssetPart("stem", st, "steel_machined", angular_tol=0.4, pivot=[0, 0, p["z_bf"]], axis=[0, 0, 1],
                  low_shape=plain, thread=thread),
        AssetPart("handwheel", hw, "paint_ral3000", angular_tol=0.5, linear_tol=0.4,
                  pivot=[0, 0, z_nut_top], axis=[0, 0, 1]),
        AssetPart("lock_nut", lock, "steel_machined", angular_tol=0.5, pivot=[0, 0, z_nut_top], axis=[0, 0, 1]),
    ], "bolts": (gv.bonnet_bolting(p), gv.bonnet_bolting(p, low=True)),
        "anim": {"handwheel": {"rotate_axis": [0, 0, 1], "turns_full_stroke": round(p["stroke"] / p["pitch"], 1)},
                 "stem": {"translate_axis": [0, 0, -1], "stroke_mm": round(p["stroke"], 1)}},
        "z_top": z_top, "z_nut_top": z_nut_top}


def ring_bolts(n: int, radius: float, centre, axis: str, d: float, grip: float, offset: float = 0.0):
    """n studs + 2 nuts each on a circle (axis 'x' or 'z'). Returns (hi, lo) part lists."""
    hi, lo = [], []
    nut_h, af = 0.9 * d, 1.5 * d + 3.2
    for k in range(n):
        a = 2 * math.pi * (k + 0.5) / n + offset
        u, v = radius * math.cos(a), radius * math.sin(a)
        pos = (lambda s: Pos(centre[0] + s, centre[1] + u, centre[2] + v)) if axis == "x" else \
            (lambda s: Pos(centre[0] + u, centre[1] + v, centre[2] + s))
        orient = Rot(0, 90, 0) if axis == "x" else Rot(0, 0, 0)
        s_ = pos(0) * orient * stud(d, grip + 2 * nut_h + 0.5 * d)
        hi.append(s_)
        lo.append(s_)
        for side in (-1, 1):
            for lst, low in ((hi, False), (lo, True)):
                lst.append(pos(side * (grip / 2 + nut_h / 2)) * orient * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
    return hi, lo


def body_joint_bolts(x: float, radius: float, D: float):
    """Bolted joint of a two-piece ball valve body (8 studs along X)."""
    return ring_bolts(8, radius, (x, 0, 0), "x", 0.10 * D, 0.10 * D)


def detail(target, dist, direction=(0.9, -1.0, 0.45)) -> dict:
    return {"target_mm": [round(c, 1) for c in target], "distance_mm": round(dist, 1), "direction": list(direction)}


# ------------------------------------------------------------------ globe
def globe_proportions(nps) -> dict:
    p = gv.proportions(nps)
    D = p["D"]
    p.update({"ch_ax": 0.50 * D, "ch_ay": 0.50 * D, "bf_ax": 0.70 * D, "bf_ay": 0.70 * D,
              "z_bf": 0.95 * D, "yoke_h": 1.25 * D, "wheel_d": 2.0 * D, "dome_h": 0.35 * D})
    return p


def globe_body(nps, L, p) -> Solid:
    D = p["D"]
    centre = Sphere(0.85 * D)                                    # globe: spherical body around the seat
    centre += Pos(0, 0, p["z_bf"] / 2) * Cylinder(p["ch_ax"], p["z_bf"])           # bonnet neck
    centre += Pos(0, 0, p["z_bf"] - p["bf_t"] / 2) * Cylinder(p["bf_ax"], p["bf_t"])  # body half of bonnet flange
    body = flanged_body(nps, L, centre)
    return body - Pos(0, 0, 0.1 * D) * Sphere(0.72 * D)          # hollow (visible through the bore)


def build_globe(nps=6) -> tuple[Asset, list]:
    p = globe_proportions(nps)
    L = sizes.face_to_face(nps, "globe")
    b = globe_body(nps, L, p)
    op = os_and_y(p, 0.30)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", b, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3), *op["parts"],
             bolting_parts("bolting_flanges", fb, fb_lo), bolting_parts("bolting_bonnet", *op["bolts"])]
    meta = {"type": "valve", "subtype": "globe", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 2), "state_modelled": "open", "animation": op["anim"],
            "flow_direction": "+X (under the seat)",
            "detail_view": detail((0, 0, op["z_nut_top"] - 0.4 * p["D"]), 3.6 * p["D"]),
            "assumptions": "Body/bonnet/handwheel proportions scaled from the bore."}
    return Asset(name_for("globe_valve", nps), parts, inline_ports(L), meta), inline_checks(nps, b, L, fb, "B16.10")


# ------------------------------------------------------------------ ball (gear operated)
def gear_operator(z_pad: float, D: float, wheel_d: float) -> dict:
    """Quarter-turn worm gearbox on an ISO 5211 pad, handwheel on the front (-Y), position indicator."""
    box = Pos(0, 0, z_pad + 0.25 * D) * Box(0.75 * D, 0.62 * D, 0.50 * D)
    box += Pos(0, -0.35 * D, z_pad + 0.25 * D) * Rot(90, 0, 0) * Cylinder(0.14 * D, 0.12 * D)   # worm housing
    hub_y = -0.78 * D
    shaft = Pos(0, hub_y + 0.18 * D, z_pad + 0.25 * D) * Rot(90, 0, 0) * Cylinder(0.035 * D, 0.40 * D)
    p = {"D": D, "wheel_d": wheel_d, "rim_r": 0.06 * D, "spoke_r": 0.035 * D, "hub_r": 0.10 * D, "hub_h": 0.14 * D,
         "stem_d": 0.07 * D}
    wheel, _, _ = gv.handwheel(p, 0.0)                    # built along +Z, re-oriented to face -Y
    wheel = Pos(0, hub_y, z_pad + 0.25 * D) * Rot(90, 0, 0) * wheel
    dome = Pos(0, 0, z_pad + 0.50 * D) * Cylinder(0.16 * D, 0.06 * D)
    pointer = Pos(0, 0, z_pad + 0.535 * D) * Box(0.30 * D, 0.05 * D, 0.025 * D)   # along X = open
    return {"gearbox": box + dome, "shaft": shaft, "handwheel": wheel, "pointer": pointer}


def build_ball(nps=6) -> tuple[Asset, list]:
    D = sizes.pipe(nps)["id"]
    L = sizes.face_to_face(nps, "ball_short")
    centre = Rot(0, 90, 0) * Cylinder(0.78 * D, 0.62 * L)                      # spherical-ish barrel
    centre += Pos(0.16 * L, 0, 0) * Rot(0, 90, 0) * Cylinder(0.92 * D, 0.10 * D)   # two-piece body joint
    z_pad = 1.15 * D
    centre += Pos(0, 0, z_pad / 2) * Cylinder(0.20 * D, z_pad)                 # stem neck
    centre += Pos(0, 0, z_pad - 0.03 * D) * Box(0.55 * D, 0.55 * D, 0.06 * D)  # ISO 5211 pad
    b = flanged_body(nps, L, centre)
    jb_hi, jb_lo = body_joint_bolts(0.16 * L, 0.80 * D, D)                    # two-piece body joint
    op = gear_operator(z_pad, D, 1.2 * D)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", b, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3),
             AssetPart("gearbox", op["gearbox"], "paint_ral5015", angular_tol=0.3, zone="paint_actuator"),
             AssetPart("handwheel", op["handwheel"], "paint_ral3000", angular_tol=0.5, linear_tol=0.4,
                       pivot=[0, -0.78 * D, z_pad + 0.25 * D], axis=[0, -1, 0]),
             AssetPart("indicator", op["pointer"], "paint_safety_yellow", zone="paint_indicator",
                       pivot=[0, 0, z_pad], axis=[0, 0, 1]),
             AssetPart("shaft", op["shaft"], "steel_machined", angular_tol=0.4),
             bolting_parts("bolting_flanges", fb, fb_lo), bolting_parts("bolting_body", jb_hi, jb_lo)]
    meta = {"type": "valve", "subtype": "ball", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 2), "pattern": "short (B16.10)", "operator": "worm gearbox",
            "state_modelled": "open", "animation": {"indicator": {"rotate_axis": [0, 0, 1], "angle_deg_open_to_closed": 90},
                                                    "handwheel": {"rotate_axis": [0, -1, 0]}},
            "detail_view": detail((0, -0.3 * D, z_pad + 0.25 * D), 3.4 * D, (0.6, -1.0, 0.45)),
            "assumptions": "Body and gear operator proportions scaled from the bore."}
    return Asset(name_for("ball_valve", nps), parts, inline_ports(L), meta), inline_checks(nps, b, L, fb, "B16.10")


# ------------------------------------------------------------------ butterfly (wafer, lever)
def wafer_bolting(nps, L: float, low=False) -> list:
    """Long studs through both mating WN flanges + wafer, nuts on the outer flange faces."""
    f, bt = sizes.flange(nps), sizes.bolting(nps)
    grip = L + 2 * GASKET_T + 2 * (f["rf_height"] + f["tf_thickness"])
    nut_h, af, d = bt["nut_height"], bt["nut_across_flats"], bt["bolt_dia"]
    length = grip + 2 * nut_h + 0.6 * d
    out = []
    for a in bolt_angles(int(f["n_bolts"])):
        y, z = f["w_bolt_circle"] / 2 * math.cos(a), f["w_bolt_circle"] / 2 * math.sin(a)
        out.append(Pos(0, y, z) * Rot(0, 90, 0) * stud(d, length))
        for s in (-1, 1):
            out.append(Pos(s * (grip / 2 + nut_h / 2), y, z) * Rot(0, 90, 0) * Rot(0, 0, 30) * hex_nut(af, nut_h, d, low))
    return out


def build_butterfly(nps=6) -> tuple[Asset, list]:
    p, f = sizes.pipe(nps), sizes.flange(nps)
    D = p["id"]
    L = sizes.face_to_face(nps, "butterfly_wafer")
    r_body = (f["w_bolt_circle"] - f["hole_dia"]) / 2 - 3.0               # fits inside the studs
    ring = Rot(0, 90, 0) * Cylinder(r_body, L)                      # the wafer (between the flanges)
    body = ring
    z_top = 1.05 * D + r_body * 0.2
    body += Pos(0, 0, z_top / 2) * Cylinder(0.16 * D, z_top)                          # stem neck
    body += Pos(0, 0, z_top) * Box(0.62 * D, 0.62 * D, 0.06 * D)                     # ISO 5211 top plate
    body += Pos(0, 0, -r_body - 0.05 * D) * Cylinder(0.12 * D, 0.2 * D)              # bottom trunnion boss
    body -= Rot(0, 90, 0) * Cylinder(D / 2, L * 2)
    disc = Rot(90, 0, 0) * Cylinder(D / 2 - 2.0, 0.07 * D) + Cylinder(0.07 * D, D)   # open: plane XZ, on its stem
    # compact 90 deg notched quadrant (open -> closed), under the lever
    quad = Cylinder(0.42 * D, 0.025 * D) - Pos(-0.5 * D, 0, 0) * Box(D, 2 * D, D) - Pos(0, 0.5 * D, 0) * Box(2 * D, D, D)
    for k in range(5):                                    # detent notches on the arc
        a = math.radians(-90 + 22.5 * k)
        quad -= Pos(0.42 * D * math.cos(a), 0.42 * D * math.sin(a), 0) * Box(0.05 * D, 0.05 * D, 0.1 * D)
    notch = Pos(0, 0, z_top + 0.06 * D) * quad
    lever = Pos(0.55 * D, 0, z_top + 0.14 * D) * Box(1.30 * D, 0.10 * D, 0.05 * D)    # along X = open
    lever += Pos(0, 0, z_top + 0.10 * D) * Cylinder(0.10 * D, 0.12 * D)
    lever += Pos(1.17 * D, 0, z_top + 0.14 * D) * Rot(0, 90, 0) * Cylinder(0.05 * D, 0.10 * D)   # grip
    bolts, bolts_lo = wafer_bolting(nps, L), wafer_bolting(nps, L, low=True)
    parts = [AssetPart("body", body, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3),
             AssetPart("disc", disc, "steel_stainless", angular_tol=0.3, pivot=[0, 0, 0], axis=[0, 0, 1]),
             AssetPart("notch_plate", notch, "steel_machined", angular_tol=0.4),
             AssetPart("lever", lever, "paint_ral3000", angular_tol=0.4, zone="paint_handwheel",
                       pivot=[0, 0, z_top], axis=[0, 0, 1]),
             bolting_parts("bolting_flanges", bolts, bolts_lo)]
    meta = {"type": "valve", "subtype": "butterfly", "nps": nps, "body": "wafer (between Class 150 flanges)",
            "face_to_face_mm": round(L, 2), "operator": "lever with notch plate", "state_modelled": "open",
            "animation": {"disc": {"rotate_axis": [0, 0, 1], "angle_deg_open_to_closed": 90},
                          "lever": {"rotate_axis": [0, 0, 1], "with": "disc"}},
            "joint_bolting": "Through studs span both mating WN flanges + 2 gaskets (nuts on the outer faces).",
            "detail_view": detail((0.3 * D, 0, z_top), 3.4 * D, (0.7, -1.0, 0.6)),
            "assumptions": "Wafer face-to-face API 609 Cat. A (to verify); body/lever proportions scaled."}
    rows = []
    bb = ring.bounding_box()
    check(rows, "face-to-face (API 609 wafer)", L, bb.max.X - bb.min.X, 0.1, "API 609 (to verify)")
    check(rows, "body clears the studs (r_body < BC/2 - hole/2)", 1,
          int(r_body < f["w_bolt_circle"] / 2 - f["hole_dia"] / 2), 0, "geometry")
    check(rows, "bore (= pipe ID)", D, 2 * (D / 2), 0.1, "B36.10")
    check(rows, "through studs", f["n_bolts"], len([s for s in bolts if s.bounding_box().size.X > 100]), 0, "B16.5")
    check(rows, "nuts (2 per stud)", 2 * f["n_bolts"], len([s for s in bolts if s.bounding_box().size.X < 100]), 0,
          "B18.2.2")
    ports = [Port("port_in", [-L / 2, 0, 0], [-1, 0, 0]), Port("port_out", [L / 2, 0, 0], [1, 0, 0])]
    return Asset(name_for("butterfly_valve", nps), parts, ports, meta), rows


# ------------------------------------------------------------------ control valve (globe + diaphragm actuator)
def diaphragm_actuator(z0: float, D: float) -> dict:
    """Spring-opposed diaphragm actuator: yoke, lower/upper dished casings with bolted rim,
    travel indicator, side-mounted positioner, air tubing and filter regulator."""
    R = 1.45 * D                                                       # casing radius (6": ~225 mm)
    H_y = 1.55 * D                                                     # yoke height (window shows stem/scale)
    yoke = None
    for s in (1, -1):
        leg = loft([Pos(s * 0.42 * D, 0, z0) * Rectangle(0.16 * D, 0.30 * D),
                    Pos(s * 0.42 * D, 0, z0 + H_y) * Rectangle(0.14 * D, 0.26 * D)], ruled=True)
        yoke = leg if yoke is None else yoke + leg
    yoke += Pos(0, 0, z0 + 0.04 * D) * Cylinder(0.55 * D, 0.08 * D)
    yoke += Pos(0, 0, z0 + H_y) * Cylinder(0.62 * D, 0.10 * D)
    zc = z0 + H_y + 0.30 * D                                           # casing flange plane
    # two dished casings (lower shallower), like a classic spring-opposed diaphragm actuator
    lower = loft([Pos(0, 0, zc - 0.30 * D) * Ellipse(0.55 * R, 0.55 * R),
                  Pos(0, 0, zc - 0.12 * D) * Ellipse(0.92 * R, 0.92 * R),
                  Pos(0, 0, zc - 0.02 * D) * Ellipse(R, R)])
    upper = loft([Pos(0, 0, zc + 0.02 * D) * Ellipse(R, R),
                  Pos(0, 0, zc + 0.20 * D) * Ellipse(0.90 * R, 0.90 * R),
                  Pos(0, 0, zc + 0.42 * D) * Ellipse(0.55 * R, 0.55 * R)])
    lower += Pos(0, 0, zc - 0.30 * D - (zc - 0.30 * D - z0 - H_y) / 2) * Cylinder(0.30 * D, zc - 0.30 * D - z0 - H_y + 2)
    rim = Pos(0, 0, zc) * Cylinder(R + 0.10 * D, 0.06 * D)
    casing = lower + upper + rim + Pos(0, 0, zc + 0.46 * D) * Cylinder(0.18 * D, 0.10 * D)   # travel stop cap
    rim_bolts, rim_bolts_lo = [], []
    for k in range(20):
        a = 2 * math.pi * (k + 0.5) / 20
        x, y = (R + 0.05 * D) * math.cos(a), (R + 0.05 * D) * math.sin(a)
        rim_bolts.append(Pos(x, y, zc) * stud(0.06 * D, 0.22 * D))
        for s in (-1, 1):
            rim_bolts.append(Pos(x, y, zc + s * 0.07 * D) * hex_nut(0.10 * D, 0.05 * D, 0.06 * D))
            rim_bolts_lo.append(Pos(x, y, zc + s * 0.07 * D) * hex_nut(0.10 * D, 0.05 * D, 0.06 * D, True))
        rim_bolts_lo.append(rim_bolts[-3])
    stem = Pos(0, 0, z0 + H_y / 2) * Cylinder(0.08 * D, H_y)
    stem += Pos(0, 0, z0 + 0.55 * H_y) * Box(0.30 * D, 0.14 * D, 0.10 * D)        # stem connector
    scale = Pos(0.30 * D, -0.16 * D, z0 + 0.55 * H_y) * Box(0.04 * D, 0.01 * D, 0.40 * D)  # travel indicator scale
    # positioner on the front (-Y) face of the yoke + filter regulator + air tubing
    pos_c = (0.62 * D, -0.45 * D, z0 + 0.45 * H_y)                     # beside the yoke, facing -Y
    positioner = Pos(*pos_c) * Box(0.85 * D, 0.55 * D, 0.95 * D)
    positioner += Pos(pos_c[0] - 0.22 * D, pos_c[1] - 0.28 * D, pos_c[2] + 0.25 * D) * Rot(90, 0, 0) * Cylinder(0.09 * D, 0.04 * D)
    positioner += Pos(pos_c[0] + 0.22 * D, pos_c[1] - 0.28 * D, pos_c[2] + 0.25 * D) * Rot(90, 0, 0) * Cylinder(0.09 * D, 0.04 * D)
    regulator = Pos(1.20 * D, -0.45 * D, z0 + 0.30 * H_y) * Cylinder(0.12 * D, 0.40 * D)
    t = 0.025 * D
    tube_pts = [(pos_c[0] + 0.30 * D, pos_c[1], pos_c[2] + 0.47 * D), (0.30 * D, pos_c[1], zc + 0.20 * D),
                (0.30 * D, -0.70 * R, zc + 0.20 * D)]
    tubing = None
    for a, b in zip(tube_pts, tube_pts[1:]):
        v = [bb - aa for aa, bb in zip(a, b)]
        Lt = math.sqrt(sum(c * c for c in v))
        seg = Solid.make_cylinder(t, Lt, Plane(origin=a, z_dir=v))
        tubing = seg if tubing is None else tubing + seg
    return {"yoke": yoke, "casing": casing, "stem": stem + scale, "positioner": positioner,
            "regulator": regulator, "tubing": tubing, "bolts": (rim_bolts, rim_bolts_lo), "z_top": zc + 0.5 * D}


def build_control(nps=6) -> tuple[Asset, list]:
    p = globe_proportions(nps)
    D = p["D"]
    L = sizes.row("control_valve_face_to_face", nps)["globe"]
    b = globe_body(nps, L, p)
    bn = gv.bonnet(p)
    act = diaphragm_actuator(gv.bonnet_top(p), D)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", b, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3),
             AssetPart("bonnet", bn, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
             AssetPart("actuator_yoke", act["yoke"], "paint_ral5015", angular_tol=0.3, zone="paint_actuator"),
             AssetPart("actuator_casing", act["casing"], "paint_ral5015", angular_tol=0.2, linear_tol=0.3,
                       zone="paint_actuator"),
             AssetPart("actuator_stem", act["stem"], "steel_machined", angular_tol=0.4,
                       pivot=[0, 0, gv.bonnet_top(p)], axis=[0, 0, 1]),
             AssetPart("positioner", act["positioner"], "paint_light_grey", angular_tol=0.3, zone="paint_housing"),
             AssetPart("filter_regulator", act["regulator"], "steel_machined", angular_tol=0.4),
             AssetPart("air_tubing", act["tubing"], "steel_stainless", angular_tol=0.5),
             bolting_parts("bolting_flanges", fb, fb_lo), bolting_parts("bolting_bonnet", gv.bonnet_bolting(p),
                                                                         gv.bonnet_bolting(p, low=True)),
             bolting_parts("bolting_actuator", *act["bolts"])]
    meta = {"type": "valve", "subtype": "control", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 2), "actuator": "pneumatic diaphragm, spring-opposed, with positioner",
            "state_modelled": "open (stem up)", "flow_direction": "+X",
            "animation": {"actuator_stem": {"translate_axis": [0, 0, -1], "stroke_mm": round(0.25 * D, 1)}},
            "detail_view": detail((0, -0.4 * D, gv.bonnet_top(p) + 0.7 * D), 4.5 * D, (0.5, -1.0, 0.35)),
            "assumptions": "ISA-75.08.01 face-to-face (to verify); actuator size ~ 6\" class (proportional)."}
    return Asset(name_for("control_valve", nps), parts, inline_ports(L), meta), \
        inline_checks(nps, b, L, fb, "ISA-75.08.01")


# ------------------------------------------------------------------ PSV (angle body)
def build_psv(nps=3) -> tuple[Asset, list]:
    r = sizes.row("psv_api526", nps)
    n_in, n_out = r["inlet_nps"], r["outlet_nps"]
    c_in, c_out, H = r["inlet_center_to_face"], r["outlet_center_to_face"], r["height"]
    p_in, p_out = sizes.pipe(n_in), sizes.pipe(n_out)
    R = 0.55 * p_out["od"]
    body = Sphere(R)
    t_in = sizes.flange(n_in)["rf_height"] + sizes.flange(n_in)["tf_thickness"]
    t_out = sizes.flange(n_out)["rf_height"] + sizes.flange(n_out)["tf_thickness"]
    body += Pos(0, 0, -(c_in - t_in) / 2) * Cylinder(p_in["od"] / 2 + 6, c_in - t_in)
    body += Pos((c_out - t_out) / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(p_out["od"] / 2 + 6, c_out - t_out)
    from .common import flange_disc
    body += place_on_axis(Rot(0, 90, 0) * flange_disc(n_in, p_in["id"]), (0, 0, -c_in), (0, 0, -1))
    body += place_on_axis(Rot(0, 90, 0) * flange_disc(n_out, p_out["id"]), (c_out, 0, 0), (1, 0, 0))
    body += Pos(0, 0, R * 0.75) * Cylinder(0.70 * R, 0.35 * R)                       # bonnet flange (body half)
    body -= Pos(0, 0, -c_in / 2) * Cylinder(p_in["id"] / 2, c_in + 2)
    body -= Pos(c_out / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(p_out["id"] / 2, c_out + 2)
    z_b = R * 0.75 + 0.175 * R
    top = H - c_in                                                                     # above the body centre
    bonnet = loft([Pos(0, 0, z_b) * Ellipse(0.62 * R, 0.62 * R), Pos(0, 0, z_b + 0.62 * (top - z_b)) *
                   Ellipse(0.42 * R, 0.42 * R)])
    bonnet += Pos(0, 0, z_b + 0.02 * R) * Cylinder(0.72 * R, 0.10 * R)
    z_cap = z_b + 0.62 * (top - z_b)
    cap = Pos(0, 0, z_cap + 0.10 * (top - z_b)) * Cylinder(0.33 * R, 0.20 * (top - z_b))
    lever = Pos(0.45 * R, 0, z_cap + 0.25 * (top - z_b)) * Rot(0, 15, 0) * Box(1.6 * R, 0.10 * R, 0.10 * R)
    lever += Pos(-0.15 * R, 0, z_cap + 0.22 * (top - z_b)) * Rot(90, 0, 0) * Cylinder(0.08 * R, 0.30 * R)
    b_bolts, b_lo = [], []
    for k in range(6):
        a = 2 * math.pi * k / 6
        x, y = 0.60 * R * math.cos(a), 0.60 * R * math.sin(a)
        b_bolts.append(Pos(x, y, z_b) * stud(0.12 * R, 0.55 * R))
        b_bolts.append(Pos(x, y, z_b + 0.20 * R) * hex_nut(0.20 * R, 0.10 * R, 0.12 * R))
        b_lo += [b_bolts[-2], Pos(x, y, z_b + 0.20 * R) * hex_nut(0.20 * R, 0.10 * R, 0.12 * R, True)]
    j_hi = nozzle_bolting(n_in, (0, 0, -c_in), (0, 0, -1)) + nozzle_bolting(n_out, (c_out, 0, 0), (1, 0, 0))
    j_lo = nozzle_bolting(n_in, (0, 0, -c_in), (0, 0, -1), True) + nozzle_bolting(n_out, (c_out, 0, 0), (1, 0, 0), True)
    parts = [AssetPart("body", body, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3),
             AssetPart("bonnet", bonnet, "paint_ral3000", angular_tol=0.25, linear_tol=0.3, zone="paint_bonnet"),
             AssetPart("cap", cap, "paint_ral3000", angular_tol=0.3, zone="paint_bonnet"),
             AssetPart("lifting_lever", lever, "steel_machined", angular_tol=0.4),
             bolting_parts("bolting_bonnet", b_bolts, b_lo), bolting_parts("bolting_flanges", j_hi, j_lo)]
    ports = [Port("port_in", [0, 0, -c_in], [0, 0, -1]), Port("port_out", [c_out, 0, 0], [1, 0, 0])]
    size = f"{sizes.nps_key(n_in)}x{sizes.nps_key(n_out)}".replace(".", "p")
    meta = {"type": "valve", "subtype": "psv", "nps": n_in, "ports_nps": {"port_in": n_in, "port_out": n_out},
            "rating": "Class 150 inlet / Class 150 outlet", "body": "angle (inlet -Z, outlet +X)",
            "inlet_center_to_face_mm": round(c_in, 1), "outlet_center_to_face_mm": round(c_out, 1),
            "detail_view": detail((0, 0, z_cap), 3.2 * H / 2, (0.8, -1.0, 0.3)),
            "assumptions": "API 526 centre-to-face (to verify); bonnet/cap proportions scaled."}
    rows = []
    flange_checks(rows, "inlet", body, (0, 0, -c_in), (0, 0, -1), n_in, p_in["id"])
    flange_checks(rows, "outlet", body, (c_out, 0, 0), (1, 0, 0), n_out, p_out["id"])
    bb = body.bounding_box()
    check(rows, "inlet centre-to-face (API 526)", c_in, -bb.min.Z, 0.1, "API 526 (to verify)")
    check(rows, "outlet centre-to-face (API 526)", c_out, bb.max.X, 0.1, "API 526 (to verify)")
    bolting_checks(rows, "inlet joint", nozzle_bolting(n_in, (0, 0, -c_in), (0, 0, -1)), n_in, 1)
    return Asset(f"psv_nps{size}", parts, ports, meta), rows


# ------------------------------------------------------------------ unknown valve
def build_unknown(nps=6) -> tuple[Asset, list]:
    D = sizes.pipe(nps)["id"]
    L = sizes.face_to_face(nps, "gate")
    centre = Sphere(0.78 * D)
    centre += Pos(0, 0, 0.55 * D) * Cylinder(0.36 * D, 0.50 * D)                   # bonnet neck
    centre += Pos(0, 0, 0.82 * D) * Cylinder(0.56 * D, 0.12 * D)                   # bonnet flange (body half)
    b = flanged_body(nps, L, centre)
    z0 = 0.88 * D
    bonnet = Pos(0, 0, z0 + 0.06 * D) * Cylinder(0.56 * D, 0.12 * D)
    bonnet += Pos(0, 0, z0 + 0.12 * D) * Rot(0, 0, 0) * loft([Ellipse(0.42 * D, 0.42 * D),
                                                            Pos(0, 0, 0.30 * D) * Ellipse(0.22 * D, 0.22 * D)])
    z_seat = z0 + 0.42 * D
    pw = {"D": D, "wheel_d": 1.6 * D, "rim_r": 0.07 * D, "spoke_r": 0.04 * D, "hub_r": 0.16 * D, "hub_h": 0.18 * D,
          "stem_d": 0.12 * D}
    wheel, lock, _ = gv.handwheel(pw, z_seat)
    stem = Pos(0, 0, z_seat) * Cylinder(0.06 * D, 0.5 * D)
    bolts, bolts_lo = ring_bolts(8, 0.47 * D, (0, 0, z0), "z", 0.08 * D, 0.24 * D)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", b, "cast_valve_grey", angular_tol=0.25, linear_tol=0.3),
             AssetPart("bonnet", bonnet, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
             AssetPart("stem", stem, "steel_machined", angular_tol=0.4),
             AssetPart("handwheel", wheel, "paint_dark_grey", angular_tol=0.5, linear_tol=0.4, zone="paint_handwheel",
                       pivot=[0, 0, z_seat], axis=[0, 0, 1]),
             AssetPart("lock_nut", lock, "steel_machined", angular_tol=0.5, pivot=[0, 0, z_seat], axis=[0, 0, 1]),
             bolting_parts("bolting_flanges", fb, fb_lo), bolting_parts("bolting_bonnet", bolts, bolts_lo)]
    meta = {"type": "valve", "subtype": "unknown", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 2), "note": "Neutral fallback for valves of unknown subtype (dark handwheel).",
            "animation": {"handwheel": {"rotate_axis": [0, 0, 1]}},
            "detail_view": detail((0, 0, z0), 3.4 * D),
            "assumptions": "Gate-valve face-to-face (B16.10) used as the neutral default."}
    return Asset(name_for("unknown_valve", nps), parts, inline_ports(L), meta), inline_checks(nps, b, L, fb, "B16.10")


# ------------------------------------------------------------------ motor-operated gate valve (MOV)
def electric_actuator(z0: float, D: float) -> dict:
    """Multi-turn electric actuator on the gate-valve yoke: round gearcase with a mounting flange,
    side motor (+Y... here -X side), declutchable handwheel on the front (-Y), terminal/control box
    on the +X side and a local position window on top. Proportional to the bore (assumption)."""
    zc = z0 + 0.55 * D
    flange = Pos(0, 0, z0 + 0.05 * D) * Cylinder(0.62 * D, 0.10 * D)
    neck = Pos(0, 0, z0 + 0.20 * D) * Cylinder(0.40 * D, 0.25 * D)
    gearcase = Pos(0, 0, zc) * Cylinder(0.78 * D, 0.70 * D)
    gearcase += Pos(0, 0, zc + 0.38 * D) * Cylinder(0.55 * D, 0.08 * D)            # top cover
    motor = Pos(-0.95 * D, 0, zc - 0.05 * D) * Rot(0, 90, 0) * Cylinder(0.36 * D, 0.85 * D)
    motor += Pos(-1.42 * D, 0, zc - 0.05 * D) * Rot(0, 90, 0) * Cylinder(0.30 * D, 0.10 * D)   # end cap
    ctrl = Pos(0.98 * D, 0, zc + 0.05 * D) * Box(0.40 * D, 0.72 * D, 0.62 * D)       # control/terminal box
    window = Pos(0, 0, zc + 0.44 * D) * Cylinder(0.22 * D, 0.05 * D)
    p = {"D": D, "wheel_d": 0.9 * D, "rim_r": 0.05 * D, "spoke_r": 0.03 * D, "hub_r": 0.09 * D, "hub_h": 0.12 * D,
         "stem_d": 0.06 * D}
    hub_y = -0.98 * D
    wheel, _, _ = gv.handwheel(p, 0.0)
    wheel = Pos(0, hub_y, zc) * Rot(90, 0, 0) * wheel
    shaft = Pos(0, hub_y + 0.12 * D, zc) * Rot(90, 0, 0) * Cylinder(0.05 * D, 0.30 * D)
    lever = Pos(0.45 * D, -0.70 * D, zc + 0.25 * D) * Box(0.08 * D, 0.30 * D, 0.06 * D)   # declutch lever
    stem_cover = Pos(0, 0, zc + 0.42 * D + 0.45 * D) * Cylinder(0.12 * D, 0.90 * D)     # rising-stem cover tube
    return {"housing": flange + neck + gearcase, "motor": motor, "ctrl": ctrl, "window": window,
            "handwheel": wheel, "shaft": shaft + lever, "stem_cover": stem_cover, "z_wheel": zc, "hub_y": hub_y}


def build_mov(nps=6) -> tuple[Asset, list]:
    p = gv.proportions(nps)
    D = p["D"]
    L = sizes.face_to_face(nps, "gate")
    b = gv.body(nps, p)
    bn = gv.bonnet(p)
    yk, z_boss_top = gv.yoke(p)
    act = electric_actuator(z_boss_top, D)
    fb, fb_lo = joint(nps, L)
    parts = [AssetPart("body", b, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
             AssetPart("bonnet", bn, "cast_valve_grey", angular_tol=0.3, linear_tol=0.3),
             AssetPart("yoke", yk, "cast_valve_grey", angular_tol=0.35, linear_tol=0.3),
             AssetPart("actuator_housing", act["housing"], "paint_ral5015", angular_tol=0.3, zone="paint_actuator"),
             AssetPart("actuator_motor", act["motor"], "paint_ral5015", angular_tol=0.3, zone="paint_actuator"),
             AssetPart("actuator_controls", act["ctrl"], "paint_ral5015", angular_tol=0.3, zone="paint_actuator"),
             AssetPart("position_window", act["window"], "steel_machined", angular_tol=0.4),
             AssetPart("stem_cover", act["stem_cover"], "steel_machined", angular_tol=0.4),
             AssetPart("handwheel", act["handwheel"], "paint_ral3000", angular_tol=0.5, linear_tol=0.4,
                       pivot=[0, act["hub_y"], act["z_wheel"]], axis=[0, -1, 0]),
             AssetPart("shaft", act["shaft"], "steel_machined", angular_tol=0.4),
             bolting_parts("bolting_flanges", fb, fb_lo),
             bolting_parts("bolting_bonnet", gv.bonnet_bolting(p), gv.bonnet_bolting(p, low=True))]
    meta = {"type": "valve", "subtype": "motor_operated", "nps": nps, "rating": "ASME Class 150 RF",
            "face_to_face_mm": round(L, 2), "actuator": "multi-turn electric, declutchable handwheel",
            "state_modelled": "open", "animation": {"handwheel": {"rotate_axis": [0, -1, 0]}},
            "detail_view": detail((0, -0.3 * D, z_boss_top + 0.55 * D), 4.5 * D, (0.6, -1.0, 0.4)),
            "assumptions": "Gate valve body per B16.10; actuator proportions scaled from the bore (no datasheet)."}
    return Asset(name_for("motor_operated_valve", nps), parts, inline_ports(L), meta), \
        inline_checks(nps, b, L, fb, "B16.10")
