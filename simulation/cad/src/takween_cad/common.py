"""Shared CAD building blocks: flanges, bolting, nuts, export, dimension checks.

Conventions (all assets):
  * millimetres in CAD (Blender converts to metres)
  * X = pipe/flow axis, Z = up, origin = body centre on the pipe centreline
"""
from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

from build123d import (
    Axis, Compound, Cylinder, GeomType, Part, Pos, RegularPolygon, Rot, Shape, Solid,
    chamfer, export_step, export_stl, extrude,
)

from . import sizes

GASKET_T = 3.2  # mm, 1/8 in ring gasket (assumption, see asme_sizes.json)


# ---------------------------------------------------------------- geometry
def along_x(shape: Shape) -> Shape:
    """Rotate a shape built along +Z so that +Z becomes +X."""
    return Rot(0, 90, 0) * shape


def bolt_angles(n: int) -> list[float]:
    """Bolt holes straddle the centrelines (half-pitch offset), in radians."""
    return [math.radians(180 / n + i * 360 / n) for i in range(n)]


def flange_disc(nps, bore: float) -> Part:
    """Raised-face flange disc along +Z: RF face at z=0, back face at z=-(rf+tf).

    Used for valve end flanges (the body is added behind it).
    """
    f = sizes.flange(nps)
    tf, rf = f["tf_thickness"], f["rf_height"]
    disc = Pos(0, 0, -rf - tf / 2) * Cylinder(f["o_outside_dia"] / 2, tf)
    disc += Pos(0, 0, -rf / 2) * Cylinder(f["r_raised_face_dia"] / 2, rf)
    disc = chamfer(disc.edges().filter_by(GeomType.CIRCLE).group_by(Axis.Z)[0]
                   .filter_by(lambda e: e.radius > f["o_outside_dia"] / 2 - 0.1), 1.5)
    r_bc = f["w_bolt_circle"] / 2
    for a in bolt_angles(int(f["n_bolts"])):
        disc -= Pos(r_bc * math.cos(a), r_bc * math.sin(a), -rf - tf / 2) * Cylinder(f["hole_dia"] / 2, tf * 3)
    disc -= Cylinder(bore / 2, 4 * (tf + rf))
    return disc


def hex_nut(across_flats: float, height: float, hole: float, low: bool = False) -> Part:
    """Heavy hex nut along +Z, centred at the origin, 30 deg chamfered corners.

    low=True: real-time version (flat chamfers, no bore - the stud fills it);
    the true chamfer is baked into the normal map from the high version.
    """
    r_corner = across_flats / math.sqrt(3)
    prism = Pos(0, 0, -height / 2) * extrude(RegularPolygon(r_corner, 6), height)
    if low:  # 30 deg corner chamfer with planar facets (12-gon instead of a cone)
        poly = Pos(0, 0, -height / 2) * extrude(RegularPolygon(r_corner * 1.0, 12), height)
        poly = chamfer(poly.edges().filter_by(Axis.Z, reverse=True), (r_corner - across_flats / 2) * 1.6)
        return prism & poly
    round_ = Cylinder(r_corner, height)
    round_ = chamfer(round_.edges().filter_by(GeomType.CIRCLE), (r_corner - across_flats / 2) * 1.15)
    nut = prism & round_
    return nut - Cylinder(hole / 2, height * 2)


def stud(dia: float, length: float) -> Part:
    s = Cylinder(dia / 2, length)
    return chamfer(s.edges().filter_by(GeomType.CIRCLE), dia * 0.08)


def joint_bolting(nps, x_face: float, outward: int, low: bool = False) -> list[Part]:
    """Studs + 2 nuts per hole for one flanged joint, along X.

    x_face: x of this asset's raised face; outward: +1 or -1 (direction to the mating flange).
    Mating flange = same class WN flange + GASKET_T gasket. low: real-time nuts.
    """
    f, b = sizes.flange(nps), sizes.bolting(nps)
    grip_half = f["tf_thickness"] + f["rf_height"]
    x_gasket = x_face + outward * GASKET_T / 2
    x_back_own = x_face - outward * grip_half
    x_back_mate = x_face + outward * (GASKET_T + grip_half)
    nut_h, af, d = b["nut_height"], b["nut_across_flats"], b["bolt_dia"]
    r_bc = f["w_bolt_circle"] / 2
    parts = []
    for a in bolt_angles(int(f["n_bolts"])):
        y, z = r_bc * math.cos(a), r_bc * math.sin(a)
        parts.append(Pos(x_gasket, y, z) * along_x(stud(d, b["stud_length"])))
        for xb, sgn in ((x_back_own, -outward), (x_back_mate, outward)):
            parts.append(Pos(xb + sgn * nut_h / 2, y, z) * along_x(Rot(0, 0, 30) * hex_nut(af, nut_h, d, low)))
    return parts


