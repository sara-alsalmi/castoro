"""Generic equipment fallback ("general" P&ID symbols, 234 in OPEN100): a clean
packaged unit on a lifting skid - filleted enclosure with panel seams, access door,
louvred vents, roof pad-eyes and a blank tag plate (the viewer prints the tag).

Nominal 1.8 x 1.1 x 1.5 m (assumption). Origin on the floor at the skid centre.
Scaling: uniform scale is safe; non-uniform up to about +-50 % still reads well.
Pipes attach to the face anchors listed in the metadata (no fixed nozzles).
"""
from __future__ import annotations

from pathlib import Path

from build123d import Axis, Box, Compound, Cylinder, GeomType, Pos, Rot, fillet

from .common import Asset, AssetPart, Port, check
from .printed import tag_plate_png
from .vessels import connected_check, tag_plate

OUT = Path(__file__).resolve().parents[2] / "out" / "generic_equipment"
L, W, H = 1800.0, 1100.0, 1300.0       # enclosure
SK_H = 180.0                            # skid height
SK_L, SK_W = L + 200, W + 100


def skid():
    """Two longitudinal C-channels + cross channels + deck, lifting pad-eyes at the corners."""
    parts = None
    for s in (-1, 1):
        ch = Pos(0, s * (SK_W / 2 - 50), SK_H / 2) * Box(SK_L, 100, SK_H)
        ch -= Pos(0, s * (SK_W / 2 - 50) + s * 12, SK_H / 2) * Box(SK_L + 2, 80, SK_H - 2 * 16)  # C-section
        parts = ch if parts is None else parts + ch
    for x in (-SK_L / 2 + 50, 0, SK_L / 2 - 50):
        parts += Pos(x, 0, SK_H / 2) * Box(100, SK_W - 180, SK_H - 20)
    parts += Pos(0, 0, SK_H - 5) * Box(SK_L - 20, SK_W - 20, 10)              # deck plate
    eyes = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            eye = Pos(sx * (SK_L / 2 - 120), sy * (SK_W / 2 + 4), SK_H - 40) * Rot(90, 0, 0) * \
                (Cylinder(45, 20) - Cylinder(20, 24))
            eyes.append(eye)
    return parts, eyes


def enclosure():
    z0 = SK_H
    box = Pos(0, 0, z0 + H / 2) * Box(L, W, H)
    box = fillet(box.edges().filter_by(Axis.Z), 45)
    try:
        box = fillet(box.edges().group_by(Axis.Z)[-1], 25)
    except Exception:
        pass
    for x in (-L / 6, L / 6):                     # vertical panel seams on front/back and roof
        for s in (-1, 1):
            box -= Pos(x, s * W / 2, z0 + H / 2) * Box(4, 4, H - 120)
        box -= Pos(x, 0, z0 + H) * Box(4, W - 120, 4)
    box -= Pos(0, 0, z0 + 60) * (Box(L + 2, W + 2, 4) - Box(L - 6, W - 6, 6))   # plinth seam (3 mm groove)
    # front (-Y): access door, slightly proud, with hinges and handle
    door_w, door_h, xd = 620.0, 1000.0, L / 2 - 60 - 310
    door = Pos(xd, -W / 2 - 3, z0 + 110 + door_h / 2) * Box(door_w, 6, door_h)
    door = fillet(door.edges().filter_by(Axis.Y), 10)
    # louvred vents on both ends (+-X): recessed panel with slanted slats
    vents = []
    for s in (-1, 1):
        box -= Pos(s * L / 2, 0, z0 + H * 0.55) * Box(30, W * 0.55, H * 0.40)
        for k in range(9):
            z = z0 + H * 0.55 - H * 0.18 + k * H * 0.045
            vents.append(Pos(s * (L / 2 - 10), 0, z) * Rot(0, s * 35, 0) * Box(4, W * 0.55 - 10, 44))
    return box, door, vents


