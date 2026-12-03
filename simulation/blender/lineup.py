"""Render a batch lineup: several assets side by side at true relative scale.

Run (repo root, background only):
  blender -b --factory-startup -P simulation/blender/lineup.py -- \
      --assets check_valve_nps6,centrifugal_pump_nps6 --out simulation/assets/previews/lineup_batch1.png
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_assets as ba  # noqa: E402


def import_asset(name: str):
    """Import one GLB; returns (root object, bbox min, bbox max)."""
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(ba.ASSETS / f"{name}.glb"))
    new = [o for o in bpy.context.scene.objects if o not in before]
    root = next(o for o in new if o.parent is None)
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" for c in o.bound_box]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    return root, lo, hi


def pretty(name: str) -> str:
    """gate_valve_nps6 -> 'gate valve 6"', reducer_nps6x5 -> 'reducer 6"x5"'."""
    base, _, size = name.partition("_nps")
    size = size.replace("p", ".").replace("x", '"x')
    return f'{base.replace("_", " ")} {size}"' if size else base.replace("_", " ")


def label(text: str, x: float, y: float, size: float):
    curve = bpy.data.curves.new(f"label_{text}", "FONT")
    curve.body, curve.size, curve.align_x = text, size, "CENTER"
    ob = bpy.data.objects.new(f"label_{text}", curve)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = (x, y, 0.001)
    mat = bpy.data.materials.new("label")
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.05, 0.06, 0.07, 1)
    curve.materials.append(mat)


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--res", default="2400x1200")
    ap.add_argument("--labels", action="store_true")
    args = ap.parse_args(argv)
    names = args.assets.split(",")

    ba.reset_scene()
    scene = bpy.context.scene
    imported = [(n, *import_asset(n)) for n in names]   # import first: label size depends on the scene width
    sizes = [hi - lo for _, _, lo, hi in imported]
    approx_w = sum(s.x for s in sizes) * 1.25
    label_size = max(0.05, 0.011 * approx_w)                  # readable at any lineup width
    label_w = lambda n: 0.56 * label_size * len(pretty(n))   # approx. text width (m)
    placed, x = [], 0.0
    for n, root, lo, hi in imported:
        size = hi - lo
        if placed:  # gap large enough for both assets AND their labels (centred under each asset)
            prev_n, _, prev_s = placed[-1]
            need = (label_w(prev_n) + label_w(n)) / 2 + 0.12 - (prev_s.x + size.x) / 2
            gap = max(0.25, 0.12 * max(size.x, prev_s.x), need)
        x_left = x + (gap if placed else 0.0)
        root.location += Vector((x_left - lo.x, -(lo.y + hi.y) / 2, -lo.z))
        placed.append((n, x_left, size))
        x = x_left + size.x
    total_w = x
    max_h = max(s.z for s in sizes)
    max_d = max(s.y for s in sizes)
    if args.labels:  # one row just in front of the deepest asset; spacing guaranteed above
        y = -max_d / 2 - 0.10 - label_size
        for n, xl, s in placed:
            label(pretty(n), xl + s.x / 2, y, label_size)

    ctr = Vector((total_w / 2, 0, max_h * 0.4))
    span = max(total_w, max_h * 2.2)
    ba.studio(scene, span * 0.55)
    scene.cycles.samples, scene.cycles.use_denoising = args.samples, True
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = -1.0
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    rx, ry = (int(v) for v in args.res.split("x"))
    bpy.ops.object.camera_add()
    cam = bpy.context.active_object
    cam.data.lens = 50
    fov_h = 2 * math.atan(18 / cam.data.lens)
    dist = (span / 2) / math.tan(fov_h / 2) * 1.12
    cam.location = ctr + Vector((0.25, -1.0, 0.42)).normalized() * dist
    ba.look_at(cam, ctr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    ba.render_view(scene, cam, args.out.resolve(), (rx, ry))
    print(f"[lineup] {args.out} width={total_w:.2f} m")


if __name__ == "__main__":
    main()
