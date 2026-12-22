# Building a high-quality mob (GeckoLib, NeoForge 1.21.1)

The path seven finished mob projects converged on, with the commands that now carry the parts each of them built by hand. Use it for a character mob with a custom model, keyframed animation, secondary motion, sounds and real behaviour. For a simple vanilla-rig mob, `add PROJECT mob NAME` is enough.

Related guides: `entities` (conventions and rendering), `api` (verified signatures), `worldgen` (homes, structures, natural spawns), `testing` (GameTests, client run), `audio`.

## The path

```text
minecraft-forge instances                                         # match the pack: Minecraft, loader, GeckoLib build
minecraft-forge quickstart <Mod>/source --mod-id ID --package PKG --name "Name" --no-examples --no-git \
    --description "One line for the mod list" --author "Owner"     # git init at <Mod> once asset-pipeline/ exists
minecraft-forge libs --add geckolib --project <Mod>/source --version <the pack's version>
minecraft-forge pipeline <Mod>/source --mob NAME                  # <Mod>/asset-pipeline: generators for every asset
python -I <Mod>/asset-pipeline/build_assets.py all --validate     # geo, textures, cube lists, animations, gen/ Java constants
# review and hand-paint in Blockbench (ai-tools blockbench-live): open media/NAME.bbmodel, screenshot, paint/edit, save
python -I <Mod>/asset-pipeline/build_assets.py bbimport           # the saved file becomes the model + texture source
minecraft-forge kit <Mod>/source geomob --mob NAME                # entity, model, renderer, registration, springs
minecraft-forge kit <Mod>/source boss --mob NAME                  # optional: boss bar, phases, attack table, shake, music
minecraft-forge texture-check <Mod>/source                        # glow masks: base, size, a lit texel
minecraft-forge devshots <Mod>/source --subject ID:NAME           # scripted client screenshot run
minecraft-forge verify <Mod>/source --client                      # compile, package, server load, GameTests, client run
minecraft-forge devlog <Mod>/source                               # gate the client log (errors, sounds, traces)
python -I <Mod>/asset-pipeline/build_assets.py shots              # one contact sheet per scene of that run
```

That is a rendering, animated blockout in a real client within minutes. `pipeline` writes a blockout skeleton into `asset-pipeline/mob/` (a body and a head, placeholder clips, every rule in the docstrings) and no finished design: a worked creature in the files a builder edits anchors the new mob to its body plan, part names and palette. Build the design from the brief and the owner's references; `pipeline ... --example` writes a complete worked creature to read for API usage.

`quickstart` commits into its own repository unless `--no-git` is given; a mob project's real tree is `<Mod>/` (source, asset-pipeline, media, docs), so start with `--no-git` and run `git init` at `<Mod>/`.

