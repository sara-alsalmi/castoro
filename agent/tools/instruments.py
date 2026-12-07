"""Instrument screening: transmitter range, alarm/trip set points, orifice plate beta and dP.

Orifice (ISO 5167-1/-2): Q = C / sqrt(1 - beta^4) * eps * (pi/4) d^2 * sqrt(2 dp / rho)
  -> dp = rho/2 * (1 - beta^4) * (Q / (C eps (pi/4) d^2))^2, beta = d / D, ISO 5167-2 limits 0.1 <= beta <= 0.75.
"""
from __future__ import annotations

import math
from typing import Optional

from .common import FAIL, NEEDS_DATA, PASS, ToolResult, missing_inputs, needs_data, rnd

REF_ISO = "ISO 5167-1:2003 eq. (1); ISO 5167-2:2003 clause 5.3.1 (0.1 <= beta <= 0.75)"


def range_check(value: Optional[float], lrv: Optional[float], urv: Optional[float], unit: str = "") -> ToolResult:
    """PASS if LRV <= value <= URV; reports % of span."""
    formula = "PASS if LRV <= value <= URV; % span = (value - LRV)/(URV - LRV)"
    miss = missing_inputs(operating_value=value, range_lower=lrv, range_upper=urv)
    if miss:
        return needs_data("range_check", miss, formula, ["IEC 61298 / transmitter datasheet"])
    assert value is not None and lrv is not None and urv is not None
    if urv <= lrv:
        return ToolResult("range_check", NEEDS_DATA, "upper range value must be above lower range value",
                          {}, ["range_upper"], formula, [])
    pct = 100 * (value - lrv) / (urv - lrv)
    out = {"value": rnd(value, 4), "lrv": rnd(lrv, 4), "urv": rnd(urv, 4), "percent_span": rnd(pct, 3)}
    u = f" {unit}" if unit else ""
    if lrv <= value <= urv:
        return ToolResult("range_check", PASS, f"{out['value']}{u} inside range {out['lrv']}-{out['urv']}{u} "
                          f"({out['percent_span']} % of span)", out, [], formula, [])
    return ToolResult("range_check", FAIL, f"{out['value']}{u} outside range {out['lrv']}-{out['urv']}{u}",
                      out, [], formula, [])


def parse_setpoints(text: str) -> dict[str, float]:
    """'PAL=2.0, PAH=9.5' -> {'PAL': 2.0, 'PAH': 9.5}; 'none' -> {}. Raises ValueError on bad format."""
    t = text.strip()
    if t.lower() in ("none", "no", "-", "لا يوجد"):
        return {}
    out = {}
    for part in t.replace(";", ",").split(","):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(f"set point '{part.strip()}' must be NAME=value")
        k, v = part.split("=", 1)
        out[k.strip().upper()] = float(v.strip())
    return out


def setpoint_check(value: Optional[float], setpoints: Optional[dict[str, float]], unit: str = "") -> ToolResult:
    """Set points must stay meaningful at the new normal value: every low alarm/trip (name contains 'L')
    below it and every high one (name contains 'H') above it; otherwise it would be active in normal operation."""
    formula = "PASS if all low set points < value < all high set points"
    miss = missing_inputs(operating_value=value, setpoints=setpoints)
    if miss:
        return needs_data("setpoint_check", miss, formula, ["ISA-18.2 alarm management"])
    assert value is not None and setpoints is not None
    bad = []
    for name, sp in setpoints.items():
        tail = name[-2:] if len(name) >= 2 else name
        is_low = "L" in tail and "H" not in tail
        is_high = "H" in tail and "L" not in tail
        if is_low and not value > sp:
            bad.append(f"{name} {sp} not below value")
        if is_high and not value < sp:
            bad.append(f"{name} {sp} not above value")
    out = {"value": rnd(value, 4), "setpoints": setpoints}
    if not setpoints:
        return ToolResult("setpoint_check", PASS, "no alarm or trip set points on this instrument", out, [], formula,
                          ["ISA-18.2 alarm management"])
    if bad:
        return ToolResult("setpoint_check", FAIL, "; ".join(bad), out, [], formula, ["ISA-18.2 alarm management"])
    return ToolResult("setpoint_check", PASS, f"set points bracket the new value {out['value']} {unit}".strip(),
                      out, [], formula, ["ISA-18.2 alarm management"])


def orifice_check(
    q_m3s: Optional[float],
    d_bore_m: Optional[float],
    d_pipe_m: Optional[float],
    c_discharge: Optional[float],
    rho: Optional[float],
    dp_range_pa: Optional[float],
    expansibility: float = 1.0,
) -> ToolResult:
    """Beta ratio within ISO 5167-2 limits and new differential pressure within the dP transmitter range.
    Liquids: expansibility = 1."""
    formula = "beta = d/D; dp = rho/2 (1 - beta^4) (Q/(C eps pi/4 d^2))^2"
    miss = missing_inputs(flow=q_m3s, bore=d_bore_m, inside_diameter=d_pipe_m, discharge_coefficient=c_discharge,
                          density=rho, dp_range=dp_range_pa)
    if miss:
        return needs_data("orifice_check", miss, formula, [REF_ISO])
    assert q_m3s is not None and d_bore_m is not None and d_pipe_m is not None
    assert c_discharge is not None and rho is not None and dp_range_pa is not None
    beta = d_bore_m / d_pipe_m
    a = math.pi / 4 * d_bore_m ** 2
    dp = rho / 2 * (1 - beta ** 4) * (q_m3s / (c_discharge * expansibility * a)) ** 2
    out = {"beta": rnd(beta, 3), "dp_mbar": rnd(dp / 100, 4), "dp_range_mbar": rnd(dp_range_pa / 100, 4)}
    bad = []
    if not (0.1 <= beta <= 0.75):
        bad.append(f"beta {out['beta']} outside ISO 5167-2 limits")
    if dp > dp_range_pa:
        bad.append(f"dp {out['dp_mbar']} mbar above transmitter range {out['dp_range_mbar']} mbar")
    if bad:
        return ToolResult("orifice_check", FAIL, "; ".join(bad), out, [], formula, [REF_ISO])
    return ToolResult("orifice_check", PASS, f"beta {out['beta']} within limits, dp {out['dp_mbar']} mbar within range "
                      f"{out['dp_range_mbar']} mbar", out, [], formula, [REF_ISO])
