"""Unit conversion for engineer inputs (to SI) and small helpers.

Only the units the data request card uses are supported; anything else is rejected
rather than guessed.
"""
from __future__ import annotations

from typing import Optional

# unit -> (dimension, factor to SI, offset to SI)
_UNITS: dict[str, tuple[str, float, float]] = {
    # volumetric flow -> m3/s
    "m3/h": ("flow", 1 / 3600, 0.0),
    "m3/s": ("flow", 1.0, 0.0),
    "l/s": ("flow", 1e-3, 0.0),
    "l/min": ("flow", 1e-3 / 60, 0.0),
    "gpm": ("flow", 3.785411784e-3 / 60, 0.0),  # US gallon = 3.785411784 L (NIST SP 811)
    # length -> m
    "m": ("length", 1.0, 0.0),
    "mm": ("length", 1e-3, 0.0),
    "in": ("length", 0.0254, 0.0),
    "ft": ("length", 0.3048, 0.0),
    # pressure -> Pa
    "Pa": ("pressure", 1.0, 0.0),
    "kPa": ("pressure", 1e3, 0.0),
    "mbar": ("pressure", 1e2, 0.0),
    "MPa": ("pressure", 1e6, 0.0),
    "bar": ("pressure", 1e5, 0.0),
    "psi": ("pressure", 6894.757293, 0.0),
    # absolute-pressure aliases (same scale; the field name says abs/gauge)
    "bara": ("pressure", 1e5, 0.0),
    "barg": ("pressure", 1e5, 0.0),
    # density -> kg/m3
    "kg/m3": ("density", 1.0, 0.0),
    # dynamic viscosity -> Pa.s
    "mPa.s": ("viscosity", 1e-3, 0.0),
    "cP": ("viscosity", 1e-3, 0.0),
    "Pa.s": ("viscosity", 1.0, 0.0),
    # velocity -> m/s
    "m/s": ("velocity", 1.0, 0.0),
    # temperature -> degC (kept in degC; tools state when kelvin is needed)
    "degC": ("temperature", 1.0, 0.0),
    "C": ("temperature", 1.0, 0.0),
    "K": ("temperature", 1.0, -273.15),
    # specific heat -> J/(kg K)
    "kJ/kg.K": ("cp", 1e3, 0.0),
    "J/kg.K": ("cp", 1.0, 0.0),
    # heat transfer -> W/K and W
    "kW/K": ("ua", 1e3, 0.0),
    "W/K": ("ua", 1.0, 0.0),
    "kW": ("power", 1e3, 0.0),
    "W": ("power", 1.0, 0.0),
    # volume -> m3
    "m3": ("volume", 1.0, 0.0),
    # time -> s
    "s": ("time", 1.0, 0.0),
    "min": ("time", 60.0, 0.0),
    "h": ("time", 3600.0, 0.0),
    # pressure gradient -> Pa/m
    "bar/100m": ("dp_per_length", 1e5 / 100.0, 0.0),
    # dimensionless
    "-": ("dimensionless", 1.0, 0.0),
    "%": ("dimensionless", 0.01, 0.0),
}

_ALIASES = {
    "m3/hr": "m3/h", "m³/h": "m3/h", "cubic meter per hour": "m3/h", "cubic metres per hour": "m3/h",
    "millimeter": "mm", "millimetre": "mm", "millimeters": "mm", "millimetres": "mm",
    "meter": "m", "metre": "m", "meters": "m", "metres": "m",
    "inch": "in", "inches": "in", '"': "in",
    "cp": "cP", "mpa.s": "mPa.s", "mpas": "mPa.s", "kg/m^3": "kg/m3", "kg/m³": "kg/m3",
    "°c": "degC", "degc": "degC", "c": "degC", "deg c": "degC",
    "kj/kgk": "kJ/kg.K", "kj/kg.k": "kJ/kg.K", "kj/(kg.k)": "kJ/kg.K", "kj/kg k": "kJ/kg.K",
    "kw/k": "kW/K", "bar(a)": "bara", "bar a": "bara", "bar(g)": "barg", "bar g": "barg",
    "m/s": "m/s", "bar/100 m": "bar/100m", "hr": "h", "hours": "h", "minutes": "min",
}


def canonical_unit(unit: str) -> Optional[str]:
    """Return the canonical spelling of a unit, or None if unknown."""
    u = unit.strip()
    if u in _UNITS:
        return u
    low = u.lower()
    if low in _ALIASES:
        return _ALIASES[low]
    for k in _UNITS:
        if k.lower() == low:
            return k
    return None


def dimension(unit: str) -> Optional[str]:
    u = canonical_unit(unit)
    return _UNITS[u][0] if u else None


def to_si(value: float, unit: str) -> float:
    u = canonical_unit(unit)
    if u is None:
        raise ValueError(f"unknown unit '{unit}'")
    _, f, off = _UNITS[u]
    return value * f + off


def from_si(value: float, unit: str) -> float:
    u = canonical_unit(unit)
    if u is None:
        raise ValueError(f"unknown unit '{unit}'")
    _, f, off = _UNITS[u]
    return (value - off) / f


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert between two units of the same dimension."""
    if dimension(from_unit) != dimension(to_unit):
        raise ValueError(f"cannot convert {from_unit} to {to_unit}")
    return from_si(to_si(value, from_unit), to_unit)
