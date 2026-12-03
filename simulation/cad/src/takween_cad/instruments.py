"""Shared parts for pipe-mounted instruments (pressure gauge, transmitter).

Axes: Z up, the instrument faces -Y (dial / display towards the viewer),
origin = process connection point at the bottom of the tap nipple.
Stack from the bottom: 1/2" nipple -> root (needle) valve -> 1/2" NPT stem -> instrument.
"""
from __future__ import annotations

from build123d import Box, Cylinder, Pos, Rot, Solid, extrude, RegularPolygon

from . import sizes
from .common import check

NIPPLE_LEN = 70.0     # mm, tap nipple (assumption)
VALVE_H = 56.0        # mm, needle valve body height (assumption)
STEM_LEN = 22.0       # mm, 1/2" NPT male stem


def tap_od() -> float:
    return sizes.pipe(0.5)["od"]


def nipple() -> Solid:
    return Pos(0, 0, NIPPLE_LEN / 2) * Cylinder(tap_od() / 2, NIPPLE_LEN)


def root_valve(z0: float) -> tuple[Solid, Solid]:
    """Hex-bar needle valve with a T-handle on +X. Returns (body, handle)."""
    hexbar = extrude(RegularPolygon(19.0, 6), VALVE_H)
    body = Pos(0, 0, z0) * hexbar
    bonnet = Pos(14, 0, z0 + VALVE_H * 0.5) * Rot(0, 90, 0) * Cylinder(9.0, 22)
    body += bonnet
    stem = Pos(32, 0, z0 + VALVE_H * 0.5) * Rot(0, 90, 0) * Cylinder(3.5, 26)
    t_bar = Pos(44, 0, z0 + VALVE_H * 0.5) * Box(6, 64, 6)
    knobs = Pos(44, 32, z0 + VALVE_H * 0.5) * Rot(90, 0, 0) * Cylinder(5, 8) + \
        Pos(44, -32, z0 + VALVE_H * 0.5) * Rot(90, 0, 0) * Cylinder(5, 8)
    return body, stem + t_bar + knobs


def npt_stem(z0: float) -> Solid:
    """1/2" NPT male stem with a wrench hex below the instrument."""
    hex_ = Pos(0, 0, z0) * extrude(RegularPolygon(13.0, 6), 10)
    thread = Pos(0, 0, z0 + 10 + STEM_LEN / 2) * Cylinder(tap_od() / 2, STEM_LEN)
    return hex_ + thread


def base_stack() -> dict:
    """Nipple + root valve + NPT stem. Returns parts and the z of the instrument seat."""
    nip = nipple()
    z_v = NIPPLE_LEN
    vbody, vhandle = root_valve(z_v)
    z_s = z_v + VALVE_H
    stem = npt_stem(z_s)
    return {"nipple": nip, "valve_body": vbody, "valve_handle": vhandle, "npt_stem": stem,
            "z_seat": z_s + 10 + STEM_LEN, "thread": {"z_from": z_s + 10, "z_to": z_s + 10 + STEM_LEN}}


def stack_checks(rows: list, nip: Solid) -> None:
    bb = nip.bounding_box()
    check(rows, "tap nipple OD (NPS 1/2, B36.10)", tap_od(), bb.max.X - bb.min.X, 0.05, "B36.10")
    check(rows, "process connection at origin (z)", 0.0, bb.min.Z, 0.01, "contract")
