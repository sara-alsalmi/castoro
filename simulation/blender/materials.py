"""Procedural PBR materials used as the BAKE SOURCE (Cycles only).

Each material slot (see simulation/assets/README.md) is built from the same
recipe: base colour + curvature edge wear + local AO dirt + roughness breakup +
optional cast-surface bump + rounded-edge (Bevel) normals. Nothing here is
exported: build_assets.py bakes it into baseColor / ORM / normal textures.

Colours are linear RGB (sRGB values converted).
"""
from __future__ import annotations

import bpy

PALETTE = {
    # name:             base colour (linear)       metal rough  wear  cast  bevel(m)
    "cast_valve_grey": ((0.155, 0.165, 0.178), 0.0, 0.52, 0.35, True, 0.0025),
    "paint_ral3000":   ((0.429, 0.024, 0.013), 0.0, 0.36, 0.30, False, 0.0015),   # flame red
    "paint_ral5015":   ((0.016, 0.165, 0.451), 0.0, 0.40, 0.25, True, 0.0020),    # sky blue
    "paint_dark_grey": ((0.040, 0.046, 0.052), 0.0, 0.58, 0.30, False, 0.0020),   # baseplates
    "steel_machined":  ((0.620, 0.620, 0.630), 1.0, 0.24, 0.0, False, 0.0006),
    "steel_bolting":   ((0.360, 0.360, 0.370), 1.0, 0.50, 0.0, False, 0.0008),
    "rubber_black":    ((0.020, 0.020, 0.020), 0.0, 0.85, 0.0, False, 0.0008),
    "paint_safety_yellow": ((0.947, 0.392, 0.0), 0.0, 0.40, 0.25, False, 0.0010),  # RAL 1003
    "bronze_cast":     ((0.500, 0.300, 0.120), 1.0, 0.45, 0.0, True, 0.0010),
    "steel_stainless": ((0.700, 0.700, 0.720), 1.0, 0.30, 0.0, False, 0.0006),
    "paint_light_grey": ((0.597, 0.631, 0.604), 0.0, 0.45, 0.15, False, 0.0010),  # RAL 7035
    "paint_black":     ((0.020, 0.020, 0.022), 0.0, 0.45, 0.0, False, 0.0005),
    "lcd_screen":      ((0.045, 0.060, 0.050), 0.0, 0.15, 0.0, False, 0.0003),
    "gauge_dial":      ((0.850, 0.850, 0.840), 0.0, 0.35, 0.0, False, 0.0003),  # printed dial (own texture)
    "paint_pipe":      ((0.254, 0.302, 0.309), 0.0, 0.48, 0.20, False, 0.0012),  # RAL 7001 silver grey
    "paint_white":     ((0.799, 0.831, 0.701), 0.0, 0.45, 0.15, False, 0.0015),  # RAL 9002 grey white (tanks)
    "paint_enclosure": ((0.235, 0.300, 0.330), 0.0, 0.42, 0.15, False, 0.0020),  # RAL 7031-ish blue grey
    "steel_galvanized": ((0.560, 0.570, 0.575), 1.0, 0.55, 0.0, False, 0.0010),
    "paint_galvanized": ((0.330, 0.345, 0.350), 0.55, 0.52, 0.06, False, 0.0010),  # hot-dip galvanized steel (recolourable zone)
    "paint_cladding":  ((0.640, 0.655, 0.670), 0.75, 0.40, 0.10, False, 0.0015),  # aluminium insulation jacket
}
# Slots that are NOT baked into the shared atlas (own material in the GLB):
UNBAKED = {"glass"}
WORN_METAL = (0.45, 0.45, 0.46)

# ---- recolourable paint -----------------------------------------------------------
# Painted slots bake a NEUTRAL grey texture (AO, edge wear, variation). The paint
# colour lives in the zone material's baseColorFactor = colour / NEUTRAL_LEVEL, so
# texture * factor reproduces the approved look and the viewer can recolour a zone.
PAINTED = {s for s in PALETTE if s.startswith("paint_") or s == "cast_valve_grey"}
NEUTRAL_LEVEL = 0.92
ZONE_DEFAULT = {  # material slot -> paint zone material name (parts may override)
    "cast_valve_grey": "paint_body", "paint_ral3000": "paint_handwheel",
    "paint_ral5015": "paint_body", "paint_dark_grey": "paint_baseplate",
    "paint_safety_yellow": "paint_guard", "paint_light_grey": "paint_housing",
    "paint_black": "paint_black", "paint_pipe": "paint_pipe",
    "paint_white": "paint_body", "paint_enclosure": "paint_body", "paint_cladding": "paint_body",
}


