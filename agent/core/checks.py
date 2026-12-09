"""Check selection and execution: quick check first, deep checks only when a trigger fires.

Quick check (every change, minimum data):
  resize line   design flow, line length, fluid + temperature -> velocity and pressure drop, old vs new size
  close valve   graph path search (which pumps lose every discharge path); asks only minimum-flow
                protection of those pumps (yes/no) and whether the closed section can be blocked in
                liquid-full (yes/no)
  open valve    expected flow -> velocity and pressure drop of the line it opens
  like-for-like no data; the engineer's statement of identical attributes
Deep checks run only when their deterministic trigger (agent/core/triggers.py, thresholds in
agent/data/triggers.yaml) fires; otherwise they appear as NOT RUN with the reason, never PASS.

Scope (triggers.yaml scope.mode): 'core' (default) keeps only CORE_DEEP and drops the thermal relief question;
every other deep check that applies is kept as a hidden 'future' row and listed in the report as not covered.

Every check declares the fields it needs (Need). A value is used only if its source is not
'assumption'/'unknown'. Values come from, in order: this CR's answers (sandbox), the plant data store,
cited reference tables (water properties, pipe sizes, roughness, API RP 14E limit). Anything else is
asked on the data request card.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..tools import instruments, pipes, pumps, relief, tanks, valves
from ..tools.common import FAIL, G, NEEDS_DATA, PASS, ToolResult, rnd
from ..tools.units import to_si
from . import lines
from . import triggers as trg
from .card import parse_curve
from .graph_model import GraphIndex, usable
from .intent import ChangeIntent, Plan
from .requirements import FIELDS, RANGE_UNIT_BY_SUBTYPE, Need

NOT_RUN = "NOT RUN"
ISOLATION_SUBTYPES = {"gate", "ball", "butterfly", "globe", "motor_operated", "plug"}
MANUAL_SUBTYPES = {"gate", "ball", "butterfly", "globe", "plug", "check", "other"}


@dataclass
class Ctx:
    base: GraphIndex            # graph before the change
    gi: GraphIndex              # sandbox (change + engineer answers of this CR)
    plan: Plan
    intent: ChangeIntent
    area: dict
    lookup: Optional[Callable[[tuple, str], Optional[dict]]] = None   # stored + reference values
    derived: dict[str, Any] = field(default_factory=dict)

    def line_ref(self) -> tuple:
        assert self.plan.line is not None
        return ("line", tuple(self.plan.line.edges))


@dataclass
class Spec:
    cid: str
    name: str
    item: str
    needs: list[Need]
    run: Callable[["Values", Ctx], ToolResult]
    what_if: Optional[str] = None
    tier: str = "quick"                       # quick | deep
    trigger: str = ""                         # why a deep check runs
    show: bool = True                         # False: only collects answers (no result row)


@dataclass
class Deep:
    """A deep check candidate: its trigger is evaluated when the quick results exist."""
    name: str
    item: str
    trigger: Callable[[Ctx], tuple[bool, str]]
    build: Callable[[str], Spec]
    what_if: Optional[str] = None
    after: Optional[str] = None   # name of the deep check whose result alone triggers this one: while that check
                                  # still waits for data, this one's data is asked on the same card


class Values:
    """Reads values for a check and records every input used (with its source)."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.used: list[dict] = []

    def raw(self, ref: tuple, key: str) -> Optional[dict]:
        gi = self.ctx.gi
        if ref[0] == "node":
            if FIELDS[key].writes_subtype:
                p = gi.nodes[ref[1]]["subtype"]
                if usable(p) and p.get("value") != "unknown":
                    return p
                return self.ctx.lookup(ref, key) if self.ctx.lookup else None
            p = gi.node_prop(ref[1], key)
        else:
            p = gi.edge_prop(ref[1][0], key)
        if usable(p):
            return p
        return self.ctx.lookup(ref, key) if self.ctx.lookup else None

    def item(self, ref: tuple) -> str:
        return self.ctx.gi.label(ref[1]) if ref[0] == "node" else line_label(self.ctx)

    def _rec(self, ref: tuple, key: str, p: dict) -> None:
        self.used.append({"item": self.item(ref), "field": key, "value": p["value"], "unit": p.get("unit", "-"),
                          "source": source_text(p)})

    def si(self, ref: tuple, key: str) -> Optional[float]:
        p = self.raw(ref, key)
        if p is None:
            return None
        self._rec(ref, key, p)
        u = p.get("unit", "-")
        return float(p["value"]) if u in ("-", "%", None) else to_si(float(p["value"]), u)

    def num(self, ref: tuple, key: str) -> Optional[float]:
        p = self.raw(ref, key)
        if p is None:
            return None
        self._rec(ref, key, p)
        return float(p["value"])

    def text(self, ref: tuple, key: str) -> Optional[str]:
        p = self.raw(ref, key)
        if p is None:
            return None
        self._rec(ref, key, p)
        return str(p["value"])

    def curve_si(self, ref: tuple, key: str) -> Optional[list[tuple[float, float]]]:
        t = self.text(ref, key)
        if t is None:
            return None
        return [(q / 3600.0, h) for q, h in parse_curve(t, 2)]

    def derived(self, name: str, item: str, label: str, unit: str, cid: str) -> Optional[float]:
        v = self.ctx.derived.get(name)
        if v is None:
            return None
        self.used.append({"item": item, "field": label, "value": v["display"], "unit": unit,
                          "source": f"computed by {cid}"})
        return v["si"]


def source_text(p: dict) -> str:
    """Source of a value as shown in results and the report."""
    m = str(p.get("method") or "")
    if "illustrative" in m:
        return "demo (illustrative)"
    if p.get("source") == "engineer" and m.startswith("stored"):
        head, _, rest = m.partition(", ")
        return f"{head} ({rest})" if rest else head
    if p.get("source") in ("reference", "rule", "drawing") and m:
        return f"{p['source']}: {m}"
    return str(p.get("source"))