Extend the pipeline from `mob/`, never by editing `lib/` (which `pipeline --force` refreshes): a project command
(block art from the prop's own shape, overlay textures, a palette measured from the reference) is a module in `mob/`
listed in an optional `mob/commands.py` (`COMMANDS`, and `ALL_ORDER` to put it into `all`). The sprites step calls
`mob/sprites.py` `write_particles()` when it exists. If `lib/` really needs a change, mark each line
`[project patch]`, keep the project off `pipeline --force`, and file a field report so the toolkit absorbs it.

Several mobs share one pipeline (`pipeline PROJECT --mob NAME --add`). By default the first mob keeps the flat layout
(`mob/`, top-level `build/` and `media/`); with `--layout mobs` every mob, the first too, has `mobs/<name>/`,
`build/<name>/` and `media/<name>/` (pipeline.json `"layout": "mobs"`). On a flat pipeline,
`pipeline PROJECT --mob FIRST --layout mobs` moves the first mob over (package, spring files, build outputs, look/,
anim/, preview/ and its .bbmodel); `build_assets.py all --validate` then rebuilds byte-identical resources. A family of
mobs reads better with one layout. `sounds` merges into `sounds.json` and `en_us.json` in place (no reordering diff
per run) and keeps a `<mob>.x` event it never wrote (one registered by hand) with a warning, instead of dropping it.

## Scripts build, Blockbench reviews and paints

Code generators are the better way for an agent to make the model: shapes, rig, mirrored limbs, UVs and clips are
exact, rerunnable and diffable, and a voxelised character of 1000+ cubes is not something to place cube by cube in an
editor. Blockbench is the better place to look at the result and to touch it up by hand. The route uses both:

1. `all --validate` builds everything from `mob/`. `texture` also writes `media/<mob>.bbmodel` (geometry, bone
   groups at the rig pivots, the texture, and the glow mask as a second texture).
2. Open that file in Blockbench: the owner in the app, or an agent through the `blockbench-live` MCP
   (`ai-tools blockbench-live --install`; `project_file open`, `capture_screenshot`, `paint_faces`, `paint_texture`,
   `bake_texture`, `project_reference`, `project_file save` back to the same path). Moving, adding or deleting cubes,
   UV fixes and painting all count.
3. `build_assets.py bbimport [FILE]` checks the file against the rig and GeckoLib and copies it to
   `mob/edited/<mob>.bbmodel`. From then on `model` writes the geometry from it and `texture` takes its painted image
   (a texture named `*glow*` becomes the glow mask); rig, clips, sheets, cube lists, sounds and every validator run as
   before, so `all --validate` and model-check still gate the edit. `bbimport drop` returns to the generators.

`texture` never overwrites a `media/<mob>.bbmodel` that was saved in Blockbench since it last wrote it; it says so and
leaves the file for `bbimport`. `mob/rig.py` stays the authority for bones (Java constants, procedural bones, springs and
clips come from it): every Blockbench group must be a rig bone with the rig's pivot and rest rotation, so move joints in
`rig.py`, rerun `rig` and `texture`, and edit the new file. Meshes are refused (GeckoLib geometry is cubes); locators
are skipped; hand-painted colours outside `palette.json`, shared or mirrored UVs and textures at a whole multiple of the UV size are allowed in an edit. `extra_textures()` overlays are not regenerated from an edit (`texture` lists the old ones to check). An
untouched round trip through Blockbench 5 gives the generated geometry (equal within 1e-6) and texture.

Big shape changes belong in `mob/model.py` while the generators are still the source; once an edit is imported, the
edit is the model, and going back to the generators (`bbimport drop`) discards hand changes unless they are redone in
code. Paint and small fixes at the end, shape work in code first.

Project layout that every finished project used: `source/` (the Gradle project), `asset-pipeline/` (generators; nothing in it ships), `media/` (review images), `mod/` (staged release JAR and manifest), `docs/` (design, validation), `reference/` (supplied material, read-only).

Several mobs in one mod share one pipeline: `pipeline PROJECT --mob second --add` creates `mobs/second/` beside `mob/` and lists it in pipeline.json `mobs`. Each command runs once per mob in its own process (`--mob a,b` selects); per-mob `build/<mob>/`, `media/<mob>/`, optional `mobs/<mob>/palette.json` and `spring_gains.json`; plan and release run once. Shared rig families or clip libraries go in a package of your own that both mob packages import. One fix point for 13 golems beat 13 pipeline copies.

## Measure the bar first

`study JAR [JAR...]` reads finished mods (the ones the owner names as the quality target, or the best of their kind in the pack) and prints what each ships: geo models with cube and bone counts, clips per file with keyframes and lengths, entity textures and their largest size, sound events and music, particle definitions, mob, goal and projectile classes, mobs that own a boss bar, animation controllers, render layers, camera shake, structures, loot tables and advancements. It reads archive entries and class headers; nothing is executed. `--json` gives every model and clip.

Use it before the checklist, and read the numbers as the bar to meet or beat, not a score and not a ceiling:

- **Encounter before geometry.** Across the boss mods measured, what separates them from an ordinary mob is the fight: a boss bar, 5 to 19 attack goals, phases keyed to health, telegraphed attacks with their own clips, camera shake, music, an arena structure, loot and advancements. Their models are small (100 to 550 cubes) and mostly rotated cubes with painted detail.
- **Cube count is not quality.** A model of thousands of axis-aligned cubes reads as stair-steps on every slanted form and costs frame time; one rotated cube per limb segment with detail in the texture reads cleaner. Spend cubes on silhouette (horns, plates, weapons), paint the rest.
- **Clips per boss**: idle, walk, hurt, death, an intro, a phase change and one clip per attack (8 to 14 attacks in the references), with sound or particle keyframes on the contact frames.
- **Reading the rows.** `geo 0` with many Java model classes is a boss mod that builds its models in code (no GeckoLib), so count its attacks and shake, not its cubes. A bar held by a base class every mob extends counts only for mobs that override its gate (`hasBossBar`, `isBoss`). A JAR with no classes and `functions N (runs every tick ...)` is a data-pack add-on that changes other bosses: `lag --instance` measures its tick cost.
- Write the measured row of the closest reference into the project's plan next to your own target, then compare with `study` on your built JAR before release.

**A floor, not a target.** A humanoid character mob built end to end with this pipeline was accepted by its owner after an in-game review ("ok", self-scored usable with gaps), so aim above it. What it had: an SDF body at 28 px per block (about 1,700 cubes, zero z-fighting), strict palette paint, 16 clips with event ticks, swap-plate eyes, 9 spring bones, server-tick combat timed by clip contact ticks, 17 GameTests, devshots turntable, mood, clip, mask and audio scenes, one designed voice for every line. What the owner still saw: voxel terracing on large masses, short legs, and two rounds of line and strap mistakes against the reference. The time went, in order, to reference-line corrections, GameTest flakes from batch cross-talk, spring measurement and audio take selection; the sections below carry the fix for each.

## Order of work

Risk first, art last. Each line is a stage with its own proof.

1. **Brief to checklist.** Write `mob/look.py` CHECKLIST from the brief in the owner's words: one row per requested feature, mapped to the view that shows it. Write the behaviour list the same way as planned GameTests. A feature without a row gets forgotten.
2. **Facts.** Read `guide api`; spot-check the rows the design depends on against the pinned sources. Record surprises in the project, not in memory.
3. **Rig and blockout.** Bones, pivots, procedural bones and swap groups in `mob/rig.py`; flat-material shapes in `mob/model.py`. `all --validate`, then the client `turntable` and `uv` scenes: orientation, scale against the hitbox, and the per-face UV proof, once.
   Right after the first paint, run the client from the side and three-quarter views too: a draped part that looked right in the front sheet showed its fault only in the client side view.
4. **The riskiest mechanic.** Whatever the mob is defined by (a chain, a transformation, a ranged attack, a carried prop, a two-entity interaction): one working slice in a real client, measured with traces, before final art. If it fails twice, switch to the planned fallback.
5. **Final geometry**, then **paint**, then **clips**: `sheets` and `anim sheet` after every change (seconds), the client run per stage (minutes). Probe the arm signs once before writing many clips (the pose rules in `mob/clips.py` REACH and JOINT_RANGES catch a hand behind the body or an elbow bent backward), then a clips scene (`s.clips(...)`, below). Review in Blockbench (`media/<mob>.bbmodel`, blockbench-live screenshots from every side) and finish by hand-painting there, then `bbimport` (see "Scripts build, Blockbench reviews and paints").
6. **Behaviour** as server-side state machines timed by ticks, each with GameTests: goals, targeting, taming or trading, spawn rules, drops.
7. **Secondary motion**: springs traced and tuned (`build_assets.py springs`).
8. **Sounds** when the events they belong to exist: `build_assets.py sfx` synthesises a complete set first (no GPU, no network), so `audio-check` is green from day one; generated or recorded takes replace single events later (`guide audio`).
9. **Release**: full scene run, `devlog` gate, `VALIDATION.md` with an honest untested list, `build_assets.py release`, then `deploy` only on the owner's request.

Gates at every milestone, not only at the end: a render-layer change broke a hand-off trace and nobody saw it until the final proof. After every client-visible task run its client scene and `devlog`; before a behaviour milestone closes, `verify PROJECT --repeat 20` (it stops at the first failing run) catches GameTest timing flakes that show in one run of seven. One `verify --client --scenes ...` is the milestone gate: it also compiles, packages, loads the server and runs the GameTests, so a plain `verify` before it pays the build twice. After editing the palette or a material, `build_assets.py stale` lists every generator that ran before the change (a sprite left on the old palette passed every validator).

## Modelling

- Describe organic forms as implicit shapes per bone (`lib/sdf.py`): superellipsoids for chunky masses, tapered capsules for limbs, smooth unions for soft joins, intersections and half-spaces for cut lines. The voxeliser partitions each blob into boxes that cannot z-fight with themselves, shifts blobs by sub-pixel offsets until none of their visible faces share a plane, and drops buried faces. `model --validate` runs the independent `model-check`; the count must be zero before texturing.
- Cell size 0.8-1.0 px on large forms, 0.5 px where the detail lives; 2 texels per pixel, 4 on faces and other focal detail; raw boxes at a higher density for pixel-art plates. Cube count has no engine limit. Finished mobs of up to about 2,000 cubes held about 1 ms of CPU per instance; a one-off boss can carry more, a herd mob wants less. Let the frame time of a client run (`s.perf(...)`) decide, and set `BUDGET`/`CAP` in `mob/model.py` only for a mob that needs one.
- Proportion is decided in the blockout. Measure it from the rig (head height against total height, limb lengths) and gate it, instead of judging a painted model.
- A part that sits at an angle to the world axes (a limb, tail, ear, horn, blade, wing, a tilted plate) gets a frame:
  `f = Frame.along(a, b, axis)` and the shape authored straight along that local axis from `a` to `f.local(b)`,
  `Part(..., frame=f)`. Frame coordinates are model coordinates turned about the pivot (`f.local(pivot) == pivot`),
  not offsets from it: author framed shapes and boxes near the pivot, converting model points with `f.local(p)`. It is voxelised in its own frame and every cube carries the frame as the GeckoLib cube
  `pivot` + `rotation` (GeckoLib 4.9.3 turns a cube about its pivot as Rz Ry Rx; JSON rotation `[-rx, -ry, rz]`, pivot
  `[-x, y, z]`), so the steps follow the limb instead of the world axes. Measured: a capsule tilted on two axes went
  from 96 world-aligned cubes to 31 oriented at cell 0.5, and its stair-steps are gone; finished reference models get
  their clean angled limbs the same way, from a few rotated boxes. Pick the axis nearest the direction (`-y` legs and
  arms, `+y` ears and horns, `+z` tails) and pivot the frame at the joint the bone turns about; `both()` mirrors the
  frame with the shape. A frame is static rest geometry inside the bone; on a bone whose chain has a rest rotation the
  framed part needs `local=True`. Keep the upright body masses unframed. `model-check` compares cubes of one rotation
  frame only, so the voxeliser checks coplanar faces across frames itself (a rotation about one axis leaves two face
  families world-aligned) and `model --validate` fails on such a pair (`frame_clashes` in the model report).
- A part that must sit at an angle and stay crisp (a socket facing 45 degrees down so it serves both a seated and a
  bent-over pose, an angled plate or visor) hangs from a bone with a rest rotation: a fourth element in `mob/rig.py`
  BONES, `(name, parent, pivot, (rx, ry, rz))`. Author its parts axis-aligned and mark them `local=True` in
  `mob/model.py`: they are built in the bone's unrotated frame, so they stay out of ambient occlusion and the body
  union, and GeckoLib turns them at load time. Voxelising a tilted shape in the model frame gives stair-stepped
  edges instead.
- A body type is a mapping of regions, not a uniform scale. A short, stocky build made by scaling a normal body down reads as
  a small normal person; shortening the legs breaks every contact solved on them. What held: keep the lower body
  and the pivots the solved clips depend on, scale the torso (about 0.65), arms (0.75) and chest (0.85) down and
  the head up (1.35), and choose the height with the renderer scale (`16 / px per block`). Keep the mapping in one
  module (`mob/proportions.py`) that rig, model and clips import, and re-run the contact gates after any change.
- Overlap parts at joints so bends do not open gaps; give swap variants their own bones and a small stagger; keep a cuff, strap or sole on its own cube so it never fights the limb it sits on.
- Soft layers (clothing, shells, fluid, glass) are separate geometries that share the main bone names (`Part(geo="shell")`), drawn by a layer that copies bone state (`kit PROJECT layer`). Build a shell as the same shapes inflated by 0.35-0.9 px; omit shell faces buried in the body or in another shell. Draw translucent shells with back-face culling so overlapping shells do not double up.
- Faces are flat plates at a higher texel density (6-8 per pixel) just proud of the voxel surface: at body density the eyes come out a few texels wide and unreadable, and a flat plate does not fight the voxel steps. Expressions are swap variants of those plates plus a procedural blink. Every variant is in the geometry, so the model must hide all but one each frame: the geomob kit's model does it from `<Mob>Rig.SWAP_GROUPS` and its `variant(entity, group)` picks the shown member (before 1.15.1 the kit showed every variant at once, and closed eyelids drew across open eyes in game while the offline sheets, which hide variants, looked right). Keep every other part out of a plate's volume: `model --validate` fails a plate that another bone's cube passes through (a snout top inside the eye plate).
- Light that defines the character (an underglow, a rim) is baked into the glow mask and scaled by a synced value; world light cannot guarantee it. labPBR `_n` and `_s` maps cost nothing without shaders and make wet and metal surfaces read with them.
- A feature that is two texels wide is a painted detail, not geometry: a one-texel highlight over a one-texel shadow reads as a ridge and costs no cubes.

## Texture

The brief and the references decide the style. The defaults below are the banded pixel-art and cel look; for a painted, high-resolution or realistic one use `ctx.ramp(name, smooth=True)` (blends between the ramp steps, `shift` may be fractional), raise `TPP`, and set `"strict": false` in `palette.json` so in-between colours pass. The game takes any texture size.

- Lock the palette first (`palette.json`, 3-5 hard steps per ramp, shadows shifted in hue). For a cel-shaded reference use `ramp_from_image(..., method="bands")`: the median colour of equal-luma bands reproduces the artist's own flat bands and their shadow hue shift (a generic shift turned warm pink shadows orange). `lib/palette.py` `ramp_from_image(ref, boxes, keep=hsv_filter(...))` measures a ramp per material from a reference: generous boxes plus a hue, saturation and value filter so background and neighbours drop out, then anchors (circular-mean hue, median mid-tone saturation, 8th-97th percentile lightness) spaced evenly; k-means gave muddy ramps. Colours the reference does not contain at measurable size (nails, thin translucent layers over a base, glints) are derived from measured ramps by mixing, so paint never leaves the palette.
- Review the back and underside: the game shows them mostly in the two darkest bands. Skin whose shadows kept the lit saturation read salmon-red there; lowering shadow saturation (factor about 0.8) brought back the reference's muted tan.
- Paint in 3D: every texel knows its rest position and the smooth normal of its shape (`mob/paint.py`). Markings are conditions on position, so they land correctly on every face of every cube and survive remodelling.
- Detail lives in paint, not cubes: trims and panel lines (`ctx.bands`), scales, plates and cracks (`ctx.cells`),
  emblems, runes, buttons and eyes (`ctx.stamp`, a text-row bitmap projected around a 3D point with a facing and depth
  gate, one mask per character), creases one ramp step darker (`ctx.cavity`) and exposed edges one step lighter
  (`ctx.edge_wear`), applied as whole ramp steps with `ctx.ramp(name, shift=...)` so everything stays on the palette
  and in hard bands. On an oriented part use `space="local"` for rings and stripes that must follow the limb. A stamp
  at one texel per bitmap pixel is only crisp on a flat aligned face; use two texels on curved voxel surfaces. Pipeline
  textures that were flat colour plus banded light read far closer to finished reference textures once trims, plates
  and edge wear carried the detail.
- `painter.contexts(geo)` builds every face's context once per process; `paint(geo, bones=..., ramps=...)` paints a
  subset of bones or a tone variant with replaced ramps, and `paint_layer(geo, fn)` builds overlays or labPBR maps on the
  same UVs. Mob-specific checks go into `validate_extra()` in `mob/model.py` or `mob/paint.py`; extra textures into
  `extra_textures()` in `mob/paint.py`.
- For the banded look: hard light bands, no gradients, no anti-aliasing, no dithering; one-texel specular chips on glossy materials (`ctx.specular(gloss)` breaks the highlight into chips by default; `chips=None` keeps a hard edge for plates and metal), pair a glossy skin with a ramp whose top step is not near white; ambient occlusion from the body union darkens folds and undersides, sampled from the smooth surface so voxel terraces do not stripe large forms.
- Cloth and armour over a round form (an apron over a belly, a breastplate, tassets): `surface_plates(name, bone, mat, shape, bands, half_width, cols)` in `lib/modeltools.py` drapes one plate per cell on the offset surface, merges rows that lie in one plane and staggers hems so no two plates share a face plane. Flat tilted slabs read as stacked boxes in game even when the front sheet looks fine.
- Parts that bend at runtime (chain segments, anything a solver poses) must be shaded from normals around their own axis only: a baked top light bands at every joint when the part rotates.
- Paint order inside a material: base ramp, cavity and hatching, sheen and specular chips, line decals (straps, seams, trims, web lines) last. A highlight painted after a strap hid it on the lit side only. `texture --validate` compares mirrored parts (`NAME_l` / `NAME_r`): more than 3 % of mirrored texels in another ramp family fails with the part and the region; list deliberate asymmetry (a scar, one eye plate) in `mob/look.py` `ASYMMETRIC`.
- Lines against a reference: write each line feature as a checklist row of topology (start, end, and what does NOT exist: "strap: plate top corner -> neck", "NO line from the plate's outer edge") and add reference crops (`REFERENCES` in `mob/look.py` or `"references"` in `pipeline.json`: view, file, box); `sheets` then writes `media/look/compare_<view>.png`, reference left and render right. A prose row let an invented strap survive two reviews; the side-by-side shows it at a glance.
- Glow: return a glow layer from the material; the painter writes `<name>_glowmask.png` only when something glows and copies the glow colour into the base texture at those texels, because GeckoLib 4.9.3 takes a glowing texel's colour from the base texture and only its alpha from the mask (a colour kept only in the mask renders as the dark base texel). Night screenshots are the proof.
- Glow and overlays (wet, flush, dirt) are drawn by passes that redraw only the cubes carrying their texels: the `cubes` step writes `gen/<Mob>Cubes.java` for every layer texture, and the kit's `CubePasses` (`GlowLayer`, `redraw`) uses it with the geomob renderer's cube filter. Measured: glow 1.55 -> 1.03 ms per instance, three overlays 3.45 -> 1.17 ms. Paint overlays on the body's own UVs (same size as the base texture) and fade them on level game time, never `tickCount` (it differs between client and server).
- Many colour variants: bake a texture per variant (or tint one layer) rather than re-rendering the whole model per frame with a tint. A whole-model extra pass costs as much as another instance.

## Animation

- Clips are functions of time returning offsets from rest (`mob/clips.py`): sums of easing curves and oscillators, not tables of keys. Sampling, key reduction, grounding and export are the toolkit's job.
- Ground locomotion and full-body clips on the legs; leave upper-body actions ungrounded and key only upper-body bones in them so the base controller keeps the legs. A hop that must stay planted is a heel-rise, not a root lift.
- `lib/ik.two_bone` points the middle joint toward `pole` (fixed in 1.5.0; before, a negative flex range pointed it away and projects mirrored the pole). Sweep the pole in from the rest direction as a squat deepens so the thigh twists continuously; key rotations are unwrapped to the nearest equivalent Euler triple, so IK output no longer makes controller transitions spin.
- Sample contact clips densely: interpolation between 20 Hz keys put a seated contact 0.78 px off its axis mid-bounce (gate 0.6); 60 Hz gave 0.31. One solver function per family of contact clips (all squats, all seat poses) with its own offline gate script keeps every clip exact.
- Contact is solved, not eyeballed: `lib/ik.py` puts a hand, paw or foot on a point of another bone for the body pose of that frame; when the target is out of reach, add a lean and a shoulder first. Props that change hands use two prop bones (one per owner) swapped at one key; check the swap error in pixels offline.
- A clip built around a fixed contact (a seat, a mount, a held partner or prop) is grounded once by its rest pose so the contact cannot drift; export the anchor points the entity code needs as constants alongside the clip ticks.
- Something that changes hands between the world and the rig (a block the mob uproots, rides or picks up) is one definition: the same shape and paint function build the block model, its texture and the prop bone, the mob faces a cardinal direction, and the hand-off is a visibility flip of identical pixels on one tick (the server removes the block while the prop appears). World-lock the prop bone in the model for the sequence (cancel root motion and the render lift) or easing out of idle moves it.
- Events carry timing: `events={"contact": [0.3]}` becomes a tick constant for the server and a timeline instruction for the client.
- A channel whose keys all sit at rest is dropped, and the base loop then keeps moving that bone under a one-shot: name it in `@clip(..., keep=("prop",))` to hold it still for the clip.
- Sign conventions of the usual biped rig: arm forward +rotX and elbow flex +rotX (a negative forearm X bends the elbow backward), thigh forward +rotX, knee bend -rotX. `anim --validate` checks `REACH` (a hand ahead of the body at an event) and `JOINT_RANGES` from `mob/clips.py` on the posed rig.
- `anim sheet` frames every frame from the model's rest bounds, so a tall mob is shown whole (a fixed one-block
  framing showed a three-block mob from the hips down).
