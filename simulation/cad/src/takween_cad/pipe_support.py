"""Pipe supports (recolourable), built for a variable height:

* `pipe_support_tpost`  - T-post stanchion: base plate with gussets and anchor bolts, round post,
  short I-beam cross-head and a welded pipe shoe with a curved saddle.
* `pipe_support_frame`  - two-post goalpost for elevated headers: two square-tube posts on base
  plates, I-beam cross-beam and the same pipe shoe at mid-span.

Height contract (the viewer sets the height):
  posts are modelled 1000 mm tall from the floor with their node origin (pivot) on the floor,
  so scaling the post node in Y gives any height; the cross-head node (`head`) has its origin
  on top of the post (z = 1000 mm) and is only translated.  `port_pipe` = pipe centreline for
  the NPS the shoe was built for (default 6); for other sizes the viewer scales the head.
Pipe axis = X.  Default paint zone `paint_support` (RAL 7035 light grey).
"""
from __future__ import annotations

from build123d import Box, Compound, Cylinder, Pos, Rot

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import extent

POST_H = 1000.0          # modelled post height (scaled by the viewer)
BEAM_H = 100.0           # I-beam depth (IPE 100-like)
SHOE_BASE_T = 12.0
SHOE_WEB_H = 90.0
SHOE_LEN = 250.0         # along the pipe
SADDLE_T = 8.0


def i_beam(length: float, h: float = BEAM_H, b: float = 55.0, tw: float = 4.1, tf: float = 5.7):
    """I-beam along Y, bottom flange at z = 0."""
    top = Pos(0, 0, h - tf / 2) * Box(b, length, tf)
    bot = Pos(0, 0, tf / 2) * Box(b, length, tf)
    web = Pos(0, 0, h / 2) * Box(tw, length, h - 2 * tf)
    return top + bot + web


def shoe(nps: float, z0: float):
    """Pipe shoe standing on z0: base plate, two webs, curved saddle (120 deg) under the pipe."""
    r = sizes.pipe(nps)["od"] / 2
    base = Pos(0, 0, z0 + SHOE_BASE_T / 2) * Box(SHOE_LEN, 150, SHOE_BASE_T)
    z_web = z0 + SHOE_BASE_T
    z_pipe = z_web + SHOE_WEB_H + r            # pipe centre
    webs = []
    for y in (-35.0, 35.0):
        w = Pos(0, y, z_web + SHOE_WEB_H / 2 + 10) * Box(SHOE_LEN - 20, 10, SHOE_WEB_H + 20)
        webs.append(w - Pos(0, 0, z_pipe) * Rot(0, 90, 0) * Cylinder(r + 1, SHOE_LEN + 10))
    saddle = Pos(0, 0, z_pipe) * Rot(0, 90, 0) * (Cylinder(r + SADDLE_T, SHOE_LEN) - Cylinder(r, SHOE_LEN + 2))
    cut = Pos(0, 0, z_pipe + (r + SADDLE_T) * 0.5 + 400) * Box(SHOE_LEN + 20, 2 * r + 60, 800)  # keep the lower 120 deg
    saddle = saddle - cut
    part = base + saddle
    for w in webs:
        part = part + w
    return part, z_pipe


def base_plate(x: float, y: float, size: float = 300.0, t: float = 20.0, post_r: float = 57.0):
    plate = Pos(x, y, t / 2) * Box(size, size, t)
    gussets = []
    for a in range(4):
        ang = a * 90.0
        g = Pos(x, y, t) * Rot(0, 0, ang) * Pos(post_r + 45, 0, 45) * Box(90, 8, 90)
        cut = Pos(x, y, t) * Rot(0, 0, ang) * Pos(post_r + 90, 0, 90) * Rot(0, 45, 0) * Box(130, 12, 130)
        gussets.append(g - cut)
    return plate, gussets


def anchors(x: float, y: float, off: float = 110.0, t: float = 20.0):
    out = []
    for dx in (-off, off):
        for dy in (-off, off):
            out.append(Pos(x + dx, y + dy, t + 15) * Cylinder(8, 30))                    # stud
            out.append(Pos(x + dx, y + dy, t + 7) * Cylinder(14, 14))                  # nut (round, low poly)
            out.append(Pos(x + dx, y + dy, t + 1.5) * Cylinder(17, 3))                     # washer
    return out