def hardware(xd: float):
    z0 = SK_H
    hinges = [Pos(xd + 310, -560.0 - 8, z0 + 110 + z) * Cylinder(10, 90) for z in (180, 820)]
    handle = Pos(xd - 270, -W / 2 - 26, z0 + 110 + 520) * Box(24, 30, 180)
    handle += Pos(xd - 270, -W / 2 - 12, z0 + 110 + 450) * Box(24, 16, 24)
    handle += Pos(xd - 270, -W / 2 - 12, z0 + 110 + 590) * Box(24, 16, 24)
    pads = [Pos(sx * (L / 2 - 150), sy * (W / 2 - 150), z0 + H + 25) * Rot(90, 0, 0) *
            (Cylinder(40, 16) - Cylinder(18, 20)) for sx in (-1, 1) for sy in (-1, 1)]
    return Compound(children=[*hinges, handle, *pads])


def build(nps=6) -> tuple[Asset, list]:
    sk, eyes = skid()
    box, door, vents = enclosure()
    xd = L / 2 - 60 - 310
    hw = hardware(xd)
    plate_c = (-L / 2 + 420, -W / 2 - 3, SK_H + H - 260)
    plate = tag_plate(plate_c, 380, 150)
    tex = tag_plate_png(OUT / "tag_plate.png", 150 / 380)
    parts = [
        AssetPart("enclosure", box, "paint_enclosure", angular_tol=0.3, linear_tol=0.3),
        AssetPart("door", door, "paint_enclosure", angular_tol=0.3, linear_tol=0.3),
        AssetPart("louvres", Compound(children=vents), "paint_dark_grey", angular_tol=0.4, linear_tol=0.4,
                  zone="paint_trim"),
        AssetPart("skid", sk, "paint_dark_grey", angular_tol=0.4, linear_tol=0.4),
        AssetPart("lifting_eyes", Compound(children=eyes), "paint_safety_yellow", angular_tol=0.4, linear_tol=0.4,
                  zone="paint_guard"),
        AssetPart("hardware", hw, "steel_stainless", angular_tol=0.4, linear_tol=0.4),
        AssetPart("tag_plate", plate, "steel_stainless", angular_tol=0.4, linear_tol=0.4, zone="tag_plate",
                  texture={"file": tex.name, "center_mm": list(plate_c), "size_mm": 380}),
    ]
    faces = {"anchor_px": ([L / 2, 0, SK_H + H / 2], [1, 0, 0]), "anchor_nx": ([-L / 2, 0, SK_H + H / 2], [-1, 0, 0]),
             "anchor_py": ([0, W / 2, SK_H + H / 2], [0, 1, 0]), "anchor_ny": ([0, -W / 2, SK_H + H / 2], [0, -1, 0]),
             "anchor_top": ([0, 0, SK_H + H], [0, 0, 1])}
    ports = [Port(k, v[0], v[1]) for k, v in faces.items()]
    meta = {"type": "equipment", "subtype": "generic", "nps": None, "size_mm": [SK_L, SK_W, SK_H + H],
            "origin": "floor level, skid centre",
            "anchors": "port_* names are face anchors (no fixed nozzles): connect pipes to the nearest face",
            "scaling": "uniform safe; non-uniform up to about +-50 %",
            "tag_plate": {"part": "tag_plate", "texture_replaceable": True, "size_mm": [380, 150]},
            "detail_view": {"target_mm": [-L / 2 + 420, -W / 2, SK_H + H - 260], "distance_mm": 1300,
                            "direction": [0.3, -1.0, 0.3]},
            "assumptions": "Nominal size and styling; represents any unclassified equipment."}
    rows = []
    bb = box.bounding_box()
    check(rows, "enclosure length (nominal)", L, bb.max.X - bb.min.X, 0.5, "assumption")
    check(rows, "enclosure width (nominal)", W, bb.max.Y - bb.min.Y, 0.5, "assumption")
    check(rows, "overall height (nominal)", SK_H + H, bb.max.Z, 0.5, "assumption")
    connected_check(rows, "enclosure", box)
    connected_check(rows, "skid", sk)
    return Asset("generic_equipment", parts, [Port(p.name.replace("anchor", "port_anchor"), p.pos, p.dir)
                                               for p in ports], meta), rows