- `posecheck` (run by `all`) poses every cube on sampled frames of every clip and reports cube centres of one body
  group buried in another (a hand in a thigh, a thigh through the other one), the rest pose included. Groups are the
  subtrees under the trunk; set `POSE_TRUNK`, `POSE_JOINTS` and `POSE_CONTACTS` in `mob/rig.py` for joints and
  contacts a clip means. On a family of large mobs it found 27-29 buried pairs per mob, most at rest (arms sunk into
  the legs): opening the bind pose by 12 degrees and two clip fixes took all three to zero.
- `jointcheck` (run by `all`) is the opposite test: a part that touches the part it hangs on at rest must still touch it
  on every sampled clip frame and at every spring clamp. It prints the gap in pixels from the exact separation of the
  posed boxes, so a floating forearm or tail is a number, not something to notice in a sheet. `JOINT_FREE` in
  `mob/rig.py` names parts that may leave (a halo, a head that comes off in one clip).
- State changes that swap visible geometry (garments, forms, held items) are best driven procedurally from a synced value over a fixed number of ticks, with the server refusing a new change while one runs; a keyframed controller cannot swap geometry sets cleanly.
- Pose changes through a server choreographer: fire the exit one-shot while the synced state already holds the destination, so the base loop is already correct when the one-shot ends (no snap back).