def build_tpost(nps: float = 6) -> tuple[Asset, list]:
    post_r = 114.3 / 2
    post = Pos(0, 0, POST_H / 2) * (Cylinder(post_r, POST_H) - Cylinder(post_r - 6, POST_H + 2))
    cap = Pos(0, 0, POST_H - 6) * Cylinder(post_r + 8, 12)
    plate, gussets = base_plate(0, 0, post_r=post_r)
    beam = Pos(0, 0, POST_H) * i_beam(450)
    s, z_pipe = shoe(nps, POST_H + BEAM_H)
    head = cap + beam + s
    base = plate
    for g in gussets:
        base = base + g
    parts = [
        AssetPart("base", base, "paint_light_grey", zone="paint_support", angular_tol=0.3, linear_tol=0.3),
        AssetPart("post", post, "paint_light_grey", zone="paint_support", angular_tol=0.2, linear_tol=0.2,
                  pivot=[0, 0, 0], axis=[0, 0, 1]),
        AssetPart("head", head, "paint_light_grey", zone="paint_support", angular_tol=0.2, linear_tol=0.2,
                  pivot=[0, 0, POST_H], axis=[0, 0, 1]),
        AssetPart("anchor_bolts", Compound(children=anchors(0, 0)), "steel_bolting", angular_tol=0.6, linear_tol=0.5),
    ]
    ports = [Port("port_pipe", [0, 0, z_pipe], [0, 0, 1])]
    meta = {"type": "support", "subtype": "t_post", "nps": nps, "rating": None,
            "height_contract": {"post_node": "post", "head_node": "head", "post_modelled_mm": POST_H,
                                "pipe_above_post_top_mm": round(z_pipe - POST_H, 1)},
            "note": "Scale node 'post' in Y and move 'head' to set the height; base stays on the floor.",
            "detail_view": {"target_mm": [0, 0, POST_H + 100], "distance_mm": 1100, "direction": [0.8, -1.0, 0.5]}}
    rows = []
    check(rows, "shoe saddle radius = pipe OD/2", sizes.pipe(nps)["od"] / 2, z_pipe - (POST_H + BEAM_H + SHOE_BASE_T + SHOE_WEB_H), 0.01, "B36.10")
    check(rows, "post OD (NPS 4 post)", 114.3, extent(post, 0), 0.2, "B36.10")
    check(rows, "base plate width", 300.0, extent(plate, 0), 0.1, "design")
    check(rows, "head cap seats on post top (12 mm socket)", POST_H - 12, head.bounding_box().min.Z, 0.5, "contract")
    return Asset("pipe_support_tpost", parts, ports, meta), rows


def build_frame(nps: float = 6, span: float = 1000.0) -> tuple[Asset, list]:
    a = 100.0
    parts = []
    bases, posts = [], []
    for side, y in (("l", -span / 2), ("r", span / 2)):
        post = Pos(0, y, POST_H / 2) * (Box(a, a, POST_H) - Box(a - 12, a - 12, POST_H + 2))
        plate, gussets = base_plate(0, y, size=260, post_r=a / 2)
        b = plate
        for g in gussets:
            b = b + g
        bases.append(b)
        posts.append(post)
        parts.append(AssetPart(f"post_{side}", post, "paint_light_grey", zone="paint_support", angular_tol=0.2,
                               linear_tol=0.2, pivot=[0, y, 0], axis=[0, 0, 1]))
    parts.insert(0, AssetPart("base", Compound(children=bases), "paint_light_grey", zone="paint_support",
                              angular_tol=0.3, linear_tol=0.3))
    beam = Pos(0, 0, POST_H) * i_beam(span + a + 80, h=120, b=64, tw=4.4, tf=6.3)
    caps = [Pos(0, y, POST_H - 5) * Box(a + 20, a + 20, 10) for y in (-span / 2, span / 2)]
    s, z_pipe = shoe(nps, POST_H + 120)
    head = beam + s + caps[0] + caps[1]
    parts.append(AssetPart("head", head, "paint_light_grey", zone="paint_support", angular_tol=0.2,
                           linear_tol=0.2, pivot=[0, 0, POST_H], axis=[0, 0, 1]))
    bolts = anchors(0, -span / 2, off=95) + anchors(0, span / 2, off=95)
    parts.append(AssetPart("anchor_bolts", Compound(children=bolts), "steel_bolting", angular_tol=0.6, linear_tol=0.5))
    ports = [Port("port_pipe", [0, 0, z_pipe], [0, 0, 1])]
    meta = {"type": "support", "subtype": "frame_2post", "nps": nps, "rating": None, "span_mm": span,
            "height_contract": {"post_nodes": ["post_l", "post_r"], "head_node": "head", "post_modelled_mm": POST_H,
                                "pipe_above_post_top_mm": round(z_pipe - POST_H, 1)},
            "note": "Scale the post nodes in Y and move 'head' to set the height.",
            "detail_view": {"target_mm": [0, 0, POST_H + 100], "distance_mm": 1800, "direction": [0.9, -1.0, 0.5]}}
    rows = []
    check(rows, "post spacing", span, abs(posts[1].bounding_box().center().Y - posts[0].bounding_box().center().Y), 0.1, "design")
    check(rows, "cap plates seat on post tops", POST_H - 10, head.bounding_box().min.Z, 0.5, "contract")
    check(rows, "shoe centred on beam", 0.0, s.bounding_box().center().Y, 0.5, "design")
    return Asset("pipe_support_frame", parts, ports, meta), rows


def build(nps: float = 6) -> tuple[Asset, list]:
    return build_tpost(nps)

