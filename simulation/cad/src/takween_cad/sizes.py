"""Read simulation/data/asme_sizes.json and return rows in millimetres."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

IN = 25.4
SIZES_FILE = Path(__file__).resolve().parents[3] / "data" / "asme_sizes.json"
UNITLESS = {"n_bolts", "iso2858_designation", "suction_dn", "discharge_dn", "motor_frame_iec", "motor_kw",
            "inlet_nps", "outlet_nps"}


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(SIZES_FILE.read_text())


def nps_key(nps: float | str) -> str:
    """6 -> '6', 2.5 -> '2.5'."""
    f = float(nps)
    return str(int(f)) if f.is_integer() else str(f)


def row(table: str, nps: float | str) -> dict:
    """One table row as {column: value}; inch tables converted to mm."""
    t = _data()[table]
    values = t["rows"][nps_key(nps)]
    to_mm = IN if t.get("units", _data()["units"]) == "in" else 1.0
    out = {}
    for col, v in zip(t["columns"], values):
        out[col] = v if col in UNITLESS or isinstance(v, str) else v * to_mm
    return out


def pipe(nps) -> dict:
    r = row("pipe", nps)
    r["id"] = r["od"] - 2 * r["wall_std"]
    return r


def flange(nps) -> dict:
    return row("flange_wn_cl150", nps)


def bolting(nps) -> dict:
    return {**row("studs_cl150", nps), "bolt_dia": flange(nps)["bolt_dia"]}


def gasket(nps) -> dict:
    return row("gasket_cl150", nps)


def face_to_face(nps, kind: str) -> float:
    return row("valve_face_to_face_cl150", nps)[kind]


def fittings(nps) -> dict:
    return row("fittings_bw", nps)


def standard(table: str) -> str:
    return _data()[table]["standard"]
