"""Check a generated .glb against the asset contract (simulation/assets/README.md).

Usage: python check_glb.py simulation/assets/gate_valve_nps6.glb
Stdlib only: reads the GLB JSON chunk.
"""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path


def read_gltf(path: Path) -> dict:
    data = path.read_bytes()
    magic, _, _ = struct.unpack("<4sII", data[:12])
    assert magic == b"glTF", "not a GLB"
    length, kind = struct.unpack("<I4s", data[12:20])
    assert kind == b"JSON"
    return json.loads(data[20:20 + length])


def rotate(q, v):
    """Rotate vector v by quaternion q = (x, y, z, w)."""
    x, y, z, w = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx)


def main() -> int:
    path = Path(sys.argv[1])
    g = read_gltf(path)
    nodes = g["nodes"]
    roots = [nodes[i] for i in g["scenes"][g.get("scene", 0)]["nodes"]]
    ok = True
    print(f"{path.name}: {len(nodes)} nodes, {len(g.get('meshes', []))} meshes, "
          f"{len(g.get('images', []))} images, {len(g.get('materials', []))} materials")
    if len(roots) != 1:
        print("  FAIL: expected exactly one root node"); ok = False
    root = roots[0]
    meta = json.loads(root.get("extras", {}).get("takween", "{}"))
    print(f"  root '{root['name']}' type={meta.get('type')} subtype={meta.get('subtype')} nps={meta.get('nps')}")
    children = [nodes[i] for i in root.get("children", [])]
    for n in children:
        if "mesh" in n:
            ex = n.get("extras", {})
            print(f"  mesh  {n['name']:18s} t={[round(v, 3) for v in n.get('translation', [0, 0, 0])]} "
                  f"slot={ex.get('material_slot')} anim_axis={ex.get('anim_axis')}")
    declared = {p["name"]: p["dir"] for p in meta.get("ports", [])}
    for n in children:
        if "mesh" not in n and n.get("name", "").startswith("port_"):
            q = n.get("rotation", [0, 0, 0, 1])
            out = rotate(q, (0, 1, 0))  # local +Y in glTF = outward
            pos = n.get("translation", [0, 0, 0])
            want = declared.get(n["name"])
            good = want is not None and sum(o * w for o, w in zip(out, want)) > 0.99
            print(f"  port  {n['name']:18s} pos={[round(c, 4) for c in pos]} outward={[round(c, 3) for c in out]} "
                  f"{'OK' if good else f'FAIL (declared {want})'}")
            ok &= good
    atlas_images = set()
    for mat in g.get("materials", []):
        pbr = mat.get("pbrMetallicRoughness", {})
        fac = [round(c, 3) for c in pbr.get("baseColorFactor", [1, 1, 1, 1])[:3]]
        if "normalTexture" not in mat:       # glass / printed parts
            print(f"  material {mat.get('name'):18s} (own) factor={fac} alpha={mat.get('alphaMode', 'OPAQUE')}")
            continue
        have = {"baseColor": "baseColorTexture" in pbr, "ORM": "metallicRoughnessTexture" in pbr,
                "occlusion": "occlusionTexture" in mat}
        src = g["textures"][pbr["baseColorTexture"]["index"]]["source"] if have["baseColor"] else None
        atlas_images.add(src)
        print(f"  material {mat.get('name'):18s} factor={fac} atlas={all(have.values())}")
        ok &= all(have.values())
    if len(atlas_images) > 1:
        print(f"  FAIL: zone materials use {len(atlas_images)} different baseColor images (expected one atlas)")
        ok = False
    zones = meta.get("paint_zones", {})
    print(f"  paint zones: {', '.join(zones) if zones else '-'}")
    print("  RESULT:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
