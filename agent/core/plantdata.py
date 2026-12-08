"""Plant data store: values the engineer gave once, kept across change requests.

outputs/agent/plant_data/<plant>.json
  {"plant": ..., "plant_level": {field: entry}, "items": {item_key: {"label": ..., "values": {field: entry}}}}
  entry = {"value", "unit", "source": "engineer", "by", "at", "cr", "history": [older entries]}

A rejected CR keeps its stored answers. Demo (illustrative) values are never stored.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from .logbook import utc_now

# Fields stored once per plant; every other field is stored per item.
PLANT_LEVEL = {"fluid", "pipe_material", "atmospheric_pressure", "velocity_limit", "dp_limit", "material_group"}
# values that describe the change itself, not the plant: kept with their change request, never stored or reused
CHANGE_ONLY = {"inside_diameter", "pump_stopped_before_closing"}


def plant_id(sheet_id: str) -> str:
    """Sheet id 'SUBSET/N' -> 'subset_n'; a sheet and its section cut-outs share one plant."""
    return re.sub(r"[^a-z0-9]+", "_", sheet_id.lower()).strip("_") or "plant"


def item_key(ref: tuple) -> str:
    if ref[0] == "node":
        return f"node:{ref[1]}"
    edges = list(ref[1])
    return f"line:{edges[0]}..{edges[-1]}" if edges else "line:?"


class PlantData:
    def __init__(self, path: Path, plant: str):
        self.path = path
        self.plant = plant
        self.data: dict[str, Any] = {"plant": plant, "plant_level": {}, "items": {}}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))

    @classmethod
    def for_sheet(cls, out_dir: Path, sheet_id: str) -> "PlantData":
        p = plant_id(sheet_id)
        return cls(Path(out_dir) / "plant_data" / f"{p}.json", p)

    def reload(self) -> None:
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")

    def get(self, key: str, ref: Optional[tuple]) -> Optional[dict]:
        if key in PLANT_LEVEL:
            return self.data["plant_level"].get(key)
        if ref is None:
            return None
        return self.data["items"].get(item_key(ref), {}).get("values", {}).get(key)

    def put(self, key: str, ref: Optional[tuple], label: str, value: Any, unit: Optional[str], by: str,
            cr: str) -> dict:
        entry = {"value": value, "unit": unit, "source": "engineer", "by": by, "at": utc_now(), "cr": cr}
        if key in PLANT_LEVEL:
            box = self.data["plant_level"]
        else:
            assert ref is not None
            it = self.data["items"].setdefault(item_key(ref), {"label": label, "values": {}})
            it["label"] = label
            box = it["values"]
        old = box.get(key)
        if old is not None:
            entry["history"] = (old.get("history") or []) + [{k: v for k, v in old.items() if k != "history"}]
        box[key] = entry
        self._save()
        return entry