def zone_of(slot: str, override: str | None = None) -> str:
    """Material name a part ends up in: its paint zone, or 'bare' for unpainted slots."""
    if slot in PAINTED:
        return override or ZONE_DEFAULT.get(slot, f"paint_{slot}")
    return "bare"


def zone_factor(slot: str) -> tuple:
    """baseColorFactor of a paint zone (linear RGB, clamped to 1)."""
    return tuple(min(c / NEUTRAL_LEVEL, 1.0) for c in PALETTE[slot][0])


def _socket(node, name: str, kind: str, outputs: bool = False):
    """Pick a socket by name AND type (Mix nodes have several 'A' sockets)."""
    socks = node.outputs if outputs else node.inputs
    return next(s for s in socks if s.name == name and s.type == kind)


def _math(nt, op, a, b=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation, n.use_clamp = op, clamp
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _mix_rgb(nt, fac, a, b):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    nt.links.new(fac, n.inputs["Factor"]) if not isinstance(fac, float) else None
    for name, v in (("A", a), ("B", b)):
        s = _socket(n, name, "RGBA")
        if isinstance(v, tuple):
            s.default_value = (*v, 1.0)
        else:
            nt.links.new(v, s)
    return _socket(n, "Result", "RGBA", outputs=True)


def _mix_float(nt, fac, a, b):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "FLOAT"
    nt.links.new(fac, n.inputs["Factor"])
    for name, v in (("A", a), ("B", b)):
        s = _socket(n, name, "VALUE")
        if isinstance(v, (int, float)):
            s.default_value = v
        else:
            nt.links.new(v, s)
    return _socket(n, "Result", "VALUE", outputs=True)


def _thread_height(nt, coord, thread: dict):
    """V-thread as a height field along Z: triangle wave of the pitch, masked to the threaded length."""
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coord.outputs["Object"], sep.inputs[0])
    z = sep.outputs["Z"]
    pitch = thread["pitch_mm"] * 0.001
    saw = _math(nt, "FRACT", _math(nt, "DIVIDE", z, pitch))
    tri = _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", saw, 0.5))          # 0 .. 0.5
    inside = _math(nt, "MULTIPLY",
                   _math(nt, "GREATER_THAN", z, thread["z_from_mm"] * 0.001),
                   _math(nt, "LESS_THAN", z, thread["z_to_mm"] * 0.001))
    return _math(nt, "MULTIPLY", tri, inside)


