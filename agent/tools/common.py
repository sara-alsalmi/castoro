"""Shared result type for the physics tools.

Every tool returns a ToolResult. A tool never guesses: if an input is None it returns
NEEDS DATA with the names of the missing inputs. Internal units are SI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

PASS = "PASS"
FAIL = "FAIL"
NEEDS_DATA = "NEEDS DATA"

G = 9.80665  # m/s2, standard gravity (ISO 80000-3 / CGPM 1901 conventional value)


@dataclass
class ToolResult:
    tool: str
    verdict: str
    reason: str
    outputs: dict[str, Any] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    formula: str = ""
    references: list[str] = field(default_factory=list)
    limit: str = ""                                         # the criterion the result is judged against
    notes: list[str] = field(default_factory=list)          # assumptions and simplifications, named

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "verdict": self.verdict,
            "reason": self.reason,
            "outputs": self.outputs,
            "missing": self.missing,
            "formula": self.formula,
            "references": self.references,
            "limit": self.limit,
            "notes": self.notes,
        }


def missing_inputs(**kwargs: Optional[Any]) -> list[str]:
    """Names of inputs that are None (not supplied with a valid source)."""
    return [k for k, v in kwargs.items() if v is None]


def needs_data(tool: str, missing: list[str], formula: str = "", references: Optional[list[str]] = None) -> ToolResult:
    return ToolResult(
        tool=tool,
        verdict=NEEDS_DATA,
        reason="missing input: " + ", ".join(missing),
        missing=missing,
        formula=formula,
        references=references or [],
    )


def rnd(x: float, sig: int = 4) -> float:
    """Round to `sig` significant figures (values are logged and reported rounded the same way)."""
    if x == 0 or x != x:
        return x
    from math import floor, log10

    return round(x, sig - 1 - int(floor(log10(abs(x)))))
