# TAKWEEN 3D asset library

Real-time equipment models for the digital twin. Every file here is **generated**
(CAD script -> Blender script) and can be replaced by a hand-modelled asset as long
as it follows the contract below.

## Files

| file | content |
|---|---|
| `<asset>.glb` | LOD0, Y-up, embedded textures (baseColor, ORM, normal) |
| `<asset>_lod1.glb` | LOD1, ~30 % of the LOD0 triangles, same node names, same textures |
| `previews/<asset>_34.png` | Cycles studio render, 3/4 view, 1600 px |
| `previews/<asset>_detail.png` | close-up |

Naming: `<type>_<subtype?>_nps<size>` with `.` -> `p` (e.g. `gate_valve_nps6`, `gate_valve_nps2p5`).

## Contract (what the viewer relies on)

* **Units: metres.** glTF axes: **+Y up**, flow axis = **+X** (inlet at -X, outlet at +X for inline items).
* **Root node** = asset name, at the body centre on the pipe centreline (origin of the piping run).
  Its `extras.takween` holds a JSON string with: `type`, `subtype`, `nps`, `rating`,
  `face_to_face_mm`, `state_modelled`, `animation`, `ports` (positions/directions in glTF axes).
* **Ports**: empty nodes `port_in`, `port_out`, `port_branch` (tees), `port_suction`,
  `port_discharge` (pumps), placed at the flange face / nozzle centre.
  Their **local +Y (glTF) points outwards**, away from the asset (Blender: local +Z).
* **Sub-objects** are named meshes, children of the root: `body`, `bonnet`, `yoke`, `stem`,
  `handwheel`, `yoke_nut`, `bolting_flanges`, `bolting_bonnet`, ... (pumps: `casing`, `impeller`,
  `motor`, `baseplate`, ...).
* **Animated parts** have their node origin on their axis and `extras.anim_axis` (glTF axes):
  valves: `handwheel` + `yoke_nut` rotate about it, `stem` translates (stroke in `extras.takween.animation`);
  pumps: `impeller` rotates.
* **Textures**: ONE baked atlas per asset, 1K (2K for pumps): `baseColor` (sRGB), `ORM`
  (R occlusion, G roughness, B metallic), `normal` (tangent space, glTF convention).
* **Materials = paint zones (recolourable).** Every material of an asset uses the same atlas.
  Painted parts are baked **neutral grey** (AO, edge wear, variation only); their colour is the
  material's `baseColorFactor`. Unpainted parts (machined steel, bolting, bronze, rubber) are in
  the material `bare` (factor 1, colour baked). Own (non-atlas) materials: `glass` (alpha blend)
  and printed parts (`dial`, `display`) with their own texture.

  | material | used for | default paint |
  |---|---|---|
  | `paint_body` | valve bodies, bonnets, yokes, covers | mid grey (cast_valve_grey) |
  | `paint_handwheel` | handwheels | RAL 3000 flame red |
  | `paint_pump` / `paint_motor` | pump casing + bearing frame / motor | RAL 5015 sky blue |
  | `paint_guard` | coupling guards | RAL 1003 signal yellow |
  | `paint_baseplate` | baseplates, pedestals | dark grey |
  | `paint_housing` | instrument housings | RAL 7035 light grey |
  | `paint_pipe` | pipes, fittings, flanges | RAL 7001 silver grey |
  | `paint_marker` | off-page marker plates | RAL 1003 signal yellow |
  | `bare` | steel, stainless, bronze, bolting, rubber | baked colour |

  `extras.takween.paint_zones` lists every zone with its `slot`, `base_color_factor` and the
  linear paint colour; `neutral_level` (0.92) is the grey the paint was baked at, so
  `factor = paint_linear / neutral_level`.

  **Recolouring at runtime** (three.js): a zone for the whole asset →
  `material.color.setRGB(r, g, b)` on that zone's material (linear values, as in glTF).
  One part only (valve closed = red, selection, heatmap) → clone the material of that mesh first:
  `mesh.material = mesh.material.clone(); mesh.material.color.set(...)`. Each mesh also has
  `extras.zone` and `extras.material_slot`.
* **Flanged joints**: inline valves include the studs and both nuts of each end joint
  (mating ASME B16.5 WN flange + 3.2 mm gasket assumed). The pipe side therefore only adds
  a weld-neck flange + gasket, no bolts.
* **Budgets**: valves 10-25 k triangles, pumps 20-60 k (LOD0).

## Material slots

| slot | look |
|---|---|
| `cast_valve_grey` | mid-grey painted cast steel, fine casting texture, edge wear |
| `paint_ral3000` | RAL 3000 flame red (handwheels) |
| `paint_ral5015` | RAL 5015 sky blue (pumps, motors) |
| `paint_dark_grey` | dark grey (baseplates) |
| `steel_machined` | bare machined steel (stems, shafts, nuts) |
| `steel_bolting` | studs and nuts |
| `rubber_black` | gaskets |
| `paint_safety_yellow`, `paint_light_grey`, `paint_pipe`, `paint_black` | guards & markers, instrument housings, piping, pointers |
| `steel_stainless`, `bronze_cast` | instrument bodies, impellers |
| `gauge_dial`, `lcd_screen` | printed: own vector-generated texture (`simulation/cad/src/takween_cad/printed.py`) |