def line_label(ctx: Ctx) -> str:
    w = ctx.plan.words
    if w.get("line_numbers"):
        return f"{w.get('line', 'line')} ({', '.join(w['line_numbers'])})"
    return w.get("line", "line")


def node(nid: str) -> tuple:
    return ("node", nid)


def _px_length(gi: GraphIndex, edges: list[str]) -> float:
    tot = 0.0
    for e in edges:
        pts = gi.edges[e]["props"].get("polyline_px", {}).get("value") or []
        tot += sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return tot


def _need(ctx: Ctx, ref: tuple, key: str, check: str, **kw) -> Need:
    tag = ctx.gi.label(ref[1]) if ref[0] == "node" else line_label(ctx)
    return Need(ref, key, tag, checks=[check], **kw)


def _line_needs(ctx: Ctx, check: str, keys: list[str]) -> list[Need]:
    line = ctx.plan.line
    assert line is not None
    ref = ctx.line_ref()
    out = []
    for k in keys:
        kw: dict[str, Any] = {}
        if k == "length":
            kw["current"] = {"value": round(_px_length(ctx.gi, line.edges)), "unit": "px",
                             "source": "reference polyline (drawing pixels, not a length)"}
        out.append(_need(ctx, ref, k, check, **kw))
    return out


# ======================================================================== quick checks

def spec_line_change(ctx: Ctx, cid: str, flow_key: str = "flow_rate", old_size: bool = True) -> Spec:
    """Velocity and pressure drop of the changed (or opened) line, old vs new size at the same flow."""
    name = ("Line velocity and pressure drop, old vs new size" if old_size
            else "Velocity and pressure drop of the line it opens")
    ref = ctx.line_ref()
    # inside diameters, roughness, fluid properties and the velocity limit are resolved from the size and
    # fluid (agent/core/resolver.py); the card asks only what has no source
    # a size or roughness with no reference (a line that is not carbon steel) is asked on the card
    no_ref = getattr(ctx.lookup, "_line_not_carbon_steel", lambda: False)()
    needs = _line_needs(ctx, f"{cid} {name}", [flow_key, "length", "fluid", "existing_nps", "elbows", "fittings"]
                        + (["inside_diameter", "roughness"] + (["inside_diameter_existing"] if old_size else [])
                           if no_ref else []))
    needs += _unknown_valve_needs(ctx, f"{cid} {name}")

    def run(v: Values, c: Ctx) -> ToolResult:
        v.text(ref, "fluid")
        vmax_p = v.raw(ref, "velocity_limit")
        dpl = v.raw(ref, "dp_limit")
        fit = line_fittings(v, c)
        r = pipes.line_change_check(
            v.si(ref, flow_key), v.si(ref, "inside_diameter"), v.si(ref, "length"), v.si(ref, "roughness"),
            v.si(ref, "density"), v.si(ref, "viscosity"), v.si(ref, "velocity_limit"),
            v.si(ref, "inside_diameter_existing") if old_size else None,
            None if dpl is None else v.si(ref, "dp_limit") / 100.0,
            v_max_source=str((vmax_p or {}).get("method") or ""),
            fittings=fit, fittings_missing=fit is None)
        if r.verdict != NEEDS_DATA:
            c.derived["line"] = r.outputs
        return r
    return Spec(cid, name, line_label(ctx), needs, run)


def _unknown_valve_needs(ctx: Ctx, check: str) -> list[Need]:
    """Valves of unknown type on the changed line: their type sets their resistance, so it is asked."""
    line = ctx.plan.line
    if line is None:
        return []
    return [_need(ctx, node(x), "valve_type", check, current={"value": "unknown", "unit": None, "source": "assumption"})
            for x in line.inline if ctx.gi.node_type(x) == "valve" and _valve_subtype(ctx, x) == "unknown"]


def line_fittings(v: Values, c: Ctx) -> Optional[dict[str, float]]:
    """Counted valves and tees plus the elbows the engineer gave; None while something is missing."""
    ref = c.line_ref()
    line = c.plan.line
    if line is not None and any(c.gi.node_type(x) == "valve" and _valve_subtype(c, x) == "unknown" for x in line.inline):
        return None
    t, n_elb = v.text(ref, "fittings"), v.num(ref, "elbows")
    if t is None or n_elb is None:
        return None
    fit = pipes.parse_fittings(t)
    if n_elb:
        fit["elbow"] = fit.get("elbow", 0) + n_elb
    return fit


def spec_answer_only(ctx: Ctx, cid: str, ref: tuple, key: str, why: str) -> Spec:
    """A quick question whose answer is read by a trigger (no result row of its own)."""
    def run(v: Values, c: Ctx) -> ToolResult:
        t = v.text(ref, key)
        return ToolResult("answer", PASS if t is not None else NEEDS_DATA, t or "", {}, [] if t else [key])
    return Spec(cid, why, ctx.gi.label(ref[1]) if ref[0] == "node" else line_label(ctx),
                [_need(ctx, ref, key, f"quick check: {why}")], run, show=False)


def spec_like_for_like(ctx: Ctx, cid: str) -> Spec:
    name = "Like-for-like confirmation (same type, size, class, materials, fail position)"
    w = ctx.plan.words

    def run(v: Values, c: Ctx) -> ToolResult:
        v.used.append({"item": w["item"], "field": "same attributes", "value": ", ".join(w["same"]), "unit": "-",
                       "source": "engineer (confirmed change request)"})
        if w["not_stated"]:
            return ToolResult("like_for_like", NEEDS_DATA, "not stated as identical: " + ", ".join(w["not_stated"]),
                              {}, w["not_stated"])
        return ToolResult("like_for_like", PASS, "engineer confirmed an identical replacement; no process conditions change",
                          {"same": w["same"]})
    return Spec(cid, name, w["item"], [], run)


# ======================================================================== deep checks

