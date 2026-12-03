"""Blender background smoke test: bevelled metal cylinder -> Cycles PNG + GLB.

Run: blender -b -P simulation/blender/scripts/link_test.py -- <out_png> <out_glb>
"""
import math
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
root = Path(__file__).resolve().parents[2]
out_png = Path(argv[0]) if len(argv) > 0 else root / "assets" / "previews" / "link_test.png"
out_glb = Path(argv[1]) if len(argv) > 1 else root / "assets" / "link_test.glb"
out_png.parent.mkdir(parents=True, exist_ok=True)
out_glb.parent.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# Geometry: cylinder with bevel modifier + smooth shading
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.5, depth=1.2, location=(0, 0, 0.6))
cyl = bpy.context.active_object
cyl.name = "LinkTestCylinder"
bev = cyl.modifiers.new("Bevel", "BEVEL")
bev.width = 0.05
bev.segments = 4
bev.limit_method = "ANGLE"
bpy.ops.object.shade_smooth()

# Metal material (Principled BSDF)
mat = bpy.data.materials.new("BrushedSteel")
mat.use_nodes = True
bsdf = mat.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.72, 0.73, 0.75, 1.0)
bsdf.inputs["Metallic"].default_value = 1.0
bsdf.inputs["Roughness"].default_value = 0.28
cyl.data.materials.append(mat)

# Ground plane
bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 0, 0))
ground = bpy.context.active_object
gmat = bpy.data.materials.new("Ground")
gmat.use_nodes = True
gmat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.18, 0.2, 0.23, 1.0)
gmat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.6
ground.data.materials.append(gmat)

# World + lights
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.55, 0.6, 0.7, 1.0)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
bpy.ops.object.light_add(type="AREA", location=(2.5, -2.5, 3.5))
key = bpy.context.active_object
key.data.energy = 600
key.data.size = 2.0
key.rotation_euler = (math.radians(50), 0, math.radians(45))

# Camera
bpy.ops.object.camera_add(location=(2.6, -2.6, 1.9))
cam = bpy.context.active_object
track = cam.constraints.new("TRACK_TO")
track.target = cyl
track.track_axis = "TRACK_NEGATIVE_Z"
track.up_axis = "UP_Y"
scene.camera = cam

# Cycles CPU, low samples
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 32
scene.cycles.use_denoising = True
scene.render.resolution_x = 800
scene.render.resolution_y = 800
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = str(out_png)
bpy.ops.render.render(write_still=True)

# Export only the cylinder as GLB (modifiers applied)
bpy.ops.object.select_all(action="DESELECT")
cyl.select_set(True)
bpy.context.view_layer.objects.active = cyl
bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", use_selection=True, export_apply=True)
print(f"OK png={out_png} glb={out_glb}")
