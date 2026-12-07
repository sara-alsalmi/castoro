"""Sandbox copy of graph.json per change request; schema validation; approved versions.

The original graph file is never written. Approved sandboxes become
outputs/agent/graphs/<sheet>_vN.json (N = next free number; earlier versions are kept).
"""
from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Optional

from .graph_model import GraphIndex
from .jsonpatch import apply_patch

log = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]
SCHEMA = REPO / "simulation" / "schema" / "graph.schema.json"


def _validator_module():
    """Import simulation/convert/validate_graph.py (the project's own validator)."""
    conv = str(REPO / "simulation" / "convert")
    if conv not in sys.path:
        sys.path.insert(0, conv)
    import validate_graph  # type: ignore

    return validate_graph


def schema_errors(graph: dict) -> list[str]:
    return list(_validator_module().schema_errors(graph))


def sheet_name(graph_path: Path) -> str:
    """'sheet_7' from '.../sheet_7.json' or '.../sheet_7_v3.json'."""
    return re.sub(r"_v\d+$", "", graph_path.stem)


class Sandbox:
    """Holds the base graph, the accumulated JSON Patch and the patched copy."""

    def __init__(self, base: dict, base_path: Path):
        self.base = base
        self.base_path = base_path
        self.ops: list[dict] = []
        self.graph: dict = json.loads(json.dumps(base))
        self.index = GraphIndex(self.graph)

    def reset(self) -> None:
        self.ops = []
        self.graph = json.loads(json.dumps(self.base))
        self.index = GraphIndex(self.graph)

    def apply(self, ops: list[dict]) -> None:
        """Apply ops to the sandbox; validate against the schema; keep them in the CR patch."""
        new = apply_patch(self.graph, ops)
        errs = schema_errors(new)
        if errs:
            raise ValueError("sandbox would not validate: " + "; ".join(errs[:5]))
        self.graph = new
        self.ops.extend(ops)
        self.index = GraphIndex(self.graph)

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.graph, indent=1, ensure_ascii=False), encoding="utf-8")
        return path


def next_version_path(graphs_dir: Path, sheet: str) -> Path:
    graphs_dir.mkdir(parents=True, exist_ok=True)
    nums = [int(m.group(1)) for p in graphs_dir.glob(f"{sheet}_v*.json")
            if (m := re.fullmatch(rf"{re.escape(sheet)}_v(\d+)", p.stem))]
    return graphs_dir / f"{sheet}_v{max(nums, default=0) + 1}.json"


def write_version(sandbox: Sandbox, graphs_dir: Path, meta: dict[str, Any]) -> Path:
    """Write the approved sandbox as the next version plus a .meta.json sidecar (CR id, patch, approver)."""
    sheet = sheet_name(sandbox.base_path)
    path = next_version_path(graphs_dir, sheet)
    sandbox.save(path)
    side = path.with_suffix(".meta.json")
    side.write_text(json.dumps({**meta, "base_graph": str(sandbox.base_path), "patch": sandbox.ops},
                               indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("approved version written: %s", path)
    return path


def validate_file(path: Path) -> Optional[list[str]]:
    return schema_errors(json.loads(path.read_text(encoding="utf-8")))