PUMP_OP_KEYS = ["pump_curve", "static_head", "min_continuous_flow", "required_flow", "pump_carries_line_flow"]
MOTOR_KEYS = ["pump_efficiency", "motor_rating"]
NPSH_KEYS = ["npshr_curve", "suction_surface_pressure", "atmospheric_pressure", "vapour_pressure",
             "suction_static_head", "suction_loss", "npsh_margin"]


def spec_pump_operating_point(ctx: Ctx, cid: str, pump: str, trigger: str) -> Spec:
    name = "Pump head at the new operating point (system curve vs pump curve)"
    lref, pref = ctx.line_ref(), node(pump)
    needs = _line_needs(ctx, f"{cid} {name}", ["flow_rate", "length", "fluid"])
    needs += [_need(ctx, pref, k, f"{cid} {name}") for k in PUMP_OP_KEYS]

    def run(v: Values, c: Ctx) -> ToolResult:
        only = v.text(pref, "pump_carries_line_flow")
        if only == "no":
            return ToolResult("pump_operating_point", NEEDS_DATA,
                              "other pumps share this line flow; Súndoq models one pump per line, so the operating "
                              "point needs a hydraulic network model", {}, ["hydraulic_model"],
                              "one pump on the line", [], "one pump delivers the line flow",
                              ["parallel or duty / standby pump operation is not modelled"])
        r = pumps.pump_operating_point(
            v.curve_si(pref, "pump_curve"), v.si(lref, "flow_rate"), v.si(pref, "static_head"),
            v.si(lref, "inside_diameter_existing"), v.si(lref, "inside_diameter"), v.si(lref, "length"),
            v.si(lref, "roughness"), v.si(lref, "density"), v.si(lref, "viscosity"),
            v.si(pref, "min_continuous_flow"), v.si(pref, "required_flow"), line_fittings(v, c))
        if "new_flow_m3h" in r.outputs:
            o = r.outputs
            c.derived[f"{pump}:new_flow"] = {"si": o["new_flow_m3h"] / 3600, "display": o["new_flow_m3h"]}
            c.derived[f"{pump}:new_head"] = {"si": o["new_head_m"], "display": o["new_head_m"]}
            c.derived["flow_change_pct"] = abs(o["new_flow_m3h"] / o["design_flow_m3h"] - 1) * 100
            c.derived["head_change_pct"] = abs(o["new_head_m"] / o["head_at_design_m"] - 1) * 100
            c.derived["new_flow_above_design_pct"] = (o["new_flow_m3h"] / o["design_flow_m3h"] - 1) * 100
        return r
    return Spec(cid, name, ctx.gi.label(pump), needs, run, tier="deep", trigger=trigger)


def spec_motor_power(ctx: Ctx, cid: str, pump: str, op_cid: Optional[str], trigger: str) -> Spec:
    name = "Motor power at the new operating point"
    lref, pref = ctx.line_ref(), node(pump)
    tag = ctx.gi.label(pump)
    needs = _line_needs(ctx, f"{cid} {name}", ["fluid"]) + [_need(ctx, pref, k, f"{cid} {name}") for k in MOTOR_KEYS]

    def run(v: Values, c: Ctx) -> ToolResult:
        q1 = v.derived(f"{pump}:new_flow", tag, "new_flow", "m3/h", op_cid or "-")
        h1 = v.derived(f"{pump}:new_head", tag, "new_head", "m", op_cid or "-")
        return pumps.motor_power_check(q1, h1, v.si(lref, "density"), v.num(pref, "pump_efficiency"),
                                       v.num(pref, "motor_rating"))
    return Spec(cid, name, tag, needs, run, tier="deep", trigger=trigger)


def spec_npsh(ctx: Ctx, cid: str, pump: str, op_cid: Optional[str], trigger: str) -> Spec:
    name = "NPSH available vs required at the new flow"
    lref, pref = ctx.line_ref(), node(pump)
    needs = _line_needs(ctx, f"{cid} {name}", ["flow_rate", "fluid"])
    needs += [_need(ctx, pref, k, f"{cid} {name}") for k in NPSH_KEYS]
    tag = ctx.gi.label(pump)

    def run(v: Values, c: Ctx) -> ToolResult:
        q1 = v.derived(f"{pump}:new_flow", tag, "new_flow", "m3/h", op_cid or "-")
        if q1 is None:
            q1 = v.si(lref, "flow_rate")
        p_s = v.si(pref, "suction_surface_pressure")
        p_atm = v.si(pref, "atmospheric_pressure")
        p_abs = None if p_s is None or p_atm is None else p_s + p_atm
        return pumps.npsh_check(q1, v.si(lref, "flow_rate"), p_abs, v.si(pref, "vapour_pressure"), v.si(lref, "density"),
                                v.si(pref, "suction_static_head"), v.si(pref, "suction_loss"),
                                v.curve_si(pref, "npshr_curve"), v.si(pref, "npsh_margin"))
    return Spec(cid, name, tag, needs, run, tier="deep", trigger=trigger)


def _discharge_pressure_barg(v: Values, c: Ctx, pump: str, op_cid: str) -> Optional[float]:
    """p_dis,g = p_surface,g + rho g (z_s - h_f(Q0) (Q1/Q0)^2 + H1) / 1e5   [bar g]"""
    tag = c.gi.label(pump)
    lref, pref = c.line_ref(), node(pump)
    q1 = v.derived(f"{pump}:new_flow", tag, "new_flow", "m3/h", op_cid)
    h1 = v.derived(f"{pump}:new_head", tag, "new_head", "m", op_cid)
    vals = [q1, h1, v.si(lref, "flow_rate"), v.si(lref, "density"), v.si(pref, "suction_surface_pressure"),
            v.si(pref, "suction_static_head"), v.si(pref, "suction_loss")]
    if any(x is None for x in vals):
        return None
    q1, h1, q0, rho, ps, zs, hf0 = vals  # type: ignore[misc]
    return (ps + rho * G * (zs - hf0 * (q1 / q0) ** 2 + h1)) / 1e5


