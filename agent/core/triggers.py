"""Deterministic deep-check triggers (never decided by the LLM). Thresholds: agent/data/triggers.yaml.

Each trigger returns (fired, reason). The reason is shown with the result: why a deep check ran, or
why it shows NOT RUN.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from . import lines

if TYPE_CHECKING:
    from .checks import Ctx

TRIGGERS_FILE = Path(__file__).resolve().parents[1] / "data" / "triggers.yaml"


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return yaml.safe_load(TRIGGERS_FILE.read_text(encoding="utf-8"))


def _f(x: float) -> str:
    return f"{x:.0f}" if abs(x) >= 10 else f"{x:.1f}"


# ------------------------------------------------------------------ resize line

def pump_operating_point(ctx: "Ctx") -> tuple[bool, str]:
    lim = float(config()["pump_operating_point"]["line_loss_increase_pct"])
    d = ctx.derived.get("line") or {}
    inc = d.get("loss_increase_pct")
    v, vmax = d.get("velocity_new_m_s"), d.get("velocity_limit_m_s")
    if inc is None or v is None:
        return False, "line loss before and after the change not computed"
    over_v = vmax is not None and v > vmax
    if inc > lim or over_v:
        parts = []
        if inc > lim:
            parts.append(f"line loss increase {_f(inc)} % > {_f(lim)} % trigger")
        if over_v:
            parts.append(f"velocity {v} m/s above limit {vmax} m/s")
        return True, "; ".join(parts)
    return False, f"line loss increase {_f(inc)} % <= {_f(lim)} % trigger and velocity {v} m/s <= {vmax} m/s"


def npsh(ctx: "Ctx") -> tuple[bool, str]:
    if (ctx.intent.side or "discharge") == "suction":
        return True, "change on the suction side of the pump"
    lim = float(config()["npsh"]["new_flow_above_design_pct"])
    up = ctx.derived.get("new_flow_above_design_pct")
    if up is None:
        return False, "change on the discharge side; new pump flow not computed (pump check not run)"
    if up > lim:
        return True, f"new pump flow {_f(up)} % above the design flow"
    return False, "change on the discharge side and the new pump flow is not above the design flow"


def _operating_change(ctx: "Ctx", flow_only: bool) -> tuple[bool, str]:
    lim = float(config()["instrument_range"]["operating_change_pct"])
    fc, hc = ctx.derived.get("flow_change_pct"), ctx.derived.get("head_change_pct")
    if fc is None:
        return False, "operating flow and pressure after the change not computed (pump check not run)"
    if fc > lim:
        return True, f"operating flow changes by {_f(fc)} % > {_f(lim)} %"
    if not flow_only and hc is not None and hc > lim:
        return True, f"pump head (discharge pressure) changes by {_f(hc)} % > {_f(lim)} %"
    what = "flow" if flow_only else "flow and pump head"
    return False, f"operating {what} change {_f(max(fc, hc or 0) if not flow_only else fc)} % <= {_f(lim)} % trigger"


def instrument_range(ctx: "Ctx") -> tuple[bool, str]:
    return _operating_change(ctx, flow_only=False)


def flow_change(ctx: "Ctx") -> tuple[bool, str]:
    return _operating_change(ctx, flow_only=True)


def tanks_through_change(ctx: "Ctx") -> list[str]:
    """Tanks/vessels in the area whose flow path goes through the changed item: removing the item
    changes which pumps, line ends or other vessels the tank is connected to."""
    gi = ctx.base
    if ctx.intent.kind == "resize_line" and ctx.plan.line:
        rn, re_ = [], ctx.plan.line.edges
    elif ctx.plan.target:
        rn, re_ = [ctx.plan.target], []
    else:
        return []
    out = []
    for t in ctx.area.get("nodes", []):
        if gi.node_type(t) not in ("tank", "vessel"):
            continue
        if lines.endpoints_from(gi, t) != lines.endpoints_from(gi, t, rn, re_):
            out.append(t)
    return out


# ------------------------------------------------------------------ valve state

def blocked_pumps(ctx: "Ctx") -> list[str]:
    """Pumps that lose every discharge path when the changed valve closes (cached on the context)."""
    if "blocked_pumps" in ctx.derived:
        return ctx.derived["blocked_pumps"]
    out: list[str] = []
    v = ctx.plan.target
    if ctx.intent.kind == "close_valve" and v:
        for p in lines.pumps(ctx.base):
            before = lines.discharge_path_search(ctx.base, p)
            after = lines.discharge_path_search(ctx.base, p, [v])
            if before and before["has_path"] and after is not None and not after["has_path"]:
                out.append(p)
    ctx.derived["blocked_pumps"] = out
    return out


def starved_pumps(ctx: "Ctx") -> list[str]:
    """Pumps not stopped on the drawing that lose every suction source when the changed valve closes."""
    if "starved_pumps" in ctx.derived:
        return ctx.derived["starved_pumps"]
    out: list[str] = []
    v = ctx.plan.target
    if ctx.intent.kind == "close_valve" and v:
        for p in lines.pumps(ctx.base):
            if ctx.base.state(p) == "stopped":
                continue
            if lines.suction_has_source(ctx.base, p) and lines.suction_has_source(ctx.base, p, [v]) is False:
                out.append(p)
    ctx.derived["starved_pumps"] = out
    return out


def deadhead(ctx: "Ctx", pump: str) -> tuple[bool, str]:
    from .checks import Values, node
    prot = Values(ctx).raw(node(pump), "min_flow_protection")
    if prot is None:
        return False, "minimum-flow protection not stated"
    if prot["value"] == "no":
        return True, f"{ctx.gi.label(pump)} loses every discharge path and has no minimum-flow protection"
    return True, (f"{ctx.gi.label(pump)} loses every discharge path; its recirculation must still pass the pump "
                  "minimum flow")


def motor_power(ctx: "Ctx") -> tuple[bool, str]:
    if any(k.endswith(":new_flow") for k in ctx.derived):
        return True, "new pump operating point computed"
    return False, "operating flow and pressure after the change not computed (pump check not run)"


def flange_rating(ctx: "Ctx") -> tuple[bool, str]:
    b = blocked_pumps(ctx)
    if b:
        return True, ("closing the valve can expose the line to the shut-off pressure of "
                      + ", ".join(ctx.gi.label(p) for p in b))
    return False, "every pump keeps a discharge path; the line does not see pump shut-off pressure"


def thermal_relief(ctx: "Ctx") -> tuple[bool, str]:
    from .checks import Values, node
    assert ctx.plan.target
    a = Values(ctx).raw(node(ctx.plan.target), "can_be_blocked_in")
    if a is None:
        return False, "blocked-in question not answered"
    if a["value"] == "yes":
        return True, "the closed section can stay liquid-full and blocked at both ends (engineer)"
    return False, "the closed section cannot be blocked in liquid-full (engineer)"


def fail_position(ctx: "Ctx") -> tuple[bool, str]:
    v = ctx.plan.target
    assert v
    st = ctx.gi.subtype(v) if ctx.gi.subtype_known(v) else "unknown"
    acts = set(config()["fail_position"]["actuated_subtypes"])
    if st == "unknown":
        return True, "valve type unknown on the drawing"
    if st in acts:
        return True, f"{st.replace('_', ' ')} valve has a fail-safe actuator"
    return False, f"{st.replace('_', ' ')} valve: no fail-safe actuator (trigger list: {', '.join(sorted(acts))})"
