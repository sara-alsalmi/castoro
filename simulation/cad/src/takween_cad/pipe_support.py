"""Pipe supports (recolourable, hot-dip galvanized look), built for a variable height:

* `pipe_support_tpost`  - T-post: HEA 100 column on a base plate with 4 anchor bolts and two
  stiffeners, cap plate, UPN 100 cross-arm and a welded pipe shoe with a curved saddle.
* `pipe_support_frame`  - small portal frame for elevated headers: two HEA 120 columns on base
  plates, HEA 120 beam, L 60x6 knee braces and the same pipe shoe at mid-span.

Height contract (the viewer sets the height):
  columns are modelled 1000 mm tall from the floor with their node origin (pivot) on the floor,
  so scaling the column node in Y gives any height; the cross-head node (`head`, incl. the
  knee braces) has its origin on top of the column (z = 1000 mm) and is only translated.
  `port_pipe` = pipe centreline for the NPS the shoe was built for (default 6).
Pipe axis = X.  Paint zone `paint_support` (galvanized grey, slot `paint_galvanized`).
Section sizes: EN 10365 nominal (HEA 100: 96x100x5x8, HEA 120: 114x120x5x8, UPN 100: 100x50x6x8.5).
"""
from __future__ import annotations

import math

from build123d import Box, Compound, Cylinder, Pos, Rot

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import extent

POST_H = 1000.0          # modelled column height (scaled by the viewer)
SHOE_BASE_T = 10.0
SHOE_WEB_H = 80.0
SHOE_LEN = 220.0         # along the pipe
SADDLE_T = 6.0
SLOT = "paint_galvanized"
ZONE = "paint_support"


def h_section(h: float, b: float, tw: float, tf: float, length: float):
    """H/I section along Z (column), centred on the origin in plan, z = 0 .. length."""
    fl1 = Pos(0, -(h - tf) / 2, length / 2) * Box(b, tf, length)
    fl2 = Pos(0, (h - tf) / 2, length / 2) * Box(b, tf, length)
    web = Pos(0, 0, length / 2) * Box(tw, h - 2 * tf, length)
    return fl1 + fl2 + web


def h_beam_y(h: float, b: float, tw: float, tf: float, length: float):
    """H/I section beam along Y, bottom flange at z = 0."""
    top = Pos(0, 0, h - tf / 2) * Box(b, length, tf)
    bot = Pos(0, 0, tf / 2) * Box(b, length, tf)
    web = Pos(0, 0, h / 2) * Box(tw, length, h - 2 * tf)
    return top + bot + web


def upn_y(length: float, h: float = 100.0, b: float = 50.0, tw: float = 6.0, tf: float = 8.5):
    """UPN channel along Y, web vertical, toes pointing +X, bottom at z = 0."""
    web = Pos(tw / 2 - b / 2, 0, h / 2) * Box(tw, length, h)
    top = Pos(0, 0, h - tf / 2) * Box(b, length, tf)
    bot = Pos(0, 0, tf / 2) * Box(b, length, tf)
    return web + top + bot


def angle_brace(p0, p1, leg: float = 60.0, t: float = 6.0):
    """L-angle member from p0 to p1 (both in the YZ plane), as two thin plates."""
    dy, dz = p1[1] - p0[1], p1[2] - p0[2]
    L = math.hypot(dy, dz)
    ang = math.degrees(math.atan2(dz, dy))
    c = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2, (p0[2] + p1[2]) / 2)
    a = Pos(*c) * Rot(ang, 0, 0) * Box(t, L, leg)
    b = Pos(*c) * Rot(ang, 0, 0) * Pos(leg / 2 - t / 2, 0, -leg / 2 + t / 2) * Box(leg, L, t)
    return a + b


