# Asset pipeline

Rerunnable generators for the model, textures, animations, sounds wiring and generated Java constants of this mob
(scaffolded by `minecraft-forge pipeline`; the files are yours). Never hand-edit their output: change the generator
and rerun. Nothing in this folder ships in the mod JAR.

`mob/` starts as a blockout skeleton (a body and a head, placeholder clips, every convention in the docstrings), not a
design: build the mob from the brief and the owner's references. `minecraft-forge pipeline ... --example [mossback|wisp]`
writes a complete worked creature instead, for reading how the API is used: mossback has smooth surfaces, horns, fur and moss
cards and a painted texture; wisp is a voxel sculpt with hard-banded colours.

```
python -I asset-pipeline/build_assets.py check
python -I asset-pipeline/build_assets.py all --validate
python -I asset-pipeline/build_assets.py <rig|model|texture|anim|sheets|sprites|sounds> [--validate]
python -I asset-pipeline/build_assets.py stale     # which outputs predate a change to their inputs (exit 1 when any)
python -I asset-pipeline/build_assets.py shots     # contact sheets of the last client run, one per scene
```

Blockbench round trip: open `media/<mob>.bbmodel` in Blockbench (or through the blockbench-live MCP), review, paint,
move or add cubes, save, then `bbimport` and `all --validate`. Groups must stay the rig's bones with its pivots;
`texture` keeps a media file that was saved in Blockbench instead of overwriting it; `extra_textures()` overlays are not
regenerated from an edit.

The first run creates `asset-pipeline/.venv` (numpy, pillow) with uv, or with venv + pip, and re-executes inside it.

| You edit | Command | Writes |
|---|---|---|
| `mob/rig.py` bones, procedural bones, swap groups, springs | `rig` | `gen/<Mob>Rig.java`, `build/rig_manifest.json` |
| `mob/model.py` parts per bone: `lib/boxes.py` surfaces, horns, boxes and cards, `lib/sdf.py` voxel shapes | `model` | `geo/entity/<mob>.geo.json`, `build/<mob>_faces.json` |
| `mob/paint.py` one function per material, `palette.json` | `texture` | `textures/entity/<mob>.png`, `_glowmask.png`, `_uvtest.png`, `media/<mob>.bbmodel` |
| `media/<mob>.bbmodel` edited and saved in Blockbench | `bbimport [FILE]` (`bbimport drop` undoes it) | `mob/edited/<mob>.bbmodel`: from then on `model` and `texture` build from it instead of `mob/model.py` and `mob/paint.py` |
| `mob/clips.py` one function per clip | `anim` (`anim sheet` for contact sheets) | `animations/entity/<mob>.animation.json`, `gen/<Mob>Clips.java` |
| `mob/look.py` views, the look checklist, `REFERENCES` crops | `sheets` | `media/look/*.png`, `media/look/CHECKLIST.md`, `compare_<view>.png` (reference left, render right) |
| `mob/sprites.py` item, particle, block and GUI art drawn with `lib/pixel.py` | `sprites` | `textures/<path>.png`, item models |
| `mob/sounds.py` events; OGG files in `assets/<mod>/sounds/<mob>/` | `sounds` | `sounds.json`, subtitles, `gen/<Mob>Sounds.java` |
| `mob/world.py` structure templates, worldgen data, natural spawns (not part of `all`: opt in) | `world` | `data/<mod>/structure/*.nbt`, `worldgen/structure*`, biome and structure tags, biome modifier |
| layer textures (`<mob>_glowmask.png`, overlays) | `cubes` (in `all`) | `gen/<Mob>Cubes.java`: the cubes each selective pass redraws (kit `CubePasses`) |
| `mob/sfx.py` recipes from `lib/sfxsynth.py` | `sfx` | synthesised takes in `audio/export/sfx/` (then `audio export`) |
| `audio/export/<voice\|sfx\|music>/` staged takes, `mob/sounds.py` `CUTS` | `audio export [DIR]`, `audio --validate` | levelled mono OGGs in `assets/<mod>/sounds/<mob>/` (onset cut, length cap, split per `CUTS`); silent, clipping, copied and 10 dB-too-quiet files fail |
| `mob/commands.py` (optional) | your own commands | `COMMANDS` adds modules from `mob/`; `ALL_ORDER` puts them into `all` |
| - | `springs [scene] [log=FILE ...]` | `spring_gains.json` from the client trace, mean of several logs, sensitivity pooled over the bone's last runs (`spring_history.json`; then `rig`); `--validate` only reads |
| `mob/rig.py` `POSE_*` (optional) | `posecheck` (in `all`) | `build/posecheck.json`: one body group buried in another on sampled clip frames; `--validate` fails over the allowance |
| `mob/rig.py` `JOINT_GAP`, `JOINT_FREE` (optional) | `jointcheck` (in `all`) | `build/jointcheck.json`: a part that leaves the part it hangs on, on sampled clip frames and at the springs' clamps, in px |
| `mob/rig.py` `COVERS` (optional) | `covercheck` (in `all`) | `build/covercheck.json`: covered parts poking through the cloth over them, at rest and at the springs' clamps |
| - | `shots [RUN]` | `<run>/sheets/<scene>.png` and a centre crop from the client run's screenshots |
| - | `stale` | every generator whose inputs changed since it last ran |
| `../docs/VALIDATION.md` | `release` | `../mod/<jar>`, `../mod/MANIFEST.json` from the verified receipt |
| `../PLAN.md` | `plan status ID STATE "evidence"`, `plan reprove [check]` | the plan's Status and Evidence cells |

