"""90 deg long-radius butt-weld elbow (ASME B16.9, R = 1.5 D).

Origin = intersection of the two leg axes. Inlet leg along -X (end face at x = -A),
outlet leg along +Z (end face at z = +A), A = centre-to-end = bend radius.
"""
from __future__ import annotations

from build123d import Axis, Circle, Plane, Pos

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import extent, pipe_od_check

from build123d import revolve


def build(nps=6) -> tuple[Asset, list]:
    p = sizes.pipe(nps)
    A = sizes.fittings(nps)["elbow90_lr_center_to_end"]
    ring = Plane(origin=(-A, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0)) * (Circle(p["od"] / 2) - Circle(p["id"] / 2))
    axis = Axis(origin=(-A, 0, A), direction=(0, -1, 0))   # bend centre, sweeps -X leg up to +Z
    body = revolve(ring, axis, 90)
    parts = [AssetPart("elbow", body, "paint_pipe", angular_tol=0.25, linear_tol=0.2)]
    ports = [Port("port_in", [-A, 0, 0], [-1, 0, 0]), Port("port_out", [0, 0, A], [0, 0, 1])]
    meta = {"type": "fitting", "subtype": "elbow_90_lr", "nps": nps, "center_to_end_mm": round(A, 2),
            "bend_radius_mm": round(A, 2),
            "detail_view": {"target_mm": [-A / 2, 0, A / 2], "distance_mm": 4 * p["od"], "direction": [0.6, -1.0, 0.4]}}
    rows = []
    bb = body.bounding_box()
    check(rows, "centre-to-end, inlet leg (B16.9)", A, -bb.min.X, 0.05, "B16.9")
    check(rows, "centre-to-end, outlet leg (B16.9)", A, bb.max.Z, 0.05, "B16.9")
    check(rows, "bend radius = 1.5 x NPS", 1.5 * float(nps) * 25.4, A, 0.05, "B16.9 LR")
    pipe_od_check(rows, "elbow", nps, extent(body, 1))
    return Asset(f"elbow_90_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
