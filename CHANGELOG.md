# Changelog

## 1.22.5 - 2026-12-30

The size of a model drawn at another density than 16 pixels per block is right, and five pins move.

- Fixed: `MODEL_*` and `REACH_*` in `gen/<Mob>Rig.java` assumed 16 px per block, so a model drawn at 28.5 was measured 1.78 times too large. `PX_PER_BLOCK` in `mob/rig.py` sets the density; without it the output is unchanged. An entity whose `modelBox` already multiplies by the renderer's scale must drop that factor when you set it. Existing pipelines: `pipeline PROJECT --mob NAME --force` refreshes `lib/`, then `build_assets.py all`.
- NeoForge templates for 1.21.1 and 26.3: newest MDK commits, ModDevGradle 2.0.152. The NeoForge versions stay.
- `ai-tools blockbench-headless`: 1.11.1 (was 1.10.1), the same 24 tools and the same exports and pictures. One call takes at most 100,000 array items.
- `ai-tools minecraft-modding`: 9.2.0 (was 9.1.0), the same 29 tools. It updates its cached index once; do not run it beside 9.1.0 on the same cache.
- `ai-tools spyglass`: 0.4.77 (was 0.4.74), the same findings on the packs compared. It no longer caches symbols, so a repeated `packcheck` takes 1 to 4 seconds longer.

## 1.22.4 - 2026-12-29

- Fixed: `packcheck` reported functions, loot tables and predicates of the pack itself as missing, in every new pack, and real gaps drowned in them. The checker now knows the pack's own files; only what is truly missing is listed.
- `docs/LIBRARIES.md` names the class of the PC the numbers were measured on.

## 1.22.3 - 2026-12-25

A mob compiles before its sounds exist, a failed `verify` gives the message of every failed GameTest, and the Minecraft modding MCP moves to 9.1.0.

- Fixed: the pipeline's `sounds` step deleted `gen/<Mob>Sounds.java` while no OGG file was in, and left events without files out of it, so the mod did not compile until its audio was made. The class now holds every event of `EVENTS`. One without files stays out of `sounds.json`, is silent with length 0, is a warning in `audio-check`, and still fails its mob's `sounds --validate`. Two events that would get the same Java name are refused by name. Existing pipelines: `pipeline PROJECT --mob NAME --force` refreshes `lib/`.
- Fixed: a failed `verify` listed the messages of the first 6 failed GameTests only; the log has just the names. It now lists up to 40, each with the report file as its `file`, and past that the last row names the report that has the rest. A failed test with `required = false` had no row at all; it has one now. A failed run keeps its report (`gametest-server.xml`) in its run folder, as a passed one did.
- Fixed: `verify` named `NoSuchFileException: server.properties` as a cause. Every server logs that line in a new game directory.
- `guide testing` and the arena template: all GameTests without a `batch` share one batch, whatever their class. A set-up that clears the whole level removes the mobs and players of the tests beside it; give such tests a batch each, or clear only `helper.getBounds()`.
- `ai-tools minecraft-modding`: adhi-jp/minecraft-modding-mcp 9.1.0 at `72dceb6` (was 9.0.0), the same 29 tools. It finds inherited members (`getHealth` on `Zombie` was "not found") and checks the parameters of `@Inject` handlers.

## 1.22.2 - 2026-12-25

The Blockbench server for model files moves to its newest upstream state.

- `ai-tools blockbench-headless --install --force` installs commit `ee06a2d` (still version 1.10.1). Compared with the previous pin on the same models: the same 24 tools, and byte-identical Bedrock geometry, animation, Java entity, Java block and rendered picture.
- `docs/TOOLS.md` says what this server downloads by itself later: its render packages at the first render, and one of its skill texts when a client opens it. The text called the install the only download.
- The server's licence is listed as its authors state it: GPL-3.0-only.

## 1.22.1 - 2026-12-24

Clip timing, game-test files kept out of git, and eased numbers in clips.

- Fixed: the kit removed a dying mob before its death clip had ended. A GeckoLib controller blends into a new clip first and plays it afterwards, 4 ticks later on the kit's base controller. `geomob` and `boss` now wait for the clip and the blend, and the boss GameTest checks it. In a mob made earlier, add the blend ticks of the controller that plays `death` to the limit in its `tickDeath()`.
- `guide animation clips` explains that delay: which thresholds need the blend ticks, and where a contact event goes when the hit has to land on the drawn pose. `guide boss` said the hit and the drawn contact frame coincide; they are 2 ticks apart.
- Fixed: new projects did not ignore `run-gametest/`, so `git add -A` after `verify` took the test world and logs. `tests PROJECT` adds the line to an existing project; files already committed need `git rm -r --cached run-gametest`.
- `keyed()` in the pipeline eases numbers and points as well as poses. It crashed between two keys that were not poses.

## 1.22.0 - 2026-12-24

Real meshes in the mob pipeline: curved surfaces with smooth light, on the same bones, clips and springs as cubes. Until now the pipeline could export boxes only.

- `Part(kind="mesh")` in `mob/model.py`. `lib/mesh.py` makes the surfaces: any implicit shape (cuts stay sharp), tubes, turned profiles, sheets through a grid of points (one layer or thick), OBJ files, or your own points and quads; they can be moved, mirrored, bent, smoothed and merged. Cubes, plates and voxels work as before, and one bone may mix them.
- UVs and paint are automatic. The surface is cut into charts by direction, every texel is painted from its place in 3D, so the brushes, markings, glow and mirrored paint work unchanged; ambient occlusion comes from the surfaces around each point.
- New kit class `MeshModels` (NeoForge 1.21.1, GeckoLib 4.9): GeckoLib parses `poly_mesh` and its own baker drops it. `kit PROJECT geomob` wires the class in; `kit PROJECT mesh` adds it to an existing mob and prints the two lines to add. The `model` step says when a mod still lacks them, because GeckoLib logs nothing.
- `jointcheck`, `posecheck`, `covercheck`, look sheets, clip sheets, grounding, culling size and the glow passes include meshes. `model --validate` reports mesh quads that lie in the plane of a cube face on the same bone.
- `preview`, `model-check` and `study` read meshes in `.geo.json` files; the first two name a layout GeckoLib cannot load (nested rows). `preview`, `model-check` and `bbmodel` say when a Blockbench project holds meshes they leave out.
- `bbimport` takes Blockbench meshes back with their UVs instead of refusing them.
- Fixed: `cubes` found no glow texels after `bbimport` of a texture at a multiple of the UV size.
- `guide modelling meshes`.
- Existing pipelines: `pipeline PROJECT --mob NAME --force` refreshes `lib/` and keeps `mob/`; then `kit PROJECT mesh`. Models without meshes build byte-identical output.

## 1.21.0 - 2026-12-23

Nothing in the toolkit tells an agent how to build a creature any more. 1.20.0 replaced one default construction (voxels) with another (tubes of flat plates), and mobs went from blocky to slabby.

- The method-per-part table is gone from the guides, `plan`, the pipeline README and the docstrings. The modelling and paint helpers are an inventory: each is listed with what it emits and what its construction looks like up close, none belongs to a body part, and none is the default. The design comes first and picks the construction; a shape no helper makes is a function in `mob/`.
- New rule in `guide modelling`: when a render shows how the model was put together before it shows the creature, and the brief did not ask for that look, change the construction of that part, not its settings.
- `pipeline --example` is removed and no finished creature ships, in the templates, the voxel example or the bundled tests. Agents copied the body plan and construction of the examples into new mobs. `build_assets.py helpers [WORD]` now also prints `Part`, `Frame`, the paint context and the palette functions with their signatures.
- `model --validate` failed a thin part that starts inside its host, such as a fin. `PLATE_JOINTS` in `mob/model.py` names such pairs, and the error says so.
- `pipeline` starts from two plain stand-in boxes instead of a plated body.
- Corrected: the guides said GeckoLib geometry has cubes only. GeckoLib 4.9.3 parses a bone's `poly_mesh`, its default baker ignores it, and a mod can register its own baker. `guide modelling draws` describes the route; the pipeline itself still exports cubes.
- The kit's entity is named as a stand-in too: the guide and `mob/clips.py` say that its clip names and melee swing are to be replaced, and where a model drawn at another density than 16 pixels per block sets its scale.
- Tests scan every guide, docstring and plan text for wording that ties a body part to a construction.
- Existing pipelines: `pipeline PROJECT --mob NAME --force` refreshes `lib/` and keeps `mob/`, including the old advice in the docstrings there. Models already built do not change.

## 1.20.0 - 2026-12-23

Character mobs no longer come out as stacks of voxels unless that is the look you want, starter mobs have turned parts, and the guides stop naming a quality level to reach.

- Pipeline modelling methods (`lib/boxes.py`), chosen per part: `loft` (a smooth surface of trimmed plates around a line of rings), `horn`, `box`, `limb`, `chain`, `shell`, cut-out `card`, `fringe`, `tufts` and `panel`, `mirror`, `curve`. Implicit shapes with the voxeliser stay as one method among them. The skeleton names no style, cell size or cube count.
- Pipeline paint brushes (`lib/brushes.py`): `fur`, `hide`, `scales`, `metal`, `bone`, `bark`, `stone`, `cloth`, `membrane`, cut-outs `ragged`, `blades`, `holes`, and the fields they are made of. New pipelines blend between palette steps (`"strict": false`); `true` keeps exact palette colours. Ramps may have any length in both.
- `pipeline --example [mossback|wisp]`: a second worked creature with smooth surfaces, antlers, fur and moss cards. `--example` alone now writes `mossback`; the earlier example is `--example wisp`.
- Fixed: a zero-thickness card drew both of its faces in the same place, which flickers in hatched stripes in game. The build keeps one face, which shows from both sides; `preview` and `sheets` draw it that way, and `model-check` counts such pairs in any GeckoLib or Blockbench model (`double_sided_planes`).
- Fixed: a model wider or taller than its hitbox vanished at the screen edge and was cropped in the scripted screenshots. The pipeline measures the model at rest and over every clip (`<Mob>Rig.MODEL_*` and `REACH_*`): the kit's entity widens its culling box to the reach, and the screenshot driver fits the rest size into the picture.
- `build_assets.py helpers [WORD]` lists the modelling, paint, clip and IK functions with their signatures. New modelling function `blade`: one feather, strand or ribbon along a line.
- Fixed (kits): a slow walker stayed in its idle clip, because GeckoLib's `isMoving()` has a motion threshold; being hit during a swing replaced the attack clip while the damage still landed.
- `anim --validate` notes parts that go below the floor. Clip sheets always include the event frames and are refreshed by `all` once made; pictures of removed views are deleted.
- `sources --project PATH NAME`: when the game and loader sources do not hold the name, the project's library JARs are searched and the exact `javap` call is printed.
- Look-sheet views fit the whole model by default, so a tall or wide creature is no longer cut off; `scale` and `center` are for close-ups.
- Fixed: faces of differently turned parts in one plane are separated by the build instead of failing it.
- With a blended palette, uneven paint on mirrored parts is a note instead of an error.
- `add mob`: the quadruped, biped and blob starters have snouts, ears, jaws, tails, shoulders and jointed limbs, many of them turned at rest, instead of upright boxes only. `blockbench/NAME.bbmodel` keeps the bone tree.
- Guides: the character-mob guide is split into `mobs` (the path), `modelling`, `animation`, `behaviour` and `boss`. A long guide opens as its outline; `guide TOPIC WORD` prints a section, `--full` everything, `guide find WORDS` searches every guide.
- Guides, `plan` and `study` no longer present cube counts, attack counts or other mods as a target. The brief and the references decide the style.
- `kit PROJECT boss` on a project from an older kit: an entity nobody edited is recognised and replaced, the constants it needs are added, and a note names what to refresh.
- `devshots --subject` says when the project's driver is older than the toolkit's; `--force` replaces it and keeps the scenes.
- Existing pipelines: `pipeline PROJECT --mob NAME --force` refreshes `lib/` and keeps `mob/`. An entity from an older kit needs the `getBoundingBoxForCulling` override from `guide modelling engine`.

