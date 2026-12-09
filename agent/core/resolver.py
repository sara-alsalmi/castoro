"""Where a check input comes from when this CR's sandbox does not hold it.

Order: plant-level answer given in this CR (also demo) -> plant data store (engineer, stored) ->
cited reference values:
  density, viscosity, vapour pressure   water table (agent/tools/water.py, IAPWS-IF97 / IAPWS 2008) for the
                                        fluid and temperature the engineer picked
  inside diameters                      ASME B36.10M STD wall, simulation/data/asme_sizes.json, for the
                                        stated nominal size
  roughness                             commercial steel 0.045 mm, Moody (1944); the size table is steel pipe
  velocity limit                        API RP 14E erosional velocity (agent/data/triggers.yaml) unless a
                                        company limit is stored
  shut-off head                         pump curve at zero flow, if the curve starts at 0
Reference defaults the engineer did not type (schedule STD, steel roughness, API RP 14E limit) are listed
in the confirmation message ("values that will be used") and can be changed there.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from ..tools.pipes import K_N, REF_14E, erosional_velocity_m_s
from ..tools.water import fluid_properties
from .card import parse_curve
from .graph_model import GraphIndex, usable
from .intent import ChangeIntent, Plan
from .plantdata import CHANGE_ONLY, PLANT_LEVEL, PlantData
from .requirements import ASME_SIZES
from . import triggers as trg

ROUGHNESS_STEEL_MM = 0.045
REF_ROUGH = "commercial steel 0.045 mm, Moody (1944) Trans. ASME 66:671; ASME B36.10M sizes are steel pipe"
REF_SIZES = "ASME B36.10M, STD wall"
# materials the steel references above apply to (ASME B36.10M is wrought steel pipe)
STEEL_NAMES = {"carbon steel", "cs", "steel", "a106", "a53", "astm a106", "astm a53"}

# fields whose value comes from a cited reference when nothing better exists (shown at confirmation)
REFERENCE_DEFAULTS = ("roughness", "velocity_limit")


def _sizes() -> dict:
    return json.loads(ASME_SIZES.read_text(encoding="utf-8"))["pipe"]["rows"]


def nps_key(nps: Any) -> str:
    f = float(nps)
    return str(int(f)) if f.is_integer() else str(f)


def std_inside_diameter_mm(nps: Any) -> Optional[float]:
    row = _sizes().get(nps_key(nps))
    if not row:
        return None
    od, wall = row
    return round((od - 2 * wall) * 25.4, 2)


def stored_prop(entry: dict) -> dict:
    p = {"value": entry["value"], "source": "engineer",
         "method": f"stored plant data, {entry.get('by', '?')}, {str(entry.get('at', ''))[:10]}"}
    if entry.get("unit") not in (None, "-", ""):
        p["unit"] = entry["unit"]
    return p


class Resolver:
    def __init__(self, gi: GraphIndex, base: GraphIndex, plan: Plan, intent: ChangeIntent, plant: PlantData,
                 cr_plant: dict[str, dict]):
        self.gi, self.base, self.plan, self.intent = gi, base, plan, intent
        self.plant, self.cr_plant = plant, cr_plant
        self.used_defaults: dict[str, dict] = {}

    # sandbox value first, then this resolver (used for chained lookups, e.g. density -> fluid)
    def get(self, ref: tuple, key: str) -> Optional[dict]:
        if ref[0] == "node":
            p = self.gi.node_prop(ref[1], key)
        else:
            p = self.gi.edge_prop(ref[1][0], key)
        return p if usable(p) else self(ref, key)

    def __call__(self, ref: tuple, key: str) -> Optional[dict]:
        if key in CHANGE_ONLY:
            if key in self.cr_plant:
                return self.cr_plant[key]
        elif key in PLANT_LEVEL:
            if key in self.cr_plant:
                return self.cr_plant[key]
            e = self.plant.get(key, None)
            if e is not None:
                return stored_prop(e)
        else:
            e = self.plant.get(key, ref)
            if e is not None:
                return stored_prop(e)
        fn: Optional[Callable[[tuple], Optional[dict]]] = getattr(self, f"_ref_{key}", None)
        return fn(ref) if fn else None

    # ------------------------------------------------------------------ reference values
    def _fluid(self, ref: tuple) -> Optional[dict]:
        p = self(ref, "fluid")
        if p is None and self.plan.line is not None:
            q = self.gi.edge_prop(self.plan.line.edges[0], "fluid")
            p = q if usable(q) else None
        return p

    def _water(self, ref: tuple, field: str, unit: str, prop_key: str) -> Optional[dict]:
        fl = self._fluid(ref)
        if fl is None:
            return None
        props = fluid_properties(str(fl["value"]))
        if props is None:
            return None
        return {"value": props[prop_key], "unit": unit, "source": "reference",
                "method": f"{props['sources'][field]}, {fl['value']}, at 1.01325 bara"}

    def _ref_density(self, ref: tuple) -> Optional[dict]:
        return self._water(ref, "density", "kg/m3", "density_kg_m3")

    def _ref_viscosity(self, ref: tuple) -> Optional[dict]:
        return self._water(ref, "viscosity", "mPa.s", "viscosity_mPa_s")

    def _ref_vapour_pressure(self, ref: tuple) -> Optional[dict]:
        return self._water(ref, "vapour_pressure", "bara", "vapour_pressure_bara")

    def _line_not_carbon_steel(self) -> bool:
        """True when the drawing gives the changed line a material the steel references do not cover (PVC,
        stainless...): its roughness and inside diameter are then asked, never taken from the steel tables."""
        line = self.plan.line
        for e in (line.edges if line is not None else []):
            m = self.base.edge_prop(e, "material")
            if usable(m) and str(m["value"]).strip().lower() not in STEEL_NAMES:
                return True
        return False

    def _ref_roughness(self, ref: tuple) -> Optional[dict]:
        if self._line_not_carbon_steel():
            return None
        p = {"value": ROUGHNESS_STEEL_MM, "unit": "mm", "source": "reference", "method": REF_ROUGH}
        self.used_defaults["roughness"] = p
        return p

    def _ref_existing_nps(self, ref: tuple) -> Optional[dict]:
        """The size the line has today: a known graph value (drawing or an approved change) first, then the
        size the engineer stated in the request (the drawing's own sizes are assumptions)."""
        it = self.intent
        if ref[0] == "line":
            p = self.base.edge_prop(ref[1][0], "nps")
            if usable(p):
                return {"value": nps_key(p["value"]), "unit": "in", "source": p["source"],
                        **({"method": p["method"]} if p.get("method") else {})}
        if it.kind == "resize_line" and it.from_nps is not None:
            return {"value": nps_key(it.from_nps), "unit": "in", "source": "engineer",
                    "method": "stated in the change request"}
        return None

    def _id_from(self, nps_prop: Optional[dict]) -> Optional[dict]:
        if nps_prop is None or self._line_not_carbon_steel():
            return None
        d = std_inside_diameter_mm(nps_prop["value"])
        if d is None:
            return None
        return {"value": d, "unit": "mm", "source": "reference",
                "method": f"{REF_SIZES}, NPS {nps_key(nps_prop['value'])}"}

    def _ref_inside_diameter_existing(self, ref: tuple) -> Optional[dict]:
        return self._id_from(self.get(ref, "existing_nps"))

    def _ref_inside_diameter(self, ref: tuple) -> Optional[dict]:
        if self.intent.kind == "resize_line" and self.intent.to_nps is not None:
            return self._id_from({"value": self.intent.to_nps})
        return self._id_from(self.get(ref, "existing_nps"))

    def _ref_fittings(self, ref: tuple) -> Optional[dict]:
        """Valves and tees on the changed line, counted on the drawing (elbows are asked: not on a P&ID)."""
        line = self.plan.line
        if ref[0] != "line" or line is None:
            return None
        gi = self.gi
        counts: dict[str, int] = {}
        left_out: list[str] = []
        for n in line.inline:
            t, st = gi.node_type(n), (gi.subtype(n) if gi.subtype_known(n) else "unknown")
            if t == "valve":
                if st in K_N or st == "butterfly":
                    counts[st] = counts.get(st, 0) + 1
                elif st != "unknown":
                    left_out.append(f"{st} valve")
            elif t == "junction" and st == "tee":
                counts["tee_run"] = counts.get("tee_run", 0) + 1
        for n in (line.start, line.end):
            if gi.node_type(n) == "junction" and gi.subtype_known(n) and gi.subtype(n) == "tee":
                counts["tee_branch"] = counts.get("tee_branch", 0) + 1
        text = ", ".join(f"{k}={v}" for k, v in counts.items()) or "none"
        notes = ["counted from the P&ID", "check valves taken as swing type", "a tee at a line end taken as branch flow"]
        if left_out:
            notes.append("not included: " + ", ".join(left_out) + " (its pressure drop is set by the valve)")
        return {"value": text, "unit": "-", "source": "drawing", "method": "; ".join(notes)}

    def _ref_velocity_limit(self, ref: tuple) -> Optional[dict]:
        cfg = trg.config()["velocity_limit"]
        rho = self._ref_density(ref)
        if rho is None or cfg.get("rule") != "api_rp_14e":
            return None
        c = float(cfg["c_factor"])
        ve = erosional_velocity_m_s(float(rho["value"]), c)
        p = {"value": round(ve, 3), "unit": "m/s", "source": "reference",
             "method": f"{REF_14E}, C = {c:g}, rho {rho['value']} kg/m3"}
        self.used_defaults["velocity_limit"] = p
        return p

    def _ref_shutoff_head(self, ref: tuple) -> Optional[dict]:
        c = self.get(ref, "pump_curve")
        if c is None:
            return None
        pts = parse_curve(str(c["value"]), 2)
        if pts and pts[0][0] == 0:
            return {"value": pts[0][1], "unit": "m", "source": "rule",
                    "method": "pump curve at zero flow"}
        return None