## Secondary motion

`kit PROJECT springs` is the solver; `mob/rig.py` SPRINGS is the data. Measure in the template's opt-in `springs` scene (`verify --client --scenes springs`): the subject glides on a sine path, and `build_assets.py springs` reads that scene by default. A standing subject under-read (proposed gains 3-30x too high) and per-tick teleports with instant reversals over-read 10-80x; the sine path brought bones into 66-78 % of each clamp in one retune; a bone that starts far above its clamp (3.5x on the example's ears) lands near it and needs a second. A scripted track must also set the subject's motion (deltaMovement) every tick it moves, or GeckoLib never plays the walk loop and the springs measure a slide. A single bone moves up to 0.17 between identical runs: tune on the mean of several logs (`springs scene log=A log=B log=C`); `springs --validate` only reads; a bone still above the band at the gain floor is kick-dominated (lower the footfall kick, not the gain). Retuning from the last run alone ping-ponged under that noise (one bone 0.63 -> 1.36 -> ...), so `springs` keeps each bone's runs in `spring_history.json` and sets the gain from the mean sensitivity (peak per unit gain) over the last four runs (the first run is the plain proportional step); changing a spring's k, c or clamps starts its history again. Read the class comment for the rules. In short: sprung parts hang from `_phys` bones no clip keys; the drive is measured acceleration (animated parent motion per frame, entity translation per tick, turning), integrated in 4 ms steps with the filter inside the steps; long frames and teleports restart the estimators; outputs are soft-clamped; gains come from a traced, scripted client scene so ordinary motion peaks at 65-85 % of each clamp. A scene labels its trace lines with `s.tag("name")`; the client shows a short teleport as three ticks of fast travel, so the solver treats a large velocity step as a jump (a scene that teleports the subject once traced 27 times the clamp before it did).