## 1.19.0 - 2026-12-22

Models are judged by numbers as well as pictures, a check finds parts that come off the body, and the asset pipeline no longer limits cube count or forces the banded pixel-art look.

- `preview --view front|right|back|left|top|bottom|sheet`: any side, or six sides on one picture at one scale; `--size` goes up to 1024. The JSON carries `measure`: size in pixels and blocks, height of the lowest point above the ground, front fill, the share of the front silhouette without a mirrored counterpart, and colours. A floating model, a missing leg or a wrong scale shows up without relying on anyone's eyes.
- Pipeline `jointcheck` (in `all`): a part that touches the part it hangs on at rest must still touch it on sampled frames of every clip and at every spring clamp. It reports the gap in pixels, names a position clamp that causes it, and lists each spring's lever arm beside the centre of its cubes. `JOINT_GAP` and `JOINT_FREE` in `mob/rig.py` tune it. Report: `build/jointcheck.json`.
- Spring clamps are documented where they are written (`mob/rig.py`, `SpringBones.Def`, `guide mobs`): the position clamp opens a joint by up to that many pixels, and the scale clamp is a fraction of the lever arm, not pixels.
- Pipeline: no default cube limit. `BUDGET` and `CAP` in `mob/model.py` are optional and off; frame time measured in a client decides.
- Pipeline: `ctx.ramp(name, smooth=True)` blends between ramp steps. With `"strict": false` in `palette.json` the symmetry check compares blended colours by the ramp they lie on, and ramps may have any length, so painted, high-resolution and realistic textures pass validation. The banded look stays the default.
- `preview` and `bbmodel` accept a file path relative to the project, as the guides write it.
- `quickstart`, `init` and `pack` create missing parent folders; a refused call still writes nothing.
- A folder without `mcforge-project.json` gets a readable error with the next command instead of a raw file error.
- `plan` for a pet, companion or mount names the vanilla base classes to extend and no longer lists the boss kit.
- Refresh an existing pipeline with `pipeline PROJECT --mob NAME --force`: it adds the new check and keeps your `mob/` files.

## 1.18.1 - 2026-12-20

Pin refresh: both NeoForge MDK templates at their current heads, which move ModDevGradle to 2.0.151.

- `neoforge-1.21.1`: NeoForgeMDKs/MDK-1.21.1-ModDevGradle `ab094d0` (was `6440947`); `neoforge-26.3`: NeoForgeMDKs/MDK-26.3-ModDevGradle `9af2984` (was `63c5593`). The only upstream change is the `net.neoforged.moddev` plugin, 2.0.150 to 2.0.151; NeoForge, Gradle 9.2.1 and the wrapper are unchanged. Vendored archives, `vendor/targets.json`, `upstreams.json` and the README target table follow.
- Existing projects keep their locked pins; `updates PATH` lists the newer ModDevGradle as a candidate.

## 1.18.0 - 2026-12-20

Pipeline checks for clipping, a folder per mob, spring followers and gravity hang in the mob kit, steadier spring tuning, and a game-test server that starts from a fresh world.

