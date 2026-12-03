"""Write simulation/assets/port_roles.json: graph port roles -> GLB port names, per asset.

The viewer connects a graph edge end (node + port role from graph.json, e.g. 'suction',
'in', 'tap', 'vent') to a nozzle of the node's asset:
  1. take the first FREE port listed under roles[<role>] for that asset;
  2. if none is listed or all are taken, pick the free port whose direction best matches
     the edge direction (see 'ports' -> 'dir', glTF axes: +Y up).
Roles: suction, discharge, in, out, branch, tap, inlet, outlet, vent, drain, anchor.

Usage: python make_port_roles.py   (reads simulation/cad/out/*/parts.json for every GLB in simulation/assets)
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CAD_OUT = ROOT / "simulation" / "cad" / "out"
ASSETS = ROOT / "simulation" / "assets"
ROLES = ["suction", "discharge", "in", "out", "branch", "tap", "inlet", "outlet", "vent", "drain", "anchor"]


def gltf(v) -> list:
    """Blender/CAD (x, y, z) Z-up -> glTF (x, z, -y) Y-up."""
    return [round(v[0], 6), round(v[2], 6), round(-v[1], 6)]


def have(names, *wanted) -> list:
    return [w for w in wanted if w in names]


def role_map(meta: dict, names: list[str]) -> dict:
    t, st = meta.get("type"), meta.get("subtype")
    r = {k: [] for k in ROLES}
    if t in ("pump", "compressor"):
        r.update(suction=have(names, "port_suction"), discharge=have(names, "port_discharge"),
                 inlet=have(names, "port_suction"), outlet=have(names, "port_discharge"))
        r["in"], r["out"] = r["suction"], r["discharge"]
    elif t == "instrument" and not str(st).startswith("flow_meter"):
        for k in ("tap", "in", "inlet", "branch"):
            r[k] = have(names, "port_process")
    elif t == "vessel":                                    # process drum with boot
        side = have(names, "port_level_low", "port_level_high")
        r.update(inlet=have(names, "port_inlet"), outlet=have(names, "port_outlet", "port_vapour_out"),
                 vent=have(names, "port_vapour_out", "port_psv"), drain=have(names, "port_drain"),
                 tap=side, branch=side + have(names, "port_psv"))
        r["in"], r["out"] = r["inlet"], r["outlet"]
        r["suction"], r["discharge"] = have(names, "port_outlet"), r["inlet"]
    elif t == "column":
        side = have(names, "port_level_low", "port_level_high")
        feeds = have(names, "port_feed", "port_reflux", "port_reboiler_return")
        r.update(inlet=feeds, outlet=have(names, "port_overhead", "port_bottoms"), vent=have(names, "port_overhead"),
                 drain=have(names, "port_bottoms"), tap=side, branch=feeds + side)
        r["in"], r["out"] = r["inlet"], r["outlet"]
        r["suction"], r["discharge"] = have(names, "port_bottoms"), feeds
    elif t == "heat_exchanger":
        ins, outs = have(names, "port_shell_in", "port_tube_in"), have(names, "port_shell_out", "port_tube_out")
        r.update(inlet=ins, outlet=outs, branch=ins + outs, drain=have(names, "port_shell_out"))
        r["in"], r["out"] = ins, outs
        r["suction"], r["discharge"] = outs, ins
    elif t == "tank":
        side = have(names, "port_level_low", "port_level_high")
        r.update(inlet=have(names, "port_inlet"), outlet=have(names, "port_outlet"), vent=have(names, "port_vent"),
                 drain=have(names, "port_drain", "port_outlet"), tap=side, branch=side)
        r["in"], r["out"] = r["inlet"], r["outlet"]
        r["suction"], r["discharge"] = r["outlet"], r["inlet"]   # a pump's suction line leaves via the outlet
    elif t == "equipment":
        anchors = [n for n in names if n.startswith("port_anchor")]
        for k in ROLES:
            r[k] = anchors
    elif t == "inlet_outlet":
        for k in ("in", "out", "inlet", "outlet", "branch"):
            r[k] = have(names, "port_in")
    elif st == "flange_wn":
        r.update(inlet=have(names, "port_pipe"), outlet=have(names, "port_mate"))
        r["in"], r["out"] = r["inlet"], r["outlet"]
    else:  # inline: valves, pipe, elbow, tee, reducer, flange pair, PSV
        r.update(inlet=have(names, "port_in"), outlet=have(names, "port_out"), branch=have(names, "port_branch"))
        r["in"], r["out"] = r["inlet"], r["outlet"]
        r["suction"], r["discharge"] = r["inlet"], r["outlet"]
        if st == "psv":
            r["vent"] = have(names, "port_out")          # relief discharge goes to vent / flare
    r["anchor"] = r["anchor"] or list(names)              # anchor = any port
    return r


def main() -> None:
    out = {"_readme": __doc__.strip().splitlines()[0],
           "roles": ROLES,
           "selection": "first free port in roles[role]; else nearest free port by direction (ports[*].dir, glTF axes)",
           "assets": {}}
    for glb in sorted(ASSETS.glob("*.glb")):
        name = glb.stem
        if name.endswith("_lod1") or name.startswith("link_test"):
            continue
        manifest = CAD_OUT / name / "parts.json"
        if not manifest.exists():
            continue
        m = json.loads(manifest.read_text())
        meta = m["meta"]
        ports_nps = meta.get("ports_nps", {})
        ports = {p["name"]: {"pos_m": gltf([c * 0.001 for c in p["pos_mm"]]), "dir": gltf(p["dir"]),
                             "nps": ports_nps.get(p["name"], meta.get("nps"))} for p in m["ports"]}
        out["assets"][name] = {"type": meta.get("type"), "subtype": meta.get("subtype"),
                               "ports": ports, "roles": role_map(meta, list(ports))}
    path = ASSETS / "port_roles.json"
    path.write_text(json.dumps(out, indent=1))
    print(f"wrote {path} ({len(out['assets'])} assets)")


if __name__ == "__main__":
    main()