Clamps of a spring are (rotation in degrees, position in px, scale as a fraction of the lever arm). The position clamp translates the part at its hinge, so it opens the joint by up to that many pixels: keep it 0 for hinged parts (tails, ears, hair, straps) and use it only for soft parts sunk in their host. A scale clamp of 0.1-0.2 is squash and stretch; read as pixels (12) it lets the part grow thirteen times. In one project tuples like `(20, 30, 12)` detached the tails of four mobs in motion and `(24, 0, 0)` fixed them; `jointcheck` now reports exactly that, with each spring's lever arm beside the centre of its cubes.

Cloth over a sprung part cannot be a child of it (it would squash with it) and cannot stay still (the part pokes through). `FOLLOWS` in `mob/rig.py` gives such a bone a share of one or two sprung bones' motion (`SpringBones.follow`, called by the kit model after `apply`): plates nearer the part take more (1.0, 0.75, 0.5, 0.25 by distance), and the bone shares the source's parent and pivot. In one project that took in-flesh clipping at the bounce extremes from 1.7 px to 0.1 px and seam gaps from 4.0 to 0.8 px. `covercheck` (run by `all`, rows in `COVERS`) is the offline gate: what must stay covered is probed against the cloth over it at rest and with the springs at their clamps, followers included.

Hanging parts (a chain on a lowered head, a pendant, a tassel) take a 7th SPRINGS element, the gravity hang (weight about x, weight about z, min and max degrees): the bone turns so what hangs from it points at world down whatever its parent does, eased over 0.09 s, and the spring swings on top. The turn is solved exactly for the Rz*Rx order GeckoLib applies (0 degrees of error up to 120 degrees of tilt inside the clamp), so a diagonal tilt hangs as true as a tilt about one axis. A chain strung between two points takes x only, with its pivot on the line through both ends.

