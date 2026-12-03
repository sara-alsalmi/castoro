"""Load a finished asset into the user's OPEN Blender (run through Blender MCP).

Usage inside Blender:
    exec(open(r"<repo>/simulation/blender/scripts/live_view.py").read())
    live_view(r"<repo>/simulation/assets/gate_valve_nps6.glb")
Clears the scene, imports the GLB, adds a studio rig and frames the asset in
every 3D viewport (Material Preview shading).
"""
import math
from pathlib import Path

import bpy
from mathutils import Vector


def _clear_scene() -> None:
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.lights, bpy.data.cameras):
        for block in list(coll):
            if block.users == 0:
                coll.remove(block)


def _studio(size: float) -> None:
    scene = bpy.context.scene
    world = scene.world or bpy.data.worlds.new("studio")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes.get("Background") or nt.nodes.new("ShaderNodeBackground")
    hdri = next(Path(bpy.app.binary_path).parent.glob("*/datafiles/studiolights/world/studio.exr"), None)
    if hdri:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(str(hdri), check_existing=True)
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 0.25
    # camera rays see a neutral grey backdrop, everything else is lit by the HDRI
    backdrop = nt.nodes.new("ShaderNodeBackground")
    backdrop.inputs["Color"].default_value = (0.62, 0.64, 0.67, 1.0)
    path = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(bg.outputs["Background"], mix.inputs[1])
    nt.links.new(backdrop.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    # studio floor
    floor_mat = bpy.data.materials.new("studio_floor")
    floor_mat.use_nodes = True
    fb = floor_mat.node_tree.nodes["Principled BSDF"]
    fb.inputs["Base Color"].default_value = (0.55, 0.57, 0.6, 1.0)
    fb.inputs["Roughness"].default_value = 0.85
    mesh = bpy.data.meshes.new("studio_floor")
    s = size * 15
    mesh.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    mesh.materials.append(floor_mat)
    floor = bpy.data.objects.new("studio_floor", mesh)
    scene.collection.objects.link(floor)
    for name, d, power, s in (("key", (1.6, -1.9, 2.2), 110, 1.4), ("fill", (-2.2, -1.2, 1.0), 30, 2.0),
                              ("rim", (-0.6, 2.4, 2.0), 110, 1.0)):
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.size = power * size * size, size * s
        ob = bpy.data.objects.new(name, light)
        scene.collection.objects.link(ob)
        ob.location = Vector(d).normalized() * size * 2.6
        ob.rotation_euler = (Vector((0, 0, size * 0.25)) - ob.location).to_track_quat("-Z", "Y").to_euler()
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = -1.0


def live_view(glb: str) -> dict:
    _clear_scene()
    bpy.ops.import_scene.gltf(filepath=glb)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    roots = [o for o in bpy.context.scene.objects if o.parent is None and o.type == "EMPTY"]
    for r in roots:  # stand on the floor
        r.location.z -= lo.z
    size = max(hi - lo)
    _studio(size)
    ctr = (lo + hi) / 2 - Vector((0, 0, lo.z))
    for area in bpy.context.screen.areas if bpy.context.screen else []:
        if area.type != "VIEW_3D":
            continue
        space = area.spaces.active
        space.shading.type = "MATERIAL"
        space.shading.use_scene_lights = True
        space.shading.use_scene_world = True
        r3d = space.region_3d
        r3d.view_perspective = "PERSP"
        r3d.view_location = ctr
        r3d.view_distance = size * 2.2
        r3d.view_rotation = (Vector((-1.0, 1.25, -0.62))).to_track_quat("-Z", "Y")
    return {"objects": sorted(o.name for o in bpy.context.scene.objects), "size_m": round(size, 3)}