`lib/` is the machinery (model parts, voxeliser, painter and brushes, renderer, animation toolkit, IK, pixel-art helpers, NBT writer); `mob/` is this mob.
A second mob shares this `lib/`: `minecraft-forge pipeline PROJECT --mob NAME --add` puts it in `mobs/NAME/`
(`--dir DIR` picks another pipeline folder instead of `asset-pipeline` beside the project). `--layout mobs` gives the
first mob the same kind of folder (`mobs/<first>/`, `build/<first>/`, `media/<first>/`); on an existing pipeline it
moves the first mob there.

## Order that avoids rework

1. Write `mob/look.py` CHECKLIST from the brief, in the owner's words, before modelling.
2. Rig and a blockout model with flat materials. `all --validate`, then prove orientation and scale in a client:
   `minecraft-forge kit PROJECT geomob --mob <mob>`, `minecraft-forge devshots PROJECT`, start the run with
   `-Dmcforge.uvtest=true` once and look at the `turntable` and `uv` shots.
3. The riskiest mechanic next (a chain, a transformation, a ranged attack): one working slice in a real client
   before final art.
4. Final shapes, then paint, then clips; `sheets` and `anim sheet` after every change, the client run per stage.
5. Springs: trace, `springs`, `rig`, rebuild, repeat until `springs --validate` passes.
6. Sounds: `sfx`, `audio export`, then `sounds --validate` (runs the toolkit's `audio-check`); replace takes later.
7. After a palette or material change run `stale`; one round per change is `all --validate` plus one client run and `shots`.

## Modelling methods

`lib/boxes.py` returns lists of parts to add up in `mob/model.py`; the table at its top says which part wants which function.

| Function | Makes |
|---|---|
| `loft` | a smooth surface of trimmed plates around a line of rings: torso, limb, neck, skull |
| `horn` | a curved, tapering spike with mitred joints |
| `box`, `limb`, `chain` | turned boxes: single, joint to joint, one per bone of a chain |
| `shell` | a grown copy of a box or a loft: armour, cuffs, clothing, a coat |
| `card`, `fringe`, `tufts`, `panel` | cut-out planes: single, rows along an edge, rooted over a loft, any outline |
| `blade` | one flat strip bent along a line: a feather, a strand, a ribbon |
| `mirror`, `curve` | the right side of `_l` parts; a smooth line through points |

`Part(kind="blob", shape=...)` voxelises an implicit shape: every slope comes out in steps, so use it where that look is wanted.
`lib/brushes.py` paints the surfaces and cuts the cards (`fur`, `hide`, `scales`, `metal`, `bone`, `bark`, `stone`, `cloth`, `membrane`,
`ragged`, `blades`, `holes`). `minecraft-forge guide modelling` has the reasoning.

## Oriented parts

`Part(..., frame=Frame(pivot, rotation))` (`from lib.modeltools import Frame, Part`) builds a part in its own unrotated
frame and writes every cube it makes with that cube `pivot` and `rotation`, so a tilted limb, tail, ear, horn or plate
keeps clean steps along its own axis and costs what an upright one costs. `Frame.along(a, b, axis="-y")` is the frame
pivoting at `a` whose local axis runs toward `b`; author the shape straight from `a` to `frame.local(b)`.
`frame.mirror()` is the other side (`both()` in `mob/model.py` mirrors it with the shape).

- Everything a framed part is authored with (shape, `normal_shape`, `lo`/`hi`, `hide` face names) is local to it.
  Frame coordinates are model coordinates turned about the pivot (`f.local(pivot) == pivot`), not offsets from it:
  author shapes and boxes where the part sits, near the pivot, converting model points with `f.local(p)`; a shape
  centred on the origin lands far from its bone.
  The painter still hands materials model-space P and N, and AO sees the part where it is drawn.
- The frame is static rest geometry inside the bone; bone rest rotation and animation apply on top. On a bone whose
  chain has a rest rotation a framed part needs `local=True` (its frame is then relative to the bone's unrotated
  frame); `model` refuses it otherwise.
- Angles that are all multiples of 90 degrees are emitted as plain axis-aligned cubes.
- `model-check` compares cubes of one rotation frame only. The voxeliser compares faces across frames itself (a
  rotation about x keeps the east and west faces world-aligned) and grows the smaller cube by hundredths of a pixel; `model
  --validate` fails on a pair that is still in one plane after that (`frame_clashes` in `build/<mob>_report.json`).

## Paint helpers

On `lib.painter.Ctx`, all decided in 3D and deterministic: `ramp(name, ..., shift=steps)` moves texels by whole ramp
steps; `cavity(strength)` (deepest occlusion, creases) and `edge_wear(radius, amount, seed)` (convex edges, box
edges) are masks for that shift; `bands(direction, period, width, offset)` trims and panel lines;
`cells(scale, seed)` returns (cell id, border distance) for scales, plates and cracks; `stamp(rows, center, normal,
size)` projects a text-row bitmap and returns a mask per character; `curvature()`; `positions("local")` and
`normals("local")` give the part's own frame, for patterns that must follow an oriented part.

`painter.contexts(geo)` builds every face's Ctx once per process (normals and AO are the slow part).
`painter.paint(geo, bones=None, ramps=None)` paints only the cubes on `bones` (the rest stays transparent) and
replaces palette ramps by name (tone variants); `painter.paint_layer(geo, fn)` builds another RGBA layer on the same
UVs (overlays, labPBR maps) from `fn(cube dict, ctx) -> (h, w, 4) or None`. Optional hooks: `mob/paint.py`
`extra_textures(geo, name, base, glow) -> {file stem: RGBA}` (written by `texture`) and `validate_extra() -> [errors]`
(`texture --validate`); `mob/model.py` `validate_extra() -> [errors]` (`model --validate`).

## Conventions

Blockbench pixels, y up, front is -Z, +X is the model's own right side; `_l` bones at negative x. Geometry and
animation JSON are written in Bedrock layout (rotation `[-rx, -ry, rz]`, pivot and position `[-x, y, z]`, cube origin
`[-x1, y0, z0]`); GeckoLib undoes it at load time. Bone and cube rotations turn about their pivot as Rz Ry Rx
(GeckoLib 4.9.3 `RenderUtil.rotateMatrixAroundCube`; see `lib/voxel.py` `Frame`). Per-face UV direction lives in `lib/voxel.py` `FACE_AXES`.
`minecraft-forge guide entities` and `guide api` hold the measured facts behind these.
