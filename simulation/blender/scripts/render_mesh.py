"""Import an STL/GLB in background Blender and render a metal preview (Cycles, CPU).

Run: blender -b --factory-startup -P render_mesh.py -- <mesh> <out_png> [--mm] [--res 800] [--samples 32]
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
mesh_path, out_png = Path(args[0]).resolve(), Path(args[1]).resolve()
to_m = 0.001 if "--mm" in args else 1.0
res = int(args[args.index("--res") + 1]) if "--res" in args else 800
samples = int(args[args.index("--samples") + 1]) if "--samples" in args else 32
out_png.parent.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

if mesh_path.suffix.lower() == ".stl":
    bpy.ops.wm.stl_import(filepath=str(mesh_path))
else:
    bpy.ops.import_scene.gltf(filepath=str(mesh_path))
obj = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = obj
obj.scale = (to_m, to_m, to_m)
bpy.ops.object.transform_apply(scale=True)
bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
obj.location = (0, 0, 0)
bpy.ops.object.shade_auto_smooth(angle=math.radians(30))
dims = obj.dimensions
size = max(dims)
obj.location.z = dims.z / 2  # rest on ground

mat = bpy.data.materials.new("CarbonSteel")
mat.use_nodes = True
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.62, 0.63, 0.65, 1.0)
bsdf.inputs["Metallic"].default_value = 1.0
bsdf.inputs["Roughness"].default_value = 0.32
obj.data.materials.clear()
obj.data.materials.append(mat)

bpy.ops.mesh.primitive_plane_add(size=size * 20, location=(0, 0, 0))
ground = bpy.context.active_object
gmat = bpy.data.materials.new("Ground")
gmat.use_nodes = True
gmat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.18, 0.2, 0.23, 1.0)
ground.data.materials.append(gmat)

world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.55, 0.6, 0.7, 1.0)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6

bpy.ops.object.light_add(type="AREA", location=(size * 2, -size * 2, size * 3))
key = bpy.context.active_object
key.data.energy = 600 * size * size
key.data.size = size * 2
key.rotation_euler = (math.radians(40), 0, math.radians(45))

target = Vector((0, 0, dims.z / 2))
bpy.ops.object.empty_add(location=target)
aim = bpy.context.active_object
bpy.ops.object.camera_add(location=target + Vector((1.0, -1.0, 0.9)).normalized() * size * 2.4)
cam = bpy.context.active_object
cam.data.lens = 50
c = cam.constraints.new("TRACK_TO")
c.target, c.track_axis, c.up_axis = aim, "TRACK_NEGATIVE_Z", "UP_Y"
scene.camera = cam

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.render.resolution_x = scene.render.resolution_y = res
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = str(out_png)
bpy.ops.render.render(write_still=True)
print(f"OK dims_m={tuple(round(d, 4) for d in dims)} png={out_png}")