def flanged_tube(nps, L: float, tube_r: float, hub_len: float) -> Part:
    """Two raised-face end flanges (faces at x = +-L/2) joined by a tube (no bore yet)."""
    f = sizes.flange(nps)
    x_back = L / 2 - f["rf_height"] - f["tf_thickness"]
    tube = Rot(0, 90, 0) * Cylinder(tube_r, 2 * x_back)
    cone = Solid.make_cone(tube_r * 1.08, tube_r, hub_len)  # short hub behind each flange
    tube += Pos(x_back, 0, 0) * Rot(0, -90, 0) * cone
    tube += Pos(-x_back, 0, 0) * Rot(0, 90, 0) * cone
    # tiny 1 mm bore here; the caller cuts the real bore through everything at the end
    right = Pos(L / 2, 0, 0) * Rot(0, 90, 0) * flange_disc(nps, 1.0)
    left = Pos(-L / 2, 0, 0) * Rot(0, -90, 0) * flange_disc(nps, 1.0)
    return tube + right + left


def place_on_axis(shape: Shape, origin, axis) -> Shape:
    """Move a shape built along +X (at x=0) so that +X -> `axis` and 0 -> `origin`."""
    ax = [float(c) for c in axis]
    if ax == [1, 0, 0]:
        rot = Rot(0, 0, 0)
    elif ax == [-1, 0, 0]:
        rot = Rot(0, 0, 180)
    elif ax == [0, 0, 1]:
        rot = Rot(0, -90, 0)
    elif ax == [0, 0, -1]:
        rot = Rot(0, 90, 0)
    elif ax == [0, 1, 0]:
        rot = Rot(0, 0, 90)
    else:
        rot = Rot(0, 0, -90)
    return Pos(*origin) * rot * shape


def nozzle_bolting(nps, face_center, outward, low: bool = False) -> list[Part]:
    """Joint studs + nuts for a flange whose raised face is at `face_center`, axis `outward`."""
    return [place_on_axis(s, face_center, outward) for s in joint_bolting(nps, 0.0, +1, low)]


# ---------------------------------------------------------------- export
@dataclass
class AssetPart:
    name: str          # sub-object name in Blender/glTF (body, bonnet, stem, ...)
    shape: Shape
    material: str      # material slot (see simulation/assets/README.md)
    angular_tol: float = 0.2   # radians; coarser for small round parts
    linear_tol: float = 0.15   # mm
    pivot: list[float] | None = None   # rotation pivot for animated parts (mm)
    axis: list[float] | None = None    # rotation/translation axis for animated parts
    low_shape: Shape | None = None     # optional simpler real-time shape
    thread: dict | None = None         # {"pitch_mm", "depth_mm", "z_from_mm", "z_to_mm"} -> baked as bump
    zone: str | None = None            # paint zone material name (default from the material slot)
    texture: dict | None = None        # printed texture: {"file", "center_mm", "size_mm"} planar on XZ (faces -Y)


@dataclass
class Port:
    name: str          # port_in / port_out / port_branch / port_suction ...
    pos: list[float]   # mm
    dir: list[float]   # outward unit vector


@dataclass
class Asset:
    name: str
    parts: list[AssetPart]
    ports: list[Port]
    meta: dict = field(default_factory=dict)


def stl_triangles(path: Path) -> int:
    with open(path, "rb") as fh:
        fh.seek(80)
        return struct.unpack("<I", fh.read(4))[0]


