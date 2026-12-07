"""Relief screening: installed vs required capacity; thermal relief need for blocked-in liquid."""
from __future__ import annotations

from typing import Optional

from .common import FAIL, PASS, ToolResult, missing_inputs, needs_data, rnd

REF_521 = "API Standard 521 (pressure-relieving and depressuring systems), hydraulic (thermal) expansion"
REF_520 = "API Standard 520 Part I (sizing of pressure-relieving devices)"


def relief_capacity(required_kg_h: Optional[float], installed_kg_h: Optional[float]) -> ToolResult:
    """PASS if installed relieving capacity >= required capacity (both from the relief study / datasheet)."""
    formula = "PASS if W_installed >= W_required"
    miss = missing_inputs(required_relief_rate=required_kg_h, installed_relief_capacity=installed_kg_h)
    if miss:
        return needs_data("relief_capacity", miss, formula, [REF_520])
    assert required_kg_h is not None and installed_kg_h is not None
    out = {"required_kg_h": rnd(required_kg_h, 4), "installed_kg_h": rnd(installed_kg_h, 4)}
    if installed_kg_h >= required_kg_h:
        return ToolResult("relief_capacity", PASS, f"installed {out['installed_kg_h']} kg/h >= required "
                          f"{out['required_kg_h']} kg/h", out, [], formula, [REF_520])
    return ToolResult("relief_capacity", FAIL, f"installed {out['installed_kg_h']} kg/h < required "
                      f"{out['required_kg_h']} kg/h", out, [], formula, [REF_520])


def thermal_relief(
    can_be_blocked_in: Optional[bool],
    liquid_full: Optional[str],
    heat_source: Optional[str],
    relief_installed: Optional[str],
) -> ToolResult:
    """A liquid-full section that can be blocked in and receive heat (sun, tracing, process) needs
    thermal relief. PASS if no need or a thermal relief valve is installed."""
    formula = "need = blocked_in AND liquid_full AND heat_source != none; PASS if not need or relief installed"
    miss = missing_inputs(can_be_blocked_in=can_be_blocked_in, liquid_full=liquid_full,
                          heat_source=heat_source, relief_installed=relief_installed)
    if miss:
        return needs_data("thermal_relief", miss, formula, [REF_521])
    need = bool(can_be_blocked_in) and str(liquid_full).lower() == "yes" and str(heat_source).lower() != "none"
    out = {"thermal_relief_needed": need, "relief_installed": relief_installed}
    if not need:
        return ToolResult("thermal_relief", PASS, "no thermal relief need (not blocked in liquid-full with heat input)",
                          out, [], formula, [REF_521])
    if str(relief_installed).lower() == "yes":
        return ToolResult("thermal_relief", PASS, "blocked-in liquid-full section with heat input; thermal relief installed",
                          out, [], formula, [REF_521])
    return ToolResult("thermal_relief", FAIL, "blocked-in liquid-full section with heat input and no thermal relief",
                      out, [], formula, [REF_521])