def spec_instrument(ctx: Ctx, cid: str, inst: str, pump: Optional[str], op_cid: Optional[str], trigger: str) -> list[Spec]:
    gi = ctx.gi
    st = gi.subtype(inst) if gi.subtype_known(inst) else "unknown"
    tag = gi.label(inst)
    if st == "unknown":
        name = "Instrument identification"

        def run_id(v: Values, c: Ctx) -> ToolResult:
            t = v.text(node(inst), "instrument_type")
            if t is None:
                return ToolResult("identification", NEEDS_DATA, "instrument type unknown on the drawing", {}, ["instrument_type"])
            return ToolResult("identification", PASS, f"identified by the engineer as {t}", {"type": t})
        cur = {"value": "unknown", "unit": None, "source": gi.nodes[inst]["subtype"].get("source", "assumption")}
        return [Spec(cid, name, tag, [_need(ctx, node(inst), "instrument_type", f"{cid} {name}", current=cur)], run_id,
                     tier="deep", trigger=trigger)]
    unit = RANGE_UNIT_BY_SUBTYPE.get(st)
    measures = {"pressure_transmitter": "pressure", "flow_transmitter": "flow"}.get(st)
    if measures is None or pump is None or op_cid is None:
        return []
    name_r = f"Transmitter range covers the new operating {measures}"
    name_s = "Alarm and trip set points still meaningful"
    nref = node(inst)

    def value(v: Values, c: Ctx) -> Optional[float]:
        if measures == "pressure":
            return _discharge_pressure_barg(v, c, pump, op_cid)
        d = v.derived(f"{pump}:new_flow", c.gi.label(pump), "new_flow", "m3/h", op_cid)
        return None if d is None else c.derived[f"{pump}:new_flow"]["display"]

    note = ["pressure estimated at the pump discharge nozzle; line loss between the pump and the transmitter and "
            "the velocity head are not included"] if measures == "pressure" else []

    def run_r(v: Values, c: Ctx) -> ToolResult:
        val = value(v, c)
        r = instruments.range_check(None if val is None else round(val, 4), v.num(nref, "range_lower"),
                                    v.num(nref, "range_upper"), unit or "")
        r.notes += note
        return r

    def run_s(v: Values, c: Ctx) -> ToolResult:
        val = value(v, c)
        sp_t = v.text(nref, "setpoints")
        sp = None if sp_t is None else instruments.parse_setpoints(sp_t)
        r = instruments.setpoint_check(None if val is None else round(val, 4), sp, unit or "")
        r.notes += note
        return r

    common: list[Need] = []
    if measures == "pressure":
        common += _line_needs(ctx, f"{cid} {name_r}", ["flow_rate", "fluid"])
        common += [_need(ctx, node(pump), k, f"{cid} {name_r}")
                   for k in ("suction_surface_pressure", "suction_static_head", "suction_loss")]
    nr = [_need(ctx, nref, "range_lower", f"{cid} {name_r}", unit=unit),
          _need(ctx, nref, "range_upper", f"{cid} {name_r}", unit=unit)] + common
    cid_s = cid + "b"
    ns = [_need(ctx, nref, "setpoints", f"{cid_s} {name_s}", unit=unit)]
    return [Spec(cid, name_r, tag, nr, run_r, tier="deep", trigger=trigger),
            Spec(cid_s, name_s, tag, ns, run_s, tier="deep", trigger=trigger)]


def spec_control_valve(ctx: Ctx, cid: str, valve: str, pump: Optional[str], op_cid: Optional[str], trigger: str) -> Spec:
    name = "Control valve capacity (required vs rated Cv)"
    lref, vref = ctx.line_ref(), node(valve)
    needs = [_need(ctx, vref, k, f"{cid} {name}") for k in ("rated_cv", "valve_dp")]
    needs += _line_needs(ctx, f"{cid} {name}", ["flow_rate", "fluid"])

    def run(v: Values, c: Ctx) -> ToolResult:
        q = None
        if pump and op_cid:
            q = v.derived(f"{pump}:new_flow", c.gi.label(pump), "new_flow", "m3/h", op_cid)
            q = None if q is None else q * 3600
        if q is None:
            q = v.num(lref, "flow_rate")
        return valves.control_valve_capacity(q, v.num(vref, "valve_dp"), v.si(lref, "density"), v.num(vref, "rated_cv"))
    return Spec(cid, name, ctx.gi.label(valve), needs, run, tier="deep", trigger=trigger)


def spec_orifice(ctx: Ctx, cid: str, fe: str, trigger: str) -> Spec:
    name = "Orifice plate beta ratio and differential pressure"
    lref, fref = ctx.line_ref(), node(fe)
    needs = [_need(ctx, fref, k, f"{cid} {name}") for k in ("bore", "discharge_coefficient", "dp_range")]
    needs += _line_needs(ctx, f"{cid} {name}", ["flow_rate", "fluid"])

    def run(v: Values, c: Ctx) -> ToolResult:
        dpr = v.num(fref, "dp_range")
        return instruments.orifice_check(v.si(lref, "flow_rate"), v.si(fref, "bore"), v.si(lref, "inside_diameter"),
                                         v.num(fref, "discharge_coefficient"), v.si(lref, "density"),
                                         None if dpr is None else dpr * 100.0)
    return Spec(cid, name, ctx.gi.label(fe), needs, run, tier="deep", trigger=trigger)


def spec_identify_equipment(ctx: Ctx, cid: str, eq: str, trigger: str) -> Spec:
    name = "Equipment identification (type unknown on the drawing)"
    cur = {"value": "unknown", "unit": None, "source": ctx.gi.nodes[eq]["subtype"].get("source", "assumption")}

    def run(v: Values, c: Ctx) -> ToolResult:
        t = v.text(node(eq), "equipment_type")
        if t is None:
            return ToolResult("identification", NEEDS_DATA, "equipment type unknown; no check runs on it until identified",
                              {}, ["equipment_type"])
        return ToolResult("identification", PASS, f"identified by the engineer as {t}; type-specific checks are "
                          "outside this change request", {"type": t})
    return Spec(cid, name, ctx.gi.label(eq), [_need(ctx, node(eq), "equipment_type", f"{cid} {name}", current=cur)],
                run, tier="deep", trigger=trigger)


