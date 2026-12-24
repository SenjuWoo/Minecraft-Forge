# Modelling and painting a GeckoLib mob

For `mob/model.py` and `mob/paint.py` of a `pipeline` project. The build order and commands are in `guide mobs`.

**The design is yours: shapes, construction, style, detail, colour.** This page holds what the engine draws, what the helpers emit,
and traps that cost earlier builders time. It recommends no construction for any body part and no look. Work from the brief, the
references and your own judgement of the render; where you know better than a line here, do that. `mob/` is plain Python and
yours, so a shape no helper makes is a function you write.

One part at a time, `guide modelling SECTION`: `draws`, `helpers`, `joints`, `faces`, `layers`, `texture`, `brushes`, `reference`, `glow`, `engine`.

## What the engine draws

- Cubes of any size, each turned freely on all three axes about its own pivot, in any number, down to zero thickness; a texture
  of any resolution with its own UV rectangle per face; alpha cut-outs, translucency and glow.
- Not only cubes. A bone in the geometry file may carry a Bedrock `poly_mesh`: GeckoLib 4.9.3 parses it (`Bone.polyMesh()`) and its
  default baker drops it. The renderer draws whatever quads the baked model holds, and a `GeoQuad` takes any four vertices with
  their own UVs. `BakedModelFactory.register(MOD_ID, factory)` swaps the baker for your namespace, so a factory that turns
  `poly_mesh` into quads gives real meshes on the same bones, clips and springs. The normal is one per quad; smooth shading needs an
  override of `GeoRenderer.createVerticesOfQuad`. Read from the 4.9.3 classes; this toolkit has not built it yet: the
  pipeline, its checks and `bbimport` handle cubes, so a mesh needs its own export, UVs and paint.
- A render layer can draw any geometry on a bone through a `VertexConsumer`, with or without GeckoLib's model format.

## Helpers

An inventory of what each function emits and what its construction looks like up close. It is not a mapping from body parts to
functions, and none is the default. Mix them, change them, or use none.

| Function (`lib/boxes.py` unless noted) | Emits | What shows of the construction |
|---|---|---|
| `box`, `limb`, `chain`, `shell` | turned boxes: one, joint to joint, one per segment, a grown copy | flat sides, square corners |
| `loft`, `horn` | a tube along a line: one flat trimmed plate per side and segment | facets, straight ring edges and seams between plates; it reads as slabs or a barrel |
| `Part(kind="blob")` with `lib/sdf.py` | an implicit shape cut into upright boxes on a grid of `cell` px | steps on every slope, at any cell size |
| `card`, `fringe`, `tufts`, `blade`, `panel` | cut-out planes: one, rows along an edge, one per `loft` plate, a strip along a line, any outline | no thickness from the side |
| `modeltools.surface_plates` | plates laid on the front of an implicit shape | flat pieces with straight edges |
| `mirror`, `curve` | the other side of `_l` parts, points along a smooth line | - |

`build_assets.py helpers [WORD]` prints every modelling, paint, clip and IK function with its signature (most take
`name, bone, mat` first). Thin tapering plates show texel steps on their trimmed outline: a higher `tpp` on that part smooths them.

**Judge the render, not the method.** When a view shows how the model was put together (steps, slabs, seams, tubes, stacked
boxes) before it shows the creature, and the brief did not ask for that look, the construction is wrong for that part, whichever
function made it. Change the construction; finer settings of the same one keep the same look.

## Joints

- Overlap parts at joints: the child's shape starts inside the parent's, so a bend opens no gap. `limb(..., over=)` runs a box
  past both joints. `jointcheck` prints any gap in pixels, over all clips and spring clamps.
- Give swap variants their own bones and a small stagger; keep a cuff, strap or sole on its own box so it never fights the limb.
- A part at a fixed angle inside a bone takes a frame (`Part(frame=Frame.along(a, b, axis))`; the functions above do it for
  you). A bone whose own rest pose is tilted takes a rest rotation in `mob/rig.py` (fourth element), and its parts
  `local=True`.
- Frame coordinates are model coordinates turned about the pivot (`f.local(pivot) == pivot`), not offsets from it: author framed
  shapes near the pivot and convert model points with `f.local(p)`.
- GeckoLib turns a cube about its pivot as Rz Ry Rx; JSON rotation is `[-rx, -ry, rz]`, pivot `[-x, y, z]`. The writer does it.

## Faces, expressions, plates

- Expressions can be swap variants (one bone each) plus a procedural blink, or anything else the design needs.
- Every variant is in the geometry, so the model must hide all but one each frame: the geomob kit does it from
  `<Mob>Rig.SWAP_GROUPS`, and `variant(entity, group)` picks the shown member. Offline sheets hide variants too.
- A thin feature on a surface (an eye, a mouth, a decal) flickers or vanishes when another part passes through it: keep it just proud
  of the surface. `model --validate` fails an unturned box thinner than 0.5 px that another
  bone's cube passes through (it does not see zero-thickness cards). A thin part rooted in its host on purpose, a fin or an ear, goes
  into `PLATE_JOINTS` in `mob/model.py`.

## Layers: cloth, shells, fluid, glass

- A soft or translucent layer is a separate geometry with the main bone names (`Part(geo="shell")`), drawn by a layer that
  copies bone state (`kit PROJECT layer`).
- Leave out shell faces buried in the body or another shell, and draw translucent shells with back-face culling so overlaps
  do not double up.
- Light that defines the character (an underglow, a rim) goes into the glow mask, scaled by a synced value; world light cannot
  guarantee it. labPBR `_n` and `_s` maps cost nothing without shaders.

