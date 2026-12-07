"""Tank and vessel screening: time to overflow / run dry, vent capacity.

  dV/dt = Q_in - Q_out
  t_overflow = (V_max - V_now) / (Q_in - Q_out)   if Q_in > Q_out
  t_dry      = (V_now - V_min) / (Q_out - Q_in)   if Q_out > Q_in
"""
from __future__ import annotations

from typing import Optional

from .common import FAIL, PASS, ToolResult, missing_inputs, needs_data, rnd

REF_LEVEL = "volume balance dV/dt = Q_in - Q_out"
REF_VENT = "API Standard 2000 (venting of atmospheric and low-pressure storage tanks): out-breathing >= fill rate, in-breathing >= empty rate"


def level_time(
    v_now_m3: Optional[float],
    v_max_m3: Optional[float],
    v_min_m3: Optional[float],
    q_in_m3s: Optional[float],
    q_out_m3s: Optional[float],
    t_response_s: Optional[float],
) -> ToolResult:
    """PASS if the time to overflow or run dry is >= the operator response time (or the level is steady)."""
    formula = "t = (V_max - V)/(Q_in - Q_out) or (V - V_min)/(Q_out - Q_in); PASS if t >= t_response"
    miss = missing_inputs(volume_now=v_now_m3, volume_max=v_max_m3, volume_min=v_min_m3, flow_in=q_in_m3s,
                          flow_out=q_out_m3s, response_time=t_response_s)
    if miss:
        return needs_data("level_time", miss, formula, [REF_LEVEL])
    assert v_now_m3 is not None and v_max_m3 is not None and v_min_m3 is not None
    assert q_in_m3s is not None and q_out_m3s is not None and t_response_s is not None
    net = q_in_m3s - q_out_m3s
    out: dict = {"net_flow_m3h": rnd(net * 3600, 4), "response_time_min": rnd(t_response_s / 60, 4)}
    if abs(net) < 1e-12:
        out["time_min"] = None
        return ToolResult("level_time", PASS, "in and out flows balance; level steady", out, [], formula, [REF_LEVEL])
    if net > 0:
        t, what = (v_max_m3 - v_now_m3) / net, "overflow"
    else:
        t, what = (v_now_m3 - v_min_m3) / (-net), "run dry"
    out["time_min"] = rnd(t / 60, 4)
    out["event"] = what
    if t >= t_response_s:
        return ToolResult("level_time", PASS, f"time to {what} {out['time_min']} min >= response time "
                          f"{out['response_time_min']} min", out, [], formula, [REF_LEVEL])
    return ToolResult("level_time", FAIL, f"time to {what} {out['time_min']} min < response time "
                      f"{out['response_time_min']} min", out, [], formula, [REF_LEVEL])


def vent_capacity(
    q_fill_m3s: Optional[float],
    q_empty_m3s: Optional[float],
    vent_out_m3s: Optional[float],
    vent_in_m3s: Optional[float],
) -> ToolResult:
    """PASS if the vent out-breathing capacity >= liquid fill rate and in-breathing >= empty rate
    (liquid displacement only; thermal breathing not included)."""
    formula = "PASS if vent_out >= Q_fill and vent_in >= Q_empty (liquid displacement)"
    miss = missing_inputs(fill_rate=q_fill_m3s, empty_rate=q_empty_m3s, vent_out_capacity=vent_out_m3s,
                          vent_in_capacity=vent_in_m3s)
    if miss:
        return needs_data("vent_capacity", miss, formula, [REF_VENT])
    assert q_fill_m3s is not None and q_empty_m3s is not None and vent_out_m3s is not None and vent_in_m3s is not None
    out = {"fill_m3h": rnd(q_fill_m3s * 3600, 4), "empty_m3h": rnd(q_empty_m3s * 3600, 4),
           "vent_out_m3h": rnd(vent_out_m3s * 3600, 4), "vent_in_m3h": rnd(vent_in_m3s * 3600, 4)}
    bad = []
    if q_fill_m3s > vent_out_m3s:
        bad.append(f"fill {out['fill_m3h']} m3/h > vent out-breathing {out['vent_out_m3h']} m3/h")
    if q_empty_m3s > vent_in_m3s:
        bad.append(f"empty {out['empty_m3h']} m3/h > vent in-breathing {out['vent_in_m3h']} m3/h")
    if bad:
        return ToolResult("vent_capacity", FAIL, "; ".join(bad), out, [], formula, [REF_VENT])
    return ToolResult("vent_capacity", PASS, "vent capacity covers fill and empty rates", out, [], formula, [REF_VENT])
