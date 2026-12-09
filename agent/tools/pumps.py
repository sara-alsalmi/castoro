"""Pump screening tools: curve interpolation, operating point, NPSH, minimum flow / deadhead.

Curves are lists of (Q [m3/s], value [m]) points from the engineer / datasheet, interpolated
piecewise-linearly and never extrapolated (outside the given points -> NEEDS DATA).

System curve: H_sys(Q) = H_static + K_rest Q^2 + h_line(Q), where h_line is the Darcy-Weisbach loss of
the changed line and K_rest is calibrated so that the system curve passes through the current duty
point on the pump curve (Q0, H_pump(Q0)) with the existing line. Operating point = intersection
H_pump(Q) = H_sys(Q) (bisection).

NPSHa = (p_surface - p_vapour)/(rho g) + z_static - h_loss_suction(Q), with
h_loss_suction(Q) = h_loss_suction(Q0) (Q/Q0)^2 (turbulent square law).
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

from .common import FAIL, G, NEEDS_DATA, PASS, ToolResult, missing_inputs, needs_data, rnd
from .pipes import fittings_n, line_head_loss

REF_HI = "ANSI/HI 9.6.1 (NPSH margin) and centrifugal pump curve / system curve intersection (e.g. Karassik, Pump Handbook)"
REF_SYS = "system curve H = H_static + K Q^2 + Darcy-Weisbach line loss"

Curve = Sequence[tuple[float, float]]


def interp_curve(curve: Curve, q: float) -> Optional[float]:
    """Piecewise-linear interpolation; None outside the given flow range."""
    pts = sorted(curve)
    if q < pts[0][0] - 1e-12 or q > pts[-1][0] + 1e-12:
        return None
    for (q0, h0), (q1, h1) in zip(pts, pts[1:]):
        if q0 <= q <= q1:
            return h0 if q1 == q0 else h0 + (h1 - h0) * (q - q0) / (q1 - q0)
    return pts[-1][1]


def solve_operating_point(curve: Curve, h_sys: Callable[[float], float]) -> Optional[float]:
    """Flow where pump head equals system head, by bisection inside the curve's flow range."""
    pts = sorted(curve)
    lo, hi = pts[0][0], pts[-1][0]

    def f(q: float) -> float:
        h = interp_curve(pts, q)
        assert h is not None
        return h - h_sys(q)

    flo, fhi = f(lo), f(hi)
    if flo < 0 or fhi > 0:  # system above pump at min flow, or pump above system at max flow
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def pump_operating_point(
    curve: Optional[Curve],
    q0_m3s: Optional[float],
    h_static_m: Optional[float],
    d_old_m: Optional[float],
    d_new_m: Optional[float],
    length_m: Optional[float],
    eps_m: Optional[float],
    rho: Optional[float],
    mu: Optional[float],
    q_min_continuous_m3s: Optional[float],
    q_required_m3s: Optional[float],
    fittings: Optional[dict[str, float]] = None,
) -> ToolResult:
    """New pump operating point after a line resize; PASS if the point is on the curve,
    Q >= pump minimum continuous flow and Q >= required process flow."""
    formula = ("K_rest = (H_pump(Q0) - H_static - h_line_old(Q0)) / Q0^2; "
               "solve H_pump(Q) = H_static + K_rest Q^2 + h_line_new(Q); h_line = pipe friction + fittings")
    fit = fittings or {}
    notes = ["the pump is taken to run today at the design flow on its curve; the rest of the system is "
             "calibrated through that point and taken as a square law (K Q^2)",
             "one pump delivers the whole line flow (stated by the engineer)"]
    miss = missing_inputs(pump_curve=curve, design_flow=q0_m3s, static_head=h_static_m,
                          inside_diameter_existing=d_old_m, inside_diameter=d_new_m, length=length_m,
                          roughness=eps_m, density=rho, viscosity=mu,
                          min_continuous_flow=q_min_continuous_m3s, required_flow=q_required_m3s)
    if miss:
        return needs_data("pump_operating_point", miss, formula, [REF_HI, REF_SYS])
    assert curve is not None and q0_m3s is not None and h_static_m is not None and d_old_m is not None
    assert d_new_m is not None and length_m is not None and eps_m is not None and rho is not None
    assert mu is not None and q_min_continuous_m3s is not None and q_required_m3s is not None
    n_old, n_new = fittings_n(fit, d_old_m), fittings_n(fit, d_new_m)

    def hl(q: float, d: float, n: float) -> float:
        return line_head_loss(q, d, length_m, eps_m, rho, mu, n)

    h0 = interp_curve(curve, q0_m3s)
    if h0 is None:
        return ToolResult("pump_operating_point", NEEDS_DATA, "design flow outside the given pump curve points",
                          {}, ["pump_curve"], formula, [REF_HI, REF_SYS])
    k_rest = (h0 - h_static_m - hl(q0_m3s, d_old_m, n_old)) / q0_m3s ** 2
    if k_rest < 0:
        return ToolResult("pump_operating_point", NEEDS_DATA,
                          "static head plus existing line loss exceed the pump head at the design flow; "
                          "check static head and pump curve", {"pump_head_at_design_m": rnd(h0, 3)},
                          ["static_head"], formula, [REF_HI, REF_SYS])

    def h_sys(q: float) -> float:
        return h_static_m + k_rest * q * q + hl(q, d_new_m, n_new)

    q1 = solve_operating_point(curve, h_sys)
    if q1 is None:
        return ToolResult("pump_operating_point", FAIL, "no intersection of the new system curve with the pump curve",
                          {"pump_head_at_design_m": rnd(h0, 3)}, [], formula, [REF_HI, REF_SYS])
    h1 = interp_curve(curve, q1)
    assert h1 is not None
    out = {
        "design_flow_m3h": rnd(q0_m3s * 3600, 4),
        "head_at_design_m": rnd(h0, 4),
        "new_flow_m3h": rnd(q1 * 3600, 4),
        "new_head_m": rnd(h1, 4),
        "line_loss_old_m": rnd(hl(q0_m3s, d_old_m, n_old), 3),
        "line_loss_new_m": rnd(hl(q1, d_new_m, n_new), 3),
        "min_continuous_flow_m3h": rnd(q_min_continuous_m3s * 3600, 4),
        "required_flow_m3h": rnd(q_required_m3s * 3600, 4),
    }
    limit = (f"new flow >= minimum continuous flow {out['min_continuous_flow_m3h']} m3/h and "
             f">= required process flow {out['required_flow_m3h']} m3/h")
    problems = []
    if q1 < q_min_continuous_m3s:
        problems.append(f"new flow {out['new_flow_m3h']} m3/h below pump minimum continuous flow "
                        f"{out['min_continuous_flow_m3h']} m3/h")
    if q1 < q_required_m3s:
        problems.append(f"new flow {out['new_flow_m3h']} m3/h below required process flow "
                        f"{out['required_flow_m3h']} m3/h")
    if problems:
        return ToolResult("pump_operating_point", FAIL, "; ".join(problems), out, [], formula, [REF_HI, REF_SYS],
                          limit, notes)
    return ToolResult("pump_operating_point", PASS,
                      f"new operating point {out['new_flow_m3h']} m3/h at {out['new_head_m']} m; "
                      f">= required {out['required_flow_m3h']} m3/h and >= minimum continuous "
                      f"{out['min_continuous_flow_m3h']} m3/h", out, [], formula, [REF_HI, REF_SYS], limit, notes)


