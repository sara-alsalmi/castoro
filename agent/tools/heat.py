"""Air cooler / heat exchanger screening.

Duty:   Q = m cp (T_in - T_out)
Outlet: with the air side treated as a constant-temperature sink (C_r -> 0, air temperature rise
        neglected - a screening simplification):
        T_out = T_air + (T_in - T_air) exp(-UA / (m cp))      (epsilon-NTU, C_r = 0)
UA back-calculated from a stated design point:
        UA = -m_d cp ln((T_out,d - T_air,d) / (T_in,d - T_air,d))
"""
from __future__ import annotations

import math
from typing import Optional

from .common import FAIL, NEEDS_DATA, PASS, ToolResult, missing_inputs, needs_data, rnd

REF = "Incropera & DeWitt, Fundamentals of Heat and Mass Transfer, epsilon-NTU with C_r = 0"


def duty_w(m_kg_s: float, cp_j_kgk: float, t_in_c: float, t_out_c: float) -> float:
    """Q = m cp (T_in - T_out) [W]."""
    return m_kg_s * cp_j_kgk * (t_in_c - t_out_c)


def ua_from_design(m_kg_s: float, cp: float, t_in_c: float, t_out_c: float, t_air_c: float) -> Optional[float]:
    """Back-calculate UA [W/K]; None if the design point is not physical (T_out <= T_air or T_out >= T_in)."""
    if not (t_air_c < t_out_c < t_in_c):
        return None
    return -m_kg_s * cp * math.log((t_out_c - t_air_c) / (t_in_c - t_air_c))


def outlet_temp_c(m_kg_s: float, cp: float, t_in_c: float, t_air_c: float, ua_w_k: float) -> float:
    return t_air_c + (t_in_c - t_air_c) * math.exp(-ua_w_k / (m_kg_s * cp))


def air_cooler_check(
    m_new_kg_s: Optional[float],
    cp: Optional[float],
    t_in_c: Optional[float],
    t_air_c: Optional[float],
    t_out_max_c: Optional[float],
    ua_w_k: Optional[float] = None,
    m_design_kg_s: Optional[float] = None,
    t_in_design_c: Optional[float] = None,
    t_out_design_c: Optional[float] = None,
    t_air_design_c: Optional[float] = None,
) -> ToolResult:
    """Outlet temperature and duty at the new flow. UA given directly or from a design point.
    PASS if T_out <= T_out_max."""
    formula = "T_out = T_air + (T_in - T_air) exp(-UA/(m cp)); Q = m cp (T_in - T_out)"
    miss = missing_inputs(mass_flow=m_new_kg_s, specific_heat=cp, inlet_temperature=t_in_c,
                          air_temperature=t_air_c, max_outlet_temperature=t_out_max_c)
    if ua_w_k is None:
        miss += missing_inputs(design_mass_flow=m_design_kg_s, design_inlet_temperature=t_in_design_c,
                               design_outlet_temperature=t_out_design_c, design_air_temperature=t_air_design_c)
    if miss:
        return needs_data("air_cooler_check", miss, formula, [REF])
    assert m_new_kg_s is not None and cp is not None and t_in_c is not None and t_air_c is not None
    assert t_out_max_c is not None
    if ua_w_k is None:
        assert m_design_kg_s is not None and t_in_design_c is not None
        assert t_out_design_c is not None and t_air_design_c is not None
        ua_w_k = ua_from_design(m_design_kg_s, cp, t_in_design_c, t_out_design_c, t_air_design_c)
        if ua_w_k is None:
            return ToolResult("air_cooler_check", NEEDS_DATA, "design point not physical (need T_air < T_out < T_in)",
                              {}, ["design_point"], formula, [REF])
    t_out = outlet_temp_c(m_new_kg_s, cp, t_in_c, t_air_c, ua_w_k)
    q = duty_w(m_new_kg_s, cp, t_in_c, t_out)
    out = {"ua_kw_k": rnd(ua_w_k / 1e3, 4), "outlet_temp_c": rnd(t_out, 4), "duty_kw": rnd(q / 1e3, 4),
           "max_outlet_temp_c": rnd(t_out_max_c, 4)}
    if t_out <= t_out_max_c:
        return ToolResult("air_cooler_check", PASS, f"outlet {out['outlet_temp_c']} degC <= max {out['max_outlet_temp_c']} degC, "
                          f"duty {out['duty_kw']} kW", out, [], formula, [REF])
    return ToolResult("air_cooler_check", FAIL, f"outlet {out['outlet_temp_c']} degC > max {out['max_outlet_temp_c']} degC",
                      out, [], formula, [REF])