def _valve_subtype(ctx: Ctx, v: str) -> str:
    return ctx.gi.subtype(v) if ctx.gi.subtype_known(v) else "unknown"


def spec_fail_position(ctx: Ctx, cid: str, valve: str, trigger: str) -> Spec:
    name = "Fail position stated and consistent with the change"
    vref = node(valve)
    st = _valve_subtype(ctx, valve)
    needs: list[Need] = []
    if st == "unknown":
        needs.append(_need(ctx, vref, "valve_type", f"{cid} {name}",
                           current={"value": "unknown", "unit": None, "source": "assumption"}))
    needs += [_need(ctx, vref, k, f"{cid} {name}") for k in ("fail_position", "required_fail_position")]

    def run(v: Values, c: Ctx) -> ToolResult:
        s = _valve_subtype(c, valve)
        if s == "unknown":
            return ToolResult("fail_position_check", NEEDS_DATA, "valve type unknown", {}, ["valve_type"])
        if s in MANUAL_SUBTYPES:
            v.used.append({"item": c.gi.label(valve), "field": "subtype", "value": s, "unit": "-",
                           "source": c.gi.nodes[valve]["subtype"]["source"]})
            return ToolResult("fail_position_check", PASS, f"{s} valve is not actuated; no fail position", {"subtype": s})
        return valves.fail_position_check(v.text(vref, "fail_position"), v.text(vref, "required_fail_position"))
    return Spec(cid, name, ctx.gi.label(valve), needs, run, tier="deep", trigger=trigger)


def spec_deadhead(ctx: Ctx, cid: str, pump: str, trigger: str) -> Spec:
    """No protection: the flow left through the pump is 0 (deadhead). With protection: the recirculation flow must
    still cover the pump minimum continuous flow (asked, never assumed adequate)."""
    name = "Pump minimum flow / deadhead"
    pref = node(pump)
    prot = Values(ctx).raw(pref, "min_flow_protection")
    protected = prot is not None and prot["value"] == "yes"
    keys = ["min_continuous_flow"] + (["recirculation_flow"] if protected else [])

    def run(v: Values, c: Ctx) -> ToolResult:
        qmin = v.si(pref, "min_continuous_flow")
        v.used.append({"item": c.gi.label(pump), "field": "open discharge path", "value": "none", "unit": "-",
                       "source": "graph path search"})
        v.text(pref, "min_flow_protection")
        q = v.si(pref, "recirculation_flow") if protected else 0.0
        return pumps.min_flow_check(q, qmin)
    return Spec(cid, name, ctx.gi.label(pump), [_need(ctx, pref, k, f"{cid} {name}") for k in keys], run,
                tier="deep", trigger=trigger)


SUCTION = "Pump suction isolated (running dry)"


def spec_suction_isolation(ctx: Ctx, cid: str, pump: str, trigger: str) -> Spec:
    """Closing the valve cuts every suction source of a pump: acceptable only if the pump is stopped first
    (isolation for maintenance); a running pump would run dry and cavitate."""
    pref = node(pump)

    def run(v: Values, c: Ctx) -> ToolResult:
        ans = v.text(pref, "pump_stopped_before_closing")
        v.used.append({"item": c.gi.label(pump), "field": "suction source after closing", "value": "none",
                       "unit": "-", "source": "graph path search"})
        if ans is None:
            return ToolResult("suction_isolation", NEEDS_DATA, "", {}, ["pump_stopped_before_closing"],
                              "PASS only if the pump is stopped before the valve closes", [])
        if ans == "yes":
            return ToolResult("suction_isolation", PASS, "no suction source; the pump is stopped before closing (engineer)",
                              {}, [], "PASS only if the pump is stopped before the valve closes", [])
        return ToolResult("suction_isolation", FAIL, "no suction source while the pump runs: it would run dry and cavitate",
                          {}, [], "PASS only if the pump is stopped before the valve closes", [])
    return Spec(cid, SUCTION, ctx.gi.label(pump), [_need(ctx, pref, "pump_stopped_before_closing", f"{cid} {SUCTION}")],
                run, tier="deep", trigger=trigger)


def spec_flange_rating(ctx: Ctx, cid: str, valve: str, blocked: list[str], trigger: str) -> Spec:
    name = "Flange rating vs pump shut-off pressure upstream (ASME B16.5)"
    vref = node(valve)
    rc = ctx.gi.node_prop(valve, "rating_class")
    cur = {"value": rc["value"], "unit": None, "source": rc["source"]} if rc else None
    needs = [_need(ctx, vref, k, f"{cid} {name}", **({"current": cur} if k == "flange_class" and cur else {}))
             for k in ("flange_class", "design_temperature", "material_group")]
    for p in blocked:
        needs += [_need(ctx, node(p), k, f"{cid} {name}") for k in ("shutoff_head", "max_suction_pressure", "fluid")]

    def run(v: Values, c: Ctx) -> ToolResult:
        p_max = None
        for p in blocked:
            h0, ps, rho = v.si(node(p), "shutoff_head"), v.num(node(p), "max_suction_pressure"), v.si(node(p), "density")
            if None in (h0, ps, rho):
                p_max = None
                break
            pb = pumps.shutoff_pressure_bar(ps, rho, h0)          # type: ignore[arg-type]
            p_max = pb if p_max is None else max(p_max, pb)
        cls = v.text(vref, "flange_class")
        r = pipes.design_pressure_check(None if p_max is None else round(p_max, 4), None if cls is None else int(cls),
                                        v.num(vref, "design_temperature"), v.text(vref, "material_group"))
        if p_max is not None:
            r.outputs["shutoff_pressure_bar"] = round(p_max, 4)
            r.formula = "p_max = p_suction_max + rho g H_shutoff; " + r.formula
        return r
    return Spec(cid, name, f"upstream of {ctx.gi.label(valve)}", needs, run, tier="deep", trigger=trigger)


