"""Shared vessel geometry: 2:1 ellipsoidal heads, shells, flanged nozzles, manways,
ladders and tag plates. Millimetres; Z up.
"""
from __future__ import annotations

import math

from build123d import (
    Axis, Box, Compound, Cylinder, Plane, Polyline, Pos, Rot, Solid, Spline, Wire, make_face, revolve,
)

from . import sizes
from .common import AssetPart, Port, check, flange_disc, hex_nut, nozzle_bolting, place_on_axis, stud

# NPS 20 Class 150 manway flange (ASME B16.5 values beyond the NPS 2-12 table: to verify)
MANWAY = {"neck_od": 508.0, "o": 698.5, "tf": 41.1, "bc": 635.0, "n_bolts": 20, "bolt": 28.6, "hole": 31.8}


def head_2to1(R: float, z_tangent: float, up: bool) -> Solid:
    """2:1 ellipsoidal head (depth R/2) on a shell of radius R, tangent line at z_tangent.
    Revolved in four 90 deg pieces (a full revolution of a curved face may not mesh)."""
    h = R / 2
    n = 24
    pts = [(R * math.cos(t), h * math.sin(t)) for t in (math.pi / 2 * i / n for i in range(n + 1))]
    curve = Spline(*[(x, 0, z) for x, z in pts])                       # (R,0) -> (0,h) in XZ
    closing = Polyline((0, 0, h), (0, 0, 0), (R, 0, 0))               # down the axis, out to R
    profile = make_face(Wire([curve, *closing.edges()]))
    q = revolve(profile, Axis.Z, 90)
    head = q + Rot(0, 0, 90) * q + Rot(0, 0, 180) * q + Rot(0, 0, 270) * q
    if not up:
        head = Rot(180, 0, 0) * head
    return Pos(0, 0, z_tangent) * head