def export_asset(asset: Asset, out_dir: Path) -> dict:
    """STEP master (named assembly, exact geometry) + one real-time STL per part
    (low_shape if given, e.g. plain stem whose thread is baked as a normal map)
    + parts.json manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*_hi.stl"):
        old.unlink()
    labelled = []
    manifest_parts = []
    for p in asset.parts:
        shape = p.shape if isinstance(p.shape, (Part, Compound)) else Compound(children=[p.shape])
        shape.label = p.name
        labelled.append(shape)
        stl = out_dir / f"{p.name}.stl"
        export_stl(p.low_shape or shape, stl, tolerance=p.linear_tol, angular_tolerance=p.angular_tol)
        bb = shape.bounding_box()
        manifest_parts.append({
            "name": p.name, "material": p.material, "stl": stl.name,
            "triangles": stl_triangles(stl),
            "bbox_mm": [round(v, 2) for v in (*bb.min, *bb.max)],
            "pivot_mm": p.pivot, "axis": p.axis, "thread": p.thread,
            "zone": p.zone, "texture": p.texture,
        })
    export_step(Compound(children=labelled, label=asset.name), out_dir / f"{asset.name}.step")
    manifest = {
        "asset": asset.name, "units": "mm", "up": "+Z", "flow_axis": "+X",
        "parts": manifest_parts,
        "ports": [{"name": p.name, "pos_mm": p.pos, "dir": p.dir} for p in asset.ports],
        "meta": asset.meta,
    }
    (out_dir / "parts.json").write_text(json.dumps(manifest, indent=1))
    return manifest


# ---------------------------------------------------------------- checks
def circle_edges(shape: Shape, radius: float, tol: float = 0.05) -> list:
    return [e for e in shape.edges().filter_by(GeomType.CIRCLE) if abs(e.radius - radius) < tol]


def measure_flange(shape: Shape, face_center, outward) -> dict:
    """Measure a raised-face flange from the circle edges of `shape`.

    face_center: centre of the raised face; outward: unit axis pointing away from the part.
    Returns od, rf_dia, rf_height, tf, bore, n_holes, hole_dia, bolt_circle (mm).
    """
    import numpy as np
    p0, a = np.array(face_center, float), np.array(outward, float)
    on_axis, off_axis = [], []
    for e in shape.edges().filter_by(GeomType.CIRCLE):
        c = np.array(tuple(e.arc_center))
        s = float(np.dot(c - p0, a))
        dist = float(np.linalg.norm((c - p0) - s * a))
        (on_axis if dist < 0.02 else off_axis).append((s, dist, e.radius))
    near = [t for t in on_axis if -80 < t[0] < 0.02]
    at_rf = [r for s, _, r in near if abs(s) < 0.02]
    big = max(r for _, _, r in near)
    s_front = max(s for s, _, r in near if abs(r - big) < 0.02)
    s_back = min(s for s, _, r in near if big - 2.0 <= r <= big and s < s_front)
    holes = [(d, r) for s, d, r in off_axis if abs(s - s_front) < 0.02 and big * 0.3 < d < big]  # own flange only
    return {"od": 2 * big, "rf_dia": 2 * max(at_rf), "rf_height": -s_front, "tf": s_front - s_back,
            "bore": 2 * min(at_rf), "n_holes": len(holes),
            "hole_dia": 2 * holes[0][1] if holes else 0.0, "bolt_circle": 2 * holes[0][0] if holes else 0.0}


def flange_checks(rows: list, label: str, shape: Shape, face_center, outward, nps, bore: float) -> None:
    """Append B16.5 Class 150 rows for one flange of `shape`."""
    f = sizes.flange(nps)
    m = measure_flange(shape, face_center, outward)
    tag = f"{label} NPS {sizes.nps_key(nps)}"
    check(rows, f"{tag} flange OD", f["o_outside_dia"], m["od"], 0.1, "B16.5")
    check(rows, f"{tag} raised face dia", f["r_raised_face_dia"], m["rf_dia"], 0.1, "B16.5")
    check(rows, f"{tag} RF height", f["rf_height"], m["rf_height"], 0.05, "B16.5")
    check(rows, f"{tag} thickness tf", f["tf_thickness"], m["tf"], 0.1, "B16.5")
    check(rows, f"{tag} bore", bore, m["bore"], 0.1, "B36.10")
    check(rows, f"{tag} bolt holes", f["n_bolts"], m["n_holes"], 0, "B16.5")
    check(rows, f"{tag} hole dia", f["hole_dia"], m["hole_dia"], 0.05, "B16.5")
    check(rows, f"{tag} bolt circle", f["w_bolt_circle"], m["bolt_circle"], 0.05, "B16.5")


def bolting_checks(rows: list, label: str, bolts: list, nps, n_joints: int) -> None:
    f, b = sizes.flange(nps), sizes.bolting(nps)

    def span(s):
        bb = s.bounding_box()
        return max(bb.max.X - bb.min.X, bb.max.Y - bb.min.Y, bb.max.Z - bb.min.Z)
    studs = [s for s in bolts if circle_edges(s, b["bolt_dia"] / 2) and span(s) > 3 * b["nut_height"]]
    check(rows, f"{label} studs", n_joints * f["n_bolts"], len(studs), 0, "B16.5")
    if studs:
        check(rows, f"{label} stud length", b["stud_length"], span(studs[0]), 0.1, "B16.5 annex")
    check(rows, f"{label} nuts", 2 * n_joints * f["n_bolts"], len(bolts) - len(studs), 0, "B18.2.2")


def check_min(rows: list, item: str, minimum: float, measured: float, ref: str) -> None:
    """Pass when measured >= minimum (clearances)."""
    rows.append({"item": item, "expected": round(minimum, 2), "measured": round(measured, 2),
                 "tol": 0, "ok": measured >= minimum, "ref": ref})


def check(rows: list, item: str, expected: float, measured: float, tol: float, ref: str) -> None:
    rows.append({"item": item, "expected": round(expected, 2), "measured": round(measured, 2),
                 "tol": tol, "ok": abs(expected - measured) <= tol, "ref": ref})


def print_checks(asset: str, rows: list) -> str:
    lines = [f"Dimension check: {asset}", f"{'item':40s} {'expected':>9s} {'measured':>9s} {'ok':>4s}  ref"]
    for r in rows:
        lines.append(f"{r['item']:40s} {r['expected']:9.2f} {r['measured']:9.2f} {'yes' if r['ok'] else 'NO':>4s}  {r['ref']}")
    text = "\n".join(lines)
    print(text)
    return text