def spec_thermal_relief(ctx: Ctx, cid: str, valve: str, trigger: str) -> Spec:
    name = "Thermal relief of a blocked-in liquid-full section"
    vref = node(valve)
    needs = [_need(ctx, vref, k, f"{cid} {name}") for k in ("heat_source", "relief_installed")]

    def run(v: Values, c: Ctx) -> ToolResult:
        b = v.text(vref, "can_be_blocked_in")
        return relief.thermal_relief(None if b is None else b == "yes", b, v.text(vref, "heat_source"),
                                     v.text(vref, "relief_installed"))
    return Spec(cid, name, f"section at {ctx.gi.label(valve)}", needs, run, tier="deep", trigger=trigger)


def spec_tank_level(ctx: Ctx, cid: str, tank: str, trigger: str) -> Spec:
    name = "Tank level: time to overflow or run dry at the new flows"
    tref = node(tank)
    keys = ["volume_now", "volume_max", "volume_min", "flow_in_after", "flow_out_after", "response_time"]
    needs = [_need(ctx, tref, k, f"{cid} {name}") for k in keys]

    def run(v: Values, c: Ctx) -> ToolResult:
        return tanks.level_time(v.si(tref, "volume_now"), v.si(tref, "volume_max"), v.si(tref, "volume_min"),
                                v.si(tref, "flow_in_after"), v.si(tref, "flow_out_after"), v.si(tref, "response_time"))
    return Spec(cid, name, ctx.gi.label(tank), needs, run, tier="deep", trigger=trigger)


def spec_check_valves(ctx: Ctx, cid: str, group: list[str], what_if: str, trigger: str) -> Spec:
    name = "Check valve on each parallel pump discharge (reverse flow)"
    needs: list[Need] = []
    paths: dict[str, list[str]] = {}
    for p in group:
        ports = ctx.gi.ports_with_role(p, "discharge")
        ln = lines.trace_from_port(ctx.gi, p, ports[0]) if ports else None
        vs = [n for n in (ln.inline if ln else []) if ctx.gi.node_type(n) == "valve"]
        paths[p] = vs
        sts = [_valve_subtype(ctx, x) for x in vs]
        if "check" not in sts:
            needs += [_need(ctx, node(x), "valve_type", f"{cid} {name}",
                            current={"value": "unknown", "unit": None, "source": "assumption"})
                      for x, s in zip(vs, sts) if s == "unknown"]

    def run(v: Values, c: Ctx) -> ToolResult:
        sub = {}
        for p, vs in paths.items():
            sub[c.gi.label(p)] = [_valve_subtype(c, x) for x in vs]
            for x in vs:
                s = c.gi.nodes[x]["subtype"]
                v.used.append({"item": c.gi.label(x), "field": "subtype", "value": s.get("value"), "unit": "-",
                               "source": s.get("source")})
        return valves.check_valve_presence(sub)
    return Spec(cid, name, ", ".join(ctx.gi.label(p) for p in group), needs, run, what_if, tier="deep", trigger=trigger)


# ======================================================================== selection

class _Ids:
    def __init__(self) -> None:
        self.c, self.w = 0, 0

    def cid(self) -> str:
        self.c += 1
        return f"C{self.c:02d}"

    def wid(self) -> str:
        self.w += 1
        return f"W{self.w:02d}"


def plan_quick(ctx: Ctx, ids: _Ids) -> list[Spec]:
    kind = ctx.intent.kind
    if kind == "replace_like_for_like":
        return [spec_like_for_like(ctx, ids.cid())]
    if kind == "resize_line":
        return [spec_line_change(ctx, ids.cid())]
    if kind == "open_valve":
        return [spec_line_change(ctx, ids.cid(), "expected_flow", old_size=False)] if ctx.plan.line else []
    if kind == "close_valve":
        v = ctx.plan.target
        assert v is not None
        out = [spec_answer_only(ctx, "Q", node(p), "min_flow_protection",
                                f"{ctx.gi.label(p)} loses every discharge path")
               for p in trg.blocked_pumps(ctx)]
        if not core_only():                    # thermal relief is outside the core screening
            out.append(spec_answer_only(ctx, "Q", node(v), "can_be_blocked_in", "blocked-in section"))
        return out
    return []


def _tank_deeps(ctx: Ctx, what: str) -> list[Deep]:
    """Tank level for every tank/vessel in the area; it runs only if the tank's path goes through the change."""
    through = set(trg.tanks_through_change(ctx))
    out = []
    for t in [x for x in ctx.area.get("nodes", []) if ctx.base.node_type(x) in ("tank", "vessel")]:
        why = (f"the tank's flow path goes through the changed {what}" if t in through
               else f"the tank's inflow and outflow paths do not go through the changed {what}")
        out.append(Deep("Tank level: time to overflow or run dry at the new flows", ctx.gi.label(t),
                        lambda c, ok=t in through, why=why: (ok, why),
                        lambda cid, t=t: spec_tank_level(ctx, cid, t, "")))
    return out


OP_POINT = "Pump head at the new operating point (system curve vs pump curve)"


