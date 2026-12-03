"""Finish a CAD asset in Blender: clean meshes, UV atlas, PBR bake, ports, LOD, GLB, previews.

Run (repo root):
  blender -b --factory-startup -P simulation/blender/build_assets.py -- --asset gate_valve_nps6
Options: --res 1024   texture size        --skip-bake    reuse textures from a previous run
         --previews-only                  re-render previews from the existing GLB

Input : simulation/cad/out/<asset>/parts.json (+ <part>.stl low, <part>_hi.stl high)
Output: simulation/assets/<asset>.glb, <asset>_lod1.glb, previews/<asset>_*.png,
        simulation/blender/bake/<asset>/*.png (baked textures, also embedded in the GLB)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from materials import (  # noqa: E402
    NEUTRAL_LEVEL, PALETTE, PAINTED, UNBAKED, make_glass_material, make_material, set_bake_mode,
    zone_factor, zone_of,
)

ROOT = HERE.parents[1]
CAD_OUT = ROOT / "simulation" / "cad" / "out"
ASSETS = ROOT / "simulation" / "assets"
PREVIEWS = ASSETS / "previews"
BAKE_DIR = HERE / "bake"
BLENDER_DIR = Path(bpy.app.binary_path).parent
STUDIO_HDRI = next(BLENDER_DIR.glob("*/datafiles/studiolights/world/studio.exr"), None)

# relative UV space per material slot (small detailed parts get more texels)
UV_WEIGHT = {"steel_machined": 2.5, "steel_bolting": 0.35, "paint_ral3000": 1.3}


def log(msg: str) -> None:
    print(f"[build_assets] {msg}", flush=True)


# ------------------------------------------------------------------ scene
def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"


def import_stl(path: Path, name: str) -> bpy.types.Object:
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.wm.stl_import(filepath=str(path), global_scale=0.001)  # mm -> m (sets object scale)
    ob = bpy.context.selected_objects[0]
    ob.name = ob.data.name = name
    select_only([ob])
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)  # mesh data in metres
    return ob


def merge_by_distance(ob, dist=1e-5) -> None:
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bm.to_mesh(ob.data)
    bm.free()


def select_only(obs, active=None) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active or obs[0]


def smooth_by_angle(ob, angle_deg=30) -> None:
    select_only([ob])
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle_deg))


def weighted_normals(ob) -> None:
    """Flat faces stay flat, curved faces smooth (keeps the sharp edges)."""
    select_only([ob])
    mod = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    mod.keep_sharp, mod.weight = True, 50
    bpy.ops.object.modifier_apply(modifier=mod.name)


def set_origin(ob, point_m) -> None:
    bpy.context.scene.cursor.location = point_m
    select_only([ob])
    bpy.ops.object.origin_set(type="ORIGIN_CURSOR")
    bpy.context.scene.cursor.location = (0, 0, 0)


def triangles(ob) -> int:
    return sum(len(p.vertices) - 2 for p in ob.data.polygons)


# ------------------------------------------------------------------ UV atlas
def uv_atlas(lows: list, slots: dict) -> None:
    """All parts share ONE atlas: smart project, weight by slot, pack together."""
    select_only(lows)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.002, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    for ob in lows:
        w = UV_WEIGHT.get(slots[ob.name], 1.0)
        if w != 1.0:
            uv = ob.data.uv_layers.active.data
            arr = np.zeros(len(uv) * 2)
            uv.foreach_get("uv", arr)
            uv.foreach_set("uv", arr * math.sqrt(w))  # area scales with w
    select_only(lows)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, margin=0.012)  # gap > bake margin (no bleeding)
    bpy.ops.object.mode_set(mode="OBJECT")


# ------------------------------------------------------------------ bake
PASSES = [  # name, bake type, samples, colour space
    ("normal", "NORMAL", 16, "Non-Color"),
    ("ao", "AO", 64, "Non-Color"),
    ("base", "EMIT", 1, "sRGB"),
    ("rough", "EMIT", 1, "Non-Color"),
    ("metal", "EMIT", 1, "Non-Color"),
]


def new_image(name: str, res: int, colorspace: str, fill) -> bpy.types.Image:
    img = bpy.data.images.new(name, res, res, alpha=False)
    img.colorspace_settings.name = colorspace
    img.generated_color = (*fill, 1.0)
    return img


def bake(lows: list, res: int, out_dir: Path) -> dict:
    """Bake all parts (each with its procedural material) into shared atlas images.

    Baked directly on the real-time mesh: rounded edges come from the Bevel
    shader, threads from a bump, contact AO from the neighbouring parts.
    """
    scene = bpy.context.scene
    if scene.world is None:
        scene.world = bpy.data.worlds.new("bake_world")
    scene.world.light_settings.distance = 0.06  # AO reach (m)
    bk = scene.render.bake
    bk.use_selected_to_active, bk.use_clear = False, True
    bk.margin, bk.margin_type = 4, "EXTEND"
    images = {}
    for name, kind, samples, cs in PASSES:
        t0 = time.time()
        fill = (0.5, 0.5, 1.0) if name == "normal" else (1.0, 1.0, 1.0) if name == "ao" else (0, 0, 0)
        img = new_image(f"bake_{name}", res, cs, fill)
        scene.cycles.samples = samples
        mode = {"base": "BASE", "rough": "ROUGH", "metal": "METAL"}.get(name, "bsdf")
        for ob in lows:
            mat = ob.active_material
            set_bake_mode(mat, mode)
            mat.node_tree.nodes["BAKE_IMG"].image = img
            mat.node_tree.nodes.active = mat.node_tree.nodes["BAKE_IMG"]
        select_only(lows)
        kw = {"normal_space": "TANGENT"} if kind == "NORMAL" else {}
        bpy.ops.object.bake(type=kind, **kw)
        img.filepath_raw = str(out_dir / f"{name}.png")
        img.file_format = "PNG"
        img.save()
        images[name] = img
        log(f"baked {name} in {time.time() - t0:.0f}s")
    return images


def pixels(img) -> np.ndarray:
    a = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(img.size[1], img.size[0], 4)


def compose_orm(images: dict, res: int, out_dir: Path) -> bpy.types.Image:
    """glTF ORM: R = occlusion, G = roughness, B = metallic."""
    ao, ro, me = (pixels(images[k])[..., 0] for k in ("ao", "rough", "metal"))
    orm = np.stack([ao, ro, me, np.ones_like(ao)], axis=-1)
    img = new_image("orm", res, "Non-Color", (0, 0, 0))
    img.pixels.foreach_set(orm.ravel())
    img.filepath_raw, img.file_format = str(out_dir / "orm.png"), "PNG"
    img.save()
    return img


def load_baked(out_dir: Path) -> dict:
    imgs = {}
    for name, cs in (("base", "sRGB"), ("orm", "Non-Color"), ("normal", "Non-Color")):
        img = bpy.data.images.load(str(out_dir / f"{name}.png"))
        img.colorspace_settings.name = cs
        imgs[name] = img
    return imgs


# ------------------------------------------------------------------ final material
def printed_material(name: str, image_path: Path) -> bpy.types.Material:
    """Dial / display: its own sRGB texture (vector-generated), not part of the atlas."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(image_path))
    tex.image.colorspace_settings.name = "sRGB"
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.4
    bsdf.inputs["Metallic"].default_value = 0.0
    return mat


