"""Concentric butt-weld reducer (ASME B16.9): large end NPS at -X, next smaller NPS at +X.
For NPS 6 this is the 6 x 5 reducer needed at the pump discharge.
"""
from __future__ import annotations

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import annulus_revolve, circle_radius_at_x, next_smaller_nps


def build(nps=6) -> tuple[Asset, list]:
    small = next_smaller_nps(nps)
    big_p, small_p = sizes.pipe(nps), sizes.pipe(small)
    H = sizes.fittings(nps)["reducer_length"]
    R1, R2 = big_p["od"] / 2, small_p["od"] / 2
    r1, r2 = big_p["id"] / 2, small_p["id"] / 2
    s = 0.18 * H                                    # straight weld ends
    outline = [(-H / 2, r1), (-H / 2, R1), (-H / 2 + s, R1), (H / 2 - s, R2), (H / 2, R2), (H / 2, r2),
               (H / 2 - s, r2), (-H / 2 + s, r1)]
    body = annulus_revolve(outline)
    parts = [AssetPart("reducer", body, "paint_pipe", angular_tol=0.15, linear_tol=0.15)]
    ports = [Port("port_in", [-H / 2, 0, 0], [-1, 0, 0]), Port("port_out", [H / 2, 0, 0], [1, 0, 0])]
    meta = {"type": "fitting", "subtype": "reducer_concentric", "nps": nps, "nps_large": nps, "nps_small": small,
            "length_mm": round(H, 2), "ports_nps": {"port_in": nps, "port_out": small},
            "detail_view": {"target_mm": [0, 0, 0], "distance_mm": 5 * big_p["od"], "direction": [0.6, -1.0, 0.4]}}
    rows = []
    bb = body.bounding_box()
    check(rows, "length H (B16.9)", H, bb.max.X - bb.min.X, 0.05, "B16.9")
    check(rows, f"large end OD (NPS {sizes.nps_key(nps)})", big_p["od"], bb.max.Y - bb.min.Y, 0.05, "B36.10")
    small_od = 2 * circle_radius_at_x(body, H / 2)
    check(rows, f"small end OD (NPS {sizes.nps_key(small)})", small_p["od"], small_od, 0.05, "B36.10")
    name = f"reducer_nps{sizes.nps_key(nps).replace('.', 'p')}x{sizes.nps_key(small).replace('.', 'p')}"
    return Asset(name, parts, ports, meta), rows
