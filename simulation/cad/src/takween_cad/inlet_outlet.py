"""Inlet/outlet (off-page) end: pipe stub + weld-neck flange closed by a bolted blind flange,
with an off-page marker plate (P&ID off-page connector shape) clamped to the stub.

Origin = gasket centre of the blind-flange joint; the line enters from -X (port_in).
The marker plate faces -Y and is blank: the viewer prints the connection tag on it.
"""
from __future__ import annotations

from build123d import Box, Compound, Cylinder, Polygon, Pos, Rot, extrude

from . import sizes
from .common import GASKET_T, Asset, AssetPart, Port, bolting_checks, check, flange_checks, joint_bolting
from .piping import blind_flange, extent, gasket, pipe_section, wn_flange

STUB = 400.0   # mm, pipe stub length (assumption)


def marker(od: float, x_c: float):
    """Pentagon arrow plate (pointing +X) on a stem, clamped around the pipe stub."""
    w, h, t = 260.0, 120.0, 4.0
    pts = [(-w / 2, -h / 2), (w / 2 - h / 2, -h / 2), (w / 2, 0), (w / 2 - h / 2, h / 2), (-w / 2, h / 2)]
    z_plate = od / 2 + 60 + h / 2
    plate = Pos(x_c, 0, z_plate) * Rot(90, 0, 0) * extrude(Polygon(*pts, align=None), t, both=True)
    stem = Pos(x_c, 0, od / 2 + 30) * Box(14, 14, 60)
    clamp = Pos(x_c, 0, 0) * Rot(0, 90, 0) * (Cylinder(od / 2 + 6, 40) - Cylinder(od / 2, 44))
    return plate, stem + clamp


def build(nps=6) -> tuple[Asset, list]:
    f, p = sizes.flange(nps), sizes.pipe(nps)
    g = GASKET_T / 2
    wn = Pos(-g, 0, 0) * Rot(0, 90, 0) * wn_flange(nps)
    blind = Pos(g, 0, 0) * Rot(0, -90, 0) * blind_flange(nps)
    gk = gasket(nps, -g, +1)
    bolts = joint_bolting(nps, -g, +1)
    bolts_lo = joint_bolting(nps, -g, +1, low=True)
    x_weld = -(g + f["y_length_thru_hub"])
    stub = pipe_section(nps, x_weld - STUB, x_weld + 0.5)
    plate, bracket = marker(p["od"], x_weld - STUB * 0.55)
    parts = [
        AssetPart("pipe_stub", stub, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
        AssetPart("flange", wn, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
        AssetPart("blind_flange", blind, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
        AssetPart("gasket", gk, "rubber_black", angular_tol=0.3, linear_tol=0.2),
        AssetPart("bolting", Compound(children=bolts), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                  low_shape=Compound(children=bolts_lo)),
        AssetPart("marker_plate", plate, "paint_safety_yellow", angular_tol=0.3, linear_tol=0.2,
                  zone="paint_marker"),
        AssetPart("marker_bracket", bracket, "steel_machined", angular_tol=0.4, linear_tol=0.3),
    ]
    ports = [Port("port_in", [x_weld - STUB, 0, 0], [-1, 0, 0])]
    meta = {"type": "inlet_outlet", "subtype": "off_page", "nps": nps, "rating": "ASME Class 150 RF",
            "marker": {"faces": "-Y", "label_area_mm": [200, 100], "points": "+X"},
            "note": "Blank marker plate: the viewer overlays the off-page tag / destination text.",
            "detail_view": {"target_mm": [round(x_weld - STUB * 0.5, 1), 0, 150], "distance_mm": 900,
                            "direction": [0.5, -1.0, 0.45]}}
    rows = []
    flange_checks(rows, "WN flange", wn, (-g, 0, 0), (1, 0, 0), nps, p["id"])
    check(rows, "blind flange OD (B16.5)", f["o_outside_dia"], extent(blind, 1), 0.1, "B16.5")
    check(rows, "blind flange thickness incl. RF", f["tf_thickness"] + f["rf_height"], extent(blind, 0), 0.05, "B16.5")
    check(rows, "stub OD", p["od"], extent(stub, 1), 0.05, "B36.10")
    bolting_checks(rows, "joint", bolts, nps, 1)
    return Asset(f"inlet_outlet_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