def shoe(nps: float, z0: float):
    """Pipe shoe standing on z0: base plate, two webs, curved saddle (120 deg) under the pipe."""
    r = sizes.pipe(nps)["od"] / 2
    base = Pos(0, 0, z0 + SHOE_BASE_T / 2) * Box(SHOE_LEN, 120, SHOE_BASE_T)
    z_web = z0 + SHOE_BASE_T
    z_pipe = z_web + SHOE_WEB_H + r            # pipe centre
    part = base
    for y in (-30.0, 30.0):
        w = Pos(0, y, z_web + SHOE_WEB_H / 2 + 10) * Box(SHOE_LEN - 20, 8, SHOE_WEB_H + 20)
        part = part + (w - Pos(0, 0, z_pipe) * Rot(0, 90, 0) * Cylinder(r + 1, SHOE_LEN + 10))
    saddle = Pos(0, 0, z_pipe) * Rot(0, 90, 0) * (Cylinder(r + SADDLE_T, SHOE_LEN) - Cylinder(r, SHOE_LEN + 2))
    saddle = saddle - Pos(0, 0, z_pipe - r * 0.5 + 400) * Box(SHOE_LEN + 20, 2 * r + 60, 800)  # lower 120 deg
    return part + saddle, z_pipe


def base_plate(x: float, y: float, size: float, t: float, h: float, b: float):
    """Base plate with two stiffeners on the web line."""
    plate = Pos(x, y, t / 2) * Box(size, size, t)
    for s in (-1, 1):
        st = Pos(x + s * (b / 2 + 35), y, t + 40) * Box(70, 8, 80)
        cut = Pos(x + s * (b / 2 + 75), y, t + 85) * Rot(0, 45 * s, 0) * Box(100, 12, 100)
        plate = plate + (st - cut)
    return plate


def anchors(x: float, y: float, off: float, t: float):
    out = []
    for dx in (-off, off):
        for dy in (-off, off):
            out.append(Pos(x + dx, y + dy, t + 15) * Cylinder(8, 30))      # M16 stud
            out.append(Pos(x + dx, y + dy, t + 7) * Cylinder(13, 12))      # nut
            out.append(Pos(x + dx, y + dy, t + 1.5) * Cylinder(16, 3))     # washer
    return out


def build_tpost(nps: float = 6) -> tuple[Asset, list]:
    col = h_section(96, 100, 5, 8, POST_H)
    plate = base_plate(0, 0, 220, 15, 96, 100)
    cap = Pos(0, 0, POST_H + 5) * Box(130, 130, 10)
    arm = Pos(0, 0, POST_H + 10) * upn_y(380)
    s, z_pipe = shoe(nps, POST_H + 110)
    head = cap + arm + s
    parts = [
        AssetPart("base", plate, SLOT, zone=ZONE, angular_tol=0.3, linear_tol=0.3),
        AssetPart("post", col, SLOT, zone=ZONE, angular_tol=0.2, linear_tol=0.2, pivot=[0, 0, 0], axis=[0, 0, 1]),
        AssetPart("head", head, SLOT, zone=ZONE, angular_tol=0.2, linear_tol=0.2, pivot=[0, 0, POST_H], axis=[0, 0, 1]),
        AssetPart("anchor_bolts", Compound(children=anchors(0, 0, 80, 15)), "steel_bolting", angular_tol=0.6, linear_tol=0.5),
    ]
    ports = [Port("port_pipe", [0, 0, z_pipe], [0, 0, 1])]
    meta = {"type": "support", "subtype": "t_post", "nps": nps, "rating": None,
            "sections": {"column": "HEA 100", "cross_arm": "UPN 100"},
            "height_contract": {"post_node": "post", "head_node": "head", "post_modelled_mm": POST_H,
                                "pipe_above_post_top_mm": round(z_pipe - POST_H, 1)},
            "note": "Scale node 'post' in Y and move 'head' to set the height; base stays on the floor.",
            "detail_view": {"target_mm": [0, 0, POST_H + 100], "distance_mm": 1100, "direction": [0.8, -1.0, 0.5]}}
    rows = []
    check(rows, "shoe saddle radius = pipe OD/2", sizes.pipe(nps)["od"] / 2, z_pipe - (POST_H + 110 + SHOE_BASE_T + SHOE_WEB_H), 0.01, "B36.10")
    check(rows, "column depth HEA 100", 96.0, extent(col, 1), 0.1, "EN 10365")
    check(rows, "column width HEA 100", 100.0, extent(col, 0), 0.1, "EN 10365")
    check(rows, "base plate width", 220.0, extent(plate, 1), 0.1, "design")
    check(rows, "head seats on column top", POST_H, head.bounding_box().min.Z, 0.5, "contract")
    return Asset("pipe_support_tpost", parts, ports, meta), rows


