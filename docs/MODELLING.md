# Modelling and painting a GeckoLib mob

For `mob/model.py` and `mob/paint.py` of a `pipeline` project. The build order and commands are in `guide mobs`.

**Nothing here is a style, a target or a limit.** The brief and the owner's references decide the look: chunky vanilla,
smooth low-poly, painterly, pixel-crisp, voxel-sculpted, realistic. Counts in this guide are measurements that explain a
cost, never a number to reach or stay under. If the best idea needs a method that is not listed, write it: `mob/` is
yours, and every helper is plain Python that emits boxes.

One part at a time, `guide modelling SECTION`: `methods`, `form`, `joints`, `faces`, `layers`, `texture`, `brushes`, `reference`, `glow`, `engine`.

## Methods: choose per part

A GeckoLib model is boxes that may turn on any axis, plus alpha cut-outs. That is enough for smooth forms: a surface made of
tilted, trimmed plates has straight slopes; a grid of upright cubes has stairs. Pick the method from the part, and mix them.

| The part | Method (`lib/boxes.py` unless noted) | Costs |
|---|---|---|
| Round or organic and smooth: torso, belly, muscle, skull, thick limb, neck | `loft(points, ring sizes, sides=)`: tilted plates trimmed to their exact outline, shaded from the smooth body | sides x segments |
| Horn, claw, tine, thorn, hooked blade | `horn(points, thick, tip, segments, sides)`: the same surface along a curve, mitred at every bend | sides x segments |
| Flat or hard-edged: armour, crate, blade, hoof, blocky vanilla mass | `box(at, size, rot)`, `limb(a, b, w, d)`, `shell(part, grow)` | 1 each |
| A feather, strand, ribbon, kelp or grass blade along a line | `blade(points, width, tip=)`: flat, bent at every point | 1 per segment |
| A chain of bones: tail, neck, tentacle, finger | `chain(bones, points, sizes)`, or one `loft` per bone | 1 per bone, or more |
| Thin, ragged or see-through: fur, mane, moss, cloth, feathers, leaves | `card`, `fringe` (rows along an edge), `tufts` (cards rooted all over a loft) | 1 each |
| Any flat outline: wing membrane, fin, ear, cape, banner | `panel(points)`; the outline is cut into the texture | 1 |
| Deliberately voxel-sculpted, or a form only an implicit shape describes | `lib/sdf.py` shapes in `Part(kind="blob")`, voxelised at `cell` px | one box per run of cells |
| Cloth or plate armour draped on an implicit form | `modeltools.surface_plates(...)` | 1 per plate |

`build_assets.py helpers [WORD]` lists every modelling, paint, clip and IK function with its full signature (most take `name, bone, mat` first), so the sources need no reading.
Thin tapering plates (a bill, a blade edge) show texel steps on their trimmed outline: `tpp=8` on that part alone smooths them.
`mirror(left_parts)` makes the right side of `_l` parts. `curve(points, n)` bends a line smoothly through a few points.
`pipeline PROJECT --mob NAME --example mossback` writes a creature made of lofts, horns, boxes and cards;
`--example wisp` writes one in the voxel-sculpted style. Read them for API use, not for looks.

**The common failure is one method used for everything.** A character voxelised from implicit shapes comes out with
terraces on every slope, whatever the cell size: finer cells give more, smaller stairs. If the brief does not ask for that
look, build the body with `loft` and keep `blob` for the parts that want it.

## Form

- Silhouette first: block out the whole creature with flat colours, look at it from the front, side, back and three-quarter
  view, and fix proportion there. A wrong proportion found after painting costs the painting.
- Decide what makes this design recognisable at a glance and exaggerate it. Then vary the scale of forms: a few large masses,
  some medium ones, small detail gathered where the eye should go. Even detail everywhere reads as noise.
- Break symmetry on purpose where the design allows it: a broken horn, uneven plates, a scar, moss on one side.
- Start limbs inside the body: the first ring of a shoulder or haunch loft sits under the trunk's surface, so the muscle grows
  out of it instead of standing on it.
- `loft` rings: put one where the form changes (elbow, calf, chest, waist), not at even steps. `square=2` is an ellipse,
  3-6 a boxier section; `sides` controls how round it reads.
- Measure proportion from the rig (head height against total height, limb lengths) instead of judging a painted model.
- A body type is a mapping of regions, not a uniform scale: scaled-down limbs and torso read as a small normal person. Keep the mapping in
  one module (`mob/proportions.py`) that rig, model and clips import.
- Whether a detail is geometry or paint depends on whether it changes the silhouette or catches the light from the side. Flat
  markings, seams and shallow relief are paint; anything seen against the sky is geometry.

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