REF_POWER = "pump shaft power P = rho g Q H / eta (hydraulic power divided by pump efficiency)"


def motor_power_check(
    q_m3s: Optional[float],
    h_m: Optional[float],
    rho: Optional[float],
    eta_pct: Optional[float],
    motor_kw: Optional[float],
) -> ToolResult:
    """Pump shaft power at the operating point vs the motor rated power; PASS if P_shaft <= P_motor."""
    formula = "P_shaft = rho g Q H / eta; PASS if P_shaft <= motor rated power"
    miss = missing_inputs(operating_flow=q_m3s, operating_head=h_m, density=rho, pump_efficiency=eta_pct,
                          motor_rating=motor_kw)
    if miss:
        return needs_data("motor_power_check", miss, formula, [REF_POWER])
    assert q_m3s is not None and h_m is not None and rho is not None and eta_pct is not None and motor_kw is not None
    p_kw = rho * G * q_m3s * h_m / (eta_pct / 100.0) / 1000.0
    out = {"shaft_power_kw": rnd(p_kw, 3), "motor_rating_kw": rnd(motor_kw, 3),
           "percent_of_rating": rnd(100 * p_kw / motor_kw, 3), "flow_m3h": rnd(q_m3s * 3600, 4), "head_m": rnd(h_m, 4),
           "efficiency_pct": rnd(eta_pct, 3)}
    limit = f"shaft power <= motor rated power {out['motor_rating_kw']} kW"
    notes = ["motor rated power taken without a service factor; motor efficiency not applied (shaft power vs nameplate)"]
    if p_kw <= motor_kw:
        return ToolResult("motor_power_check", PASS,
                          f"shaft power {out['shaft_power_kw']} kW <= motor rating {out['motor_rating_kw']} kW",
                          out, [], formula, [REF_POWER], limit, notes)
    return ToolResult("motor_power_check", FAIL,
                      f"shaft power {out['shaft_power_kw']} kW > motor rating {out['motor_rating_kw']} kW",
                      out, [], formula, [REF_POWER], limit, notes)


