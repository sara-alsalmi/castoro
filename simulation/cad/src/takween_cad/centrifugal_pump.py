"""End-suction centrifugal pump set (ISO 2858 style) on a steel baseplate.

Axes: shaft = +X (suction nozzle at -X, motor at +X), Z up, origin on the floor
below the impeller centre. Nozzle flanges are ASME B16.5 Class 150 (suction =
line size, discharge one size smaller); every other dimension comes from the
'pump_end_suction' ASSUMPTION table in asme_sizes.json or is proportional to
the impeller diameter D2.
"""
from __future__ import annotations

import math

from build123d import (
    Box, Circle, Compound, Cylinder, Plane, Pos, Rot, Solid, extrude, loft,
)

from . import sizes
from .common import (
    Asset, AssetPart, Port, bolting_checks, check, flange_disc, hex_nut, nozzle_bolting, place_on_axis, stud,
)

NPS_BY_DN = {32: 1.25, 50: 2, 65: 2.5, 80: 3, 100: 4, 125: 5, 150: 6, 200: 8, 250: 10, 300: 12}


def pump_row(nps) -> dict:
    return sizes.row("pump_end_suction", nps)  # metres (assumption table)


def proportions(nps) -> dict:
    r = pump_row(nps)
    D2 = r["impeller_dia"] * 1000
    R2 = D2 / 2
    p = {"D2": D2, "R2": R2}
    p["nps_s"], p["nps_d"] = NPS_BY_DN[int(r["suction_dn"])], NPS_BY_DN[int(r["discharge_dn"])]
    p["base_L"], p["base_W"], p["base_H"] = (r[k] * 1000 for k in ("baseplate_length", "baseplate_width", "baseplate_height"))
    p["z_axis"] = p["base_H"] + r["shaft_height_above_base"] * 1000
    p["motor_H"] = float(r["motor_frame_iec"][:3])        # IEC frame number = shaft height (mm)
    p["Rt"] = 1.10 * R2                                   # volute base circle
    p["a0"], p["a1"] = 0.12 * R2, 0.42 * R2               # volute section radius start / end
    p["Wc"] = 0.56 * R2                                   # casing axial width (inner disc)
    p["L_suction"] = 0.55 * D2                            # casing face -> suction flange face
    p["z_disch"] = 1.25 * D2                              # discharge flange face above the axis
    return p


# ------------------------------------------------------------------ casing
def volute(p, r_dn: float) -> dict:
    """Spiral casing (one loft around the shaft) + discharge throat (second loft).

    The throat starts ON the last spiral section (same circle, same +Z tangent) and
    blends smoothly to the nozzle radius r_dn, so the two meet without a gap or crease.
    They must be separate lofts: a single loft would self-intersect, because the first
    spiral sections lie inside the throat (OCC then returns an invalid solid that the
    union silently drops). Returns the pieces so build() can verify them.
    """
    Rt, a0, a1 = p["Rt"], p["a0"], p["a1"]
    secs = []
    n = 18
    for i in range(n + 1):
        t = 0.12 + (2 * math.pi - 0.12) * i / n
        a = a0 + (a1 - a0) * t / (2 * math.pi)
        rc = Rt + a
        origin = (0, rc * math.cos(t), rc * math.sin(t))
        tangent = (0, -math.sin(t), math.cos(t))
        secs.append(Plane(origin=origin, x_dir=(1, 0, 0), z_dir=tangent) * Circle(a))
    spiral = loft(secs)
    y_d = Rt + a1
    throat_secs = []
    for z_f, f in ((0.0, 0.0), (0.12, 0.30), (0.30, 0.80), (0.45, 1.0)):   # smooth, starts tangent to +Z
        throat_secs.append(Plane(origin=(0, y_d, z_f * p["D2"]), x_dir=(1, 0, 0), z_dir=(0, 0, 1))
                           * Circle(a1 + (r_dn - a1) * f))
    throat = loft(throat_secs)
    disc = Rot(0, 90, 0) * Cylinder(Rt + a0, p["Wc"])
    return {"spiral": spiral, "throat": throat, "disc": disc, "body": spiral + throat + disc}