- Eyes and mouths that must stay readable are flat plates at a higher texel density than the skin around them, just proud of
  the surface. Expressions are swap variants of those plates plus a procedural blink.
- Every variant is in the geometry, so the model must hide all but one each frame: the geomob kit does it from
  `<Mob>Rig.SWAP_GROUPS`, and `variant(entity, group)` picks the shown member. Offline sheets hide variants too.
- Keep every other part out of a plate's volume: `model --validate` fails a plate that another bone's cube passes through.

## Layers: cloth, shells, fluid, glass

- A soft or translucent layer is a separate geometry with the main bone names (`Part(geo="shell")`), drawn by a layer that
  copies bone state (`kit PROJECT layer`). Build it as the body's shapes grown by a fraction of a pixel.
- Leave out shell faces buried in the body or another shell, and draw translucent shells with back-face culling so overlaps
  do not double up.
- Light that defines the character (an underglow, a rim) goes into the glow mask, scaled by a synced value; world light cannot
  guarantee it. labPBR `_n` and `_s` maps cost nothing without shaders.

## Texture

- Lock the colours in `palette.json` before painting: one ramp per material, from dark to light, shadows shifted in hue instead
  of only darker. Any number of steps.
- `"strict": false` (the skeleton's setting) blends between the steps: a painted look. `"strict": true` keeps every texel on an
  exact palette colour, in whole steps: crisp pixel art or cel shading, and `texture --validate` then fails stray colours.
- `tpp` is texels per pixel, free per part. 1 matches a 16x pack on a mob drawn at block scale, 2 a 32x pack; more is allowed anywhere it
  helps. The game takes any texture size.
- Paint in 3D: a material knows each texel's rest position (`ctx.P`), smooth normal (`ctx.N`), occlusion and light. A marking
  is a condition on position, so it lands on every face and survives remodelling. On a tilted part use
  `ctx.positions("local")` for rings and stripes that follow the limb.
- Layers that make a surface read as a material: its own directional grain (hair, wood, brushed metal), large soft
  variation (dirt, sun, dye), contact darkening where parts meet (baked for you), worn edges, then marks last.
- Paint order inside a material: base, grain and variation, highlights, line features (straps, seams, trims) last. A
  highlight painted after a strap hides it on the lit side only. `texture --validate` compares `NAME_l` with `NAME_r`: an
  error under a strict palette, a note under a painted one. `mob/look.py` `ASYMMETRIC` lists deliberate differences.
- Review the back and underside: the game shows them mostly in the darkest part of the ramp. Skin whose shadows keep the lit
  saturation reads salmon-red there.
- Parts that turn at runtime (chain segments, anything a solver poses) are shaded around their own axis only: a baked top light
  shows a band at every joint once they rotate.

## Brushes

`lib/brushes.py` returns finished surfaces to layer and retune: `fur`, `hide`, `scales`, `metal`, `bone`, `bark`, `stone`,
`cloth`, `membrane`; cut-outs `ragged`, `blades`, `holes`, `cut`; and the fields they are made of, `strands`, `patches`, `rim`,
`shade`, `mix`.

```python
def pelt(ctx):
    rgb = B.fur(ctx, "pelt", along=(0, -1, 0.6), length=5, clump=6)
    return B.mix(rgb, B.hide(ctx, "moss", scale=3), B.patches(ctx, 4) < (ctx.P[..., 1] - 40) / 8)
```

On `Ctx` itself: `ramp(name, light, shift=, smooth=)`, `bands` (trims, rings), `cells` (scales, plates, cracks), `stamp` (a
text-row bitmap projected around a 3D point: runes, eyes, buttons), `cavity`, `edge_wear`, `specular`, `noise`.
A stamp is crisp at one texel per bitmap pixel on a flat aligned face; give it two on a curved one.
`painter.paint(geo, bones=, ramps=)` paints a tone variant and `painter.paint_layer(geo, fn)` an overlay on the same UVs.

## Matching a reference

- Measure ramps instead of guessing them: `palette.ramp_from_image(ref, boxes, keep=hsv_filter(...))`, with generous boxes and
  a filter that drops the background. `method="bands"` reproduces a cel-shaded artist's own flat bands and shadow hues.
- Write each line feature as topology in the checklist: start, end, and what does NOT exist ("strap: plate top corner ->
  neck", "NO line from the plate's outer edge"). A prose row let an invented strap survive two reviews.
- Add reference crops (`REFERENCES` in `mob/look.py`: view, file, box); `sheets` writes `media/look/compare_<view>.png`,
  reference left, render right. Compare those, not renders alone.
- Look at your own render as a critic would: name the weakest thing in it, fix that, render again. Repeat while there is
  something to name.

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
