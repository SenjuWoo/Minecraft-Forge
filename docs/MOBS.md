# Building a character mob (GeckoLib, NeoForge 1.21.1)

The route for a mob with a custom model, keyframed animation, secondary motion, sounds and real behaviour. For a simple
mob on a vanilla-style rig, `add PROJECT mob NAME` is enough.

Read this page, then one guide per stage, when you reach that stage:

| Stage | Guide |
|---|---|
| Model and texture | `modelling` |
| Clips, springs, hanging parts, contacts | `animation` |
| Goals, state machines, sequences, vanilla traps | `behaviour` |
| Boss bar, phases, attack table, music, shake | `boss` |
| Homes, structures, natural spawns | `worldgen` |
| Sounds | `audio` |
| GameTests, client runs, traces | `testing` |
| Signatures, rendering conventions | `api`, `entities` |

**How good should it be?** As good as you can make it. Nothing in this toolkit is the level to reach or the way it has to be built:
it holds engine facts, traps and helpers, written by earlier builders. When you know or find a better way, use it.
Copying the body plan, construction, style or numbers of another mob, this owner's earlier ones included, gives every mod the same mob.

## The path

```text
minecraft-forge instances                                         # match the pack: Minecraft, loader, GeckoLib build
minecraft-forge quickstart <Mod>/source --mod-id ID --package PKG --name "Name" --no-examples --no-git \
    --description "One line for the mod list" --author "Owner"     # git init at <Mod> once asset-pipeline/ exists
minecraft-forge libs --add geckolib --project <Mod>/source --version <the pack's version>
minecraft-forge pipeline <Mod>/source --mob NAME                  # <Mod>/asset-pipeline: generators for every asset
python -I <Mod>/asset-pipeline/build_assets.py all --validate     # geo, textures, cube lists, animations, gen/ Java constants
minecraft-forge kit <Mod>/source geomob --mob NAME                # entity, model, renderer, registration, springs
minecraft-forge kit <Mod>/source boss --mob NAME                  # optional: boss bar, phases, attack table, shake, music
minecraft-forge devshots <Mod>/source --subject ID:NAME           # scripted client screenshot run
minecraft-forge verify <Mod>/source --client                      # compile, package, server, GameTests, screenshots
python -I <Mod>/asset-pipeline/build_assets.py shots              # contact sheets of that run
minecraft-forge devlog <Mod>/source                               # numbers from the client log
```

Around it: `kit PROJECT actions` (one-shot actions), `kit PROJECT home --mob NAME` (home block and structure), `kit PROJECT layer` (a
second geometry on the same bones), `kit PROJECT mesh` (draws meshes in a mob from an older kit), `texture-check`, `audio-check`.

Project layout: `<Mod>/source/` (the Gradle project), `asset-pipeline/` (generators, never shipped), `media/` (review images),
`mod/` (staged release), `docs/`, `reference/` (supplied material, read-only). `quickstart` commits into its own repository unless
`--no-git` is given; the real tree here is `<Mod>/`, so run `git init` there.

## Order of work

Risk first, art last. Each stage has its own proof.

1. **Brief to checklist.** Write `mob/look.py` CHECKLIST in the owner's words: one row per requested feature, mapped to the view that
   shows it. List the behaviour the same way, as planned GameTests. A feature without a row gets forgotten.
2. **Design.** Decide silhouette, forms, materials and what makes this creature unlike the last one, before opening `model.py` or
   reading what the helpers make: the design picks the construction, never the other way round. With references, name what
   each contributes. A plan that names a helper instead of a form ("body from lofts") has skipped this step.
3. **Rig and blockout.** Bones, pivots, swap groups in `mob/rig.py`; flat-colour masses in `mob/model.py`. `all --validate`, then the client `turntable` and `uv` scenes: orientation, scale against the
   hitbox, UV proof, once. Pixels per block are free: `SCALE` in `<Mob>Renderer.java` is 16 / (your px per block), and
   `PX_PER_BLOCK` in `mob/rig.py` is the px per block: `<Mob>Rig.MODEL_*` and `REACH_*` are then real blocks. An entity whose `modelBox`
   already multiplies by that scale keeps doing so without `PX_PER_BLOCK`; never both.
4. **The riskiest mechanic.** Whatever defines the mob (a chain, a transformation, a ranged attack, a two-entity
   interaction): one working slice in a real client, measured with traces, before final art. If it fails twice, take the
   planned fallback.
5. **Final form, then paint, then clips.** `sheets` and `anim sheet` after every change (seconds), the client run per stage
   (minutes). Criticise the sheet, fix the weakest thing, repeat.
6. **Behaviour** as server-side state machines timed by ticks, each with GameTests. The kit's entity (a walker with one melee
   swing and five clips) is a stand-in like the two boxes: replace its goals, attack and clip names with the design's.
7. **Secondary motion**, traced and tuned (`build_assets.py springs`).
8. **Sounds**: `build_assets.py sfx` synthesises a complete set first, so `audio-check` is green early; generated or
   recorded takes replace single events later.
9. **Release**: full scene run, `devlog` gate, `VALIDATION.md` with an honest untested list, `build_assets.py release`, then
   `deploy` only on the owner's request.

No client allowed (no display, or the owner said so)? Go on with the offline sheets, `verify` and GameTests, and list what only a client shows as
not run: glow, springs, head look, feet against ground speed, frame time.

