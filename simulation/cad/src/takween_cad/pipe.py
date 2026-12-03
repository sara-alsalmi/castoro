"""Straight STD-wall pipe, 1 m long (ASME B36.10). Ends at x = -500 / +500 mm."""
from __future__ import annotations

from . import sizes
from .common import Asset, AssetPart, Port, check
from .piping import extent, pipe_od_check, pipe_section

LENGTH = 1000.0


def build(nps=6) -> tuple[Asset, list]:
    p = sizes.pipe(nps)
    body = pipe_section(nps, -LENGTH / 2, LENGTH / 2)
    parts = [AssetPart("pipe", body, "paint_pipe", angular_tol=0.2, linear_tol=0.2)]
    ports = [Port("port_in", [-LENGTH / 2, 0, 0], [-1, 0, 0]), Port("port_out", [LENGTH / 2, 0, 0], [1, 0, 0])]
    meta = {"type": "pipe", "subtype": "straight", "nps": nps, "schedule": "STD", "length_mm": LENGTH,
            "note": "Unit length: the viewer may scale along X or repeat it for longer runs.",
            "detail_view": {"target_mm": [LENGTH / 2, 0, 0], "distance_mm": 4 * p["od"], "direction": [1.0, -0.8, 0.5]}}
    rows = []
    pipe_od_check(rows, "pipe", nps, extent(body, 1))
    check(rows, "wall (STD)", p["wall_std"], (extent(body, 1) - p["id"]) / 2, 0.05, "B36.10")
    check(rows, "length", LENGTH, extent(body, 0), 0.05, "unit length")
    return Asset(f"pipe_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
