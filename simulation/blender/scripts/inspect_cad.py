"""Quick geometry inspection of a CAD asset (Workbench, flat colours per material).

Renders front / side / top / 3-4 views of simulation/cad/out/<asset>/parts.json.
Run: blender -b --factory-startup -P inspect_cad.py -- <asset_dir> <out_dir> [--stl-key stl]
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
asset_dir, out_dir = Path(args[0]).resolve(), Path(args[1]).resolve()
stl_key = args[args.index("--stl-key") + 1] if "--stl-key" in args else "stl"
out_dir.mkdir(parents=True, exist_ok=True)
manifest = json.loads((asset_dir / "parts.json").read_text())

COLORS = {"cast_valve_grey": (0.45, 0.47, 0.5), "paint_ral3000": (0.55, 0.05, 0.04),
          "steel_machined": (0.8, 0.8, 0.82), "steel_bolting": (0.6, 0.6, 0.62),
          "paint_ral5015": (0.05, 0.3, 0.65), "paint_dark_grey": (0.15, 0.16, 0.17)}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
for p in manifest["parts"]:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.wm.stl_import(filepath=str(asset_dir / p[stl_key]))
    ob = bpy.context.selected_objects[0]
    ob.name = p["name"]
    ob.scale = (0.001,) * 3
    ob.color = (*COLORS.get(p["material"], (0.7, 0.7, 0.7)), 1)

bpy.context.view_layer.update()  # refresh matrix_world after scaling
world = bpy.data.worlds.new("bg")
world.color = (0.82, 0.83, 0.85)
scene.world = world
objs = [o for o in scene.objects if o.type == "MESH"]
pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
lo = Vector([min(p[i] for p in pts) for i in range(3)])
hi = Vector([max(p[i] for p in pts) for i in range(3)])
ctr, size = (lo + hi) / 2, max(hi - lo)

scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light, sh.color_type = "STUDIO", "OBJECT"
sh.show_cavity, sh.cavity_type = True, "BOTH"
sh.show_object_outline = True
scene.render.resolution_x = scene.render.resolution_y = 900
scene.render.film_transparent = False
bpy.ops.object.camera_add()
cam = bpy.context.active_object
scene.camera = cam
VIEWS = {"front": (0, -1, 0), "side": (1, 0, 0), "top": (0, 0, 1), "iso": (1, -1, 0.8)}
for name, d in VIEWS.items():
    d = Vector(d).normalized()
    cam.location = ctr + d * size * 3
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y" if name != "top" else "Y").to_euler()
    if name == "top":
        cam.rotation_euler = (0, 0, 0)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = size * 1.15
    scene.render.filepath = str(out_dir / f"inspect_{name}.png")
    bpy.ops.render.render(write_still=True)
print("OK", out_dir)
