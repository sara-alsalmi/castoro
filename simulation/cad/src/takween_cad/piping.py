"""Shared piping geometry: pipe sections, weld-neck / blind flanges (ASME B16.5 Class 150),
butt-weld fittings (ASME B16.9). All along +X unless noted; millimetres.
"""
from __future__ import annotations

import math

from build123d import Axis, Circle, Cylinder, Plane, Polyline, Pos, Rot, Solid, chamfer, make_face, revolve, GeomType

from . import sizes
from .common import GASKET_T, bolt_angles, check, flange_disc, place_on_axis


def pipe_section(nps, x0: float, x1: float, bevel: bool = True) -> Solid:
    """Straight STD pipe from x0 to x1 along X (bore included)."""
    p = sizes.pipe(nps)
    L = x1 - x0
    tube = Pos((x0 + x1) / 2, 0, 0) * Rot(0, 90, 0) * (Cylinder(p["od"] / 2, L) - Cylinder(p["id"] / 2, L + 2))
    if bevel:  # small weld-prep chamfer on the outer edges
        try:
            outer = [e for e in tube.edges().filter_by(GeomType.CIRCLE) if abs(e.radius - p["od"] / 2) < 0.01]
            tube = chamfer(outer, p["wall_std"] * 0.45)
        except Exception:
            pass
    return tube


def wn_flange(nps) -> Solid:
    """Weld-neck flange along +Z: raised face at z = 0, hub towards -Z, weld end at z = -Y."""
    f, p = sizes.flange(nps), sizes.pipe(nps)
    disc = flange_disc(nps, p["id"])
    z_back = -f["rf_height"] - f["tf_thickness"]
    hub = Pos(0, 0, z_back) * Rot(180, 0, 0) * Solid.make_cone(f["x_hub_dia"] / 2, p["od"] / 2,
                                                              f["y_length_thru_hub"] + z_back)
    hub -= Pos(0, 0, -f["y_length_thru_hub"] / 2) * Cylinder(p["id"] / 2, f["y_length_thru_hub"] + 2)
    return disc + hub


def blind_flange(nps) -> Solid:
    """Blind flange along +Z: raised face at z = 0, no bore."""
    f = sizes.flange(nps)
    t = f["rf_height"] + f["tf_thickness"]
    return flange_disc(nps, 0.5) + Pos(0, 0, -t / 2) * Cylinder(2.0, t)  # plug the tiny pilot bore


def gasket(nps, x_face: float, outward: int) -> Solid:
    """Ring gasket on the raised face at x_face (thickness GASKET_T towards `outward`)."""
    g, p = sizes.gasket(nps), sizes.pipe(nps)
    ring = Cylinder(g["od"] / 2, GASKET_T) - Cylinder(p["od"] / 2, GASKET_T + 2)
    return Pos(x_face + outward * GASKET_T / 2, 0, 0) * Rot(0, 90, 0) * ring


def annulus_revolve(points_xr: list[tuple[float, float]]) -> Solid:
    """Revolve a closed (x, r) outline about the X axis in four 90 deg pieces (robust meshing)."""
    face = make_face(Polyline(*points_xr, close=True).moved(Plane.XY.location))
    q = revolve(face, Axis.X, 90)
    return q + Rot(90, 0, 0) * q + Rot(180, 0, 0) * q + Rot(270, 0, 0) * q


def circle_radius_at_x(shape, x: float) -> float:
    """Largest circle-edge radius whose centre lies at the given x (measured on the B-rep)."""
    return max(e.radius for e in shape.edges().filter_by(GeomType.CIRCLE) if abs(e.arc_center.X - x) < 0.01)


def extent(shape, axis: int) -> float:
    """Bounding-box size along axis 0/1/2 (X/Y/Z)."""
    bb = shape.bounding_box()
    return [bb.max.X - bb.min.X, bb.max.Y - bb.min.Y, bb.max.Z - bb.min.Z][axis]


def pipe_od_check(rows: list, label: str, nps, measured: float) -> None:
    check(rows, f"{label} OD (B36.10 NPS {sizes.nps_key(nps)})", sizes.pipe(nps)["od"], measured, 0.05, "B36.10")


def next_smaller_nps(nps) -> float:
    keys = [float(k) for k in sizes._data()["nps_list"]]
    i = keys.index(float(nps))
    return keys[max(i - 1, 0)]
