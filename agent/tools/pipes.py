"""Pipe screening tools: velocity, pressure drop, flange rating, material screening.

All inputs SI (m, m3/s, kg/m3, Pa.s, Pa, degC). Formulas:
  velocity        v = Q / (pi D^2 / 4)
  Reynolds        Re = rho v D / mu
  friction factor Swamee-Jain (1976): f = 0.25 / [log10(eps/(3.7 D) + 5.74 / Re^0.9)]^2,
                  valid 5e3 <= Re <= 1e8 and 1e-6 <= eps/D <= 1e-2; laminar f = 64/Re (Re < 2000)
  Darcy-Weisbach  dp = f (L / D) rho v^2 / 2
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

from .common import FAIL, NEEDS_DATA, PASS, ToolResult, missing_inputs, needs_data, rnd

DATA = Path(__file__).resolve().parents[1] / "data"

REF_SJ = "Swamee P.K., Jain A.K. (1976), J. Hydraulics Div. ASCE 102(5):657-664"
REF_DW = "Darcy-Weisbach equation (e.g. Crane TP-410, ch. 1)"


def area(d_m: float) -> float:
    return math.pi * d_m * d_m / 4.0


def velocity(q_m3s: float, d_m: float) -> float:
    """Mean velocity v = Q / A."""
    return q_m3s / area(d_m)


def reynolds(rho: float, v: float, d_m: float, mu: float) -> float:
    """Re = rho v D / mu."""
    return rho * v * d_m / mu


def friction_factor(re: float, eps_m: float, d_m: float) -> tuple[float, str]:
    """Darcy friction factor and the regime used.

    Laminar (Re < 2000): 64/Re. Turbulent: Swamee-Jain. Transitional (2000 <= Re < 4000): the larger
    of both (conservative screening choice).
    """
    def sj(r: float) -> float:
        return 0.25 / math.log10(eps_m / (3.7 * d_m) + 5.74 / r ** 0.9) ** 2

    if re < 2000:
        return 64.0 / re, "laminar"
    if re < 4000:
        return max(64.0 / re, sj(re)), "transitional (conservative max of laminar and Swamee-Jain)"
    return sj(re), "turbulent (Swamee-Jain)"


def darcy_dp(f: float, length_m: float, d_m: float, rho: float, v: float) -> float:
    """Darcy-Weisbach pressure drop dp = f (L/D) rho v^2 / 2 [Pa]."""
    return f * (length_m / d_m) * rho * v * v / 2.0


def line_head_loss(q_m3s: float, d_m: float, length_m: float, eps_m: float, rho: float, mu: float,
                   n_fittings: float = 0.0) -> float:
    """Head loss of a line [m of fluid] at flow q: pipe friction plus fittings (used for system curves)."""
    from .common import G

    if q_m3s <= 0:
        return 0.0
    v = velocity(q_m3s, d_m)
    f, _ = friction_factor(reynolds(rho, v, d_m, mu), eps_m, d_m)
    return (darcy_dp(f, length_m, d_m, rho, v) + fittings_dp(n_fittings, eps_m, d_m, rho, v)) / (rho * G)


# ---------------------------------------------------------------- fittings and valves (minor losses)

# Resistance of fittings and fully open valves as K = n f_T, n = equivalent length in pipe diameters (L/D),
# f_T = friction factor in the fully turbulent zone for the pipe size. Values as listed in Crane TP-410,
# Appendix A "Representative resistance coefficients K"; NOT yet checked against a copy (to verify).
REF_K = "Crane TP-410, Appendix A, K = n f_T (reference, not verified)"
K_N = {
    "gate": 8,            # gate valve, full open
    "ball": 3,            # ball valve, full bore
    "plug": 18,           # plug valve, straight way
    "globe": 340,         # globe valve, full open
    "check": 100,         # swing check valve (taken as swing type)
    "elbow": 30,          # standard 90 degree elbow
    "tee_run": 20,        # standard tee, flow through run
    "tee_branch": 60,     # standard tee, flow through branch
}
K_NAMES = {"gate": "gate valve", "ball": "ball valve", "plug": "plug valve", "globe": "globe valve",
           "check": "check valve (swing)", "butterfly": "butterfly valve", "elbow": "90 deg elbow",
           "tee_run": "tee, run", "tee_branch": "tee, branch"}


def butterfly_n(d_m: float) -> int:
    """Butterfly valve n by size (Crane TP-410: NPS 2-8: 45, 10-14: 35, 16-24: 25), size from the inside diameter."""
    return 45 if d_m <= 0.22 else 35 if d_m <= 0.34 else 25


def f_turbulent(eps_m: float, d_m: float) -> float:
    """Friction factor in the fully turbulent zone: Swamee-Jain with Re -> infinity, 0.25 / log10(eps/(3.7 D))^2."""
    return 0.25 / math.log10(eps_m / (3.7 * d_m)) ** 2


def fittings_n(counts: dict[str, float], d_m: float) -> float:
    """Sum of n (L/D) over the counted fittings; unknown kinds raise KeyError."""
    tot = 0.0
    for k, c in counts.items():
        tot += c * (butterfly_n(d_m) if k == "butterfly" else K_N[k])
    return tot


def fittings_dp(n_sum: float, eps_m: float, d_m: float, rho: float, v: float) -> float:
    """Pressure drop of the fittings dp = (sum n) f_T rho v^2 / 2 [Pa]."""
    if n_sum <= 0:
        return 0.0
    return n_sum * f_turbulent(eps_m, d_m) * rho * v * v / 2.0


def parse_fittings(text: str) -> dict[str, float]:
    """'gate=1, check=1, tee_run=1' -> {kind: count}; 'none' -> {}. Unknown kinds raise ValueError."""
    t = (text or "").strip().lower()
    if t in ("", "none", "0"):
        return {}
    out: dict[str, float] = {}
    for part in t.replace(";", ",").split(","):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(f"'{part.strip()}' is not kind=count")
        k, c = (x.strip() for x in part.split("=", 1))
        if k not in K_N and k != "butterfly":
            raise ValueError(f"unknown fitting '{k}' (known: {', '.join(list(K_N) + ['butterfly'])})")
        n = float(c)
        if n < 0 or n != int(n):
            raise ValueError(f"count of {k} must be a whole number >= 0")
        if n:
            out[k] = out.get(k, 0) + n
    return out


def line_hydraulics(
    q_m3s: Optional[float],
    d_m: Optional[float],
    length_m: Optional[float],
    eps_m: Optional[float],
    rho: Optional[float],
    mu: Optional[float],
    v_max: Optional[float],
    dp_max_pa_per_m: Optional[float],
) -> ToolResult:
    """Velocity and pressure drop of a line against the engineer's limits.

    PASS if v <= v_max and dp/L <= dp_max. Inputs SI; outputs in m/s, bar and bar/100 m.
    """
    formula = "v = Q/(pi D^2/4); Re = rho v D/mu; f = Swamee-Jain; dp = f (L/D) rho v^2/2"
    miss = missing_inputs(flow=q_m3s, inside_diameter=d_m, length=length_m, roughness=eps_m,
                          density=rho, viscosity=mu, velocity_limit=v_max, dp_limit=dp_max_pa_per_m)
    if miss:
        return needs_data("line_hydraulics", miss, formula, [REF_SJ, REF_DW])
    assert q_m3s is not None and d_m is not None and length_m is not None and eps_m is not None
    assert rho is not None and mu is not None and v_max is not None and dp_max_pa_per_m is not None
    v = velocity(q_m3s, d_m)
    re = reynolds(rho, v, d_m, mu)
    f, regime = friction_factor(re, eps_m, d_m)
    dp = darcy_dp(f, length_m, d_m, rho, v)
    dp_100 = dp / length_m * 100.0
    out = {
        "velocity_m_s": rnd(v, 3),
        "reynolds": rnd(re, 3),
        "friction_factor": rnd(f, 3),
        "regime": regime,
        "dp_bar": rnd(dp / 1e5, 3),
        "dp_bar_per_100m": rnd(dp_100 / 1e5, 3),
        "velocity_limit_m_s": rnd(v_max, 3),
        "dp_limit_bar_per_100m": rnd(dp_max_pa_per_m * 100 / 1e5, 3),
    }
    problems = []
    if v > v_max:
        problems.append(f"velocity {out['velocity_m_s']} m/s above limit {out['velocity_limit_m_s']} m/s")
    if dp_100 > dp_max_pa_per_m * 100:
        problems.append(f"pressure drop {out['dp_bar_per_100m']} bar/100 m above limit {out['dp_limit_bar_per_100m']} bar/100 m")
    if problems:
        return ToolResult("line_hydraulics", FAIL, "; ".join(problems), out, [], formula, [REF_SJ, REF_DW])
    reason = (f"velocity {out['velocity_m_s']} m/s <= {out['velocity_limit_m_s']} m/s, "
              f"pressure drop {out['dp_bar_per_100m']} bar/100 m <= {out['dp_limit_bar_per_100m']} bar/100 m")
    return ToolResult("line_hydraulics", PASS, reason, out, [], formula, [REF_SJ, REF_DW])


def erosional_velocity_m_s(rho: float, c_factor: float) -> float:
    """API RP 14E (1991) section 2.5: Ve = C / sqrt(rho), Ve in ft/s, rho in lb/ft3; returned in m/s."""
    rho_lb_ft3 = rho / 16.018463
    return c_factor / math.sqrt(rho_lb_ft3) * 0.3048


REF_14E = "API RP 14E, 5th ed. (1991), section 2.5 (erosional velocity) (reference, not verified)"


def line_change_check(
    q_m3s: Optional[float],
    d_new_m: Optional[float],
    length_m: Optional[float],
    eps_m: Optional[float],
    rho: Optional[float],
    mu: Optional[float],
    v_max: Optional[float],
    d_old_m: Optional[float] = None,
    dp_max_pa_per_m: Optional[float] = None,
    v_max_source: str = "",
    fittings: Optional[dict[str, float]] = None,
    fittings_missing: bool = False,
) -> ToolResult:
    """Quick line check: velocity and pressure drop at the design flow, before (d_old) and after (d_new).

    PASS if the new velocity <= v_max and, when a company limit is given, the new dp/100 m <= that limit.
    Without a company pressure-drop limit the pressure drop is reported, not judged.
    """
    formula = ("v = Q/(pi D^2/4); Re = rho v D/mu; f = Swamee-Jain; dp = f (L/D) rho v^2/2 + (sum n) f_T rho v^2/2; "
               "old and new D at the same Q")
    refs = [REF_SJ, REF_DW] + ([REF_K] if fittings else []) + ([v_max_source] if v_max_source else [])
    miss = missing_inputs(flow=q_m3s, inside_diameter=d_new_m, length=length_m, roughness=eps_m, density=rho,
                          viscosity=mu, velocity_limit=v_max) + (["fittings"] if fittings_missing else [])
    if miss:
        return needs_data("line_change_check", miss, formula, refs)
    assert q_m3s is not None and d_new_m is not None and length_m is not None and eps_m is not None
    assert rho is not None and mu is not None and v_max is not None
    fit = fittings or {}

    def calc(d: float) -> tuple[float, float, float, float, float, str]:
        v = velocity(q_m3s, d)
        re = reynolds(rho, v, d, mu)
        f, regime = friction_factor(re, eps_m, d)
        dpf = fittings_dp(fittings_n(fit, d), eps_m, d, rho, v)
        return v, darcy_dp(f, length_m, d, rho, v) + dpf, f, dpf, re, regime

    v1, dp1, f1, dpf1, re1, reg1 = calc(d_new_m)
    out: dict = {"velocity_new_m_s": rnd(v1, 3), "dp_new_bar": rnd(dp1 / 1e5, 3),
                 "dp_new_bar_per_100m": rnd(dp1 / length_m * 100 / 1e5, 3), "friction_factor_new": rnd(f1, 3),
                 "velocity_limit_m_s": rnd(v_max, 3), "reynolds_new": rnd(re1, 3)}
    if fit:
        out.update({"dp_fittings_new_bar": rnd(dpf1 / 1e5, 3), "fittings_n_new": rnd(fittings_n(fit, d_new_m), 4),
                    "f_turbulent_new": rnd(f_turbulent(eps_m, d_new_m), 3)})
    regimes = [reg1]
    if d_old_m is not None:
        v0, dp0, _, dpf0, _, reg0 = calc(d_old_m)
        regimes.append(reg0)
        out.update({"velocity_old_m_s": rnd(v0, 3), "dp_old_bar": rnd(dp0 / 1e5, 3),
                    "loss_increase_pct": rnd((dp1 / dp0 - 1) * 100, 3) if dp0 > 0 else None})
        if fit:
            out["dp_fittings_old_bar"] = rnd(dpf0 / 1e5, 3)
    tnotes = []
    if fit:
        tnotes.append("fittings counted: " + ", ".join(f"{K_NAMES.get(k, k)} {c:g}" for k, c in fit.items())
                      + f"; K = n f_T ({REF_K})")
    else:
        tnotes.append("no fittings or valves counted on the line; pipe friction only")
    if v_max_source:
        tnotes.append(f"velocity limit from {v_max_source}")
    if any(r.startswith("transitional") for r in regimes):
        tnotes.append("Reynolds number between 2000 and 4000: the larger of the laminar and turbulent friction "
                      "factors is used (conservative)")
    limit = f"velocity <= {out['velocity_limit_m_s']} m/s" + (
        f"; pressure drop <= {rnd(dp_max_pa_per_m * 100 / 1e5, 3)} bar/100 m" if dp_max_pa_per_m is not None else "")
    problems, notes = [], []
    if v1 > v_max:
        problems.append(f"velocity {out['velocity_new_m_s']} m/s above limit {out['velocity_limit_m_s']} m/s")
    else:
        notes.append(f"velocity {out['velocity_new_m_s']} m/s <= limit {out['velocity_limit_m_s']} m/s")
    if dp_max_pa_per_m is not None:
        out["dp_limit_bar_per_100m"] = rnd(dp_max_pa_per_m * 100 / 1e5, 3)
        if dp1 / length_m > dp_max_pa_per_m:
            problems.append(f"pressure drop {out['dp_new_bar_per_100m']} bar/100 m above limit "
                            f"{out['dp_limit_bar_per_100m']} bar/100 m")
        else:
            notes.append(f"pressure drop {out['dp_new_bar_per_100m']} bar/100 m <= {out['dp_limit_bar_per_100m']} bar/100 m")
    else:
        notes.append(f"pressure drop {out['dp_new_bar']} bar"
                     + (f" (was {out['dp_old_bar']} bar)" if "dp_old_bar" in out else "")
                     + ", no company limit stored")
    if problems:
        return ToolResult("line_change_check", FAIL, "; ".join(problems), out, [], formula, refs, limit, tnotes)
    return ToolResult("line_change_check", PASS, "; ".join(notes), out, [], formula, refs, limit, tnotes)


# ---------------------------------------------------------------- flange rating (ASME B16.5)

def _ratings() -> dict:
    return json.loads((DATA / "asme_b16_5_ratings.json").read_text(encoding="utf-8"))


def flange_rating_bar(material_group: str, pressure_class: int, temp_c: float) -> Optional[float]:
    """Max allowable working pressure [bar g] by linear interpolation in ASME B16.5 Table 2.

    Returns None if the group/class is not in the table or the temperature is outside it.
    """
    tab = _ratings()["groups"].get(material_group)
    if not tab or str(pressure_class) not in tab["classes"]:
        return None
    temps = tab["temps_c"]
    vals = tab["classes"][str(pressure_class)]
    if temp_c < temps[0] or temp_c > temps[-1]:
        return None
    if temp_c <= temps[0]:
        return float(vals[0])
    for i in range(1, len(temps)):
        if temp_c <= temps[i]:
            t0, t1, p0, p1 = temps[i - 1], temps[i], vals[i - 1], vals[i]
            return p0 + (p1 - p0) * (temp_c - t0) / (t1 - t0)
    return None


def design_pressure_check(
    p_max_operating_bar: Optional[float],
    pressure_class: Optional[int],
    design_temp_c: Optional[float],
    material_group: Optional[str],
    p_design_bar: Optional[float] = None,
) -> ToolResult:
    """Maximum operating pressure vs the flange class rating (and the stated design pressure if given).

    PASS if p_max <= min(B16.5 rating at design temperature, design pressure). Gauge pressures in bar.
    """
    formula = "p_allow = min(ASME B16.5 rating(group, class, T_design), p_design); PASS if p_max <= p_allow"
    ref = _ratings()["standard"] + " (reference, not verified)"
    miss = missing_inputs(max_operating_pressure=p_max_operating_bar, flange_class=pressure_class,
                          design_temperature=design_temp_c, material_group=material_group)
    if miss:
        return needs_data("design_pressure_check", miss, formula, [ref])
    assert p_max_operating_bar is not None and pressure_class is not None
    assert design_temp_c is not None and material_group is not None
    rating = flange_rating_bar(material_group, int(pressure_class), design_temp_c)
    if rating is None:
        return ToolResult("design_pressure_check", NEEDS_DATA,
                          f"no B16.5 rating in the agent table for group {material_group}, class {pressure_class}, "
                          f"{design_temp_c} degC", {}, ["flange_rating"], formula, [ref])
    allow = rating if p_design_bar is None else min(rating, p_design_bar)
    out = {"flange_rating_bar": rnd(rating, 3), "allowable_bar": rnd(allow, 3),
           "max_operating_bar": rnd(p_max_operating_bar, 3)}
    if p_max_operating_bar <= allow:
        return ToolResult("design_pressure_check", PASS,
                          f"max operating {out['max_operating_bar']} bar g <= allowable {out['allowable_bar']} bar g",
                          out, [], formula, [ref])
    return ToolResult("design_pressure_check", FAIL,
                      f"max operating {out['max_operating_bar']} bar g > allowable {out['allowable_bar']} bar g",
                      out, [], formula, [ref])


# ---------------------------------------------------------------- material screening

def material_compatibility(material: Optional[str], fluid: Optional[str]) -> ToolResult:
    """Screening lookup in agent/data/materials.json. Screening only, not a corrosion study."""
    tab = json.loads((DATA / "materials.json").read_text(encoding="utf-8"))
    miss = missing_inputs(material=material, fluid=fluid)
    if miss:
        return needs_data("material_compatibility", miss, "table lookup", [tab["source"]])
    assert material is not None and fluid is not None
    row = tab["table"].get(material.lower(), {}).get(fluid.lower())
    if row is None:
        return ToolResult("material_compatibility", NEEDS_DATA,
                          f"pair {material} / {fluid} not in the screening table; ask a materials engineer",
                          {}, ["materials_review"], "table lookup", [tab["source"]])
    verdict = PASS if row["rating"] == "acceptable" else FAIL
    return ToolResult("material_compatibility", verdict, f"{row['rating']} (screening only): {row['note']}",
                      {"rating": row["rating"]}, [], "table lookup", [tab["source"]])