## Texture

- Colours come from the ramps in `palette.json`, dark to light, any number of ramps and steps; `ctx.flat` and plain RGB arrays work too.
- `"strict": false` (the skeleton's setting) blends between the steps. `"strict": true` keeps every texel on an exact palette
  colour, in whole steps, and `texture --validate` then fails stray colours.
- `tpp` is texels per pixel, free per part; the game takes any texture size.
- Paint is computed in 3D: a material knows each texel's rest position (`ctx.P`), smooth normal (`ctx.N`), occlusion and light. A marking
  is a condition on position, so it lands on every face and survives remodelling. On a tilted part
  `ctx.positions("local")` follows the limb.
- Whatever a material paints last lies on top: a highlight painted after a strap hides the strap on the lit side only.
  `texture --validate` compares `NAME_l` with `NAME_r`: an error under a strict palette, a note under a blended one. `mob/look.py`
  `ASYMMETRIC` lists deliberate differences.
- Parts that turn at runtime (chain segments, anything a solver poses) are shaded around their own axis only: a baked top light
  shows a band at every joint once they rotate.

## Brushes

`lib/brushes.py` returns surfaces to layer, retune, rewrite or ignore: `fur`, `hide`, `scales`, `metal`, `bone`, `bark`, `stone`,
`cloth`, `membrane`; cut-outs `ragged`, `blades`, `holes`, `cut`; and the fields they are made of, `strands`, `patches`, `rim`,
`shade`, `mix`.

```python
def material(ctx):
    rgb = B.shade(ctx, "ramp_a", B.patches(ctx, 4) - 0.5)
    return B.mix(rgb, B.shade(ctx, "ramp_b"), ctx.P[..., 1] > 14)          # a second ramp above y = 14
```

On `Ctx` itself: `ramp(name, light, shift=, smooth=)`, `bands` (trims, rings), `cells` (scales, plates, cracks), `stamp` (a
text-row bitmap projected around a 3D point: runes, eyes, buttons), `cavity`, `edge_wear`, `specular`, `noise`.
A stamp is crisp at one texel per bitmap pixel on a flat aligned face; give it two on a curved one.
`painter.paint(geo, bones=, ramps=)` paints a tone variant and `painter.paint_layer(geo, fn)` an overlay on the same UVs.

## Matching a reference

- Ramps can be measured from the picture: `palette.ramp_from_image(ref, boxes, keep=hsv_filter(...))`, with generous boxes and
  a filter that drops the background. `method="bands"` reproduces a cel-shaded artist's own flat bands and shadow hues.
- Write each line feature as topology in the checklist: start, end, and what does NOT exist ("strap: plate top corner ->
  neck", "NO line from the plate's outer edge"). A prose row let an invented strap survive two reviews.
- Add reference crops (`REFERENCES` in `mob/look.py`: view, file, box); `sheets` writes `media/look/compare_<view>.png`,
  reference left, render right. Compare those, not renders alone.
- Name the weakest thing in your own render, fix that, render again, until nothing is left to name.

## Glow and overlays

- Return `(rgb, glow)` from a material; the painter writes `<name>_glowmask.png` only when something glows. GeckoLib 4.9.3
  takes a glowing texel's colour from the base texture and only its alpha from the mask; the painter copies it for you.
- Glow and overlays (wet, frost, dirt) redraw only the cubes that carry their texels: the `cubes` step writes
  `gen/<Mob>Cubes.java`, and the kit's `CubePasses` uses it. Measured: glow 1.55 -> 1.03 ms per instance, three overlays
  3.45 -> 1.17 ms. Fade overlays on level game time, never `tickCount` (it differs between client and server).
- Many colour variants: bake a texture per variant. A whole-model extra pass costs as much as another instance.

## Engine facts and cost

- Model size has no engine limit; frame time decides. Measure a crowd in a client scene (`s.perf("eight", 8, 60)`) for a mob
  that spawns in numbers. Measured once: a 1,500-cube mob took about 1 ms of CPU per instance with the glow pass filtered.
  Set `BUDGET` or `CAP` in `mob/model.py` only for a mob whose measurement asks for it.
- Faces another part hides are left out and cost nothing. `hide=` drops more.
- Two faces in one plane flicker. The build separates them (boxes grow by hundredths of a pixel, blobs shift) and
  `model --validate` runs the independent `model-check`; the count must be zero before texturing.
- A card (a box of zero thickness) needs one face only: entity render types do not cull, so it shows from both sides, and a second
  face in the same place flickers in stripes. The build drops the inner one; `model-check` counts such pairs in other models.
- The game culls by the hitbox unless the entity says otherwise, so a model wider than its hitbox vanishes at the screen edge.
  The kit's entity widens the box to the measured model (`<Mob>Rig.REACH_RADIUS`, over every clip); one from an older kit takes it by hand
  (`<Mob>Rig` has the constants after `pipeline --force` and `build_assets.py all`):

  ```java
  @Override
  public AABB getBoundingBoxForCulling() {
      double r = MyMobRig.REACH_RADIUS * 1.1 * getScale();
      return getBoundingBox().minmax(new AABB(getX() - r, getY() + MyMobRig.REACH_BOTTOM * getScale(), getZ() - r,
              getX() + r, getY() + MyMobRig.REACH_TOP * 1.1 * getScale(), getZ() + r));
  }
  ```
- Alpha cut-outs work with the default `entityCutoutNoCull`: use translucency only for partial alpha.
- `preview PROJECT FILE --view sheet` and `sheets` render with the game's entity light. Judge measurable things by the printed
  numbers, then look at the picture.