def nozzle(nps, face_center, outward, neck_len: float) -> Solid:
    """Flanged nozzle (neck + B16.5 raised-face flange); raised face at face_center."""
    p, f = sizes.pipe(nps), sizes.flange(nps)
    t = f["rf_height"] + f["tf_thickness"]
    neck = Pos(-(neck_len + t) / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(p["od"] / 2, neck_len - t + 1)
    noz = neck + Rot(0, 90, 0) * flange_disc(nps, p["id"])
    noz -= Pos(-neck_len / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(p["id"] / 2, neck_len + 2)
    return place_on_axis(noz, face_center, outward)


def manway(face_center, outward, neck_len: float, low: bool = False) -> tuple[Solid, Solid, list]:
    """NPS 20 manway: neck + flange (body), bolted blind cover with handle, studs + nuts."""
    m = MANWAY
    neck = Pos(-neck_len / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(m["neck_od"] / 2, neck_len)
    flange = Pos(-m["tf"] / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(m["o"] / 2, m["tf"])
    body = neck + flange
    cover = Pos(m["tf"] / 2 + 3, 0, 0) * Rot(0, 90, 0) * Cylinder(m["o"] / 2, m["tf"])
    handle = Pos(m["tf"] + 3 + 45, 0, 0) * Box(20, 220, 20) + Pos(m["tf"] + 3 + 22, 100, 0) * Box(45, 20, 20) + \
        Pos(m["tf"] + 3 + 22, -100, 0) * Box(45, 20, 20)
    bolts = []
    for k in range(m["n_bolts"]):
        a = 2 * math.pi * (k + 0.5) / m["n_bolts"]
        y, z = m["bc"] / 2 * math.cos(a), m["bc"] / 2 * math.sin(a)
        L = 2 * m["tf"] + 3 + 2.2 * m["bolt"]
        bolts.append(Pos(m["tf"] / 2 + 1.5, y, z) * Rot(0, 90, 0) * stud(m["bolt"], L))
        for x in (-m["tf"] - 0.45 * m["bolt"], m["tf"] + 3 + 0.45 * m["bolt"] + 1):
            bolts.append(Pos(x, y, z) * Rot(0, 90, 0) * Rot(0, 0, 30) * hex_nut(1.5 * m["bolt"] + 3.2,
                                                                                  0.9 * m["bolt"], m["bolt"], low))
    place = lambda s: place_on_axis(s, face_center, outward)
    return place(body), place(cover + handle), [place(b) for b in bolts]


def ladder(x: float, y: float, z0: float, z1: float, along: str = "x", width: float = 450.0) -> Solid:
    """Vertical ladder: two flat-bar rails + round rungs every 300 mm (EN ISO 14122-4 pitch)."""
    rails = None
    for s in (-1, 1):
        off = (s * width / 2, 0) if along == "x" else (0, s * width / 2)
        r = Pos(x + off[0], y + off[1], (z0 + z1) / 2) * Box(12 if along == "y" else 60, 60 if along == "y" else 12,
                                                            z1 - z0)
        rails = r if rails is None else rails + r
    rungs = []
    z = z0 + 300
    while z < z1 - 100:
        rung = Pos(x, y, z) * (Rot(0, 90, 0) if along == "x" else Rot(90, 0, 0)) * Cylinder(12, width)
        rungs.append(rung)
        z += 300
    return Compound(children=[rails, *rungs])


def top_platform(x_c: float, y_out: float, y_in: float, z: float, width: float = 900.0,
                 opening: float = 500.0) -> Compound:
    """Small landing platform (grating + toe plates) with handrails (top 1100 / knee 550 mm)
    on the outer and side edges, leaving an opening of `opening` mm for the ladder.
    The platform spans x_c +- width/2 and y from y_out (outer edge) to y_in (shell side)."""
    t = 30.0
    xs = (x_c - width / 2, x_c + width / 2)
    depth = abs(y_in - y_out)
    yc = (y_in + y_out) / 2
    grating = Pos(x_c, yc, z - t / 2) * Box(width, depth, t)
    toe = Pos(x_c, y_out, z + 50) * Box(width, 6, 100)
    parts = [grating, toe]
    for x in xs:  # side toe plates, posts, rails
        parts.append(Pos(x, yc, z + 50) * Box(6, depth, 100))
        for y in (y_out, y_in + 150 * (1 if y_out < y_in else -1)):
            parts.append(Pos(x, y, z + 550) * Cylinder(20, 1100))
        for h in (550, 1100):
            parts.append(Pos(x, yc, z + h) * Rot(90, 0, 0) * Cylinder(17, depth))
    seg = (width - opening) / 2                       # outer rail split around the ladder opening
    for xm in (xs[0] + seg / 2, xs[1] - seg / 2):
        for h in (550, 1100):
            parts.append(Pos(xm, y_out, z + h) * Rot(0, 90, 0) * Cylinder(17, seg))
    return Compound(children=parts)


def saddle(x_s: float, R: float, za: float) -> tuple:
    """Horizontal-vessel saddle at x_s: base plate, web, three ribs, 120 deg wear plate, 2 anchors."""
    shell_cut = Pos(x_s, 0, za) * Rot(0, 90, 0) * Cylinder(R + 10, 600)
    W = 0.90 * 2 * R
    base = Pos(x_s, 0, 10) * Box(260, W, 20)
    web = Pos(x_s, 0, za / 2) * Box(16, 0.84 * 2 * R, za) - shell_cut
    web -= Pos(x_s, 0, za + 0.5 * R) * Box(40, 3 * R, 2 * R)
    ribs = None
    for y in (-0.36 * 2 * R, 0, 0.36 * 2 * R):
        rib = Pos(x_s, y, za / 2) * Box(240, 14, za) - shell_cut
        rib -= Pos(x_s, y, za + 0.5 * R) * Box(300, 40, 2 * R)
        ribs = rib if ribs is None else ribs + rib
    wear = Pos(x_s, 0, za) * Rot(0, 90, 0) * (Cylinder(R + 10, 320) - Cylinder(R, 330))
    wear -= Pos(x_s, 0, za - R * math.cos(math.radians(60)) + R) * Box(400, 3 * R, 2 * R)
    anchors = []
    for y in (-W / 2 + 70, W / 2 - 70):
        anchors += [Pos(x_s, y, 55) * stud(24, 80), Pos(x_s, y, 32) * hex_nut(41, 24, 24, True)]
    return base + web + ribs + wear, anchors


def seam_bands(shape, axis: str, positions: list[float], r: float, za: float = 0.0, depth: float = 3.0,
               width: float = 8.0):
    """Cut shallow circumferential grooves (insulation jacket overlaps) into a cylinder."""
    for p in positions:
        ring = Cylinder(r + 5, width) - Cylinder(r - depth, width + 2)
        ring = (Pos(p, 0, za) * Rot(0, 90, 0) * ring) if axis == "x" else (Pos(0, 0, p) * ring)
        shape -= ring
    return shape


def ring_platform(r_in: float, r_out: float, a0_deg: float, a1_deg: float, z: float,
                  gap_deg: tuple | None = None, open_end: bool = False) -> Compound:
    """Circular platform segment around a column (grating + toe plate + handrail on the outer arc),
    from azimuth a0 to a1. gap_deg=(g0, g1): opening in the outer handrail; open_end: no end rail
    at a1 (the ladder arrives there)."""
    from build123d import Polygon, extrude as _extrude

    def sector(r1, r2, za, zb, b0=a0_deg, b1=a1_deg):
        n = max(4, int(abs(b1 - b0) / 6))
        pts = [(r2 * math.cos(math.radians(b0 + (b1 - b0) * i / n)), r2 * math.sin(math.radians(b0 + (b1 - b0) * i / n)))
               for i in range(n + 1)]
        pts += [(r1 * math.cos(math.radians(b1 - (b1 - b0) * i / n)), r1 * math.sin(math.radians(b1 - (b1 - b0) * i / n)))
                for i in range(n + 1)]
        return Pos(0, 0, za) * _extrude(Polygon(*pts, align=None), zb - za)

    parts = [sector(r_in, r_out, z - 30, z), sector(r_out - 6, r_out, z, z + 100)]
    spans = [(a0_deg, a1_deg)] if not gap_deg else [(a0_deg, gap_deg[0]), (gap_deg[1], a1_deg)]
    for b0, b1 in spans:
        if b1 - b0 < 1:
            continue
        for h in (550, 1100):                             # knee + top rail as thin arc sectors
            parts.append(sector(r_out - 30, r_out, z + h - 17, z + h + 17, b0, b1))
        n_posts = max(2, int(abs(b1 - b0) / 15) + 1)
        for i in range(n_posts):
            a = math.radians(b0 + (b1 - b0) * i / (n_posts - 1))
            parts.append(Pos((r_out - 15) * math.cos(a), (r_out - 15) * math.sin(a), z + 550) * Cylinder(20, 1100))
    for b in ((a0_deg,) if open_end else (a0_deg, a1_deg)):  # end rails back to the shell
        a = math.radians(b)
        rm = (r_in + r_out) / 2
        for h in (550, 1100):
            parts.append(Pos(rm * math.cos(a), rm * math.sin(a), z + h) * Rot(0, 0, b) * Box(r_out - r_in, 30, 34))
    return Compound(children=parts)


CAGE_R, CAGE_LEG, LADDER_HALF_W = 360.0, 300.0, 225.0   # hoop arc radius, straight leg depth, rail offset


def cage_hoop_path(dist: float) -> list[tuple[float, float]]:
    """Centreline of one cage hoop in plan (local frame: ladder plane at y = -dist, outward = -Y).
    Starts ON the left rail, flares out to the arc, wraps the climbing space, ends ON the right rail."""
    yc = -dist - CAGE_LEG                                  # arc centre (climbing space centre line)
    pts = [(-LADDER_HALF_W, -dist)]
    for i in range(13):                                    # 180 -> 360 deg, passing through the far side
        a = math.radians(180 + 180 * i / 12)
        pts.append((CAGE_R * math.cos(a), yc + CAGE_R * math.sin(a)))
    pts.append((LADDER_HALF_W, -dist))
    return pts


def _bar_along(p, q, z: float, thick: float = 8.0, height: float = 50.0) -> Solid:
    """Flat bar from p to q in plan (slightly overlapping the next bar), bottom at z."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    L = math.hypot(dx, dy) + thick
    return Pos((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, z + height / 2) * Rot(0, 0, math.degrees(math.atan2(dy, dx))) \
        * Box(L, thick, height)


def ladder_cage(azimuth_deg: float, dist: float, z0: float, z1: float, skip: list | None = None):
    """Safety cage fixed to the ladder: U hoops every 900 mm from 2.3 m, each starting and ending on
    the side rails and wrapping the climbing space outside the ladder, tied by 5 vertical straps.
    skip: [(za, zb), ...] height ranges left open (landings). Returns (cage, hoops)."""
    skip = skip or []
    is_open = lambda z: any(za <= z <= zb for za, zb in skip)
    cuts = sorted({max(z0, 2300.0), z1, *[v for r in skip for v in r if max(z0, 2300.0) < v < z1]})
    segments = [(a, b) for a, b in zip(cuts, cuts[1:]) if b - a > 300 and not is_open((a + b) / 2)]
    path = cage_hoop_path(dist)
    yc = -dist - CAGE_LEG
    hoops, straps = [], []
    for a_z, b_z in segments:
        z = a_z
        while z <= b_z - 50:
            hoops.append(Compound(children=[_bar_along(p, q, z) for p, q in zip(path, path[1:])]))
            z += 900
        for k in range(5):                                 # straps on the arc, tangent to it
            a = math.radians(210 + 30 * k)
            x, y = CAGE_R * math.cos(a), yc + CAGE_R * math.sin(a)
            straps.append(Pos(x, y, (a_z + b_z) / 2) * Rot(0, 0, math.degrees(a) + 90) * Box(40, 8, b_z - a_z))
    hoops = [to_azimuth(h, azimuth_deg) for h in hoops]
    straps = [to_azimuth(s, azimuth_deg) for s in straps]
    return Compound(children=hoops + straps), hoops


def _inside(pt, poly) -> bool:
    """Even-odd point-in-polygon test (plan)."""
    x, y = pt
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def cage_checks(rows: list, ladder, hoops: list, dist: float) -> None:
    """Every hoop touches both side rails; in plan the hoop (closed along the rail line) encloses the
    ladder centreline and the climbing-space centre.
    `ladder`: the placed ladder compound (rails = its two tall solids, in final position)."""
    from .common import check
    rails = [s for s in ladder.solids() if s.bounding_box().size.Z > 1000]
    check(rows, "ladder side rails found", 2, len(rails), 0, "geometry")
    touching = sum(1 for h in hoops if all(h.distance_to(r) <= 0.5 for r in rails))
    check(rows, "cage hoops touching both ladder rails", len(hoops), touching, 0, "EN ISO 14122-4")
    path = cage_hoop_path(dist)
    encl = int(_inside((0.0, -dist - 10.0), path) and _inside((0.0, -dist - CAGE_LEG - 50.0), path))
    check(rows, "cage encloses ladder centreline + climbing space", 1, encl, 0, "EN ISO 14122-4")
    depth = max(-y for _, y in path) - dist
    check(rows, "cage depth from ladder (mm, 650-800)", 700, depth, 100, "EN ISO 14122-4")


MIN_ACCESS_GAP = 100.0   # mm: ladders/platforms keep this clear of nozzles, flanges, bolts, manways


def to_azimuth(shape, azimuth_deg: float):
    """Rotate a shape built on the -Y side (azimuth 270 deg) to the given azimuth about Z."""
    return Rot(0, 0, azimuth_deg - 270.0) * shape


def ladder_at(azimuth_deg: float, dist: float, z0: float, z1: float, shell_r: float,
              bracket_z: list[float]) -> Compound:
    """Ladder at a given azimuth, `dist` from the vessel axis, with brackets back to the shell."""
    lad = ladder(0, -dist, z0, z1, along="x")
    brackets = [Pos(s * 225, -(dist + shell_r) / 2, z) * Box(40, dist - shell_r + 20, 12)
                for z in bracket_z for s in (-1, 1)]
    return to_azimuth(Compound(children=[lad, *brackets]), azimuth_deg)


def head_platform(azimuth_deg: float, r_in: float, r_out: float, z: float, head_z_at, width: float = 900.0):
    """Landing over a vertical vessel's top head on the ladder side: grating from r_in to
    r_out (radial, from the axis), handrails, and two posts down to the head surface.
    head_z_at(rho) -> z of the head surface at radius rho."""
    plat = top_platform(0, -r_out, -r_in, z, width=width)
    posts = []
    r_post = r_in + 120                                    # posts near the inner edge stand on the head
    for x in (-width / 2 + 60, width / 2 - 60):
        z_head = head_z_at(math.hypot(x, r_post))
        if z_head is not None and z_head < z - 30:
            posts.append(Pos(x, -r_post, (z - 30 + z_head) / 2) * Box(60, 60, z - 30 - z_head + 20))
    return to_azimuth(Compound(children=[plat, *posts]), azimuth_deg)


def clearance_checks(rows: list, label: str, access, keepouts: dict, min_gap: float = MIN_ACCESS_GAP) -> float:
    """Min distance from an access structure to every keep-out (nozzle + its bolting, manway).
    Adds one row per keep-out and returns the overall minimum."""
    from .common import check_min
    worst = 1e9
    for name, shape in keepouts.items():
        d = access.distance_to(shape)
        worst = min(worst, d)
        check_min(rows, f"{label} clear of {name} (mm)", min_gap, d, "access rule")
    return worst


def tag_plate(center, width: float = 300.0, height: float = 120.0) -> Solid:
    """Thin plate facing -Y with its centre at `center` (texture applied in Blender)."""
    return Pos(*center) * Box(width, 4, height)


def nozzle_set(defs: list[dict]) -> tuple[list, list, list, list]:
    """defs: {name, nps, face, out, neck}. Returns (solids, ports, bolts_hi, bolts_lo)."""
    solids, ports, bolts, bolts_lo = [], [], [], []
    for d in defs:
        solids.append(nozzle(d["nps"], d["face"], d["out"], d["neck"]))
        ports.append(Port(d["name"], list(d["face"]), list(d["out"])))
        bolts += nozzle_bolting(d["nps"], d["face"], d["out"])
        bolts_lo += nozzle_bolting(d["nps"], d["face"], d["out"], low=True)
    return solids, ports, bolts, bolts_lo


def nozzle_checks(rows: list, body: Solid, defs: list[dict]) -> None:
    from .common import flange_checks
    for d in defs:
        flange_checks(rows, d["name"], body, d["face"], d["out"], d["nps"], sizes.pipe(d["nps"])["id"])


def connected_check(rows: list, label: str, shape) -> None:
    check(rows, f"{label} is one connected solid", 1, len(shape.solids()), 0, "geometry")