Procedural recipes: `simulation/blender/materials.py` (baked, never exported as nodes).

## Asset list (so far)

Valves: `gate_valve_nps6`, `check_valve_nps6` · Pumps: `centrifugal_pump_nps6` (origin on the floor) ·
Instruments: `pressure_gauge`, `pressure_transmitter` (origin = process connection) ·
Piping: `pipe_nps6` (1 m unit length), `elbow_90_nps6` (origin = leg intersection),
`tee_nps6`, `reducer_nps6x5` (`ports_nps` in extras), `flange_pair_nps6`, `flange_wn_nps6`
(pipe-side mate for valves/pumps), `inlet_outlet_nps6` (off-page end, blank marker plate for a tag).
Equipment: `generic_equipment` (fallback for unclassified "general" symbols; origin floor/skid centre;
no fixed nozzles - `port_anchor_px/nx/py/ny/top` are face anchors to route pipes to; uniform scaling
safe, non-uniform up to about +-50 %), `vertical_tank` (4 legs; ports `port_inlet`, `port_outlet`,
`port_vent`, `port_level_low/high`), `horizontal_tank` (2 saddles; adds `port_drain`).

Valve family (Batch 4, built on the gate-valve code in `cad/src/takween_cad/valve_family.py`):
`globe_valve_nps6` (B16.10), `ball_valve_nps6` (short pattern, worm gear operator + indicator),
`butterfly_valve_nps6` (wafer, API 609; includes the through studs for both mating flanges;
`disc` rotates), `control_valve_nps6` (ISA-75.08.01 F2F, diaphragm actuator + positioner;
`actuator_stem` translates), `psv_nps3x4` (API 526 angle body: `port_in` NPS 3 down, `port_out`
NPS 4 side), `unknown_valve_nps6` (neutral fallback, dark handwheel).

Batch 5: `vessel_drum` (horizontal process drum, aluminium-clad insulation, water boot,
ports `port_inlet`, `port_vapour_out`, `port_outlet`, `port_psv`, `port_drain`, `port_level_low/high`),
`column` (12 m tower on a skirt; `port_feed`, `port_reflux`, `port_reboiler_return`, `port_overhead`,
`port_bottoms`, `port_level_low/high`; 2 manways, ring platforms, caged ladder, top platform),
`heat_exchanger` (shell-and-tube, BEM-style; `port_shell_in/out`, `port_tube_in/out`),
`basket_strainer_nps6` (inline), `flow_meter_nps6` (magnetic, ISO 13359 F2F, LCD "125.4 m3/h").

Batch 6: `pd_pump_nps4` (triplex plunger pump package; `port_suction` NPS 4, `port_discharge`
NPS 3, both facing -Y; 2K atlas), `compressor_centrifugal` (horizontally split casing, upward
`port_suction` NPS 12 / `port_discharge` NPS 10, gearbox, motor, lube-oil console; `shafts` rotate).

## Access rule (ladders and platforms)

Ladders, cages and platforms keep at least 100 mm from every nozzle (incl. its flange bolting)
and manway; the CAD build measures the real B-rep distances and fails otherwise (see each
asset's `dimension_check.txt`, rows "... clear of ..."). Top landings are placed so the top
nozzles stay within reach (gap <= 400 mm). Ladder cages are U hoops fixed to both side rails
(checked: every hoop touches both rails; in plan the hoop encloses the ladder centreline and
the climbing space), tied by 5 vertical straps and left open at every landing.

## Port roles (`port_roles.json`)

Maps graph port roles (`suction, discharge, in, out, branch, tap, inlet, outlet, vent, drain,
anchor`) to each asset's GLB port names, in order of preference, plus every port's position,
outward direction (glTF axes) and NPS. Viewer rule: take the first free port listed for the
edge's role; if none, take the free port whose direction best matches the edge.
Regenerate after adding assets: `python simulation/blender/scripts/make_port_roles.py`.

## Tag plates

Equipment carries a blank stainless `tag_plate` mesh with its own material `tag_plate`
(texture `tag_plate.png`, planar front projection, faces -Y). The viewer can replace that
material's map with a canvas texture holding the real tag (e.g. `ACW-PU-211A`).

## Regenerate an asset

```powershell
# 1. CAD (dimensions from simulation/data/asme_sizes.json; prints a dimension check)
simulation\.venv-cad\Scripts\python.exe simulation\cad\build_cad.py gate_valve --nps 6
# 2. Blender finish: clean, UV atlas, bake, ports, LOD1, GLB, previews
blender -b --factory-startup -P simulation\blender\build_assets.py -- --asset gate_valve_nps6
```

CAD output (`simulation/cad/out/<asset>/`): `<asset>.step` (exact master, named parts),
one real-time `.stl` per part, `parts.json` (materials, pivots, ports, metadata),
`dimension_check.txt`.

## Replacing a file by hand

Keep: root name, metres + Y-up, port empties and their orientation, sub-object names used by
animations, `extras.takween` (copy it from the generated file). Anything else is free.