def make_material(slot: str, name: str | None = None, thread: dict | None = None) -> bpy.types.Material:
    color, metal, rough, wear, cast, bevel_r = PALETTE[slot]
    worn = WORN_METAL
    if slot in PAINTED:  # neutral bake: grey paint, chipped edges slightly lighter
        color = (NEUTRAL_LEVEL,) * 3
        worn = (min(NEUTRAL_LEVEL + 0.08, 1.0),) * 3
    mat = bpy.data.materials.new(name or f"src_{slot}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    L = nt.links

    coord = nt.nodes.new("ShaderNodeTexCoord")
    # breakup noise (object space, ~3 cm features) and fine cast noise (~2 mm)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 30.0
    noise.inputs["Detail"].default_value = 6.0
    L.new(coord.outputs["Object"], noise.inputs["Vector"])
    fine = nt.nodes.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value = 900.0
    fine.inputs["Detail"].default_value = 3.0
    L.new(coord.outputs["Object"], fine.inputs["Vector"])

    # curvature edge mask: 1 - dot(rounded normal, true normal)
    bevel = nt.nodes.new("ShaderNodeBevel")
    bevel.samples = 8
    bevel.inputs["Radius"].default_value = bevel_r
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    dot = nt.nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    L.new(bevel.outputs["Normal"], dot.inputs[0])
    L.new(geo.outputs["Normal"], dot.inputs[1])
    edge = _math(nt, "SUBTRACT", 1.0, dot.outputs["Value"])
    edge = _math(nt, "MULTIPLY", edge, 9.0)
    breakup = _math(nt, "MULTIPLY", noise.outputs["Fac"], 1.6)
    wear_mask = nt.nodes.new("ShaderNodeMapRange")
    wear_mask.interpolation_type = "SMOOTHSTEP"
    wear_mask.inputs["From Min"].default_value = 0.35
    wear_mask.inputs["From Max"].default_value = 0.9
    L.new(_math(nt, "MULTIPLY", edge, breakup), wear_mask.inputs["Value"])
    wear_fac = _math(nt, "MULTIPLY", wear_mask.outputs["Result"], wear)

    # local AO -> cavity dirt (local only: other objects never darken the bake)
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.only_local = True
    ao.inputs["Distance"].default_value = 0.03
    dirt = _math(nt, "SUBTRACT", 1.0, ao.outputs["AO"])
    darken = _math(nt, "SUBTRACT", 1.0, _math(nt, "MULTIPLY", dirt, 0.45))
    tint = _math(nt, "ADD", 0.93, _math(nt, "MULTIPLY", noise.outputs["Fac"], 0.14))  # +-7 % colour breakup

    base = _mix_rgb(nt, wear_fac, color, worn)
    shade = nt.nodes.new("ShaderNodeMix")
    shade.data_type, shade.blend_type = "RGBA", "MULTIPLY"
    shade.inputs["Factor"].default_value = 1.0
    L.new(base, _socket(shade, "A", "RGBA"))
    comb = nt.nodes.new("ShaderNodeCombineColor")
    f = _math(nt, "MULTIPLY", darken, tint)
    for i in range(3):
        L.new(f, comb.inputs[i])
    L.new(comb.outputs[0], _socket(shade, "B", "RGBA"))
    base_out = _socket(shade, "Result", "RGBA", outputs=True)

    rough_var = _math(nt, "ADD", rough - 0.08, _math(nt, "MULTIPLY", noise.outputs["Fac"], 0.16))
    rough_out = _mix_float(nt, wear_fac, rough_var, 0.32)
    metal_out = _mix_float(nt, wear_fac, metal, 1.0) if wear > 0 else _math(nt, "ADD", metal, 0.0)
    rough_out = _math(nt, "ADD", rough_out, 0.0, clamp=True)

    # normal: rounded edges (bevel) + fine cast pitting (+ thread if any)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35 if cast else 0.0
    bump.inputs["Distance"].default_value = 0.0004
    L.new(fine.outputs["Fac"], bump.inputs["Height"])
    L.new(bevel.outputs["Normal"], bump.inputs["Normal"])
    if thread:
        tb = nt.nodes.new("ShaderNodeBump")
        tb.inputs["Strength"].default_value = 1.0
        tb.inputs["Distance"].default_value = thread["depth_mm"] * 0.002  # height 0..0.5 -> depth
        L.new(_thread_height(nt, coord, thread), tb.inputs["Height"])
        L.new(bump.outputs["Normal"], tb.inputs["Normal"])
        bump = tb

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "BSDF"
    L.new(base_out, bsdf.inputs["Base Color"])
    L.new(rough_out, bsdf.inputs["Roughness"])
    L.new(metal_out, bsdf.inputs["Metallic"])
    L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.name = "EMIT"
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.name = "OUT"
    L.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    img = nt.nodes.new("ShaderNodeTexImage")  # bake target (unconnected, active)
    img.name = "BAKE_IMG"
    nt.nodes.active = img
    # remember the three bake channels on reroutes so bake modes can find them
    for key, sock in (("BASE", base_out), ("ROUGH", rough_out), ("METAL", metal_out)):
        r = nt.nodes.new("NodeReroute")
        r.name = key
        L.new(sock, r.inputs[0])
    return mat


def _band(nt, x, lo: float, hi: float):
    """1 where lo <= x <= hi."""
    return _math(nt, "MULTIPLY", _math(nt, "GREATER_THAN", x, lo), _math(nt, "LESS_THAN", x, hi))


def _near_int(nt, x, half_width: float):
    """1 where x is within half_width of an integer (tick marks)."""
    f = _math(nt, "FRACT", x)
    return _math(nt, "MAXIMUM", _math(nt, "LESS_THAN", f, half_width), _math(nt, "GREATER_THAN", f, 1 - half_width))


def make_dial_material(name: str, dial: dict) -> bpy.types.Material:
    """Gauge dial: white face, 270 deg scale with 50 minor / 10 major ticks, arc and red zone.

    dial = {"center_mm": [x, y, z], "radius_mm": r}; the dial lies in the XZ plane facing -Y.
    """
    mat = make_material("gauge_dial", name)
    nt, L = mat.node_tree, mat.node_tree.links
    coord = next(n for n in nt.nodes if n.type == "TEX_COORD")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    L.new(coord.outputs["Object"], sep.inputs[0])
    cx, _, cz = (c * 0.001 for c in dial["center_mm"])
    R = dial["radius_mm"] * 0.001
    dx = _math(nt, "SUBTRACT", sep.outputs["X"], cx)
    dz = _math(nt, "SUBTRACT", sep.outputs["Z"], cz)
    r = _math(nt, "DIVIDE", _math(nt, "SQRT", _math(nt, "ADD", _math(nt, "MULTIPLY", dx, dx),
                                                    _math(nt, "MULTIPLY", dz, dz))), R)
    ang = _math(nt, "ARCTAN2", dx, dz)                    # 0 at 12 o'clock, clockwise positive
    t = _math(nt, "DIVIDE", _math(nt, "ADD", ang, 2.3562), 4.7124)   # 0..1 over the 270 deg scale
    in_scale = _band(nt, t, 0.0, 1.0)
    minor = _math(nt, "MULTIPLY", _near_int(nt, _math(nt, "MULTIPLY", t, 50), 0.10), _band(nt, r, 0.80, 0.90))
    major = _math(nt, "MULTIPLY", _near_int(nt, _math(nt, "MULTIPLY", t, 10), 0.03), _band(nt, r, 0.70, 0.90))
    arc = _band(nt, r, 0.895, 0.912)
    black = _math(nt, "MULTIPLY", _math(nt, "MAXIMUM", _math(nt, "MAXIMUM", minor, major), arc), in_scale)
    black = _math(nt, "MAXIMUM", black, _band(nt, r, 0.0, 0.06))       # centre pin
    red = _math(nt, "MULTIPLY", _math(nt, "MULTIPLY", _band(nt, t, 0.8, 1.0), _band(nt, r, 0.84, 0.895)),
                _math(nt, "SUBTRACT", 1.0, black))
    base = nt.nodes["BASE"].inputs[0].links[0].from_socket
    with_ticks = _mix_rgb(nt, black, base, (0.01, 0.01, 0.01))
    with_red = _mix_rgb(nt, red, with_ticks, (0.55, 0.02, 0.015))
    L.new(with_red, nt.nodes["BSDF"].inputs["Base Color"])
    L.new(with_red, nt.nodes["BASE"].inputs[0])
    return mat


def make_glass_material(name: str) -> bpy.types.Material:
    """Clear window glass (exported as its own alpha-blended glTF material, not baked)."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.9, 0.95, 1.0, 1.0)
    b.inputs["Roughness"].default_value = 0.03
    b.inputs["Alpha"].default_value = 0.07
    for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
        if hasattr(mat, attr):
            try:
                setattr(mat, attr, val)
            except TypeError:
                pass
    return mat


def set_bake_mode(mat: bpy.types.Material, mode: str) -> None:
    """mode: 'bsdf' (normal shading) or 'BASE' / 'ROUGH' / 'METAL' (emit that channel)."""
    nt = mat.node_tree
    out, emit = nt.nodes["OUT"], nt.nodes["EMIT"]
    if mode == "bsdf":
        nt.links.new(nt.nodes["BSDF"].outputs["BSDF"], out.inputs["Surface"])
        return
    nt.links.new(nt.nodes[mode].outputs[0], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