def casing(nps, p) -> tuple[Solid, dict]:
    """Volute + suction nozzle (axial, -X) + discharge nozzle (vertical) + foot."""
    R2, za = p["R2"], p["z_axis"]
    s_pipe, d_pipe = sizes.pipe(p["nps_s"]), sizes.pipe(p["nps_d"])
    y_d = p["Rt"] + p["a1"]
    r_dn = d_pipe["od"] / 2 + 0.03 * R2
    vol = volute(p, r_dn)                     # spiral + throat up to z = 0.45 D2
    body = vol["body"]
    f_d = sizes.flange(p["nps_d"])
    z_back_d = p["z_disch"] - f_d["rf_height"] - f_d["tf_thickness"]
    z0_neck = 0.45 * p["D2"] - 2.0           # 2 mm overlap into the throat (no gap)
    neck_d = Pos(0, y_d, (z0_neck + z_back_d) / 2) * Cylinder(r_dn, z_back_d - z0_neck + 1)
    flange_d = Pos(0, y_d, p["z_disch"]) * flange_disc(p["nps_d"], d_pipe["id"])
    body += neck_d + flange_d
    # suction: cone from the casing eye to the suction nozzle and flange (-X)
    f_s = sizes.flange(p["nps_s"])
    x_face = -(p["Wc"] / 2 + p["L_suction"])
    x_back = x_face + f_s["rf_height"] + f_s["tf_thickness"]
    r_sn = s_pipe["od"] / 2 + 0.03 * R2
    eye = Pos(-p["Wc"] / 2, 0, 0) * Rot(0, -90, 0) * Solid.make_cone(0.80 * R2, r_sn, 0.25 * p["D2"])
    neck_s = Pos((x_back - p["Wc"] / 2 - 0.25 * p["D2"]) / 2, 0, 0) * Rot(0, 90, 0) * \
        Cylinder(r_sn, abs(x_back + p["Wc"] / 2 + 0.25 * p["D2"]) + 2)
    flange_s = Pos(x_face, 0, 0) * Rot(0, -90, 0) * flange_disc(p["nps_s"], s_pipe["id"])
    body += eye + neck_s + flange_s
    # bores through the nozzles
    body -= Pos(x_face / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(s_pipe["id"] / 2, abs(x_face) + 2)
    body -= Pos(0, y_d, (0.45 * p["D2"] + p["z_disch"]) / 2 + 1) * Cylinder(
        d_pipe["id"] / 2, p["z_disch"] - 0.45 * p["D2"] + 4)
    # casing foot down to the baseplate top
    z_top_base = p["base_H"] - za
    foot_h = abs(z_top_base) - (p["Rt"] + 0.15 * R2)
    foot = Pos(0, 0, z_top_base + foot_h / 2 + 10) * Box(0.45 * R2, 1.1 * R2, foot_h + 20)
    foot += Pos(0, 0, z_top_base + 10) * Box(0.7 * R2, 1.5 * R2, 20)
    body += foot
    body = Pos(0, 0, za) * body
    ports = {"suction": (x_face, 0.0, za), "discharge": (0.0, y_d, za + p["z_disch"])}
    integrity = {"spiral": vol["spiral"], "throat": vol["throat"], "neck": neck_d}
    return body, ports, integrity


def spiral_volume_estimate(p) -> float:
    """Analytic volume of the spiral tube: integral of pi a(t)^2 * rc(t) dt (mm^3)."""
    n, v = 400, 0.0
    for i in range(n):
        t = 0.12 + (2 * math.pi - 0.12) * (i + 0.5) / n
        a = p["a0"] + (p["a1"] - p["a0"]) * t / (2 * math.pi)
        v += math.pi * a * a * (p["Rt"] + a) * (2 * math.pi - 0.12) / n
    return v


def casing_integrity_checks(rows: list, p, cas, chk) -> None:
    """Fail the build if the volute or throat was lost or the discharge nozzle floats."""
    est = spiral_volume_estimate(p)
    sp, th, nk = chk["spiral"], chk["throat"], chk["neck"]
    check(rows, "volute spiral solid valid (1 = yes)", 1, int(sp.is_valid and sp.volume > 0), 0, "geometry")
    check(rows, "volute spiral volume / analytic (~1)", 1.0, round(sp.volume / est, 2), 0.1, "geometry")
    check(rows, "discharge throat solid valid (1 = yes)", 1, int(th.is_valid and th.volume > 0), 0, "geometry")
    overlap = (nk & (sp + th)).volume
    check(rows, "discharge nozzle overlaps volute (1 = yes)", 1, int(overlap > 1.0), 0, "geometry")
    check(rows, "casing is one connected solid", 1, len(cas.solids()), 0, "geometry")


def bearing_frame(p) -> tuple[Solid, float]:
    """Back cover + adapter + finned bearing housing + support foot. Returns (solid, x_end)."""
    R2, za = p["R2"], p["z_axis"]
    x0 = p["Wc"] / 2
    cover = Pos(x0 + 0.06 * R2, 0, 0) * Rot(0, 90, 0) * Cylinder(p["Rt"] + 0.10 * R2, 0.12 * R2)
    x1 = x0 + 0.12 * R2
    adapter = Pos(x1, 0, 0) * Rot(0, 90, 0) * Solid.make_cone(0.72 * R2, 0.42 * R2, 0.45 * R2)
    x2 = x1 + 0.45 * R2
    L_h = 1.25 * R2
    housing = Pos(x2 + L_h / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(0.40 * R2, L_h)
    for k in range(8):  # cooling ribs
        a = math.radians(22.5 + 45 * k)
        housing += Pos(x2 + L_h / 2, 0.40 * R2 * math.cos(a), 0.40 * R2 * math.sin(a)) * \
            Rot(math.degrees(a), 0, 0) * Box(L_h * 0.9, 0.035 * R2, 0.10 * R2)
    for xc in (x2 + 0.03 * R2, x2 + L_h - 0.03 * R2):  # bearing caps
        housing += Pos(xc, 0, 0) * Rot(0, 90, 0) * Cylinder(0.46 * R2, 0.08 * R2)
    # oil sight glass boss on the side
    housing += Pos(x2 + 0.5 * L_h, -0.44 * R2, -0.18 * R2) * Rot(90, 0, 0) * Cylinder(0.07 * R2, 0.08 * R2)
    z_top_base = p["base_H"] - za
    foot_h = abs(z_top_base) - 0.35 * R2
    foot = Pos(x2 + 0.65 * L_h, 0, z_top_base + foot_h / 2) * Box(0.30 * R2, 0.30 * R2, foot_h)
    foot += Pos(x2 + 0.65 * L_h, 0, z_top_base + 8) * Box(0.45 * R2, 1.1 * R2, 16)
    part = Pos(0, 0, za) * (cover + adapter + housing + foot)
    return part, x2 + L_h


def cover_bolting(p, low=False) -> list:
    R2, za = p["R2"], p["z_axis"]
    d = 16.0
    out = []
    x = p["Wc"] / 2 + 0.12 * R2
    r = p["Rt"] + 0.02 * R2
    for k in range(12):
        a = math.radians(15 + 30 * k)
        y, z = r * math.cos(a), r * math.sin(a)
        out.append(Pos(x + 0.012 * R2, y, za + z) * Rot(0, 90, 0) * stud(d, 0.22 * R2))
        out.append(Pos(x + 0.06 * R2, y, za + z) * Rot(0, 90, 0) * Rot(0, 0, 30) * hex_nut(27.0, 15.0, d, low))
    return out


# ------------------------------------------------------------------ drive train
def coupling(p, x_shaft0, x_gap0, x_gap1) -> Solid:
    R2, za = p["R2"], p["z_axis"]
    r_s = 0.11 * R2
    shaft = Pos((x_shaft0 + x_gap0) / 2, 0, za) * Rot(0, 90, 0) * Cylinder(r_s, x_gap0 - x_shaft0)
    hub_len = 0.20 * R2
    hubs = Pos(x_gap0 - hub_len / 2, 0, za) * Rot(0, 90, 0) * Cylinder(0.33 * R2, hub_len)
    hubs += Pos(x_gap1 + hub_len / 2, 0, za) * Rot(0, 90, 0) * Cylinder(0.33 * R2, hub_len)
    spacer = Pos((x_gap0 + x_gap1) / 2, 0, za) * Rot(0, 90, 0) * Cylinder(0.18 * R2, x_gap1 - x_gap0)
    return shaft + hubs + spacer


def coupling_guard(p, x0, x1) -> Solid:
    """Sheet-metal U guard: half cylinder on top, flat sides down to the baseplate."""
    R2, za = p["R2"], p["z_axis"]
    r, t, L = 0.50 * R2, 3.0, x1 - x0
    xc = (x0 + x1) / 2
    top = Pos(xc, 0, za) * Rot(0, 90, 0) * (Cylinder(r, L) - Cylinder(r - t, L + 2))
    top -= Pos(xc, 0, za - r / 2) * Box(L + 4, 2 * r + 4, r)          # keep the upper half
    side_h = za - p["base_H"]
    sides = Pos(xc, r - t / 2, p["base_H"] + side_h / 2) * Box(L, t, side_h)
    sides += Pos(xc, -r + t / 2, p["base_H"] + side_h / 2) * Box(L, t, side_h)
    return top + sides


def motor(p, x_m0) -> tuple[Solid, Solid, float]:
    """TEFC motor: drive-end shield, finned body, fan cowl, terminal box, feet.

    Returns (painted motor, steel details, x of the non-drive end)."""
    H, za = p["motor_H"], p["z_axis"]
    Lm = 3.6 * H
    r_b = 0.86 * H
    x = x_m0
    shield = Pos(x + 0.08 * H, 0, za) * Rot(0, 90, 0) * Solid.make_cone(0.55 * H, r_b, 0.16 * H)
    x += 0.16 * H
    L_body = 0.62 * Lm
    body = Pos(x + L_body / 2, 0, za) * Rot(0, 90, 0) * Cylinder(r_b, L_body)
    for k in range(28):  # longitudinal cooling fins, not in the bottom sector (feet)
        a = math.radians(-90 + 6.4 + k * 12.85)
        if abs(math.degrees(a) + 90) < 35:
            continue
        body += Pos(x + L_body / 2, (r_b + 0.06 * H) * math.cos(a), za + (r_b + 0.06 * H) * math.sin(a)) * \
            Rot(math.degrees(a), 0, 0) * Box(L_body * 0.96, 0.13 * H, 0.025 * H)
    x += L_body
    nde = Pos(x + 0.06 * H, 0, za) * Rot(0, 90, 0) * Cylinder(r_b * 0.98, 0.12 * H)
    x += 0.12 * H
    L_cowl = 0.22 * Lm
    cowl = Pos(x + L_cowl / 2, 0, za) * Rot(0, 90, 0) * Cylinder(1.04 * r_b + 0.06 * H, L_cowl)
    x_end = x + L_cowl
    for i in range(1, 5):  # grille rings on the cowl end
        rr = (1.04 * r_b) * i / 5
        cowl -= Pos(x_end, 0, za) * Rot(0, 90, 0) * (Cylinder(rr + 4, 8) - Cylinder(rr - 4, 10))
    tb_x = x_m0 + 0.16 * H + 0.35 * L_body
    tbox = Pos(tb_x, 0, za + r_b + 0.06 * H + 0.17 * H) * Box(0.55 * H, 0.62 * H, 0.34 * H)
    tbox += Pos(tb_x, 0, za + r_b + 0.06 * H + 0.36 * H) * Box(0.60 * H, 0.67 * H, 0.05 * H)  # lid
    feet = None
    web_h = H - 0.08 * H - 0.6 * r_b          # from the foot plate up into the body
    for fx in (x_m0 + 0.16 * H + 0.15 * L_body, x_m0 + 0.16 * H + 0.85 * L_body):
        foot = Pos(fx, 0, za - H + 0.04 * H) * Box(0.30 * H, 1.6 * H, 0.08 * H)   # bottom at za - H
        foot += Pos(fx, 0, za - H + 0.08 * H + web_h / 2) * Box(0.22 * H, 1.1 * H, web_h)
        feet = foot if feet is None else feet + foot
    painted = shield + body + nde + cowl + tbox + feet
    # steel details: shaft stub, two cable glands on the terminal box, lifting eye
    det = Pos(x_m0 - 0.12 * H, 0, za) * Rot(0, 90, 0) * Cylinder(0.12 * H, 0.26 * H)
    z_tb = za + r_b + 0.06 * H + 0.15 * H
    for gx, gr in ((tb_x - 0.12 * H, 0.07 * H), (tb_x + 0.12 * H, 0.055 * H)):
        det += Pos(gx, 0.31 * H + 0.05 * H, z_tb) * Rot(90, 0, 0) * Cylinder(gr, 0.12 * H)
    eye =Pos(x_m0 + 0.16 * H + 0.7 * L_body, 0, za + r_b + 0.16 * H) * Rot(90, 0, 0) * \
        (Cylinder(0.12 * H, 0.04 * H) - Cylinder(0.07 * H, 0.06 * H))
    det += eye
    return painted, det, x_end


# ------------------------------------------------------------------ baseplate
def baseplate(p, x_min, x_max, pedestal) -> tuple[Solid, list]:
    """Fabricated baseplate with drip-lip pan, pads, motor pedestal and anchor bolts."""
    L, W, H = p["base_L"], p["base_W"], p["base_H"]
    xc = (x_min + x_max) / 2
    plate = Pos(xc, 0, H / 2) * Box(L, W, H)
    plate -= Pos(xc, 0, H - 12) * Box(L - 60, W - 60, 25)            # drain pan
    plate -= Pos(xc, 0, H / 2 - 10) * Box(L - 140, W - 140, H - 40)  # channel frame (open below)
    plate += Pos(xc, 0, H - 13) * Box(L - 60, W - 60, 6)              # deck plate
    for s in (1, -1):  # C-channel look: recessed web between the top and bottom flanges
        plate -= Pos(xc, s * (W / 2 - 15), H / 2) * Box(L - 40, 32, H - 2 * 18)
    for s in (1, -1):  # end channels
        plate -= Pos(xc + s * (L / 2 - 15), 0, H / 2) * Box(32, W - 40, H - 2 * 18)
    plate += pedestal
    bolts = []
    for bx in (xc - L / 2 + 90, xc, xc + L / 2 - 90):
        for by in (-W / 2 + 70, W / 2 - 70):
            bolts.append(Pos(bx, by, H + 25) * stud(24.0, 90.0))
            bolts.append(Pos(bx, by, H + 6) * Rot(0, 0, 30) * hex_nut(41.0, 24.0, 24.0, True))
            bolts.append(Pos(bx, by, H + 0.5) * Cylinder(26.0, 3.0))   # washer
    return plate, bolts


# ------------------------------------------------------------------ impeller
def impeller(p) -> Solid:
    R2, za = p["R2"], p["z_axis"]
    back = Pos(0.10 * R2, 0, 0) * Rot(0, 90, 0) * Cylinder(R2, 0.04 * R2)
    front = Pos(-0.12 * R2, 0, 0) * Rot(0, -90, 0) * Solid.make_cone(R2 * 0.98, 0.55 * R2, 0.18 * R2)
    front -= Pos(-0.12 * R2, 0, 0) * Rot(0, 90, 0) * Cylinder(0.45 * R2, 0.6 * R2)
    hub = Pos(0.05 * R2, 0, 0) * Rot(0, 90, 0) * Cylinder(0.22 * R2, 0.22 * R2)
    imp = back + front + hub
    for k in range(6):  # backswept vanes between the shrouds (plates containing the X axis)
        vane = Pos(0, 0.62 * R2, 0) * Rot(25, 0, 0) * Box(0.20 * R2, 0.62 * R2, 0.05 * R2)
        imp += Rot(60 * k, 0, 0) * vane
    return Pos(0, 0, za) * imp


# ------------------------------------------------------------------ build
def build(nps=6) -> tuple[Asset, list]:
    p = proportions(nps)
    R2, za = p["R2"], p["z_axis"]
    cas, noz, integrity = casing(nps, p)
    bf, x_bf_end = bearing_frame(p)
    x_gap0 = x_bf_end + 0.45 * R2
    x_gap1 = x_gap0 + 0.10 * R2
    x_m0 = x_gap1 + 0.20 * R2 + 0.12 * p["motor_H"]
    cpl = coupling(p, x_bf_end, x_gap0, x_gap1)
    guard = coupling_guard(p, x_bf_end + 0.08 * R2, x_m0 - 0.02 * R2)
    mot, mot_det, x_end = motor(p, x_m0)
    ped_h = za - p["motor_H"] - p["base_H"]
    pedestal = Pos((x_m0 + x_end) / 2 - 0.05 * p["motor_H"], 0, p["base_H"] + ped_h / 2) * \
        Box(0.75 * (x_end - x_m0), 1.65 * p["motor_H"], ped_h)
    x_min = noz["suction"][0] + 0.25 * R2
    bp, anchors = baseplate(p, min(x_min, -p["base_L"] * 0.22), max(x_end + 60, -p["base_L"] * 0.22 + p["base_L"]),
                            pedestal)
    imp = impeller(p)
    s_bolts = nozzle_bolting(p["nps_s"], noz["suction"], (-1, 0, 0))
    d_bolts = nozzle_bolting(p["nps_d"], noz["discharge"], (0, 0, 1))
    s_lo = nozzle_bolting(p["nps_s"], noz["suction"], (-1, 0, 0), low=True)
    d_lo = nozzle_bolting(p["nps_d"], noz["discharge"], (0, 0, 1), low=True)
    cb, cb_lo = cover_bolting(p), cover_bolting(p, low=True)

    parts = [
        AssetPart("casing", cas, "paint_ral5015", angular_tol=0.1, linear_tol=0.15, zone="paint_pump"),
        AssetPart("bearing_frame", bf, "paint_ral5015", angular_tol=0.3, linear_tol=0.3, zone="paint_pump"),
        AssetPart("impeller", imp, "bronze_cast", angular_tol=0.35, linear_tol=0.4,
                  pivot=[0, 0, za], axis=[1, 0, 0]),
        AssetPart("coupling", cpl, "steel_machined", angular_tol=0.35, linear_tol=0.3),
        AssetPart("coupling_guard", guard, "paint_safety_yellow", angular_tol=0.3, linear_tol=0.3),
        AssetPart("motor", mot, "paint_ral5015", angular_tol=0.3, linear_tol=0.4, zone="paint_motor"),
        AssetPart("motor_details", mot_det, "steel_machined", angular_tol=0.4, linear_tol=0.4),
        AssetPart("baseplate", bp, "paint_dark_grey", angular_tol=0.4, linear_tol=0.4),
        AssetPart("bolting_anchor", Compound(children=anchors), "steel_bolting", angular_tol=0.75, linear_tol=0.6),
        AssetPart("bolting_casing", Compound(children=cb), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                  low_shape=Compound(children=cb_lo)),
        AssetPart("bolting_nozzles", Compound(children=s_bolts + d_bolts), "steel_bolting",
                  angular_tol=0.75, linear_tol=0.6, low_shape=Compound(children=s_lo + d_lo)),
    ]
    ports = [Port("port_suction", list(noz["suction"]), [-1, 0, 0]),
             Port("port_discharge", list(noz["discharge"]), [0, 0, 1])]
    row = pump_row(nps)
    meta = {
        "type": "pump", "subtype": "centrifugal", "nps": nps,
        "iso2858": row["iso2858_designation"], "suction_nps": p["nps_s"], "discharge_nps": p["nps_d"],
        "ports_nps": {"port_suction": p["nps_s"], "port_discharge": p["nps_d"]},
        "impeller_dia_mm": p["D2"], "motor": f"IEC {row['motor_frame_iec']} {row['motor_kw']} kW (assumption)",
        "origin": "floor level, below the impeller centre",
        "animation": {"impeller": {"rotate_axis": [1, 0, 0], "rpm": 1480}},
        "detail_view": {"target_mm": [0, 0.2 * R2, round(za, 1)], "distance_mm": round(3.4 * p["D2"], 1),
                        "direction": [-0.9, -1.0, 0.45]},
        "assumptions": "Pump/motor/baseplate sizes from the pump_end_suction assumption table; shapes proportional.",
    }
    rows = []
    s_pipe, d_pipe = sizes.pipe(p["nps_s"]), sizes.pipe(p["nps_d"])
    from .common import flange_checks
    flange_checks(rows, "suction", cas, noz["suction"], (-1, 0, 0), p["nps_s"], s_pipe["id"])
    flange_checks(rows, "discharge", cas, noz["discharge"], (0, 0, 1), p["nps_d"], d_pipe["id"])
    bolting_checks(rows, "suction joint", s_bolts, p["nps_s"], 1)
    bolting_checks(rows, "discharge joint", d_bolts, p["nps_d"], 1)
    check(rows, "shaft height above baseplate (assump.)", row["shaft_height_above_base"] * 1000,
          za - p["base_H"], 0.5, "assumption")
    bb = bp.bounding_box()
    check(rows, "baseplate length (assump.)", p["base_L"], bb.max.X - bb.min.X, 1.0, "assumption")
    check(rows, "baseplate width (assump.)", p["base_W"], bb.max.Y - bb.min.Y, 1.0, "assumption")
    ib = imp.bounding_box()
    check(rows, "impeller diameter (assump.)", p["D2"], ib.max.Y - ib.min.Y, 1.0, "ISO 2858 / assumption")
    casing_integrity_checks(rows, p, cas, integrity)
    cb_ = cas.bounding_box()
    check(rows, "volute clears baseplate (gap > 0)", 1, 1 if cb_.min.Z >= p["base_H"] - 25 else 0, 0, "geometry")
    name = f"centrifugal_pump_nps{sizes.nps_key(nps).replace('.', 'p')}"
    return Asset(name, parts, ports, meta), rows