def planar_uv(ob, center_m, size_m) -> None:
    """Front projection on XZ (the part faces -Y): u right (+X), v up (+Z)."""
    me = ob.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    uv = me.uv_layers.active.data
    for poly in me.polygons:
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            uv[li].uv = ((co.x - center_m[0]) / size_m + 0.5, (co.z - center_m[2]) / size_m + 0.5)


def gltf_output_group() -> bpy.types.NodeTree:
    """The glTF exporter reads occlusion from a group named 'glTF Material Output'."""
    g = bpy.data.node_groups.get("glTF Material Output")
    if g is None:
        g = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        g.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    return g


def final_material(name: str, base, orm, normal, factor=(1.0, 1.0, 1.0)) -> bpy.types.Material:
    """Shared-atlas PBR material; `factor` becomes glTF baseColorFactor (paint colour)."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt, L = mat.node_tree, mat.node_tree.links
    bsdf = nt.nodes["Principled BSDF"]
    t_base, t_orm, t_n = (nt.nodes.new("ShaderNodeTexImage") for _ in range(3))
    t_base.image, t_orm.image, t_n.image = base, orm, normal
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    grp = nt.nodes.new("ShaderNodeGroup")
    grp.node_tree = gltf_output_group()
    mul = nt.nodes.new("ShaderNodeMix")  # texture x factor -> exported as baseColorFactor
    mul.data_type, mul.blend_type = "RGBA", "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    a = next(s for s in mul.inputs if s.name == "A" and s.type == "RGBA")
    b = next(s for s in mul.inputs if s.name == "B" and s.type == "RGBA")
    b.default_value = (*factor, 1.0)
    L.new(t_base.outputs["Color"], a)
    L.new(next(s for s in mul.outputs if s.name == "Result" and s.type == "RGBA"), bsdf.inputs["Base Color"])
    L.new(t_orm.outputs["Color"], sep.inputs["Color"])
    L.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
    L.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    L.new(sep.outputs["Red"], grp.inputs["Occlusion"])
    L.new(t_n.outputs["Color"], nmap.inputs["Color"])
    L.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ------------------------------------------------------------------ ports, extras, export
def to_gltf_axes(v) -> list:
    """Blender (x, y, z) Z-up -> glTF (x, z, -y) Y-up."""
    return [round(v[0], 6), round(v[2], 6), round(-v[1], 6)]


def add_port(name: str, pos_m, direction, parent) -> bpy.types.Object:
    """Empty whose local +Z (Blender) points outwards = local +Y in glTF."""
    e = bpy.data.objects.new(name, None)
    e.empty_display_type, e.empty_display_size = "SINGLE_ARROW", 0.12
    e.location = pos_m
    e.rotation_mode = "QUATERNION"
    e.rotation_quaternion = Vector(direction).to_track_quat("Z", "Y")
    e["port"] = name
    bpy.context.scene.collection.objects.link(e)
    e.parent = parent
    return e


def export_glb(path: Path, root) -> None:
    select_only([root, *root.children_recursive], active=root)
    props = bpy.ops.export_scene.gltf.get_rna_type().properties.keys()
    kw = dict(filepath=str(path), export_format="GLB", use_selection=True, export_apply=True,
              export_yup=True, export_extras=True, export_cameras=False, export_lights=False)
    if "export_tangents" in props:
        kw["export_tangents"] = True
    bpy.ops.export_scene.gltf(**kw)


def make_lod(lows: list, ratio: float) -> None:
    for ob in lows:
        mod = ob.modifiers.new("lod", "DECIMATE")
        mod.ratio, mod.use_collapse_triangulate = ratio, True
        select_only([ob])
        bpy.ops.object.modifier_apply(modifier=mod.name)


# ------------------------------------------------------------------ previews
def look_at(cam, target: Vector) -> None:
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()


def eevee_engine_id() -> str:
    items = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    return next(i for i in items if "EEVEE" in i)


def studio(scene, size: float, eevee: bool = False) -> None:
    """Neutral HDRI + key / fill / rim area lights + floor.

    Cycles: shadow-catcher floor on transparent film (composited later).
    EEVEE (no shadow catcher): grey studio floor + grey backdrop for camera rays.
    """
    world = bpy.data.worlds.new("studio")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes["Background"]
    if STUDIO_HDRI:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(str(STUDIO_HDRI))
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 0.25
    lights = [("key", (1.6, -1.9, 2.2), 110, 1.4), ("fill", (-2.2, -1.2, 1.0), 30, 2.0),
              ("rim", (-0.6, 2.4, 2.0), 110, 1.0)]
    for name, d, power, s in lights:
        bpy.ops.object.light_add(type="AREA", location=Vector(d).normalized() * size * 2.6)
        li = bpy.context.active_object
        li.name = name
        li.data.energy = power * size * size
        li.data.size = size * s
        look_at(li, Vector((0, 0, size * 0.25)))
    bpy.ops.mesh.primitive_plane_add(size=size * 60)
    floor = bpy.context.active_object
    if not eevee:
        floor.is_shadow_catcher = True
        scene.render.film_transparent = True
        return
    fm = bpy.data.materials.new("studio_floor")
    fm.use_nodes = True
    fb = fm.node_tree.nodes["Principled BSDF"]
    fb.inputs["Base Color"].default_value = (0.62, 0.64, 0.67, 1.0)
    fb.inputs["Roughness"].default_value = 0.85
    floor.data.materials.append(fm)
    backdrop = nt.nodes.new("ShaderNodeBackground")
    backdrop.inputs["Color"].default_value = (0.62, 0.64, 0.67, 1.0)
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    out = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(bg.outputs["Background"], mix.inputs[1])
    nt.links.new(backdrop.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    scene.render.film_transparent = False


def render_view(scene, cam, path: Path, res, backdrop=((0.93, 0.935, 0.945), (0.76, 0.78, 0.80))) -> None:
    rx, ry = (res, res) if isinstance(res, int) else res
    scene.render.resolution_x, scene.render.resolution_y = rx, ry
    scene.render.filepath = str(path)
    scene.camera = cam
    bpy.ops.render.render(write_still=True)
    if not scene.render.film_transparent:
        return
    # alpha-over onto a soft vertical gradient (shadow catcher keeps the shadow)
    img = bpy.data.images.load(str(path))
    px = pixels(img)
    top, bottom = np.array(backdrop[0]), np.array(backdrop[1])
    t = np.linspace(0, 1, px.shape[0])[:, None, None]  # row 0 = bottom
    bg = bottom * (1 - t) + top * t
    a = px[..., 3:4]
    rgb = px[..., :3] * a + bg * (1 - a)
    out = np.concatenate([rgb, np.ones_like(a)], axis=-1)
    img.pixels.foreach_set(out.astype(np.float32).ravel())
    img.save()


def render_previews(glb: Path, asset: str, meta: dict, res: int, samples: int, engine: str = "cycles") -> list[Path]:
    reset_scene()
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in scene.objects if o.type == "MESH"]
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    # stand the asset on the floor (z = 0)
    root = next(o for o in scene.objects if o.parent is None and o.type == "EMPTY") if any(
        o.parent is None and o.type == "EMPTY" for o in scene.objects) else None
    shift = Vector((0, 0, -lo.z))
    for o in ([root] if root else meshes):
        o.location += shift
    lo, hi = lo + shift, hi + shift
    ctr, radius = (lo + hi) / 2, (hi - lo).length / 2
    eevee = engine == "eevee"
    studio(scene, max(hi - lo), eevee)
    if eevee:
        scene.render.engine = eevee_engine_id()
        scene.eevee.taa_render_samples = samples
        if hasattr(scene.eevee, "use_raytracing"):
            scene.eevee.use_raytracing = True
    else:
        scene.cycles.samples, scene.cycles.use_denoising = samples, True
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = -1.0
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass

    out = []
    bpy.ops.object.camera_add()
    cam = bpy.context.active_object
    cam.data.lens = 70
    fov = 2 * math.atan(18 / cam.data.lens)
    cam.location = ctr + Vector((1.0, -1.25, 0.62)).normalized() * radius / math.sin(fov / 2) * 1.05
    look_at(cam, ctr)
    p = PREVIEWS / f"{asset}_34.png"
    render_view(scene, cam, p, res)
    out.append(p)

    dv = meta.get("detail_view")
    if dv:
        tgt = Vector(dv["target_mm"]) * 0.001 + shift
        cam.data.lens = 85
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = dv["distance_mm"] * 0.001
        cam.data.dof.aperture_fstop = 8.0
        cam.location = tgt + Vector(dv["direction"]).normalized() * dv["distance_mm"] * 0.001
        look_at(cam, tgt)
        p = PREVIEWS / f"{asset}_detail.png"
        render_view(scene, cam, p, res)
        out.append(p)
    return out


# ------------------------------------------------------------------ main
def build(asset: str, res: int, skip_bake: bool, lod: bool = True) -> dict:
    t0 = time.time()
    src = CAD_OUT / asset
    manifest = json.loads((src / "parts.json").read_text())
    bake_dir = BAKE_DIR / asset
    bake_dir.mkdir(parents=True, exist_ok=True)
    reset_scene()

    lows, unbaked, slots = [], [], {}
    for p in manifest["parts"]:
        lo = import_stl(src / p["stl"], p["name"])
        merge_by_distance(lo)
        smooth_by_angle(lo, 30)
        weighted_normals(lo)
        slots[lo.name] = p["material"]
        if p["material"] in UNBAKED:        # e.g. glass: own material, not in the atlas
            lo.data.materials.append(make_glass_material("glass"))
            unbaked.append(lo)
            continue
        if p.get("texture"):                # printed dial / display: own vector texture
            t = p["texture"]
            planar_uv(lo, [c * 0.001 for c in t["center_mm"]], t["size_mm"] * 0.001)
            lo.data.materials.append(printed_material(p.get("zone") or p["name"], src / t["file"]))
            unbaked.append(lo)
            continue
        lo.data.materials.append(make_material(p["material"], f"src_{p['name']}", p.get("thread")))
        lows.append(lo)
    log(f"imported {len(lows)} baked + {len(unbaked)} unbaked parts")

    uv_atlas(lows, slots)
    if skip_bake:
        imgs = load_baked(bake_dir)
    else:
        baked = bake(lows, res, bake_dir)
        imgs = {"base": baked["base"], "orm": compose_orm(baked, res, bake_dir), "normal": baked["normal"]}

    # one material per paint zone (+ 'bare'), all sharing the same atlas textures
    part_info = {p["name"]: p for p in manifest["parts"]}
    zone_mats, zones = {}, {}
    for lo in lows:
        slot = slots[lo.name]
        zone = zone_of(slot, part_info[lo.name].get("zone"))
        if slot in PAINTED and zone in zones and zones[zone]["slot"] != slot:  # same name, other paint
            zone = f"{zone}_{slot}"
        if zone not in zone_mats:
            factor = zone_factor(slot) if slot in PAINTED else (1.0, 1.0, 1.0)
            zone_mats[zone] = final_material(zone, imgs["base"], imgs["orm"], imgs["normal"], factor)
            zones[zone] = {"slot": slot if slot in PAINTED else "unpainted",
                           "base_color_factor": [round(c, 4) for c in factor],
                           "paint_linear": [round(c, 4) for c in PALETTE[slot][0]] if slot in PAINTED else None}
        lo["zone"] = zone

    root = bpy.data.objects.new(asset, None)
    bpy.context.scene.collection.objects.link(root)
    meta = manifest["meta"]
    root["takween"] = json.dumps({**meta, "units": "m", "up": "+Y (glTF)", "paint_zones": zones,
                                  "neutral_level": NEUTRAL_LEVEL,
                                  "ports": [{"name": p["name"], "pos": to_gltf_axes([c * 0.001 for c in p["pos_mm"]]),
                                             "dir": to_gltf_axes(p["dir"])} for p in manifest["ports"]]})
    tri = {}
    for lo in lows:
        lo.data.materials.clear()
        lo.data.materials.append(zone_mats[lo["zone"]])
        info = part_info[lo.name]
        if info.get("pivot_mm"):
            set_origin(lo, [c * 0.001 for c in info["pivot_mm"]])
            lo["anim_axis"] = to_gltf_axes(info["axis"])
        lo["material_slot"] = info["material"]
        lo.parent = root
        tri[lo.name] = triangles(lo)
    for ob in unbaked:
        ob["material_slot"] = slots[ob.name]
        ob["zone"] = ob.active_material.name
        ob.parent = root
        tri[ob.name] = triangles(ob)
    for p in manifest["ports"]:
        add_port(p["name"], [c * 0.001 for c in p["pos_mm"]], p["dir"], root)

    ASSETS.mkdir(parents=True, exist_ok=True)
    glb = ASSETS / f"{asset}.glb"
    export_glb(glb, root)
    report = {"asset": asset, "triangles": tri, "triangles_total": sum(tri.values()), "texture_res": res,
              "glb_mb": round(glb.stat().st_size / 1e6, 2)}
    if lod:
        make_lod(lows, 0.3)
        report["triangles_lod1"] = sum(triangles(lo) for lo in lows)
        export_glb(ASSETS / f"{asset}_lod1.glb", root)
    report["build_s"] = round(time.time() - t0)
    (bake_dir / "report.json").write_text(json.dumps(report, indent=1))
    log(json.dumps(report))
    return manifest


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--res", type=int, default=1024)
    ap.add_argument("--skip-bake", action="store_true")
    ap.add_argument("--previews-only", action="store_true")
    ap.add_argument("--preview-res", type=int, default=1600)
    ap.add_argument("--samples", type=int, default=96)
    ap.add_argument("--engine", choices=["eevee", "cycles"], default="eevee", help="preview renderer")
    ap.add_argument("--no-lod", action="store_true")
    args = ap.parse_args(argv)
    manifest = json.loads((CAD_OUT / args.asset / "parts.json").read_text())
    if not args.previews_only:
        build(args.asset, args.res, args.skip_bake, lod=not args.no_lod)
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    shots = render_previews(ASSETS / f"{args.asset}.glb", args.asset, manifest["meta"],
                            args.preview_res, args.samples, args.engine)
    log(f"previews: {[str(s) for s in shots]}")


if __name__ == "__main__":
    main()
