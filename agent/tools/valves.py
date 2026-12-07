"""Valve screening tools: control valve capacity, check valve presence, fail position.

Cv (liquid, non-choked): Kv = Q sqrt(SG / dp) with Q in m3/h, dp in bar (IEC 60534-2-1 basic form);
Cv = 1.156 Kv (Cv in US gpm/psi^0.5).
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

from .common import FAIL, NEEDS_DATA, PASS, ToolResult, missing_inputs, needs_data, rnd

REF_CV = "IEC 60534-2-1 / ISA-75.01.01 liquid sizing, non-choked turbulent flow (Cv = 1.156 Kv)"
REF_CHECK = "API RP 14C / good practice: non-return valve on each discharge of parallel pumps"

WATER_DENSITY_15C = 999.1  # kg/m3 at 15 degC, reference for SG (IAPWS-95 tables)


def cv_required(q_m3h: float, dp_bar: float, sg: float) -> float:
    """Required Cv for a liquid: Cv = 1.156 Q sqrt(SG/dp)."""
    return 1.156 * q_m3h * math.sqrt(sg / dp_bar)


def control_valve_capacity(
    q_m3h: Optional[float],
    dp_bar: Optional[float],
    rho: Optional[float],
    cv_rated: Optional[float],
) -> ToolResult:
    """PASS if required Cv <= rated Cv of the installed trim."""
    formula = "Cv_req = 1.156 Q sqrt(SG/dp), SG = rho/999.1; PASS if Cv_req <= Cv_rated"
    miss = missing_inputs(flow=q_m3h, valve_dp=dp_bar, density=rho, rated_cv=cv_rated)
    if miss:
        return needs_data("control_valve_capacity", miss, formula, [REF_CV])
    assert q_m3h is not None and dp_bar is not None and rho is not None and cv_rated is not None
    if dp_bar <= 0:
        return ToolResult("control_valve_capacity", NEEDS_DATA, "valve pressure drop must be > 0",
                          {}, ["valve_dp"], formula, [REF_CV])
    sg = rho / WATER_DENSITY_15C
    cv = cv_required(q_m3h, dp_bar, sg)
    out = {"cv_required": rnd(cv, 3), "cv_rated": rnd(cv_rated, 3), "percent_of_rated": rnd(100 * cv / cv_rated, 3)}
    if cv <= cv_rated:
        return ToolResult("control_valve_capacity", PASS,
                          f"required Cv {out['cv_required']} <= rated Cv {out['cv_rated']} "
                          f"({out['percent_of_rated']} % of rated)", out, [], formula, [REF_CV])
    return ToolResult("control_valve_capacity", FAIL,
                      f"required Cv {out['cv_required']} > rated Cv {out['cv_rated']}", out, [], formula, [REF_CV])


def check_valve_presence(paths: dict[str, Sequence[str]]) -> ToolResult:
    """Each parallel pump discharge path must hold a check valve.

    `paths` maps pump tag -> valve subtypes on its discharge path (from the drawing).
    A path with an 'unknown' valve and no check valve -> NEEDS DATA (the unknown valve may be one).
    """
    formula = "topology: subtype 'check' on every parallel pump discharge path"
    if not paths:
        return needs_data("check_valve_presence", ["parallel_pump_paths"], formula, [REF_CHECK])
    missing, unknown, ok = [], [], []
    for pump, subtypes in paths.items():
        if "check" in subtypes:
            ok.append(pump)
        elif "unknown" in subtypes:
            unknown.append(pump)
        else:
            missing.append(pump)
    out = {"with_check_valve": ok, "without_check_valve": missing, "unknown_valve_type": unknown}
    if missing:
        return ToolResult("check_valve_presence", FAIL, "no check valve on discharge of " + ", ".join(missing),
                          out, [], formula, [REF_CHECK])
    if unknown:
        return ToolResult("check_valve_presence", NEEDS_DATA,
                          "valve type unknown on discharge of " + ", ".join(unknown), out,
                          ["valve_type"], formula, [REF_CHECK])
    return ToolResult("check_valve_presence", PASS, "check valve present on discharge of " + ", ".join(ok),
                      out, [], formula, [REF_CHECK])


FAIL_POSITIONS = ("fail open", "fail closed", "fail last")


def fail_position_check(stated: Optional[str], required: Optional[str]) -> ToolResult:
    """Fail position stated and consistent with the safe position the engineer requires after the change."""
    formula = "PASS if stated fail position == required safe position"
    miss = missing_inputs(fail_position=stated, required_fail_position=required)
    if miss:
        return needs_data("fail_position_check", miss, formula, ["IEC 61511 / project safe-state philosophy"])
    assert stated is not None and required is not None
    s, r = stated.strip().lower(), required.strip().lower()
    out = {"fail_position": s, "required_fail_position": r}
    if s == r:
        return ToolResult("fail_position_check", PASS, f"fail position '{s}' matches required '{r}'",
                          out, [], formula, ["IEC 61511 / project safe-state philosophy"])
    return ToolResult("fail_position_check", FAIL, f"fail position '{s}' differs from required '{r}'",
                      out, [], formula, ["IEC 61511 / project safe-state philosophy"])
