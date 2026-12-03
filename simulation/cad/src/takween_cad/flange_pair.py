"""Bolted weld-neck flange pair (ASME B16.5 Class 150 RF) with ring gasket, studs and nuts.

Origin = gasket centre, axis X. Weld ends (ports) at x = -(g/2 + Y) and +(g/2 + Y).
"""
from __future__ import annotations

from build123d import Compound, Pos, Rot

from . import sizes
from .common import GASKET_T, Asset, AssetPart, Port, bolting_checks, check, flange_checks, joint_bolting
from .piping import circle_radius_at_x, extent, gasket, wn_flange


def build(nps=6) -> tuple[Asset, list]:
    f, p = sizes.flange(nps), sizes.pipe(nps)
    g = GASKET_T / 2
    fa = Pos(-g, 0, 0) * Rot(0, 90, 0) * wn_flange(nps)      # RF faces +X, hub towards -X
    fb = Pos(g, 0, 0) * Rot(0, -90, 0) * wn_flange(nps)      # mirror
    gk = gasket(nps, -g, +1)
    bolts = joint_bolting(nps, -g, +1)
    bolts_lo = joint_bolting(nps, -g, +1, low=True)
    x_end = g + f["y_length_thru_hub"]
    parts = [
        AssetPart("flange_a", fa, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
        AssetPart("flange_b", fb, "paint_pipe", angular_tol=0.2, linear_tol=0.2),
        AssetPart("gasket", gk, "rubber_black", angular_tol=0.3, linear_tol=0.2),
        AssetPart("bolting", Compound(children=bolts), "steel_bolting", angular_tol=0.75, linear_tol=0.6,
                  low_shape=Compound(children=bolts_lo)),
    ]
    ports = [Port("port_in", [-x_end, 0, 0], [-1, 0, 0]), Port("port_out", [x_end, 0, 0], [1, 0, 0])]
    meta = {"type": "fitting", "subtype": "flange_pair_wn", "nps": nps, "rating": "ASME Class 150 RF",
            "length_mm": round(2 * x_end, 2), "gasket_mm": GASKET_T,
            "detail_view": {"target_mm": [0, 0, 0], "distance_mm": 4 * f["o_outside_dia"] / 2.5,
                            "direction": [0.8, -1.0, 0.5]}}
    rows = []
    flange_checks(rows, "flange A", fa, (-g, 0, 0), (1, 0, 0), nps, p["id"])
    check(rows, "flange A length thru hub Y", f["y_length_thru_hub"], extent(fa, 0), 0.05, "B16.5")
    check(rows, "weld end OD = pipe OD", p["od"], 2 * circle_radius_at_x(fa, -(g + f["y_length_thru_hub"])),
          0.05, "B16.5")
    check(rows, "gasket OD (B16.21)", sizes.gasket(nps)["od"], extent(gk, 1), 0.05, "B16.21 (to verify)")
    bolting_checks(rows, "joint", bolts, nps, 1)
    return Asset(f"flange_pair_nps{sizes.nps_key(nps).replace('.', 'p')}", parts, ports, meta), rows