- Pipeline `posecheck` (in `all`): poses every cube on sampled frames of every clip (and the rest pose) and reports cube centres of one body group buried in another; `--validate` fails over the allowance. Groups are the subtrees under the trunk; `mob/rig.py` `POSE_TRUNK`, `POSE_JOINTS`, `POSE_CONTACTS` and `POSE_OVERLAYS` tune it. Report: `build/posecheck.json`.
- Pipeline `covercheck` (in `all`): `COVERS` rows in `mob/rig.py` name parts that must stay under the cloth over them; probes are tested at rest and with the springs at their clamp extremes, followers included. A row that matches nothing fails under `--validate`. Report: `build/covercheck.json`.
- Kit `SpringBones`: `Follow` bones carry a weighted share of one or two sprung bones' motion (cloth lying on a sprung part), written by `SpringBones.follow` right after `apply`; the geomob model calls it with `<Mob>Rig.FOLLOWS`. Rig rows: `FOLLOWS` in `mob/rig.py`, validated by `rig --validate` (procedural, sprung sources, the source's parent for a one-source follower, weight in (0, 1]).
- Kit `SpringBones`: gravity hang. An optional 7th `SPRINGS` element (weight about x, weight about z, min and max degrees) turns the bone so what hangs from it points at world down whatever its parent does, solved exactly for GeckoLib's Rz*Rx order and eased over 0.09 s; the spring swings on top. The 10-argument `Def` stays, so older generated rigs compile.
- Kit `SharedBoneLayer`: `flatLight` lights every face of a layer as one facing up, so thin painted cloth facing down no longer renders darker than the same cloth hanging in front.
- `kit geomob --force` replaces an old `<Mob>Rig.java` placeholder that lacks `FOLLOWS`; pipeline-generated output gets a note to refresh the lib and rerun `rig`.
- Pipeline layout "mobs": `pipeline PROJECT --mob NAME --layout mobs` puts the first mob in `mobs/<name>/` (with `build/<name>/`, `media/<name>/`) like every other mob; on an existing flat pipeline it moves the first mob over (package, spring files, build outputs, look/, anim/, preview/, its .bbmodel files), and the rebuilt resources are byte-identical. `--add` on a flat pipeline names the command. `--force` never recreates `mob/` in that layout.
- Pipeline `anim sheet`: contact sheets are framed from the model's bounds, so a tall mob shows whole (a fixed one-block framing cut it at the hips).
- Pipeline `springs`: each bone's runs go to `spring_history.json`; the gain comes from the mean sensitivity over the last four runs (the first run is the proportional step as before), so run-to-run noise no longer makes gains ping-pong. Changing a spring's k, c or clamps starts its history again.
- Pipeline `sounds`: merges into `sounds.json` and `en_us.json` in place (a rerun is no reordering diff) and keeps a `<mob>.x` event it never wrote (one registered by hand) with a warning, instead of dropping it.
- Test mod (`init --with-tests`, `tests`): the game-test server runs in `run-gametest/` and deletes its world before each run, so saved data a crashed or failed run left behind never loads into the next. `guide testing` has the lines for older projects.
- `guide testing`: the game-test server ticks as fast as it can (wall-clock delays need a large `timeoutTicks` or tick-based timing in tests); heightmaps inside a plot return the barrier roof (scan from the actor's feet instead).
- `guide mobs`, pipeline README and `plan`: the new commands, rig rows and layout.

## 1.17.1 - 2026-12-19

A clear failure for a normal-world client run with no scenes, NeoForge 1.21.1 traps in the mob, testing and worldgen guides, and the Minecraft modding MCP at 9.0.0.

- `verify --client`: a run whose script took no screenshots now says so instead of "reported 0 screenshots but 0 were found". With `--world normal` and the starter `DevScenes` (whose `NORMAL_WORLD` branch has no steps) it names the empty branch and the log line `MCFORGE-DEVSHOTS script steps=0`; with a `--scenes` filter that shot nothing it names the filter. The starter `DevScenes` comment says the same.
- `guide testing`: mock players are never physics-ticked (fluid contact never updates; read the fluid at the player's block), `@GameTest(skyAccess = true)` for mobs taller than the template (the barrier roof blocks their sight), the normal-world scene requirement, `MOTION_BLOCKING_NO_LEAVES` for surface counts under a forest canopy, and a longer wait before a snap after a far teleport.
- `guide mobs`: rideable flyers turn gravity off while airborne (a dedicated server kicks a rider whose vehicle floats for 80 ticks; singleplayer allows flight and never shows it), `NeutralMob.updatePersistentAnger(level, false)` for anger that runs out, squid overwrite their own velocity, GeckoLib's renderer ignores the age scale, `PathNavigation.isDone()` is true with no path.
- `guide worldgen`: a spawn-predicate entity search is always empty at chunk generation (`WorldGenRegion`), and a structure `add_spawns` modifier replaces the biome's spawns of that category inside the pieces. `plan` carries both worldgen pitfalls.
- `ai-tools minecraft-modding`: adhi-jp/minecraft-modding-mcp 9.0.0 at `6af02ad` (was 9.0.0-rc.5; release commit, the same 29 tools).
- `plan`: the character-mob route matches "wobble" and "soft body".

## 1.17.0 - 2026-12-18

One-test fix loops, a devshots subject that switches, and the goal tick cadence in the mob guide.

- `verify PATH --tests NAME[,NAME]`: the game-test server runs only the named GameTests (a method, a `@GameTestHolder` class or `Class.method`; NeoForge 1.21.1 test mod), so fixing one failing test no longer reruns the whole suite. The test mod's new `TestFilter.java` trims the server's test list when verify sets `MCFORGE_TESTS` (NeoForge 1.21.1 selects tests by namespace only); every other run clears the variable. The receipt names what ran (`tests.filter`) and never counts for `deploy` or `verify --check`. `tests PROJECT` adds `TestFilter.java` to a project that already has the test mod; new test mods get it from `init --with-tests` and `tests`.
- `devshots`: the `devShots` run reads its subject from `mcforge-project.json` when it starts instead of a literal in `build.gradle`, so a multi-mob project can switch subjects. `devshots PATH --subject MOD:NAME` on a project that already has the driver switches the subject (lock and run block only; engine and scenes untouched) instead of asking for `--force`, and replaces a pre-1.17.0 literal block.
- `guide mobs` and `plan`: goals run on alternate ticks (`canUse` only when `tickCount + entity id` is even in 1.21.1), so a `tickCount % N` throttle never fires for some mobs; throttle with a game-time deadline, and `requiresUpdateEveryTick()` for a goal whose `tick()` counts.

## 1.16.4 - 2026-12-18

Kit fix: action clips with timeline events no longer make GeckoLib warn.

- `kit geomob` and `kit boss`: the `action` controller now has the same custom-instruction handler as `base`, so an action clip with timeline events (contact, cast, a spell scene) reaches `instructionSink` instead of GeckoLib logging an unhandled-keyframe warning on every event. Seen on a client run with NeoForge 21.1.268 and GeckoLib 4.9.6.
- `kit boss` still replaces a geomob entity written by an earlier kit version without the new handler; the hand-wiring steps for a changed entity name the handler.

## 1.16.3 - 2026-12-18

Agent docs only; no command or option changed.

- `AGENTS.md`: the learning loop. Before toolkit work, read `lesson-inbox/` and take each lesson on its merits; anything learned about a tool, forge or skill an agent is not there to change (this toolkit too, during mod work) goes to its owner through the bundle's lesson tool instead of an edit to its tree.

## 1.16.2 - 2026-12-17

Record fixes after the 1.16.1 pin refresh; the bundled template archives are byte-identical.

- `vendor/targets.json` and `vendor/manifest.json` carry the date the archives were re-verified (2026-12-17); `scripts/vendor_templates.py` now writes the date of the run instead of a fixed one.
- `docs/TOOLS.md`: the `CI=true` sources note names ModDevGradle 2.0.136 and later (checked against the 2.0.150 source the templates ship) instead of the old 2.0.148 pin.

## 1.16.1 - 2026-12-17

Pin refresh: the bundled templates move to their current upstream commits and the Minecraft modding MCP to 9.0.0-rc.5.

- NeoForge MDKs (1.21.1 at `6440947`, 26.3 at `63c5593`): ModDevGradle 2.0.150 (was 2.0.148). The scaffold still writes NeoForge 21.1.265 and 26.3.0.119; the Gradle wrapper stays 9.2.1.
- Fabric templates (fabric-example-mod branch heads of 2026-12-05): Fabric API 0.92.13+1.20.1, 0.116.19+1.21.1 and 0.169.0+26.3. Loom 1.19.7 and Gradle 9.8.2 are unchanged.
- Forge 26.3 MDK 66.1.12 (was 66.1.11; upstream fix for connecting to vanilla servers). Forge 1.20.1 stays at 47.4.28: the 47.4.29 MDK moved to ForgeGradle 7 and Gradle 9.8.2, which is a port of the scaffold (PLAN B07).
- `ai-tools minecraft-modding`: adhi-jp/minecraft-modding-mcp 9.0.0-rc.5 at `ef0beb9` (was 9.0.0-rc.3): mapping, mixin-validation and search fixes and bounded caches; the same 29 tools.
- `upstreams.json`: the four Gradle wrapper rows are declared as template-driven pins (they move only when a template moves its wrapper), and the rows touched here carry what was checked.

## 1.16.0 - 2026-12-15

The agent contract made true and tested, the MCP bridge shipped, the 1.15.2 version-bump damage repaired, and an audio level check.

- Agent contract: every command accepts `--json` (`guide TOPIC --json` gives `{topic, path, text}`, `gradle --json` one result with the log and failure tail, `sources --json` the matches). Under `--json` an error is one JSON envelope on stdout with `error`, `fix` and `next` (the exact call to make next) and stderr stays empty; without `--json` it stays on stderr. JSON is indented at a terminal and compact when captured.
- `capabilities` is brief by default (one line per command, under 8 KB); `capabilities COMMAND` gives one command's options, `capabilities --full` the previous full listing. `libs` lists slug, loaders and version span by default; `libs --full` adds title, category, purpose, licence and page.
- `doctor` reports installed skill copies that differ from this toolkit by content hash (installed runtime and agent skill folders; `MCFORGE_SKILL_DIRS` names more) and settings that point at missing paths, as warnings with a fix.
- `forge_mcp.py` (the opt-in stdio MCP bridge) and `CLAUDE.md` are now in the package and the install; the package check fails when a file the agent docs name is missing from the archive.
- `install` from a checkout refreshes changed private guides in the install (`local/guides/*.md`, the replaced copy kept as `.bak-<time>`) and reports `guides_synced`.
- `audio-check --level [--target-lufs -16] [--tolerance 3]`: one EBU R128 pass per file (integrated loudness against the target, true peak); without FFmpeg a named skip, never a failure. `plan` routes loudness requests to it.
- Pipeline `texture`: a kept Blockbench save whose cubes the generators have since changed is reported as behind the model (`N cubes now, M in the kept file`) with how to get a fresh export.
- Fixed: the 1.15.2 version bump had renamed the Minecraft 1.15.1 facts key to 1.15.2 (two `1.15.2` objects; 1.15.1 lost). The hygiene check now rejects duplicate JSON keys and the owner's machine identity in public text.
- `docs/RELEASE.md` is the one release path (it ends with the install on this PC); the stale `docs/ROADMAP.md` is gone. CI runs the documented install under Windows PowerShell 5.1.

## 1.15.2 - 2026-12-11

AI-first contract: --json accepted on every command, capabilities and plan on every forge, an opt-in stdio MCP bridge (python forge_mcp.py: plan, capabilities, doctor, run), and an agent-contract test in the suite.

## 1.15.1 - 2026-12-11

Fixes found building and reviewing the next character mob, two of them reported by the owner from game screenshots.

- Kit geomob: the model now hides every swap-group variant but one each frame (`<Mob>Rig.SWAP_GROUPS`, pick the shown member in `variant(entity, group)`). Before, all variants drew at once: closed eyelids showed across open eyes in game, while the offline sheets (which hide variants) looked right. Projects made with earlier kits keep their own model class: add the loop from the template (and `SWAP_GROUPS` to a placeholder Rig the pipeline has not regenerated).
- `build_assets.py` parses options anywhere on the line (`springs --validate log=FILE` failed with "unrecognized arguments" on Python 3.11).
- `model --validate` fails a plate (a cube under 0.5 px thin) that another bone's cube passes through; model-check sees coplanar faces only. The worked example's snout no longer reaches into its eye plate.
- Devshots world cleanup: slimes and magma cubes are shrunk to the smallest size before the kill (a killed slime split into smaller ones that stayed in the scene), and a second kill pass follows a few ticks later.
- `texture --validate` compares mirrored parts (`NAME_l` / `NAME_r`): more than 3 % of mirrored texels in another palette ramp fails with the part and region; `mob/look.py` `ASYMMETRIC` lists deliberate exceptions. The skeleton's `mob/paint.py` documents the paint order (line decals last).
- `sheets` writes `media/look/compare_<view>.png` (reference crop left, render right) for `REFERENCES` in `mob/look.py` or `"references"` in `pipeline.json`; `sheets --validate` fails a missing reference or a stale compare sheet.
- Devshots: an opt-in `springs` scene (the subject glides on a sine path with its motion set) and `shotFramedAt(name, yaw, pitch, factor, aimFrac)` for face shots of tall subjects; `build_assets.py springs` measures the `springs` scene by default when the log has it.
- `audio export`: per-sound `CUTS` in `mob/sounds.py` (`onset` cut at the hit, `max_s` length cap with a fade, `split` of a multi-hit take into variants); `audio --validate` fails a file more than 10 dB under the set's median (`QUIET` lists exceptions).
- Guides: protector target goals outrank `HurtByTargetGoal`, GameTest batch cross-talk, the mock server player that is always creative, `spawnWithNoFreeWill` keeping target goals (arena template carries the batch snippet), checklist rows as line topology, a quality bar an owner accepted.

## 1.15.0 - 2026-12-11

Lessons from four finished character-mob projects: receipts that keep every tier's evidence, a blank starting point for new mobs, and pipeline fixes found in real builds.

- `pipeline` writes a blockout skeleton into `mob/` (a body and a head, placeholder clips, every convention in the docstrings) instead of a finished creature; `--example` writes the worked example. A finished design in the files a builder edits anchored new mobs to its body plan, part names and palette.
- `verify`: each run keeps its own GameTest report copy (`gametest-server.xml`, `gametest-client.xml`) and the client game log; the output names the per-run `run_receipt` and, for a client run, a `client` summary (screenshot count, scenes, archived log). A headless run on unchanged inputs after a passing client run reports it as `client_evidence` instead of erasing it. `verify --repeat N` runs the whole check N times and stops at the first failure. The receipt carries `model_check` for the mod's own models and warnings for template metadata left in `mods.toml` / `fabric.mod.json`. `verify source` run from inside `source/` says to pass `.`.
- `init` / `quickstart --description D --author A`; without them the template's example description and authors are replaced by the mod name and an empty authors field. New projects ignore `run-devshots/`.
- `devlog --run SCENES-WORLD` gates an archived client log; rules can name a `world` and are skipped (listed) for logs of another world.
- NeoForge content generators no longer emit the deprecated `bus = EventBusSubscriber.Bus.MOD` argument.
- Kits: `kit PROJECT actions` (`ActionMachine`: one-shot actions timed from clip ticks, ended on death, with a 24-entry transition history for test messages). The geomob and boss entities tick their timers from `tick()`, so a NoAI subject finishes its action. `CubePasses` keeps GeckoLib's tracked bone matrices intact through overlay passes. The footfall kick is -3.5 (with the walk loop playing, -6 drove sprung parts into their clamps). `DevTrace` and `DevShots.trace` lines carry `scene=`.
- Devshots: framing distance from the subject's size and the field of view (factor 1 fills about 60 % of the picture height); `Script.clips(...)` bursts every action clip around its event ticks; `Script.perf(id, count, ticks)` traces the frame rate with N copies.
- Pipeline: `sfx` synthesises a full first sound set from `mob/sfx.py` recipes (`lib/sfxsynth.py`, numpy only); `stale` lists generators whose inputs changed since they ran; `shots` makes contact sheets of the last client run. `anim --validate` checks `REACH` and `JOINT_RANGES` pose rules; `@clip(keep=...)` keeps rest-valued channels; `gen/<Mob>Clips.java` gains `EVENT_TICKS` and `ACTIONS`. `springs` averages several logs, never writes under `--validate`, and reports kick-dominated bones instead of retuning them. `dezfight` groups by the bones' rest frames (swap-group variants no longer grow), `surface_plates` drapes plates over a round form, ambient occlusion samples the smooth surface, `specular` breaks highlights into chips, `ramp_from_image(method="bands")` reproduces cel-shaded bands.
- The worked example's forearm keys bent the elbow backward; fixed, and the rig sign conventions are documented in its clips.
- Guides: milestone gates and repeat runs, per-run receipts, proving a regression test red, mock-player and lethal-hit GameTest recipes, damage sources and armour, `FollowOwnerGoal` with amphibious navigation, tracked matrix origins, standing on an exact spot, synthesised sounds first, `quickstart --no-git` for mob projects, more verified NeoForge 21.1 signatures.

## 1.14.1 - 2026-12-09

Character mobs: scripts build the model, Blockbench reviews and paints it, and the edit comes back as the source.

- Pipeline `bbimport [FILE]`: a `media/<mob>.bbmodel` saved in Blockbench (by hand or through blockbench-live) is checked against the rig and GeckoLib and becomes `mob/edited/<mob>.bbmodel`. While it exists, `model` writes the geometry from it and `texture` takes its painted image (a `*glow*` texture is the glow mask); rig, clips, sheets, cube lists, sounds and all validators run as before. `bbimport drop` returns to the generators.
- `texture` no longer overwrites a media `.bbmodel` that was saved in Blockbench since it wrote it; the generated file now carries the glow mask as a second texture.
- Reads Blockbench 4.x and 5.x projects (5.x keeps group data in a top-level list). Refused with a reason: groups that are not rig bones or have other pivots/rest rotations, meshes, rotated face UVs, several base textures. An untouched round trip through Blockbench 5.2 gives the generated geometry (within 1e-6) and texture.
- `plan` and `guide mobs` put the Blockbench review/paint step and `bbimport` into the character mob route.

## 1.14.0 - 2026-12-09

Pack validation, published mods into a pack, and worlds from heightmaps.

- `packcheck PATH [--minecraft V]`: Spyglass checks every `.mcfunction` command and pack JSON (recipes, loot tables, advancements, tags, worldgen, models, blockstates) against vanilla for that version, in a pack folder or a mod project's resources. Errors exit 1; unknown IDs from other mods are warnings; the project's own namespace is listed apart.
- `ai-tools spyglass` (SpyglassMC, MIT, npm 0.4.74, external): exact-version npm install into the per-user root, probed with a real check. The same install is a stdio language server for editors (`ai-tools` lists the command; no MCP config, it is not an MCP server).
- `mod-add SLUG --instance INSTANCE | --mods-dir DIR`: the newest Modrinth release for the target's loader and Minecraft version, refused unless its sha512 matches; names required dependencies the target lacks and the JARs it replaces. `--apply` writes it (backup, running-game check, deploy ledger); exits with the `preflight` command to run next.
- `worldpainter HEIGHTMAP --out DIR --minecraft V | --instance INSTANCE [--apply]`: a Java world from a heightmap through WorldPainter's headless `wpscript`, in the map format of the game version (WorldPainter writes the newest format by default). Worlds are never overwritten. `doctor` reports `worldpainter` and `wpscript`.
- `links`/`preflight`: a JAR built for several loaders (WorldEdit's `worldedit-mod`) no longer blocks because its other loader's platform classes extend that loader's API; those are counted as unresolved (another loader's platform code). A single-loader JAR extending an unloaded class still blocks.
- `plan` routes pack validation to `packcheck`, adding a published mod to `mod-add` (not `deploy`), and heightmaps/custom maps to `worldpainter`.

## 1.13.0 - 2026-12-09

A live Blockbench bridge joins `ai-tools`, so an agent can paint, look at and compare a model in the real editor, not only edit the file.

- `ai-tools blockbench-live` (RenasDemirbas/BlockBenchMCP 1.11.2, GPL-3.0-only, external): drives the Blockbench desktop editor - texture painting, baking, seams and PBR maps, screenshots and multi-view captures, silhouette match against a reference picture, meshes and armatures, GeckoLib projects, every Blockbench codec. Installed from the release's two files, each refused unless its sha256 matches the pin.
- `--install` for it also sets up the app side: an installed Blockbench is found (per-user, Program Files or `MCFORGE_BLOCKBENCH_EXE`); on Windows an absent one is installed per user from the official 5.2.4 installer (sha256-pinned, silent, no admin). The bridge plugin is registered through Blockbench's devtools port on a fresh start, the GeckoLib format plugin comes from Blockbench's plugin store, and a live `get_status` call must report a connected bridge before the install is recorded. With `BB_HEADLESS=1` (in the reported `mcp_config`) the server starts Blockbench hidden when a tool needs it.
- `minecraft-modding` pin moved to 9.0.0-rc.3 (`072d099`: scoped search fixes, download retry fixes).
- `doctor` reports the Blockbench app path (its installer puts nothing on PATH) and the live bridge entrypoint; `plan` routes texture painting and reference matching to the live bridge.
- Evaluated, not adopted: sosadly/blockbench-mcp (MIT; its server needs Blockbench already open with the plugin started by hand, and listens inside Blockbench). See DECISIONS.md.

## 1.12.0 - 2026-12-08

An audit release: wrong answers fixed against the loaders' own rules, faster pack checks, and the docs made true again. No command or option was removed.

Pack checks (`preflight`, `links`, `inventory`, `lag`)
- NeoForge/Forge nested JARs: one copy per `group:artifact` is loaded, the highest version that every requesting range contains (the loader's JarJar selection rule). `links` and `preflight` now apply it, so a library several mods bundle in different versions no longer produces false missing-member rows.
- A JAR that carries both `neoforge.mods.toml` and `fabric.mod.json` keeps both views; `preflight` resolves dependencies from the block the running loader reads.
- A malformed version range (`[21.1.0,`) is its own blocking dependency row (`bad_range`) instead of passing silently.
- One crash report that cannot be stat'ed sorts last instead of hiding every report.
- `links` scans the top-level JARs in worker processes and joins them in path order: a 311-JAR pack went from 26.8 s to 6.7 s with a byte-identical report. Small sets stay in one process; `MCFORGE_LINKS_WORKERS=1` forces serial.
- `lag`: `--instance` reads a Prism/MultiMC instance's game folder; gzipped (`.log.gz`) and UTF-16 logs and thread dumps are read; a truncated spark profile is an error instead of fewer samples; exits 1 when it reports findings.
- The running-game check before `deploy` matches the instance name up to a delimiter, so a running `Pack2` no longer blocks `Pack`.

Content and models
- Axes and hoes take their vanilla tier's damage and speed (they were fixed at iron); armor reads the matching vanilla armor material: enchantability, durability, body defense, knockback resistance, equip sound and repair item.
- `add` refuses to overwrite a Java class another entry (or a person) wrote with other content, before writing anything; `--force` overwrites.
- Imported Blockbench bone names are unique both as written and as Java variables; a blob mob keeps its head look after a Blockbench round trip.
- `preview` draws rotated Blockbench cubes (as a child bone at the cube origin); the Java entity import still refuses them. The player-skin preview rig now matches vanilla `PlayerModel` (UVs, unmirrored left limbs, leg and slim-arm pivots).
- Auto texture styles come from whole words of the id (`stone_furnace` is stone, not leather from "fur"; `blender` is not arcane), with a stone family (cobblestone, brick, deepslate, ...).
- `read_png` decodes 1/2/4/16-bit and palette PNGs (checked against Pillow on 24 cases) and decodes large images far faster.
- `model-check` on a folder skips `build/`, `run/` and other output copies; `texture-check` reads every source set (Fabric `src/client`); `study` counts GeckoLib 5 asset folders; `packs` refuses entity retextures (UV layouts, not tiles).
- `devlog` matches the mod id as a namespace (`craft:` is not `minecraft:`) and counts one exception with its Caused-by chain once.

Asset pipeline
- Euler unwrap picks the representative of rest + key rotation, as GeckoLib rotates by the sum.
- Placeholders (den structure, sprites) are named after the mob, so a second mob added with `--add` no longer collides.
- The painter samples ambient occlusion for every blob face in one call: the shared paint pass went from 1.69 s to 0.39 s with byte-identical textures.
- Framed shapes are documented as model coordinates turned about the pivot (model template, README, `Frame.local`, `guide mobs`).

Everything else
- Every text subprocess (ai-tools build and probe, audio-check, launcher queries, `java -version`) decodes UTF-8 with replacement, so a non-UTF-8 Windows console no longer crashes it.
- `ai-tools --install --force` keeps the copy it just moved aside and removes older ones.
- `verify` asks git for ignored paths once per run instead of once per folder (a 180-file project: 4.3 s to 0.6 s, same inputs); `doctor` looks each tool up once, beside the JDK probes; failure-cause extraction is linear on long logs.
- Pins: Loom 1.19.7 (all Fabric targets), NeoForge 26.3.0.119, Forge 26.3-66.1.11 with ForgeGradle 7.0.41; NeoForge 21.1.265
  stays on `neoforge-1.21.1`, the version real 1.21.1 packs run. Every target was rebuilt end to end (compile, package, server load).
- Facts: Minecraft 26.4 (pack formats, Java 25, layout); library catalog refreshed.
- Duplicated code removed: `asset` textures are drawn by the shared pixel-art module (byte-identical output), one Gradle wrapper parser, one text form for link rows.
- Docs corrected: pipeline README, launcher and performance guides, the output contract in AGENTS.

## 1.11.0 - 2026-12-06

Two pinned optional AI MCP servers join the workbench, provisioned like `setup-java` and never bundled (the toolkit stays MIT and server-free by default). No command or option was removed.

- New `ai-tools [NAME] [--install] [--force]`: status JSON for the pins (installed? at the pin? Node fit? the exact `mcp_config` for an AI client), or provisioning. `--install` clones the pinned commit into the per-user ai-tools root (`%LOCALAPPDATA%\Minecraft-Tools\ai-tools`, `~/.local/share/minecraft-forge/ai-tools`, or `MCFORGE_AI_TOOLS_ROOT`), npm-installs/builds it there, verifies the checkout is the pin, probes it over MCP stdio (initialize + tools/list), and records provenance beside it. An existing folder is refused unless `--force` moves it aside.
- `blockbench-headless` (jasonjgardner/blockbench-mcp-plugin @ `97a8a80`, GPL-3.0-or-later, external): edits `.bbmodel` files directly by MCP - groups/cubes/UVs/textures, animations and keyframes, validation gates, renders and Bedrock/Java/GeckoLib exports - with no Blockbench app, confined to `--root {project}`. Validated live: create/edit/validate/keyframe/export/render cycles, and its output passes `model-check`.
- `minecraft-modding` (adhi-jp/minecraft-modding-mcp 9.0.0-rc.2 @ `5d0a135`, MIT, external): source/mapping lookup across versions, class/version diffs, mod JAR inspection, Mixin/access validation and NBT tools, complementing `sources`. Validated live against a real NeoForge JAR.
- `doctor`: `optional_tools` gains `blockbench_headless` and `minecraft_modding` entrypoints (null until provisioned), and the `mcp` line now says what is and is not registered.
- `plan`: MCP/Blockbench-MCP requests route to `ai-tools` and `guide tools`.
- Guides/facts updated (`guide tools`, AGENTS, skill, THIRD-PARTY pins and licences). Evaluated and not adopted: live-only Blockbench bridges that need the desktop app (the same upstream release ships that plugin for later), and a modding server whose native dependencies do not build on the tested Node 26 host.

## 1.10.1 - 2026-12-05

Sixteen field lessons folded in. No command or option was removed.

- `verify`: git-ignored folders (a reference extract, a nested worktree, a junction into one) are no longer verification inputs and no longer refuse the run; only the project's own repository's ignores apply, tracked files stay inputs, and a link that is not ignored still refuses.
- `pipeline`: scaffolding leaves `mcforge-project.json` alone, and mobs are discovered from `mobs/<name>/rig.py` instead of one central list that parallel builders conflict on (a legacy `pipeline.json` "mobs" list is still honoured). A pipeline on another drive stores an absolute project path instead of being refused.
- Pipeline rig generator: a bone named `look` no longer emits a duplicate `LOOK` field, and a rig with no look bone (`LOOK = None`) generates `LOOK = null` and skips the procedural-look check instead of crashing.
- `model-check` accepts a folder beside a file: it walks `.bbmodel`/`.geo.json` anywhere and `.json` under `models/` or `geo/`, reports elementless block/item models as skipped with the reason instead of failing, and names any unreadable file as a problem without hiding the rest.
- `--instance` accepts a bare instance name (as plans write it, `--instance WooVoid`) resolved against the launcher roots, for `deploy`, `inventory`, `links`, `preflight`, `lag` and `packcompat`; an unknown or ambiguous name fails naming `instances`, never a guessed cwd folder.
- `devshots`: the audio scene plays this mod's sound namespace (`DevShots.MOD_ID`, passed as `mcforge.devshots.modid`; the `<modid>_tests` suffix fallback covers older `build.gradle` files) instead of the subject's - with the default `minecraft:pig` subject that was every vanilla sound. `locate` now stores the surface height inside the found start, so `heightAbove` means above the ground instead of above placement cell y=0. New `shotPlayer`/`restoreCamera` camera-stand shots for the local player's own body, and `shotHud` plus `hudRow` overflow traces (`used`/`panel`/`overflow`) for gating HUD rows with devlog.
- Generated geometry: the pipeline's `dezfight` pass inflates the smaller cube of any same-frame coplanar overlapping pair by 0.03 px before UVs are assigned, so authored boxes that share a plane come out of `model --validate` clean; models without clashes are byte-identical.
- `preview`: `player_skin_rig()` builds the vanilla 64x64 player (second layers inflated, left limbs mirrored, optional slim arms) as a rig, and costume pieces are extra cubes on a part, so skins and costumes preview without the game.
- Guides: the testing guide now documents the mock `ServerPlayer` limits (its connection rejects `neoforge:sync_attachments`; 60 ticks of spawn invulnerability), a hand-built survival mock player recipe for NeoForge 1.21.1 GameTests, and parallel package builds (sibling worktrees plus a run-slot lock).

## 1.10.0 - 2026-12-03

The command line as a contract, faster checks, and releases that can be rebuilt byte for byte. No command or option was removed.

- Wrong calls answer with the right one. A usage error is one JSON object on stderr (exit 2): `error`, `usage`, `did_you_mean` for a mistyped command, `choices` for a bad value, a working `example` for that command and the `help` call. Every command has an example, and a test parses each one.
- `--json` is accepted by every command that prints JSON (it already was the output; the flag no longer fails). `gradle`, `guide` and `sources` print text.
- stderr is quiet on success: progress lines (Gradle log path, downloads) appear on a terminal or with `MCFORGE_INFO=on`, not in a captured run. Errors and the bounded failure tail are unchanged.
- `doctor`: `checks` split by cause (`toolchain`, `payload`, `discovery`) and a `failures` list of `{check, cause, fix}` with the command that repairs it. A damaged bundled template now makes it not ready. JDKs are probed in parallel.
- `verify`: a failed run prints a report on stdout with `failed_check`, `failures` (`{check, file, cause}` per compiler error, failed GameTest or exception), the tiers reached, the logs and the receipt path; stderr keeps the one-line error and the exit code stays 2. A missing folder or a folder that is not a project is named and nothing is written into it.
- `verify --client` takes the machine's `screen` lock for the run when a lock tool is present (`MCFORGE_MACHINE_LOCK`: a script path, or `off`; wait with `MCFORGE_MACHINE_LOCK_WAIT`, default 600 s) and releases it afterwards; a screen held by another run stops the client before it starts and names the holder. Without a lock tool the run goes ahead and the receipt says `"machine_lock": "none"`.
- `self-test` runs the test modules in parallel and prints a JSON verdict with a `failures` list and the slowest modules: about 21 s instead of 77 s. `--quick` (about 6 s) leaves out the modules that build the pipeline example or copy whole installs; `--only MODULE`, `--jobs N`, `--serial`.
- `install`: keeps one rollback (`--keep-backups N`, default 1) and removes older `.bak-*` folders, listed as `removed_backups`; a backup that still holds a `local/` cache is never removed. Refuses a root above the source tree and a folder that is not an earlier install. The install parent is created outside a packaged app's private storage, so the path it reports is the path other programs see.
- Packages: built from tracked files only (an untracked file the allowlist would match stops the build), built twice and compared, with one fixed host id so Windows and Linux give the same bytes. Beside the ZIP: `.sha256` and `.receipt.json` (version, commit, uncommitted files, file count, size, Python). `dist/` keeps this release and the previous one (`--no-prune` keeps all).
- New `texture-check PATH` (read-only, before the build): every glow mask (`*_glowmask.png`) has its base texture, the same size and at least one lit texel; a glow layer in the code has a mask to read; base texels darker than the glow above them are a warning with the count and the first texel. Exit 1 on problems.
- `init` / `quickstart --no-examples` leaves no example code: the main class is named after the mod (`--name "Ruby Things"` gives `RubyThings`, recorded as `main_class` in `mcforge-project.json`), and the example config, setup handlers, hello log lines, config language rows and Fabric example mixins are gone. The source of a project made with examples is unchanged.
- A new project is a Git repository with one commit (`--no-git` or `MCFORGE_GIT=0` to skip; skipped inside an existing work tree). The user's Git identity is used; without one the commit is made as `mcforge`, never a name read from the machine. The generated `AGENTS.md` no longer contains a machine path.
- `preview` renders a Blockbench project with per-face UV textured (it was untextured), honours texture resolution, `inflate` and `mirror`, and puts loose cubes in a root bone. `bbmodel` checks the project format against `--block` / `--entity`, refuses what the target cannot hold with the cube named (per-face UV on a vanilla entity, block coordinates outside -16..32, angles a block model has no value for, several textures), and keeps a hand-edited file unless `--force` (listed as `skipped`).
- `asset` and `add`: every spec is checked before the first file is written; an existing language entry is kept; `cube_column` and `cube_bottom_top` blocks get their textures per face; records of earlier runs are merged instead of replaced.
- `devlog`: every ERROR and FATAL line of the mod's own logger counts (full or shortened logger name), and a rules file with an unknown key, a check that tests nothing or no gate at all is a problem instead of a silent pass.
- `audio-check` finds sound events registered the way `kit boss` writes them and reports an OGG with no samples. `pipeline --force` with another mob's name is refused with the `--add` call. `devshots` takes the recorded subject first. A mob hitbox that is zero or not a number is refused with an example.
- `deploy` reads a dependency's version range the way `preflight` does (one reader instead of two that disagreed): a bare version such as `4.9` is a recommendation, not a lower bound.
- PNG reading: `tRNS` transparency for greyscale and RGB, and a damaged file (bad palette index, unknown filter, missing palette, oversized data) is an error instead of a wrong picture.
- `mcforge-project.json` is replaced atomically by `kit`, `pipeline` and `devshots`.
- Starts about 15% faster (`--help` 176 to 150 ms): the parser no longer loads the content and texture generators.
- `--target` that contradicts `--loader` or `--minecraft` is refused instead of silently winning. `quickstart --fetch` no longer adds the example tests of a target this release never built. `libs --add` keeps the line endings and byte-order mark of `build.gradle` and replaces it atomically; `libs --resolve` honours `--version`. A cached template that fails its hash is fetched again instead of failing forever.
- A relative output path inside a launcher instance is refused like an absolute one; the error names the path and the marker file.
- `plan`: Minecraft versions such as `1.21.11` and `26.1` are read whole; "eating", "homes", "ported" and "logs" route like their base words.
- Pins in `build.gradle` are read correctly through Groovy triple-quoted strings.
- Release hygiene scans forward-slash and doubled-backslash machine paths and file names outside ASCII.

## 1.9.1 - 2026-12-02

- `plan`: a boss request ("a boss like X with phases", "camera shake", "attack pattern") now routes to the character-mob path (`study` the reference, `pipeline`, `kit geomob`, `kit boss`) instead of only `add mob`.
- `study`: a boss bar held by a base class every mob extends counts only for mobs that override its gate (`hasBossBar`, `isBoss`...); one measured mod family read 26 bosses of 26 mobs, now 4 plus the base. Data-pack functions are counted, and a tick tag is named with a pointer to `lag`.
- `guide mobs`: how to read `study` rows for code-built models, gated bars and data-pack boss add-ons.

## 1.9.0 - 2026-12-02

Packs that crash, the quality bar, boss encounters and angled model parts. No command or option was removed.

- New `preflight` (read-only): what will stop a pack from launching, before launching it.
  - `--instance PATH` or `--mods-dir DIR` (a copy of `mods/` with a change applied). One pass over the JARs, about 20 s for 330 mods.
  - Dependencies resolved the way the loader does, nested JARs included; mixin collisions (`redirect-conflict`, `constant-conflict`, `overwrite-conflict`, `overwrite-shadowed`); a Fabric-named refmap in a NeoForge/Forge JAR; a config whose every target class is absent; a mod that hooks the crash handler; the `links` rows.
  - The last launch is read from `latest.log` and the crash reports: its verdict, the failing network channel and first mod frame of a failed world join, and which crash reports are stale.
  - Exit 1 only for rows predicted to stop the launch. Collisions a mixin config plugin may switch off and link rows that fail only when their code runs are risk rows: counted, the first five per kind printed, all of them with `--all` or `--json`.
  - Fabric and Quilt: `depends` and unconditional `breaks`, with `provides` ids counted as installed.
  - A JAR or nested JAR that could not be opened is a named risk row (`unreadable`): the result is never "clean" while one was skipped.
  - Checked against a real chain of eight faults in a 345-mod pack: seven are reported from the JARs alone, and the fixed pack exits 0.
- `links` and `preflight` know which nested JARs the loader loads (NeoForge and Forge: listed in `META-INF/jarjar/metadata.json`; Fabric and Quilt: listed in `jars`). New row `class-not-loaded`: a class whose supertype exists only in a nested JAR that is never loaded.
- New `study JAR...` (read-only): what a finished mod ships, as numbers to budget against: models with cube and bone counts, clips, textures, sounds, particles, mob, goal and projectile classes, mobs with a boss bar, structures, loot tables, advancements. `plan` puts it first on the character-mob route; `guide mobs` has the reading of those numbers. Exit 1 when a JAR could not be opened.
- New `kit PROJECT boss --mob NAME` (NeoForge 1.21.1, on a `geomob` mob): a boss bar that follows health, health phases that fire once and survive a save, an attack table run by a server-side state machine whose hits land on the clip's contact ticks (melee cone, slam with a ground shockwave, leap, ranged volley), camera shake, fight music, an advancement, a loot table and GameTests. Proven by compile, package and four GameTests on a headless server (also in CI); shake and music have not been run in a client.
- Asset pipeline: oriented parts. `Part(..., frame=Frame.along(a, b, axis))` voxelises a limb, tail, horn or blade in its own frame and writes rotated cubes, so slanted forms lose their stair-steps (a capsule tilted on two axes: 96 cubes to 31). New paint helpers for detail on the palette: `bands`, `cells`, `stamp`, `cavity`, `edge_wear`, `ramp(shift=)`; `painter.contexts`, `paint(bones=, ramps=)`, `paint_layer`; `validate_extra()` and `extra_textures()` hooks. Projects that do not use frames build byte-identical output. `model --validate` now fails on coplanar faces across rotation frames.
- `lag`: the tick split into its parts (entities, scheduled ticks, chunk ticks, datapack functions) and work per mod by the nearest mod frame, with mixin handlers counted and wrapper mods no longer blamed for the work they wrap. New finding and `--instance` scan for datapack tick functions that select entities with `nbt=`: measured at 49.9% of a server thread in one pack (15.9 to 19.3 TPS without it). `@n` selectors are counted like `@e`.
- `verify`: a failed Gradle step, game-test server or client run ends with `cause:` lines read from its log (compiler errors with file and line, the failed GameTest names, a mixin or mod-loading failure, the innermost exceptions).
- `scripts/ci_target.py` (CI, NeoForge 1.21.1) also builds a second mob with `kit boss` and requires its four GameTests.
- Commands no longer stop on a mod file name outside the console's code page: such characters are printed escaped.
- `guide api`: boss bar, entity events as a one-shot client signal, camera angles and music selection signatures.
- Guides: `launchers` (preflight, working a crash chain, position-addressed injectors that break across loader updates), `performance` (tick functions, reading the two mod lists), `mobs` (measure the bar first, boss encounters, oriented parts, paint detail), `testing` (failure causes).

## 1.8.0 - 2026-12-01

Server tick lag. No command or option was removed.

- New `lag` (read-only): for high FPS with slow or frozen mobs, crops and machines.
  - `--log LOG` (latest.log, debug.log or a launcher console paste) reads the "Can't keep up!" lines with the rule that writes them (more than 2 s behind and 300 completed ticks since the last warning, then the backlog is forgiven): each warning window gets its completed ticks and average TPS, and a backlog far above what a steady overload builds is reported as freezes.
  - `--profile FILE.sparkprofile` splits the server thread into tick work, chunk waits inside the tick, chunk waits between ticks (tasks another thread queued with an off-thread getChunk) and idle, and lists the heaviest mods inside the tick. Average MSPT leaves the between-ticks time out, which is how a server shows 15-30 ms MSPT while freezing for 20 s.
  - `--dumps DIR` reads jstack / jcmd thread dumps taken during freezes and names the code that makes the server thread generate chunks for another thread (the first mod frame below `ServerChunkCache.getChunkOffThread`).
  - `--instance PATH` adds CPU threads, Distant Horizons and C2ME thread counts, render and simulation distance and commonly tick-heavy mods, reported as leads, not measurements.
- New `guide performance`: telling tick lag from frame-rate lag, reading the warnings, measuring (world copy, spark, thread dumps, ticks per wall second next to MSPT), and the causes found so far. Measured: a worldgen feature that asks the server level's StructureManager from a generation thread froze a 1.21.1 pack for 11-21 s every half minute under Distant Horizons' FEATURES generation; a mixin that answers from the generation region brought it to a steady 20 TPS.
- `plan` routes tick-lag phrasings (TPS, tick rate, "can't keep up", lag, MSPT) to `lag` without creating a project.
- `guide libraries`: the Distant Horizons thread settings there were measured on frame rate; it now says to check TPS as well.

## 1.7.0 - 2026-12-01

Disk use and reproducible builds. No command or option was removed.

- Builds use your shared Gradle cache: `GRADLE_USER_HOME` when set, else `~/.gradle`. Until now every toolkit copy kept its own cache in `local/gradle` (several GB per copy, duplicating the shared cache). Gradle keys its caches by content and version, so the location does not change what a build produces.
  - `MCFORGE_GRADLE_ISOLATED=1` keeps a private cache in `local/gradle` (CI uses it); `MCFORGE_GRADLE_HOME=DIR` names any other folder.
  - A shared home that carries its own `gradle.properties` or init scripts is not inherited: builds fall back to `local/gradle` and `doctor` says why.
  - `doctor` reports the cache in use (`gradle_cache`: path, mode, source) and notes an old `local/gradle` that can be deleted.
  - `sources` also looks in the shared cache for Fabric Loom and ForgeGradle source jars, then in an old `local/gradle`.
  - The JDK is chosen as before: the installed JDK of the target's major version (`JAVA_HOME`, Program Files vendors, the per-user JDK folder); Gradle never downloads one.
- NeoForge projects created by `init` / `quickstart` no longer put the datagen cache (`.cache/<hash>`, which records when data generation ran) into the jar. The MDK's exclude pattern was relative to the project while resource patterns are relative to each source folder, so it never matched and two builds of the same sources differed. Existing projects: change `exclude("src/generated/**/.cache")` to `exclude(".cache/**")` in `build.gradle`.

## 1.6.0 - 2026-11-26

Lessons from bringing newer Minecraft content into a 1.21.1 NeoForge pack. No command or option was removed.

- New `guide backport`: bringing content from a newer release into an older pack as one mod. Scope from the two versions' data-generator reports, reference sources for both (a throwaway project of the newer target; 26.x needs JDK 25), the vanilla-namespace decision and its checks, modules built in parallel worktrees with shared generated files rebuilt from the union of the content lists, converters checked against the older jar's own files, the 26.3 -> 1.21.1 format rules (recipes, loot tables, advancements, tags, block models, item definitions, equipment textures, signs, boats, worldgen features, noises, biomes, surface rules, structure templates, spawns, mob variants, AI, components), new overworld biomes through a TerraBlender region with the newer climate points, an API difference table (among others `Mob#stopInPlace` that keeps sliding, block entities lost when a block ages into the next of its family), GameTest pitfalls and what stays out of scope.
- New `packcompat PACK --minecraft V --out DIR` (or `--instance PATH [--apply]`, `--mod-jar JAR`): a resource pack whose models use a newer model format than the game reads renders those blocks as the missing model. The command applies the overlays the target reads, rewrites only the affected models (one rotation axis, angles clamped to the allowed steps, `shade_direction_override`, `light_emission`, texture objects) and, given the mod's JAR, replaces blockstates written for a snapshot of a block. Output is a small pack placed directly above the original; the original pack and `options.txt` are never changed. On a real pack it reproduced a hand-built overlay file for file.
- `links` (and `inventory --links`) report classes compiled for a newer Java than the instance runs (`java_too_new`, exit 1). The instance's Java comes from its own Java setting (the JDK's `release` file, nothing is run), else its launcher metadata or Minecraft version; `--java N` overrides. A JAR that registers such a class as a Java service is flagged as loaded at startup (seen: an OpenCL module compiled for Java 25 that made a Java 21 game exit at load without a crash report); a low-code module whose mixin plugin runs on this Java is reported as guarded and does not fail the check.
- `plan` routes backport requests to `guide backport` (and targets the older of two named versions), resource pack missing-model symptoms to `packcompat`, and silent exits at load to `links`.
- Guides: `guide packs` (newer-format models in resource packs, blockstate parse warnings that stay), `guide testing` (a KubeJS pack showcase: every block and entity on a grid, screenshots, model-error counts), `guide libraries` (C2ME worker count measured in flight; the OpenCL module in a Java 21 pack), `guide launchers` (the class-version check).
- README corrections and presentation (already on main before this release):
  - README rewritten around a cover image and proof from real runs: `doctor` and `plan`, a quickstart-add-tests-verify build that passes compile, package and server load, the `preview` renders that `add` writes, and the mob asset pipeline with its look sheet (`docs/presentation/`, not part of the package).
  - README corrections: the library catalog has about 70 entries (was "~60"), `setup-java` also provisions JDK 8, the core needs only the standard library while the mob pipeline creates its own environment with numpy and Pillow when the interpreter lacks them, and `links` is listed under what you can make.

## 1.5.3 - 2026-11-25

Pack lessons from a 1.21.1 NeoForge performance audit and a crash after a mod update. No command or option was removed.

- New `links --instance PATH` (or `--mods-dir DIR`, `--json`; also `inventory --links`): reads the class files of every installed mod, including jar-in-jar, and reports calls from one mod into another that the installed version no longer has: missing methods, fields and classes, and abstract interface methods an implementing class lacks. These are the `NoSuchMethodError`, `NoClassDefFoundError` and `AbstractMethodError` crashes that appear after an update even though every declared version range is satisfied. References that a mixin may add at runtime, or that leave the scanned jars, are counted as unresolved rather than reported. Exit 1 when it finds a broken reference. A 221-mod pack scans in about 9 seconds. On a real pack it flagged a Sodium beta that renamed `VertexBufferWriter.push`, which three installed mods still called.
- `plan` routes crash text with those errors, and "mod update", to the link check.
- `guide libraries`: the performance section is rewritten from moving-camera measurements. It covers measuring in motion; Sodium betas with closed-source mods built against the Sodium API; measured results for DLSS and FSR upscalers; where far terrain starts with Distant Horizons under a shader pack (the pack's own DH program decides, not `DistantHorizons.toml`); Distant Horizons generation threads; Physics Mod vine and ocean costs; and why Rust rewrites are not an option for a modded pack. Replaces the 1.5.1 advice to keep `overdrawPrevention` at 0.5.

## 1.5.2 - 2026-11-24

Lessons from six more mod builds and a pack audit (NeoForge 1.21.1, GeckoLib 4.9.3 and 4.9.4). No command or option was removed.

- Several mobs in one pipeline: `pipeline PROJECT --mob NAME --add` puts another mob in `mobs/NAME/` beside `mob/` with one shared `lib/`. Every command runs once per mob in its own process (`--mob a,b` selects); per-mob `build/` and `media/` folders, optional per-mob `palette.json` and spring gains; plan and release run once. Single-mob pipelines are unchanged.
- Fixed: `lib/rigtools` imported `mob/rig.py` at import time, so a mob module that imported `lib.animtools` met a half-initialised module; the rig is now read on first use.
- Fixed: kit `springs` peaks rose with the frame rate. Frames shorter than the 4 ms sub-step dropped their force; the force is now averaged over every frame since the last sub-step (same scene: 0.81 at low fps, 1.9-2.3 at high fps before).
- `lib/ik.two_bone` returns the Euler representative nearest the rest pose, and `two_bone_blend` the one nearest its start, so blends and additive offsets take the short way round (an arm reach swung through the body before). New `animtools.nearest_euler`.
- `lib/voxel`: fine cells search finer sub-pixel offsets, so small parts no longer run out of clash-free shifts.
- `mob/sounds.py` patterns may name another mob's folder (`"other_mob/step_*"`): a shared sound bank with a pitch offset.
- Devshots: the screenshot world is NORMAL difficulty (peaceful deleted hostile subjects and actors mid-scene) and the script clears world-generation mobs before the first summon.
- `deploy` checks the JAR's required dependencies against the instance (missing or outside the declared range is a mismatch), refuses `--apply` while a game runs from the instance (`--allow-running` overrides) and records each deploy in `mcforge-deployed.json`.
- `inventory` reports `dependency_problems` for the whole pack, `deployed_missing` (deployed mods a launcher reinstall or pack update dropped) and `fml` for libraries FML loads through their manifest or a loader service; such a multi-loader library with only `fabric.mod.json` is no longer listed as Fabric-only.
- Guides: GeckoLib 4.9.4 compatibility (signatures and glow-mask builder compared with 4.9.3), `GeoObjectRenderer` re-render offset, holding entities by riding, synced attachments, replacing any mob's look at render time, a layer on every renderer, bosses, titans, block-textured creatures, block sound types, shared sound banks, interrupted audio jobs, scene hygiene.

## 1.5.1 - 2026-11-24

Library catalog and guide notes from a 221-mod NeoForge 1.21.1 pack audit. No command changed.

- `libs` catalog: new `performance` category with Lithium, ModernFix, FerriteCore, ImmediatelyFast, EntityCulling, Sodium Extra, BadOptimizations and Structure Layout Optimizer; rendering entries for Distant Horizons and Physics Mod; `probejs` for KubeJS and `resourceful-config`. Titles, licences and Minecraft ranges are read from Modrinth; 71 entries (was 59).
- `docs/LIBRARIES.md`: performance-stack and rendering-boundary rules measured on the pack - Lithium/ModernFix duplicate mixins, only one render-scale/frame-generation mod (DLSS measured at 51.9% of the render thread and 178 -> 84 fps under shaders), Distant Horizons `CHUNKS_ONLY` with custom worldgen, cave culling and overdraw/fade settings for the vanilla border, Physics Mod ocean off under shaders, orphaned-library check, spark profiling.

## 1.5.0 - 2026-11-18

Lessons from two more GeckoLib mob builds (NeoForge 1.21.1, GeckoLib 4.9.3), turned into pipeline steps, a kit and guide notes. No command or option was removed.

- New pipeline step `cubes` (part of `all`): `gen/<Mob>Cubes.java` lists, for every layer texture (glowmask, overlays), the cubes that carry its texels. New kit `passes` (`CubePasses`, also part of `geomob`): a glow layer and an overlay redraw that draw only those cubes; the geomob renderer implements the cube filter. Measured in the builds: glow 1.55 -> 1.03 ms per instance, three overlays 3.45 -> 1.17 ms.
- New pipeline step `audio`: `audio export [STAGING]` writes a staged sound set into the mod (35 Hz high-pass, silence trim, RMS levelling per class, soft limiter, mono Vorbis, only changed files); `audio --validate` fails on silent, clipping, very short or non-mono files and on variants that are copies.
- `audio-check` reports variants of one event that are the same audio (same bytes, or the same decoded samples with FFmpeg).
- Pipeline rig: an optional rest rotation per bone (`(name, parent, pivot, (rx, ry, rz))`, mirrored for `_L` bones) written to the geometry and the Blockbench export; parts marked `local=True` stay out of ambient occlusion and the body union.
- Fixed: `lib/ik.two_bone` turned the middle joint away from the pole for the default negative flex range. The joint now points toward the pole for either sign; projects that mirrored the pole to compensate should un-mirror it.
- Fixed: glow rendered dark. GeckoLib 4.9.3 takes a glowing texel's colour from the base texture and only its alpha from the glowmask; the painter now copies the glow colour into the base texture (found by a client night shot of the selective glow pass).
- Animation export unwraps key rotations to the nearest equivalent Euler triple, so IK output no longer makes GeckoLib's controller transitions spin.
- Project commands without patching `lib/`: an optional `mob/commands.py` (`COMMANDS`, `ALL_ORDER`). The sprites step calls `mob/sprites.py` `write_particles()` when present.
- `mob/sounds.py` PLANNED: events still being made are reported, never an error and never in `sounds.json` (fixes `sounds --validate` failing on listed events without files).
- `lib/palette.py`: `ramp_from_image` measures anchors by default (circular-mean hue, median mid-tone saturation, percentile lightness, evenly spaced steps) with `hsv_filter` for material pixels; k-means stays available as `method="kmeans"`.
- `devshots`: an opt-in `audio` scene plays every sound event of the mod (`verify --client --scenes audio`, then `devlog`); `DevShots.named(scene)` for scenes a plain run skips.
- Guides: body types by region mapping, angled crisp parts, palette review of dark bands, dense sampling of contact clips, block-to-prop hand-offs from one definition, sequences as server tick tables with one abort path, POI lookups, no float world positions, overlays on game time (`mobs`); emissive pass order and glow keyed to the real texture (`entities`); pitch ceilings and the shift limit, staging, copies, levels (`audio`); scene cleanup and window focus (`testing`); vegetation instead of structures and proving it (`worldgen`).

## 1.4.1 - 2026-11-17

- `verify PROJECT --client` turns NeoForge's early loading window off in the screenshot run's game directory (`run-devshots/config/fml.toml`, `earlyWindowControl = false`). With the GPU busy, the early window could fail to hand over to the game window and show an error dialog; the unattended run then hung until it was killed. Only that line of the file is changed.

## 1.4.0 - 2026-11-17

The reusable parts of seven finished GeckoLib mob projects (NeoForge 1.21.1, GeckoLib 4.9.3), turned into commands. Each of those projects rebuilt the same asset scripts, physics classes, screenshot driver and log checker; they now ship with the toolkit.

- New `pipeline PROJECT --mob NAME`: scaffolds `asset-pipeline/` beside the project, a code-driven generator set the project owns. `lib/`: vectorised implicit shapes, the voxeliser (partition per blob, sub-pixel placement, buried faces dropped), a 3D texture painter with palette ramps, glow masks and a UV test texture, a preview renderer with the game's entity lighting, an animation toolkit (clips as functions of time, easing, grounding, key reduction, events exported as server tick constants and client timeline instructions), two-bone IK for solved contact, pixel-art helpers for item, particle and GUI sprites, sounds wiring (`sounds.json`, subtitles, a self-registering sounds class), an NBT structure writer, spring tuning from the client trace, release staging from the verified receipt and plan helpers. `mob/`: a small example creature to replace. `build_assets.py all --validate` is the offline gate (rig rules, cube budget, UV bounds, `model-check`, palette, loop continuity, grounding, look checklist). It needs numpy and Pillow and creates its own virtual environment; the toolkit core stays standard-library only.
- New `kit PROJECT bonemath|trace|springs|layer|geomob`: Java kits for GeckoLib mobs. `BoneMath` (same-frame bone transforms, model to world, chain segments), `SpringBones` (data-driven secondary motion: measured acceleration, fixed 4 ms steps, hitch and teleport guards, soft clamps, a traced tuning statistic), `SharedBoneLayer` (a second geometry that follows the main bones), `DevTrace`, and `geomob`: a compiling GeckoLib mob skeleton (entity with base and action controllers and server-timed contact, model with head look and springs, renderer, self-registering content class, spawn egg, lang, loot table, dependency declaration).
- New `kit PROJECT home --mob NAME`, the pipeline's `world` command and `guide worldgen`: a mob that belongs to a place. A home block whose block entity forms the mob, adopts an existing one and re-forms it (instead of an entity stored in a structure template); a structure type that anchors a template to a natural fluid surface read from the generator's base column (cave lava, the Nether lava sea, water), with its template piece; structure templates built from code with the structure, structure-set, template-pool, biome-tag and natural-spawn data, validated for the "all four files" rule; GameTests that the home forms exactly one resident and that the fluid scanner obeys its rules.
- `verify --client --world normal`: the screenshot run in a normal-terrain world with structure generation on (the flat test world has it off, where a structure's placement check passes but nothing ever generates). The engine gains a bounded `locate` step that logs a trace and flies the camera to the structure.
- `devshots` is now a scripted engine plus a scene script the project owns: `DevShots.java` (replaced by `--force`) plays steps built in `DevScenes.java` (never overwritten): commands, camera stations, framed shots, server-side actions, burst frames, trace lines. Starter scenes: turntable, UV orientation proof (including straight above and below) and night. `verify --client --scenes a,b` runs chosen scenes; the receipt records the filter and warns about runs of identical consecutive screenshots (a clicked window freezes the camera). `s.tag("name")` labels the trace lines of a scene; the spring solver ignores the velocity step of a scripted teleport.
- New `devlog PROJECT [--rules FILE] [--gate NAME]`: gates the client run's log. Built in: the script finished, no exception names the mod or its libraries, no sound event without a sound, no missing model or texture. With a rules JSON it checks `MCFORGE-TRACE kind key=value` lines: bounds, counts, distinct values, per-group reductions (last, max, p90 ...) and ratios between selections, with a per-kind summary for choosing thresholds.
- New guides: `guide worldgen` (above), `guide mobs` (the build path and order of work for a character mob, modelling, texture, animation, secondary motion, behaviour, proof) and `guide api` (verified NeoForge 21.1.265 and GeckoLib 4.9.3 signatures and behaviours, with the commands to re-verify them). `guide list` shows all guides, including private ones on the machine: Markdown files in `local/guides/` beside the toolkit or in folders named by `MCFORGE_GUIDES` load through `guide NAME`, are never packaged and survive updates. `plan` routes character-mob requests to the new path and names local guides.
- `voxel`: new shapes `intersect`, `halfspace` and `torus`, per-blob `texels_per_pixel`, and a white band on the UV test texture that shows where v starts.
- Fixed: the per-face UV direction of top and bottom faces. GeckoLib 4.9.3 maps `up` with u toward -X and v toward -Z and `down` with u toward -X and v toward +Z (read from its quad builder); `guide entities` and `preview` had both faces wrong, so previews of non-symmetric top or bottom textures were mirrored.
- Fixed: `voxel` placed blobs so that same-facing faces could sit 0.005 px apart while `model-check` flags anything under 0.01 px; the placement window is now 0.012 px.
- Fixed: `libs --add SLUG --version NUMBER` wrote the version number into the Gradle coordinate, which can resolve another loader's file. It now resolves the release of that number for the project's loader and writes its version id.
- Fixed: the screenshot driver waited forever on a new game directory, which opens the accessibility onboarding screen before the title screen.
- `guide entities`: a second geometry must come from `GeckoLibCache` (not `GeoModel.getBakedModel`), glow masks must be non-empty and the base texture's size, tracked bone matrices lag a frame and carry an offset in their rotation part, frame-rate independent spring filtering, the traced tuning statistic. `guide testing`: the scripted driver, `devlog`, repeatable scenes, harness habits that removed flaky runs, a run with the target pack's mods loaded. `guide audio`: levelling short sounds by RMS, vanilla loudness targets, take selection by measurement, staging generated audio outside the mod.

## 1.3.1 - 2026-11-15

Maintenance release from a full audit. No command, option or file format was removed.

- Fixed: the installed launcher (`Minecraft-Forge.cmd` / `Minecraft-Forge`) changed into the install folder, so a relative path such as `pack mypack` wrote inside the toolkit install. It now runs in the caller's folder and finds the package through `PYTHONPATH` (`-P`, so a folder named `mcforge` beside you cannot shadow it). Reinstall with `install --force` to get the new launcher.
- Fixed: malformed input (a truncated PNG, a lock file without `mod_id`, two keyframes at one time) printed a Python traceback and exited 1, the code for "problems found". Every command that cannot run now prints one JSON error line and exits 2; exit codes are documented in the README.
- Fixed: `search` always filtered to NeoForge. New `--loader neoforge|fabric|forge|quilt` (default unchanged).
- Fixed: `pack PATH --zip` named the archive `My.zip` for a folder `My.Pack`, and refused an existing ZIP only after writing the pack folder. It now writes `PATH.zip` and checks first.
- Fixed: `targets` and `doctor` reported no loader version for the Fabric targets; they now show Fabric Loader 0.20.1, the version the templates pin.
- Fixed: a fetched Fabric template compared Loom versions as text (`1.5.8` counted as newer than `1.19`).
- `deploy --apply` also backs up a file that already has the destination name but was not recognised as this mod, instead of overwriting it.
- `verify` replaces a lock left by a killed run (its recorded process no longer exists) and notes it in the receipt; a live lock names its run, process and path. `verify --check` accepts the project path in any letter case on Windows.
- `add`, `asset`, `bbmodel` and `voxel --project` refuse a project inside a launcher instance or behind a link, like `init` and `verify` already did.
- `scripts/package.py` hash-checks all seven bundled templates, not only the default one.
- `install` lists the backups earlier updates left (`backups`); the README covers update and removal.
- CI runs once per commit (pushes to main and pull requests), not again for tags and pull-request branches.

## 1.3.0 - 2026-11-14

Lessons from a large animated GeckoLib companion mob (NeoForge 1.21.1, GeckoLib 4.9.3), turned into commands.

- New `voxel SPEC.json`: implicit shapes (ellipsoids, superellipsoids, tapered capsules, boxes, unions, smooth unions, subtractions) become voxel cubes for GeckoLib: a greedy partition per blob (no self z-fighting by construction), a checked sub-pixel offset per blob against earlier blobs, buried faces left out of the per-face UV map (GeckoLib builds no quad for them), a packed texture, a UV test texture, a Blockbench project and a `model-check` report. Example: `templates/voxel/example.json`.
- `preview` renders GeckoLib `.geo.json` with the game's entity lighting (`--vanilla-light` for other models), poses it from an animation (`--animation FILE --clip NAME --time T`), skips missing faces like GeckoLib, and is much faster on large models.
- New `ground`: keys the root bone so the lowest leg point sits at y = 0 on every keyframe of the chosen clips. Its pose evaluator (Blockbench space, GeckoLib's Z-Y-X rotation order) reproduced in-game-proven root offsets of a shipped 941-cube model to within 0.001 px.
- New `audio-check PROJECT`: `sounds.json` events against registered `SoundEvent` ids and OGG files, plus channels, sample rate, duration, streaming and (with FFmpeg) loudness spread.
- New `devshots PROJECT` and `verify PROJECT --client` (NeoForge 1.21.1 with the test mod): a generated development-only client run creates a flat world, photographs the subject from ten stations and quits; the receipt records the screenshots and `client_load: passed`. First run here: a generated `add mob` creature rendered in a real client.
- `guide entities`: voxel modelling, preview lighting, grounding, underwater breathing tag and water movement attribute, attack reach, `TamableAnimal` sitting and guard goals, custom-coloured drip particles. `guide testing`: mock players are not in the level, fast-pass guards, `time set` delay, camera distances, richer scene recipes, dev-run log noise. `guide audio`: `audio-check`, shared-GPU generation, deriving variants, loudness matching. `guide workflow`: `python -I` and sibling imports.
- Public text: the code of conduct is reworded in neutral terms, and the release hygiene gate now rejects a list of blocked words (stored only as hashes) in every tracked file.

## 1.2.0 - 2026-11-14

Lessons from a finished GeckoLib horse mob (NeoForge 1.21.1, GeckoLib 4.9.3).

- Fixed: `guide testing` put the arena's centre at `(7, 1, 7)`, which is the floor block. GameTest positions are relative to the structure block and the template sits one block above it, so mobs stand at y = 2; a mob at y = 1 suffocates in the floor. The starter and `tests` now ship `ArenaTests` with `STAND = (7, 2, 7)`, `FLOOR`, and a regression test that keeps a horse there for 100 ticks and requires it alive, unhurt and on the floor (run in CI on Windows and Linux).
- New `--no-examples` for `init` and `quickstart` on every target: no example block, item, creative tab or their names (NeoForge/Forge main classes keep their empty registers and config; Fabric skips the generated examples). With `--with-tests` the test mod keeps the arena, report writer, load test and arena test, without the example recipe provider and its two tests. CI now builds and server-loads every MDK target this way.
- New `model-check FILE`: lists z-fighting (same-facing, coplanar, overlapping faces) in a `.bbmodel`, `.geo.json` or block model, skips overlaps another cube covers (containing or touching them from outside), and exits 1 while any remain.
- `verify` excludes every root `run-*` game directory (for example `run-devshots/`), so a screenshot run between `verify` and `verify --check` no longer invalidates the receipt.
- Fixed: `Minecraft-Forge.ps1` aborted a successful run under Windows PowerShell 5.1 when the caller merged stderr (`2>&1`): the first progress line became a terminating error. The `gradle` command now prints its log path and exit code on stdout; JSON commands keep progress on stderr, and `MCFORGE_INFO=off` hides it. `sources --project PATH QUERY` prints each `Source:` header on stdout with its matches.
- `doctor --project` warns when `gradle.properties` starts with a UTF-8 byte-order mark (Windows PowerShell 5.1 `Set-Content -Encoding utf8`) and refuses to read pins when Gradle would lose the first property.
- `guide testing`: client screenshot driver keeps running unattended (no pause on lost focus, closes the pause screen), entity tags are server-only, deterministic actions through the integrated server, breeding and natural-spawn GameTests. `guide entities`: client-side animation predicates read synced state only, horse flags, GeckoLib baby scaling, layer re-rendering, glowmask per texture variant, cutout per-texel alpha, keyed-plus-procedural bone drift, UV directions per face, spring tuning target, rideable horse values, horse armor on a custom model, inverted-hull outline glow. `guide tools` and `guide workflow`: Windows PowerShell 5.1 pitfalls.

## 1.1.0 - 2026-11-13

- New `guide entities`: GeckoLib entity work measured on NeoForge 1.21.1 / GeckoLib 4.9.3: the JSON sign conventions for scripted `.geo.json` and animation files (rotation `[-x,-y,z]`, pivot `[-x,y,z]`, additive animation rotation, unchanged face keys), head look from `EntityModelData`, controllers and triggered actions, prop swaps, translucent render type, z-fighting checks, spring-based secondary motion, villager-brain goals, village spawning at meeting points.
- New `guide audio`: `sounds.json` and `SoundEvent` wiring, mono OGG Vorbis encoding without shell quoting traps, synthesis recipes for original effects, and voice generation practice (non-verbal tags, one reference voice, scored takes).
- `init --with-tests` / `quickstart` also write an `arena` GameTest structure (15x7x15, smooth-stone floor) so mobs are not boxed in by the 3x3x3 `empty` template; `verify` and `scripts/verify_starter.py` reject it in the mod JAR.
- `guide testing`: entity/AI GameTest pitfalls (far-from-origin plots break pathing and line of sight; zombies burn in daylight) and a client screenshot automation run. `guide workflow`: larger content mods, asset generators and deliverable layout.
- `plan` routes animation and sound requests to the new guides.

## 1.0.2 - 2026-11-13

- `setup-java` installs JDKs into one per-user folder (`%LOCALAPPDATA%\Minecraft-Tools\jdks`, `~/.local/share/minecraft-forge-jdks`, or `MCFORGE_JDK_ROOT`) that every copy of the toolkit reads, so a clone and an installed copy share them. JDKs in an older copy's `local/tools/` are still found by that copy.
- `install --force` keeps the previous install's `local/` folder (Gradle cache, fetched templates) instead of leaving it in the backup.

## 1.0.1 - 2026-11-13

- Release checksum files (`.zip.sha256`) are written with LF line endings on every platform, so `sha256sum -c` works on Linux and macOS. `verify_package.py` now rejects a CRLF checksum file and one that does not match the ZIP. The 1.0.0 release's checksum asset was replaced with an LF copy of the same hash; its ZIP is unchanged.

## 1.0.0 - 2026-11-13

First stable release: one workbench for NeoForge, Fabric and Forge.

- **Loaders and versions.** Seven bundled targets from pinned official templates (NeoForge 1.21.1/26.3, Fabric 1.20.1/1.21.1/26.3, Forge 1.20.1/26.3) via `init`/`quickstart --loader --minecraft` or `--target`; `targets` lists them; `--fetch` resolves any other official template on demand. Fabric Loom and ForgeGradle version ranges/snapshots are replaced by exact releases. Project locks, drift detection and `updates` cover all three build systems.
- **Content.** `add` writes blocks, items, food, swords, pickaxes, axes, shovels, hoes, toolsets, armor sets, furniture (8 shapes, facing, collision) and mobs (3 rigs, AI goals, model, renderer, spawn egg) with assets and data for the project's exact version, and compiling Java on NeoForge 1.21.1, Fabric 1.21.1/1.20.1 and Forge 1.20.1.
- **Blockbench and previews.** Furniture and mobs ship `.bbmodel` projects; `bbmodel` imports block and entity projects back (exact round trip, Blockbench's own export arithmetic); `preview` renders models and textures without the game.
- **Libraries.** `libs`: catalog of ~60 popular libraries read from Modrinth; `--resolve` and `--add` write an exact Modrinth version id with the right Gradle configuration per build system.
- **Packs.** `pack` creates resource packs (with procedural retextures), data packs and Iris/OptiFine shader packs; pack formats, folder names and recipe JSON shape are read from each release's client JAR (1.14 to 26.3).
- **Launchers.** `instances` reads ATLauncher, Prism/MultiMC, CurseForge, Modrinth App and the official launcher; `deploy` copies a verified JAR into an instance with a backup, only with `--apply`.
- **Evidence.** Receipts record compile, package, server load, client load and gameplay as separate tiers. Fabric projects get Fabric's official game-test wiring and a load test; `tests` adds one to NeoForge 1.21.1; `verify --load` boots the game-test server elsewhere. A server that did not start can no longer pass.
- **Tooling.** `plan` routes a request before any file is written; `capabilities` is generated from the parser. JDK discovery covers common vendors, CI and Linux/macOS layouts; `setup-java --major 8|17|21|25` on Windows, Linux and macOS. Every local JDK is offered to Gradle as a toolchain.

## 0.4.1 WIP — 2026-11-12

- Fix `Minecraft-Forge.ps1` under Windows PowerShell 5.1. Every command failed with `NameError: name 'mcforge' is not defined`, because that shell removes the double quotes inside an argument passed to a native program and the launcher carried its Python start-up code in one. The launcher now runs the package with `python -m`.
- Add a launcher regression test that starts the script through `powershell.exe -File` from a folder whose name has a space, `!` and parentheses, and checks the exit code and that arguments arrive unchanged.

## 0.4.0 WIP — 2026-10-31

- Add `asset`: deterministic, standard-library-only 16/32 px textures, block/item models, blockstates, language entries, block loot tables and an asset manifest. No paid service or downloaded art.
- Add `quickstart`: create a pinned `--with-tests` project and dress its example block/item in one command.
- Add `install`: copy the portable product into a versionless local root with a launcher and a timestamped backup on update. No PATH or global settings changes.
- Report optional free asset tools (`magick`, `ffmpeg`, `blockbench`, `krita`, `gimp`, `audacity`) from `doctor`.
- Add asset, install and CLI regression tests plus the free-asset guide.

## 0.3.2 WIP — 2026-10-31

- Replace the generic Contributor Covenant with the project's own code of conduct: any content is allowed except backdoors, content that exploits minors, malware and hidden destructive behavior.

## 0.3.1 WIP — 2026-10-31

- Add a Contributor Covenant 2.1 code of conduct and a short credits index pointing at the existing third-party notices.
- Add a release-hygiene gate that rejects tracked build artifacts, local paths, stale legacy-account links, unexpanded manifest versions and credential-shaped strings; run it in CI.
- Document the workbench's scope and explicit non-claims in the README.

## 0.3.0 WIP — 2026-10-29

- Add project-aware diagnostics and complete target locks for new projects, including Gradle distribution, wrapper, ModDevGradle and mappings. Legacy locks remain readable with an explicit warning.
- Add explicit, read-only upstream update checks with same-branch NeoForge candidates and separately reported port targets.
- Add `verify` to run datagen, configured GameTests and build, then bind source, generated files, actual XML cases, JAR and logs into a verification receipt. `verify --check` rejects changed evidence; failed or interrupted runs invalidate prior success.
- Resolve prepared Java sources from the exact project's NeoForge version. Preserve direct source-path searches.
- Allow a small set of native Gradle diagnostic flags; retain complete per-run logs and stop owned workers on interruption.
- Exercise new commands, stale evidence and failure handling in offline tests, portable package checks and real NeoForge CI.

## 0.2.0 WIP — 2026-10-27

- Add opt-in `init --with-tests`: isolated development mod, two GameTests, a working recipe data provider and XML test reporting. Bare scaffolds retain their existing behavior.
- Generate nine example items from one example block; test registration, placement, successful crafting and rejection of unrelated input.
- Add starter verification for actual generated JSON, nonempty passing XML results, final JAR contents and exclusion of development classes/structures.
- Exercise the full datagen → GameTest → build → artifact-inspection path in CI; include and verify the templates in portable packages.
- Preserve custom Java packages containing the MDK's example mod ID; allow 0.x production versions in the development test-mod dependency.
- Handle proven transient Windows sharing locks during final project publication with a bounded retry, retaining no-overwrite and persistent-error behavior.

## 0.1.0 — 2026-10-27

- Public WIP repository preparation: Windows/Linux CI, real NeoForge build check, package proof, contribution/security policies and roadmap. No stable release declared.

- Initial NeoForge 1.21.1 CLI workbench, pinned official ModDevGradle MDK and target lock.
- Read-only ATLauncher/JAR inventory; source search, library discovery, runtime diagnostics and foreground Gradle workflows.
- Focused agent instructions, test/evidence guidance, optional verified local Java provisioning and portable packaging.
- No standing MCP, global settings changes, launcher deployment or public publication.