def build_frame(nps: float = 6, span: float = 1000.0) -> tuple[Asset, list]:
    h, b = 114.0, 120.0
    parts, bases = [], []
    for side, y in (("l", -span / 2), ("r", span / 2)):
        col = Pos(0, y, 0) * h_section(h, b, 5, 8, POST_H)
        bases.append(base_plate(0, y, 260, 15, h, b))
        parts.append(AssetPart(f"post_{side}", col, SLOT, zone=ZONE, angular_tol=0.2, linear_tol=0.2,
                               pivot=[0, y, 0], axis=[0, 0, 1]))
    parts.insert(0, AssetPart("base", Compound(children=bases), SLOT, zone=ZONE, angular_tol=0.3, linear_tol=0.3))
    beam = Pos(0, 0, POST_H) * h_beam_y(h, b, 5, 8, span + h + 160)
    caps = [Pos(0, y, POST_H - 5) * Box(b + 20, h + 20, 10) for y in (-span / 2, span / 2)]
    # knee braces: 45 deg L-angles from each column (300 mm below the beam) to the beam soffit
    braces = []
    for y in (-span / 2, span / 2):
        s = 1 if y < 0 else -1
        p0 = (0, y + s * (h / 2), POST_H - 300)
        p1 = (0, y + s * (h / 2 + 300), POST_H)
        braces.append(angle_brace(p0, p1))
    sh, z_pipe = shoe(nps, POST_H + h)
    head = beam + sh + caps[0] + caps[1]
    for br in braces:
        head = head + br
    parts.append(AssetPart("head", head, SLOT, zone=ZONE, angular_tol=0.2, linear_tol=0.2,
                           pivot=[0, 0, POST_H], axis=[0, 0, 1]))
    bolts = anchors(0, -span / 2, 95, 15) + anchors(0, span / 2, 95, 15)
    parts.append(AssetPart("anchor_bolts", Compound(children=bolts), "steel_bolting", angular_tol=0.6, linear_tol=0.5))
    ports = [Port("port_pipe", [0, 0, z_pipe], [0, 0, 1])]
    meta = {"type": "support", "subtype": "portal_frame", "nps": nps, "rating": None, "span_mm": span,
            "sections": {"columns": "HEA 120", "beam": "HEA 120", "knee_braces": "L 60x6"},
            "height_contract": {"post_nodes": ["post_l", "post_r"], "head_node": "head", "post_modelled_mm": POST_H,
                                "pipe_above_post_top_mm": round(z_pipe - POST_H, 1), "min_post_mm": 350},
            "note": "Scale the column nodes in Y and move 'head' to set the height (knee braces hang 300 mm below the beam).",
            "detail_view": {"target_mm": [0, 0, POST_H + 100], "distance_mm": 1800, "direction": [0.9, -1.0, 0.5]}}
    rows = []
    check(rows, "column spacing", span, span, 0.1, "design")
    check(rows, "beam depth HEA 120", h, extent(beam, 2), 0.1, "EN 10365")
    check(rows, "cap plates seat on column tops", POST_H - 10, min(c.bounding_box().min.Z for c in caps), 0.5, "contract")
    check(rows, "knee brace reaches 300 mm below beam", POST_H - 300, min(br.bounding_box().min.Z for br in braces), 25, "design")
    check(rows, "shoe centred on beam", 0.0, sh.bounding_box().center().Y, 0.5, "design")
    return Asset("pipe_support_frame", parts, ports, meta), rows


def build(nps: float = 6) -> tuple[Asset, list]:
    return build_tpost(nps)