Gate every milestone, not only the end: after a client-visible task run its scene and `devlog`; before a behaviour
milestone closes, `verify PROJECT --repeat 20` (stops at the first failing run) catches timing flakes. `verify --client --scenes ...`
also compiles, packages, loads the server and runs the GameTests, so a plain `verify` before it pays the build twice. After
editing the palette or a material, `build_assets.py stale` lists every output older than its inputs.

## Working in the pipeline

Everything of the mob is in `mob/`: `rig`, `model`, `paint`, `clips`, `look`, `sounds`, `sfx`, `sprites`, `world`. The docstring at the top
of each file has its conventions; the pipeline's own README lists commands and outputs.

`lib/` is refreshed by `pipeline --force`, so extend from `mob/`: a project command is a module there, listed in an
optional `mob/commands.py` (`COMMANDS`, and `ALL_ORDER` to put it into `all`). If `lib/` itself needs a change, mark each line
`[project patch]`, keep that project off `--force`, and send the finding to the toolkit's owner.

Several mobs share one pipeline: `pipeline PROJECT --mob second --add` creates `mobs/second/`; `--mob a,b` selects. Each has its own
`build/<mob>/`, `media/<mob>/`, optional `palette.json` and `spring_gains.json`; `plan` and `release` run once. `--layout mobs` gives the first mob
the same kind of folder, and moves an existing flat one there (`all --validate` then rebuilds identical resources). Shared
rigs or clip libraries go in a package of your own that the mob packages import. `sounds` merges into `sounds.json` and `en_us.json` in
place and keeps events it never wrote, with a warning.

## Blockbench round trip

Scripts are exact, mirrored and rerunnable; Blockbench is the better place to look from every side and touch up by hand.

1. `texture` writes `media/<mob>.bbmodel`: geometry, bone groups at the rig pivots, the texture, the glow mask as a second texture.
2. Open it in Blockbench, or through the `blockbench-live` MCP (`ai-tools blockbench-live --install`): move, add or delete cubes and meshes,
   fix UVs, paint, save to the same path.
3. `build_assets.py bbimport [FILE]` checks it against the rig and GeckoLib and makes it the source of geometry and texture; rig,
   clips and every validator run as before. `bbimport drop` returns to the generators.

`mob/rig.py` stays the authority for bones: every group must be a rig bone with the rig's pivot and rest rotation. Meshes come
back with their UVs; Blockbench keeps no normals, so their edges are lit by the default crease. Locators are skipped; colours outside the palette, shared or mirrored UVs and textures at a whole multiple of
the UV size are fine. `extra_textures()` overlays are not regenerated from an edit. `texture` never overwrites a file
saved in Blockbench since it last wrote it. Do shape work in code first: once an edit is imported it is the model.

## Studying other mods

`study JAR [JAR...]` prints how finished mods are built: models, bones, rotated cubes, clips and lengths, textures, sounds,
goal classes, boss bars, controllers, shake, structures, loot. Entries and class headers are read; nothing runs.

Use it to learn how something was made or to see what an encounter consists of. It says nothing about whether the result looks good, and
a popular mod is not automatically a good one: judge looks from pictures, take the idea you want, and leave the rest.

- `geo 0` with many Java model classes is a mod that builds its models in code.
- A bar held by a base class every mob extends counts only for mobs that override its gate (`hasBossBar`, `isBoss`).
- No classes and `functions N (runs every tick ...)` is a data-pack add-on; `lag --instance` measures its tick cost.

## Proving it

| Claim | Proof |
|---|---|
| Geometry is clean | `model --validate` (UVs, required bones, `model-check` zero) |
| It looks as asked | `sheets --validate` (every checklist row has a current view, every reference a compare sheet) and someone actually comparing them |
| Expressions and moods | a mood scene looping the synced states with `shotFramedAt(..., 0.9)` face shots: `shotFramed` aims at the hitbox middle and frames the chest of a tall mob |
| Orientation and UV | client `uv` scene, once per model |
| Nothing comes apart or sinks in | `jointcheck` and `posecheck --validate` (gaps and burials in numbers, clips and spring clamps) |
| Animation reads | `anim sheet`, then client burst frames per action |
| Behaviour | GameTests, one per rule; negative tests for the things that must not happen |
| Numbers | `devlog` rules over `MCFORGE-TRACE` lines: spring peaks, chain stretch, spawn offsets, frame rate with one and with eight instances (`s.perf("eight", 8, 60)`) |
| It exists in the world | `kit home` GameTests, then `verify --client --world normal` with a `locate` scene: structures only generate in a world created with them on |
| Nothing is missing | `devlog` built-ins: script finished, no exception naming the mod, no unknown sound, no missing model or texture |
| Sounds | `audio-check`; say "not listened to" until someone has |

## Planning and evidence

- A plan is a task table (`| ID | Task | Status | Depends on | Verify | Evidence |`) where every row has a command or file that proves it. `build_assets.py plan status` updates a row; `plan reprove` reruns every proof at the release commit.
- Keep the plan and state ledgers out of the commits whose hashes they record.
- Evidence tiers are separate claims: compile, package, server load, client load, gameplay. Report the ones that ran.
- GUI: check every screen at GUI scale 2 and 3 in screenshots; long text belongs in a side panel, not inside a 176 px frame.
- Every extra library is failure surface in a large pack: check first whether an attribute, a data component or an event does it.
- A client screenshot run proves rendering, not feel. Say what nobody has checked: sound by ear, the real pack, shaders, multiplayer.