def plan_deep(ctx: Ctx, ids: _Ids) -> list[Deep]:
    """Deep check candidates, in run order (later triggers may use earlier results)."""
    kind = ctx.intent.kind
    gi = ctx.gi
    out: list[Deep] = []
    if kind == "replace_like_for_like":
        return out
    if kind == "resize_line":
        line = ctx.plan.line
        assert line is not None
        for eq in [n for n in line.nodes if gi.node_type(n) == "equipment" and not gi.subtype_known(n)]:
            out.append(Deep("Equipment identification (type unknown on the drawing)", gi.label(eq),
                            lambda c: (True, "equipment of unknown type on the changed line"),
                            lambda cid, eq=eq: spec_identify_equipment(ctx, cid, eq, "equipment of unknown type on the changed line")))
        pump = line.start if gi.node_type(line.start) == "pump" else None
        op_holder: dict[str, Optional[str]] = {"cid": None}
        if pump:
            def b_op(cid: str, pump: str = pump) -> Spec:
                op_holder["cid"] = cid
                return spec_pump_operating_point(ctx, cid, pump, "")
            out.append(Deep(OP_POINT, gi.label(pump),
                            trg.pump_operating_point, b_op))
            out.append(Deep("Motor power at the new operating point", gi.label(pump), trg.motor_power,
                            lambda cid, pump=pump: spec_motor_power(ctx, cid, pump, op_holder["cid"], ""),
                            after=OP_POINT))
            out.append(Deep("NPSH available vs required at the new flow", gi.label(pump), trg.npsh,
                            lambda cid, pump=pump: spec_npsh(ctx, cid, pump, op_holder["cid"], "")))
        for inst in line.instruments:
            out.append(Deep("Instrument range and set points", gi.label(inst), trg.instrument_range,
                            lambda cid, inst=inst: spec_instrument(ctx, cid, inst, pump, op_holder["cid"], "")))  # type: ignore[arg-type,return-value]
        for x in line.inline:
            st = _valve_subtype(ctx, x)
            if gi.node_type(x) == "valve" and st == "control":
                out.append(Deep("Control valve capacity (required vs rated Cv)", gi.label(x), trg.flow_change,
                                lambda cid, x=x: spec_control_valve(ctx, cid, x, pump, op_holder["cid"], "")))
            if (gi.node_type(x) == "fitting" and gi.subtype(x) == "orifice_plate") or st == "flow_orifice":
                out.append(Deep("Orifice plate beta ratio and differential pressure", gi.label(x), trg.flow_change,
                                lambda cid, x=x: spec_orifice(ctx, cid, x, "")))
        out += _tank_deeps(ctx, "line")
        return out

    v = ctx.plan.target
    assert v is not None
    if kind == "open_valve":
        ends = [x for x in ((ctx.plan.line.start, ctx.plan.line.end) if ctx.plan.line else ()) if gi.node_type(x) == "pump"]
        for p in dict.fromkeys(ends + lines.pumps_feeding(ctx.base, v)):
            out.append(Deep("Pump flow after opening (run-out)", gi.label(p),
                            lambda c: (False, "flow sharing after opening is not calculated by Súndoq; check the pump "
                                       "flow against its curve with a hydraulic model (process engineer)"),
                            lambda cid: spec_like_for_like(ctx, cid)))
    out.append(Deep("Fail position stated and consistent with the change", gi.label(v), trg.fail_position,
                    lambda cid: spec_fail_position(ctx, cid, v, "")))
    if kind == "close_valve":
        for p in trg.blocked_pumps(ctx):
            out.append(Deep("Pump minimum flow / deadhead", gi.label(p), lambda c, p=p: trg.deadhead(c, p),
                            lambda cid, p=p: spec_deadhead(ctx, cid, p, "")))
        for p in trg.starved_pumps(ctx):
            why = f"closing the valve cuts every suction source of {gi.label(p)}"
            out.append(Deep(SUCTION, gi.label(p), lambda c, why=why: (True, why),
                            lambda cid, p=p, why=why: spec_suction_isolation(ctx, cid, p, why)))
        blocked = trg.blocked_pumps(ctx)
        out.append(Deep("Flange rating vs pump shut-off pressure upstream (ASME B16.5)", f"upstream of {gi.label(v)}",
                        trg.flange_rating, lambda cid: spec_flange_rating(ctx, cid, v, blocked, "")))
        out.append(Deep("Thermal relief of a blocked-in liquid-full section", f"section at {gi.label(v)}",
                        trg.thermal_relief, lambda cid: spec_thermal_relief(ctx, cid, v, "")))
    out += _tank_deeps(ctx, "valve")
    feeding = lines.pumps_feeding(ctx.base, v)
    groups: list[list[str]] = []
    for p in feeding:
        if any(p in g for g in groups):
            continue
        par = [q for q in lines.parallel_pumps(gi, p) if q in feeding]
        if par:
            groups.append([p] + par)
    for g in groups:
        why = "parallel pumps feed the changed valve"
        wi1 = f"{gi.label(g[0])} trips while {', '.join(gi.label(p) for p in g[1:])} run"
        out.append(Deep("Check valve on each parallel pump discharge (reverse flow)", gi.label(g[0]),
                        lambda c, why=why: (True, why),
                        lambda cid, g=g, wi1=wi1, why=why: spec_check_valves(ctx, cid, [g[0]], wi1, why), wi1))
        wi2 = "standby pump starts; parallel pumps run together"
        out.append(Deep("Check valve on each parallel pump discharge (reverse flow)", ", ".join(gi.label(p) for p in g),
                        lambda c, why=why: (True, why),
                        lambda cid, g=g, wi2=wi2, why=why: spec_check_valves(ctx, cid, g, wi2, why), wi2))
    return out


def collect_needs(specs: list[Spec], ctx: Ctx) -> list[Need]:
    """Missing fields of all specs, de-duplicated per (item, field), in check order."""
    v = Values(ctx)
    out: dict[tuple, Need] = {}
    for s in specs:
        for nd in s.needs:
            if v.raw(nd.ref, nd.key) is not None:
                continue
            ident = (("plant",), nd.key) if nd.key in PLANT_KEYS else nd.ident
            if ident in out:
                for c in nd.checks:
                    if c not in out[ident].checks:
                        out[ident].checks.append(c)
            else:
                out[ident] = Need(nd.ref, nd.key, nd.item_tag, nd.unit, nd.hint, nd.hint_source, nd.current,
                                  list(nd.checks))
    return list(out.values())


from .plantdata import PLANT_LEVEL as PLANT_KEYS  # noqa: E402