def npsh_available(p_surface_pa: float, p_vapour_pa: float, rho: float, z_static_m: float, h_loss_m: float) -> float:
    """NPSHa = (p_surface - p_vapour)/(rho g) + z_static - h_loss  [m]."""
    return (p_surface_pa - p_vapour_pa) / (rho * G) + z_static_m - h_loss_m


def npsh_check(
    q_m3s: Optional[float],
    q0_m3s: Optional[float],
    p_surface_pa: Optional[float],
    p_vapour_pa: Optional[float],
    rho: Optional[float],
    z_static_m: Optional[float],
    h_loss_suction_q0_m: Optional[float],
    npshr_curve: Optional[Curve],
    margin_m: Optional[float],
) -> ToolResult:
    """PASS if NPSHa(Q) >= NPSHr(Q) + margin."""
    formula = "NPSHa = (p_s - p_v)/(rho g) + z - h_f(Q0)(Q/Q0)^2; PASS if NPSHa >= NPSHr(Q) + margin"
    miss = missing_inputs(operating_flow=q_m3s, design_flow=q0_m3s, suction_surface_pressure=p_surface_pa,
                          vapour_pressure=p_vapour_pa, density=rho, suction_static_head=z_static_m,
                          suction_loss=h_loss_suction_q0_m, npshr_curve=npshr_curve, npsh_margin=margin_m)
    if miss:
        return needs_data("npsh_check", miss, formula, [REF_HI])
    assert q_m3s is not None and q0_m3s is not None and p_surface_pa is not None and p_vapour_pa is not None
    assert rho is not None and z_static_m is not None and h_loss_suction_q0_m is not None
    assert npshr_curve is not None and margin_m is not None
    npshr = interp_curve(npshr_curve, q_m3s)
    if npshr is None:
        return ToolResult("npsh_check", NEEDS_DATA, "operating flow outside the given NPSHr curve points",
                          {}, ["npshr_curve"], formula, [REF_HI])
    h_f = h_loss_suction_q0_m * (q_m3s / q0_m3s) ** 2
    npsha = npsh_available(p_surface_pa, p_vapour_pa, rho, z_static_m, h_f)
    out = {"flow_m3h": rnd(q_m3s * 3600, 4), "npsha_m": rnd(npsha, 3), "npshr_m": rnd(npshr, 3),
           "margin_m": rnd(margin_m, 3), "suction_loss_m": rnd(h_f, 3)}
    if npsha >= npshr + margin_m:
        return ToolResult("npsh_check", PASS,
                          f"NPSHa {out['npsha_m']} m >= NPSHr {out['npshr_m']} m + margin {out['margin_m']} m",
                          out, [], formula, [REF_HI])
    return ToolResult("npsh_check", FAIL,
                      f"NPSHa {out['npsha_m']} m < NPSHr {out['npshr_m']} m + margin {out['margin_m']} m",
                      out, [], formula, [REF_HI])


def min_flow_check(
    q_after_m3s: Optional[float],
    q_min_continuous_m3s: Optional[float],
) -> ToolResult:
    """Deadhead / minimum flow: PASS if the flow left through the pump (e.g. a minimum-flow
    recirculation line when a discharge valve closes) is >= the pump minimum continuous flow."""
    formula = "PASS if Q_through_pump >= Q_min_continuous"
    miss = missing_inputs(flow_after=q_after_m3s, min_continuous_flow=q_min_continuous_m3s)
    if miss:
        return needs_data("min_flow_check", miss, formula, [REF_HI])
    assert q_after_m3s is not None and q_min_continuous_m3s is not None
    out = {"flow_after_m3h": rnd(q_after_m3s * 3600, 4), "min_continuous_flow_m3h": rnd(q_min_continuous_m3s * 3600, 4)}
    if q_after_m3s >= q_min_continuous_m3s:
        return ToolResult("min_flow_check", PASS,
                          f"flow through pump {out['flow_after_m3h']} m3/h >= minimum {out['min_continuous_flow_m3h']} m3/h",
                          out, [], formula, [REF_HI])
    why = "deadhead (no flow path)" if q_after_m3s == 0 else "below minimum continuous flow"
    return ToolResult("min_flow_check", FAIL,
                      f"{why}: {out['flow_after_m3h']} m3/h < minimum {out['min_continuous_flow_m3h']} m3/h",
                      out, [], formula, [REF_HI])


def shutoff_pressure_bar(p_suction_max_bar: float, rho: float, h_shutoff_m: float) -> float:
    """Maximum discharge pressure [bar g] = max suction pressure + rho g H_shutoff."""
    return p_suction_max_bar + rho * G * h_shutoff_m / 1e5