Thin translucent cloth on a `SharedBoneLayer` is lit by its own normals, so a strip facing down (under a bulge) renders far darker than the panel hanging in front of it (98 against 148 in one in-game sample). `layer.flatLight = true` lights every face of that layer as one facing up, for cloth whose texture already carries its shading (203 against 200 after).

Chains that must reach somewhere (hoses, ropes, tethers) are a different tool: a verlet chain pinned at one or both ends, simulated in world space on the client, written to sibling segment bones with `BoneMath.writeSegment`. Lessons: a driven chain never carries slack (derive segment length from the arc you want), sub-step with the anchor travel (at most 0.5 px per step) so a snapping hand cannot stretch it, re-seed on a stall frame as on a teleport, trace stretch and gate it (0.9-1.15), and keep an analytic catenary as the fallback.

## Behaviour

- The server decides everything from tick counts; the client draws. Hits land at the clip's contact tick, items spawn at theirs, and a `MCFORGE-TRACE` line can compare where the server spawned something with where the client drew the source.
- Start from the vanilla base that gives the most for free (`TamableAnimal` for owner, sit and follow; `NeutralMob` for anger; `AbstractHorse` for riding) and note what its side effects cost (`guide api`, `guide entities`).
- Goals that script an action take the movement flags and hold the mob still; random idle actions run only when nothing else does.
- Goals run on alternate ticks. In 1.21.1 `Mob.serverAiStep` calls the full `goalSelector.tick()` (it evaluates `canUse` and `canContinueToUse`, and ticks every running goal) only when `tickCount + getId()` is even; on the other ticks only running goals whose `requiresUpdateEveryTick()` is true get `tick()`. A throttle `tickCount % N == 0` with an even N in `canUse` (or in a goal's `tick()`) therefore never fires for a mob with an odd entity id, and a game-time modulo only moves the problem (a pick-up GameTest passed one run and failed the next; a scan cooldown of 20 acted as 40). Throttle with a deadline instead: `long now = mob.level().getGameTime(); if (now < nextTry) return false; nextTry = now + N;`, and return true from `requiresUpdateEveryTick()` in a goal whose `tick()` counts ticks. `adjustedTickDelay` halves delays for the same reason.
- Protectors and guardians: the goal "a hostile is targeting someone I protect" goes in the target selector at priority 1 and `HurtByTargetGoal` at 2. A running priority-1 `HurtByTargetGoal` is never interrupted, so the mob kept fighting whatever hit it while a villager next to it was attacked. Exclude the mob itself from the protected set (`e.getTarget() != this`) so its own attackers never outrank a monster chasing someone else; keep "protected", "ignored" and "hunters" as entity type tags so packs can extend them.
- One-shot actions (hug, cook, offer, lay, harvest): `kit PROJECT actions` writes `ActionMachine`, timed from the generated clip table. Tick it from `tick()` on the server, never from `customServerAiStep` (a NoAI subject never runs it, so a devshots burst or a statue freezes mid-action), end the action when the mob is dying, and put its `describe()` (state plus the last 24 transitions) in every behaviour GameTest message.
- Standing on an exact spot (a nest, a mark): vanilla navigation stops about a block short and re-pathing never settles. Path while far, below about 2.5 blocks hand over to the move control (`setWantedPosition(centre, 1.0)`), and on the align step snap once (navigation stop, cardinal yaw, zero motion, `setWantedPosition(centre, 0.0)`); three timing flakes in 20 runs went to none.
- Per-instance client state (springs, chain nodes, blink timers) lives in a client-only field of the entity typed `Object`, never in a static.
- Natural spawns, loot and structures are data (biome modifiers, tags, loot tables, structure sets) so a pack can retune them. A mob that belongs to a place gets a home block inside a structure (`kit PROJECT home`, `build_assets.py world`, `guide worldgen`), never an entity stored in the template.
- Config values read in GameTests need safe getters (defaults before the config loads).
- A sequence (a ride, a scene, a ritual) is a server table of (phase, tick) -> effects built from the generated clip tick constants; the entity counts ticks and never waits for the client. One abort path restores everything (blocks, props, wardrobe, camera, items), with a GameTest per abort cause.
- Find blocks the mob needs (food, plants, stations) with a POI type on the right block state (`PoiManager` search), not by scanning blocks every few ticks; the POI updates itself when the block grows or is used.
- Never sync a world position as a float: at large coordinates it is off by about 0.1 block. A seat or camera uses an entity's own double position.
- A boss: one per structure through its home block, no biome spawns; music as a looping streamed sound started and stopped on the client with boss-bar membership. "At most one per world, only after X" is a server spawner gated on SavedData, not a biome modifier.
- Effects on any mob (possession, curses, merges) live in a data attachment on the host, not in a replacement entity: the host keeps its model, loot and identity, and it works on modded mobs and players.
- A titan: author at a native size near 42 px and scale the renderer (1.75 gave a 4.6-block boss at about 2,000 cubes); cell 1.0 px for the body, 0.5 px for face, claws and teeth.
- A creature of any block: texture it at runtime from the block atlas (per-face sprites, procedural UV from rest-pose positions, block tint) instead of baking per block; hand-made variants seed the painter with the vanilla block texture.
- One-of-a-kind companions: `updateInterval(1)` on the entity type makes client-side motion reading smooth.

Vanilla traps read in the 1.21.1 sources:

- **A rideable flyer turns gravity off while airborne.** On a dedicated server (`allow-flight=false`, the default) `ServerGamePacketListenerImpl.handleMoveVehicle` marks a vehicle that hovers with gravity on as floating, and `tick()` kicks the rider after 80 ticks at default gravity ("kicked for floating a vehicle too long"). The integrated server allows flight (`IntegratedServer.initServer`), so singleplayer and devshots runs never show the kick: test the mount on a dedicated server. `setNoGravity(true)` while the mount flies, false when it lands.
- **Anger that ends.** `NeutralMob.updatePersistentAnger(level, true)` never counts the anger timer down while the target is a player, so the fight never ends on its own; pass false for a timed fight.
- **Squid set their own velocity.** `Squid.aiStep` overwrites delta movement every tick, so a pull, drag or knockback through `setDeltaMovement`/`push` does not move them (or mobs built on them); move them by position or leave them out.
- **GeckoLib babies render full-sized.** `GeoEntityRenderer` scales by `LivingEntity.getScale()` (the `SCALE` attribute) only, not `getAgeScale()`; a baby needs its own scale in the renderer's `scaleModelForRender`.
- **`PathNavigation.isDone()` is also true with no path** (`path == null`): an arrival check that trusts it reads a failed path as "arrived"; check the distance too.

## A boss encounter (`kit PROJECT boss --mob NAME`)

Finished boss mods ship, per boss, a boss bar, one to three health phases, 5-19 distinct attacks driven by a state
machine timed to animation clips, camera shake on heavy hits, looping fight music, an advancement and a loot table.
`kit PROJECT boss --mob NAME` adds all of that to a mob made by `kit PROJECT geomob --mob NAME` (NeoForge 1.21.1,
GeckoLib 4.9).

### What the kit writes

| File | Owner afterwards | What it is |
|---|---|---|
| `kit/BossFight.java` | shared by every boss | `ServerBossEvent` wrapper: bar progress from health each tick, ordered health phases with a one-shot `onPhase(int)`, an invulnerable transition window, name from the custom name, phase in NBT, the synced "engaged" flag |
| `kit/AttackMachine.java` | shared | the attack table runner: weighted pick among rows whose range, phase, cooldown and condition fit; contacts fire on their exact tick; helpers `hitCone`, `hitRing`, `shockwave`, `leapAt`, `push` |
| `kit/BossAttackGoal.java` | shared | the one combat goal: approach, ask the machine, stand still for rooted rows, turn toward the target only during the wind-up |
| `kit/BossShake.java`, `kit/client/ScreenShake.java` | shared | camera shake through a vanilla entity event (ids 100 light, 101 heavy) and `ViewportEvent.ComputeCameraAngles`; no payload |
| `kit/BossMusicSource.java`, `kit/client/BossMusic.java` | shared | looping music for an engaged boss in range, fade in 1 s, fade out 3 s, vanilla music held off through `SelectMusicEvent`; no packets |
| `<mob>/<Mob>Entity.java` | the project | the boss variant of the geomob entity, written only when the entity is missing or still byte-identical to the geomob output; otherwise the kit leaves it alone and prints numbered integration steps |
| `<mob>/<Mob>Attacks.java` | the project | the attack table: the one file to edit to add attacks |
| `<mob>/<Mob>BossContent.java` | the project | registers the `music.<mob>` sound event (self-registering, the geomob registration class is not edited) |
| `gen/<Mob>Clips.java` | the pipeline | replaced by a boss placeholder only while it is the untouched geomob placeholder |
| `testing/<Mob>BossTests.java` | the project | GameTests, when the test mod exists |
| `advancement/slay_<mob>.json`, `loot_table/entities/<mob>.json`, `sounds.json` entry, lang keys | the project | written only where nothing is in the way; the loot table only replaces the empty geomob placeholder |

A second run creates nothing and lists every file as kept. `--force` rewrites the Java the kit owns or wrote, never
data, never pipeline output.

### The attack table

One row per attack, built with `row(id, clip, ticks)` and these columns:

| Column | Meaning |
|---|---|
| `id` | name for cooldowns and scripted starts (`machine().start(id, target)`) |
| `clip`, `ticks` | `<Mob>Clips.X` and `X_TICKS`: the clip triggered on the `action` controller and how long the row holds the machine |
| `contacts(X_CONTACT)` | ticks after the start on which `onContact(boss, target, index)` fires |
| `cooldown(t)` | ticks before the row may start again, counted from its end |
| `range(min, max)` | blocks from the boss's edge (centre distance minus half its width) to the target's centre |
| `weight(w)` | relative chance among the rows that fit right now |
| `phases(p, ...)` | phases that may use the row (1 = full health, 2 below 66 %, 3 below 33 %) |
| `when(...)` | optional extra condition: line of sight, on the ground, target airborne |
| `rooted()` | the boss stands still while the row runs |
| `onStart`, `onEnd` | optional hooks; `onEnd` also runs when a phase change interrupts the row |

Damage reads the `ATTACK_DAMAGE` attribute times a factor, so one number in `createAttributes` tunes the table. The
examples: a quick melee cone (light shake), a heavy slam (ring AoE with falloff, heavy shake, plus an expanding ground
shockwave from phase 2), a leap (contact 0 take-off, contact 1 landing ring), and a phase-2-only fireball volley.

### Clip contact ticks drive damage

The asset pipeline exports each clip twice: the animation for GeckoLib and `gen/<Mob>Clips.java` for the server.
`X_TICKS = round(seconds * 20)`; `X_CONTACT` exists only when the clip has `events={"contact": [...]}`, one entry per
hit, in seconds. Use lengths and event times in multiples of 0.05 s so the rounding is exact. Tick 0 is the tick the
attack starts on (frame 0 of the clip); contact tick c fires c ticks later, while the client shows the clip's contact
frame. The server never waits for the client. The boss placeholder timings, as `mob/clips.py` lines:

```python
@clip("slam", 1.6, loop=False, ground=None, events={"contact": [0.85]}, group="action")     # SLAM_TICKS 32, SLAM_CONTACT {17}
@clip("leap", 1.4, loop=False, ground=None, events={"contact": [0.4, 1.1]}, group="action") # LEAP_TICKS 28, LEAP_CONTACT {8, 22}
@clip("cast", 1.2, loop=False, ground=None, events={"contact": [0.6]}, group="action")      # CAST_TICKS 24, CAST_CONTACT {12}
@clip("phase", 2.0, loop=False, ground=None, group="action")                                  # PHASE_TICKS 40
```

Keep `attack` (with its contact) and `death`. Full-body clips may use the default grounding instead of `ground=None`.

### Adding an attack

1. Author the clip in `mob/clips.py` with its `contact` events; run `build_assets.py anim`.
2. Add one row to `<Mob>Attacks.table()` using `<Mob>Clips.X`, `X_TICKS`, `X_CONTACT`.
3. Nothing else: the entity registers every row's clip as a triggerable animation, and the machine picks it up.
4. Add a GameTest that starts it by id and checks its effect on its contact tick.

### Phase rules

- Thresholds are health fractions, descending (`PHASES = {0.66f, 0.33f}`); crossing the n-th enters phase n + 2.
- Phases only go forward. One hit that crosses both thresholds fires phase 2, then phase 3, once each. Healing and
  loading a saved boss never fire `onPhase` again.
- On a phase change the entity interrupts the running attack, plays the `phase` clip, pauses new attacks and refuses
  damage for `PHASE_TICKS` (damage that bypasses invulnerability still lands).
- The flinch clip shares the `action` controller, so it plays only while no attack runs.

### Music and shake

- The server keeps an "engaged" flag in synced entity data (alive and a target, or hurt by a mob within the last
  100 ticks). `BossMusic` scans loaded entities every 5 client ticks; nothing else crosses the network.
- The track is `assets/<modid>/sounds/music/<mob>.ogg`, `stream: true`, category music (the music slider applies).
- Shake falls off linearly with distance (light 16 blocks, heavy 32) and is drawn as trauma squared.

### What was proven, at which tier

| Claim | Tier | Evidence |
|---|---|---|
| Files, placeholders, ownership rules, idempotent re-run, data never overwritten | toolkit unit tests | `tests/test_kit_boss.py` |
| The kit's Java compiles against NeoForge 21.1.265 and GeckoLib 4.9.3 | compile, package | proof project `verify` |
| Bar follows health; phase 2 fires exactly once, blocks damage, survives a save; the slam lands on its contact tick and frees the machine after its clip; a player's kill grants the advancement and the bar leaves with the body | headless GameTest server | `<Mob>BossTests` in the proof project's GameTest report |
| Shake, music, fade, vanilla music held off, clip sync with damage | not proven | needs a client run (`verify PROJECT --client`) and a person listening and watching |
| Feel: timing, readability, difficulty | not proven | playtest |

## Proving it

| Claim | Proof |
|---|---|
| Geometry is clean | `model --validate` (UVs, required bones, `model-check` zero) |
| It looks as asked | `sheets --validate` (every checklist row has a current view, every reference a current compare sheet) and a person or agent actually comparing them |
| Expressions and moods | a mood scene looping the synced states (`setMood` from the integrated server) with `shotFramedAt(..., 0.9)` face shots: `shotFramed` aims at the hitbox middle and frames the chest of a tall mob |
| Orientation and UV | client `uv` scene, once per model |
| Nothing comes apart or sinks in | `jointcheck` and `posecheck --validate` (gaps and burials in numbers, clips and spring clamps) |
| Animation reads | `anim sheet`, then client burst frames per action |
| Behaviour | GameTests, one per rule; negative tests for the things that must not happen |
| Numbers | `devlog` rules over `MCFORGE-TRACE` lines: spring peaks, chain stretch, spawn offsets, frame rate with one and with eight instances (`s.perf("eight", 8, 60)`) |
| It exists in the world | `kit home` GameTests (the home forms one resident), then `verify --client --world normal` with a `locate` scene: structures only generate in a world created with them on |
| Nothing is missing | `devlog` built-ins: script finished, no exception naming the mod, no unknown sound, no missing model or texture |
| Sounds | `audio-check`; say "not listened to" until someone has |

Performance budget that held: about 1 ms of CPU per instance, and eight instances keeping at least 60 % of the empty-scene frame rate. The usual wins: draw glow only for cubes that have glow texels, bake colour variants instead of tint passes, cull back faces on the CPU for closed shells.

## Planning and evidence

- A plan is a task table (`| ID | Task | Status | Depends on | Verify | Evidence |`) where every row has a command or file that proves it. `build_assets.py plan status` updates a row; `plan reprove` reruns every proof at the release commit.
- Keep the plan and state ledgers out of the commits whose hashes they record.
- Evidence tiers are separate claims: compile, package, server load, client load, gameplay. Report the ones that ran.
- GUI: check every screen at GUI scale 2 and 3 in screenshots; long text belongs in a side panel, not inside a 176 px frame.
- Dependencies: every extra library is failure surface in a large pack. First-person seat staging replaced a player-animation library; one data component plus an attribute-modifier event replaced rewriting items.
- A client screenshot run proves rendering, not feel. Say what nobody has checked: sound by ear, the real pack, shaders, multiplayer.
