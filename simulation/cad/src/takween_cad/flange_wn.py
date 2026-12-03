"""Single weld-neck flange + ring gasket: the pipe-side mate of a valve/pump flange.

Valves and pumps already carry the studs and nuts of their joints, so this asset has
no bolting. Origin = gasket face that touches the equipment's raised face; the flange
lies on -X (towards the pipe), its weld end is the port.
"""
from __future__ import annotations

from build123d import Pos, Rot

from . import sizes
from .common import GASKET_T, Asset, AssetPart, Port, check, flange_checks
from .piping import extent, gasket, wn_flange


def build(nps=6) -> tuple[Asset, list]:
    f, p = sizes.flange(nps), sizes.pipe(nps)
    fl = Pos(-GASKET_T, 0, 0) * Rot(0, 90, 0) * wn_flange(nps)   # RF faces +X at x = -GASKET_T
    gk = gasket(nps, -GASKET_T, +1)                                # from x = -g to 0
    x_end = GASKET_T + f["y_length_thru_hub"]
    parts = [AssetPart("flange", fl, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
             AssetPart("gasket", gk, "rubber_black", angular_tol=0.3, linear_tol=0.2)]
    ports = [Port("port_pipe", [-x_end, 0, 0], [-1, 0, 0]), Port("port_mate", [0, 0, 0], [1, 0, 0])]
    meta = {"type": "fitting", "subtype": "flange_wn", "nps": nps, "rating": "ASME Class 150 RF",
            "note": "Mates with a valve/pump flange (their assets include the joint bolting).",
            "detail_view": {"target_mm": [-40, 0, 0], "distance_mm": 3.5 * f["o_outside_dia"] / 2,
                            "direction": [0.9, -1.0, 0.5]}}
    rows = []
    flange_checks(rows, "WN flange", fl, (-GASKET_T, 0, 0), (1, 0, 0), nps, p["id"])
    check(rows, "length thru hub Y", f["y_length_thru_hub"], extent(fl, 0), 0.05, "B16.5")
    return Asset(f"flange_wn_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