def run_spec(spec: Spec, ctx: Ctx) -> dict:
    v = Values(ctx)
    try:
        r = spec.run(v, ctx)
    except ValueError as exc:  # malformed stored value (should not happen after card validation)
        r = ToolResult(spec.name, NEEDS_DATA, f"invalid stored value: {exc}", {}, ["value"])
    miss = [nd.key for nd in spec.needs if v.raw(nd.ref, nd.key) is None]
    if r.verdict != NEEDS_DATA and miss:
        r = ToolResult(r.tool, NEEDS_DATA, "missing input: " + ", ".join(sorted(set(miss))), r.outputs, miss,
                       r.formula, r.references)
    seen = set()
    inputs = []
    for u in v.used:
        k = (u["item"], u["field"])
        if k not in seen:
            seen.add(k)
            inputs.append(u)
    return {"id": spec.cid, "name": spec.name, "item": spec.item, "what_if": spec.what_if, "tool": r.tool,
            "verdict": r.verdict, "reason": r.reason, "inputs": inputs, "outputs": r.outputs,
            "missing": sorted(set(r.missing + miss)), "formula": r.formula, "references": r.references,
            "limit": r.limit or limit_text(r), "notes": list(r.notes),
            "tier": spec.tier, "trigger": spec.trigger, "show": spec.show, **refs_of(spec.needs)}


def refs_of(needs: list) -> dict[str, list[str]]:
    """Graph ids a check reads values for (the twin colours them by verdict)."""
    nodes, edges = set(), set()
    for nd in needs:
        kind, ident = nd.ref[0], nd.ref[1] if len(nd.ref) > 1 else None
        if kind == "node" and ident:
            nodes.add(ident)
        elif kind == "line" and ident:
            edges.update(ident)
    return {"nodes": sorted(nodes), "edges": sorted(edges)}


def limit_text(r: ToolResult) -> str:
    """The criterion of a result, from the tool's own outputs (no number that the tool did not give)."""
    o = r.outputs
    t = r.tool
    if t == "npsh_check" and "npshr_m" in o:
        return f"NPSHa >= NPSHr {o['npshr_m']} m + margin {o['margin_m']} m"
    if t == "min_flow_check" and "min_continuous_flow_m3h" in o:
        return f"flow through the pump >= minimum continuous flow {o['min_continuous_flow_m3h']} m3/h"
    if t == "design_pressure_check" and "allowable_bar" in o:
        return f"maximum operating pressure <= allowable {o['allowable_bar']} bar g"
    if t == "control_valve_capacity" and "cv_rated" in o:
        return f"required Cv <= rated Cv {o['cv_rated']}"
    if t == "range_check" and "urv" in o:
        return f"lower range {o['lrv']} <= value <= upper range {o['urv']}"
    if t == "level_time" and "response_time_min" in o:
        return f"time to overflow or run dry >= operator response time {o['response_time_min']} min"
    return {"setpoint_check": "low set points < value < high set points",
            "orifice_check": "beta ratio within ISO 5167-2 limits and differential pressure within the transmitter range",
            "fail_position_check": "stated fail position = required safe position",
            "thermal_relief": "thermal relief installed when the section can be blocked in liquid-full with heat input",
            "check_valve_presence": "a check valve on every parallel pump discharge",
            "like_for_like": "identical type, size, class, materials and fail position",
            "identification": "item type known"}.get(t, "")


def not_run(cid: str, d: Deep, reason: str) -> dict:
    return {"id": cid, "name": d.name, "item": d.item, "what_if": d.what_if, "tool": "trigger", "verdict": NOT_RUN,
            "reason": reason, "inputs": [], "outputs": {}, "missing": [], "formula": "", "references": [],
            "limit": "", "notes": [], "tier": "deep", "trigger": reason, "show": True, "nodes": [], "edges": []}


IDENTIFY = "Equipment identification (type unknown on the drawing)"
DEADHEAD = "Pump minimum flow / deadhead"
RUN_OUT = "Pump flow after opening (run-out)"
CORE_DEEP = {OP_POINT, DEADHEAD, IDENTIFY, RUN_OUT, SUCTION}       # deep checks of the core screening
OUTSIDE = "not covered by this screening (future work); review by a process engineer"


def core_only() -> bool:
    """Core screening only (agent/data/triggers.yaml scope.mode), the default."""
    return (trg.config().get("scope") or {}).get("mode", "core") == "core"


def outside(d: Deep) -> dict:
    """A check outside the core screening: kept for the report, never shown as a result row."""
    return {**not_run("-", d, OUTSIDE), "show": False, "scope": "future"}


def evaluate(ctx: Ctx) -> tuple[list[dict], list[Need], str]:
    """Run the quick check; if its data is complete, evaluate the deep triggers in order.

    Returns (results, needs, stage) with stage 'quick' (quick data missing; deep not evaluated yet) or 'deep'."""
    ids = _Ids()
    core = core_only()
    quick = plan_quick(ctx, ids)
    results = [run_spec(s, ctx) for s in quick]
    needs = collect_needs(quick, ctx)
    if needs:
        return results, needs, "quick"
    fired: list[Spec] = []
    early: list[Spec] = []                    # not run yet, but certain to run once the check before it has its data
    waiting: set[str] = set()                 # deep checks that ran and still miss data
    for d in plan_deep(ctx, ids):
        if core and d.name not in CORE_DEEP:
            results.append(outside(d))
            continue
        ok, why = d.trigger(ctx)
        cid = ids.wid() if d.what_if else ids.cid()
        if not ok:
            results.append(not_run(cid, d, why))
            if d.after and d.after in waiting:
                b = d.build(cid)
                early += b if isinstance(b, list) else [b]
            continue
        built = d.build(cid)
        for s in (built if isinstance(built, list) else [built]):
            s.trigger = why
            s.tier = "deep"
            fired.append(s)
            results.append(run_spec(s, ctx))
            if collect_needs([s], ctx):
                waiting.add(d.name)
    return results, collect_needs(fired + early, ctx), "deep"


VERDICTS = (PASS, FAIL, NEEDS_DATA, NOT_RUN)
