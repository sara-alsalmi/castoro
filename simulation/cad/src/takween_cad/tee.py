"""Equal butt-weld tee (ASME B16.9). Run along X, branch along +Z; origin at the centre."""
from __future__ import annotations

from build123d import Axis, Cylinder, GeomType, Pos, Rot, fillet

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import extent, pipe_od_check


def build(nps=6) -> tuple[Asset, list]:
    p = sizes.pipe(nps)
    C = sizes.fittings(nps)["tee_center_to_end"]
    ro, ri = p["od"] / 2, p["id"] / 2
    run = Rot(0, 90, 0) * Cylinder(ro, 2 * C)
    branch = Pos(0, 0, C / 2) * Cylinder(ro, C)
    body = run + branch
    try:  # smooth crotch: fillet the run/branch intersection edge
        crotch = [e for e in body.edges() if e.geom_type not in (GeomType.CIRCLE, GeomType.LINE)]
        body = fillet(crotch, 0.18 * ro)
    except Exception:
        pass
    body -= Rot(0, 90, 0) * Cylinder(ri, 2 * C + 2)
    body -= Pos(0, 0, C / 2 + 1) * Cylinder(ri, C + 2)
    parts = [AssetPart("tee", body, "paint_pipe", angular_tol=0.15, linear_tol=0.15)]
    ports = [Port("port_in", [-C, 0, 0], [-1, 0, 0]), Port("port_out", [C, 0, 0], [1, 0, 0]),
             Port("port_branch", [0, 0, C], [0, 0, 1])]
    meta = {"type": "fitting", "subtype": "tee_equal", "nps": nps, "center_to_end_mm": round(C, 2),
            "detail_view": {"target_mm": [0, 0, ro], "distance_mm": 4.5 * p["od"], "direction": [0.7, -1.0, 0.5]}}
    rows = []
    bb = body.bounding_box()
    check(rows, "run centre-to-end C (B16.9)", 2 * C, bb.max.X - bb.min.X, 0.05, "B16.9 (2C)")
    check(rows, "branch centre-to-end M (B16.9)", C, bb.max.Z, 0.05, "B16.9")
    pipe_od_check(rows, "tee", nps, extent(body, 1))
    return Asset(f"tee_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
