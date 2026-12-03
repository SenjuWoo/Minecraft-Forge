# Roadmap and status

## Available in 1.0.0

- Seven bundled targets from pinned official templates: NeoForge 1.21.1 and 26.3, Fabric 1.20.1, 1.21.1 and 26.3, Forge 1.20.1 and 26.3. On-demand `--fetch` for any other official template.
- `add` for blocks, items, food, tools, toolsets, armor, furniture and mobs, with Java on NeoForge 1.21.1, Fabric 1.21.1/1.20.1 and Forge 1.20.1, and version-correct assets/data everywhere.
- Blockbench import/export (`bbmodel`, generated `.bbmodel` projects), software previews, procedural pixel art.
- Library catalog (~70 projects) with exact Modrinth resolution and `build.gradle` integration.
- Resource, data and shader pack scaffolds with pack formats read from the game.
- Launcher discovery (ATLauncher, Prism/MultiMC, CurseForge, Modrinth App, official) and a backed-up `deploy`.
- Verification receipts with separate evidence tiers; headless server-load proof on every bundled target.
- JDK 8/17/21/25 discovery and verified provisioning on Windows, Linux and macOS.

## Added in 1.1.0

- `guide entities`: GeckoLib geometry/animation coordinate conventions for scripted assets, head look, triggered actions, prop swaps, translucent rendering, spring-based secondary motion, villager-brain goals and village spawning.
- `guide audio`: `sounds.json` and registry wiring, OGG encoding, synthesized original effects, voice generation practice.
- `--with-tests` ships a 15x7x15 `arena` GameTest structure; `guide testing` covers entity/AI GameTests and a client screenshot automation run.

## Added in 1.2.0

- `ArenaTests` with the arena's correct stand height and a regression test; `--no-examples` for projects that start from scratch; `model-check` for z-fighting; `run-*` game directories excluded from receipts; PowerShell 5.1 launcher and BOM fixes; client-run and GeckoLib lessons in `guide testing` and `guide entities`.

## Added in 1.3.0

- `voxel` (implicit shapes to z-fighting-free GeckoLib voxel models), `ground` (planted animations), `preview` for `.geo.json` with game lighting and poses, `audio-check`, and a generated client screenshot run recorded by `verify --client`.

## Fixed in 1.3.1

- Installed launcher keeps the caller's folder; one JSON error contract with documented exit codes; `search --loader`; `pack --zip` naming; Fabric loader versions in `targets`; stale verification locks; deploy never overwrites; write guards on every content command; every template hash-checked when packaging.

## Added in 1.4.0

- `pipeline` (a code-driven asset pipeline scaffold for GeckoLib mobs), `kit` (Java kits: bone math, spring solver, shared-bone layer, trace, a GeckoLib mob skeleton), a scripted `devshots` engine with scene filters, `devlog` (a rules gate over the client log), `guide mobs` and `guide api`, `kit home` and the pipeline's `world` step (home block, structures from code, lava and Nether anchoring), `verify --client --world normal`, `guide worldgen`, private local guides, more voxel shapes; the top and bottom face UV direction corrected.

## Added in 1.5.0

- Selective glow and overlay passes (`cubes` step, `passes` kit), the pipeline `audio` post-processor and validator, copies in `audio-check`, bone rest rotation, the IK pole fix and Euler continuity, project commands in `mob/commands.py`, planned sound events, palette anchors, an opt-in audio scene.

## Added in 1.6.0

- `guide backport` (newer Minecraft content in an older pack as one mod), `packcompat` (a resource pack's newer-format models rewritten into an overlay pack), the class-version check in `links` (classes compiled for a newer Java than the instance runs), plan routes for both.

## Added in 1.10.0

- The command line as a contract (JSON usage errors with a working example, quiet stderr, `failures` lists from `verify` and `self-test`, `doctor` checks by cause), a parallel `self-test` with `--quick`, packages rebuilt byte for byte with a checksum and a receipt, one install rollback, a scaffold with no example leftovers and a first commit, `texture-check`, the machine lock around client runs.
- Next: an off-screen window for the client run (the lock stops two runs colliding; the window still takes focus), one archive walk shared by `preflight` and `links`, a pin refresh (newer loader, Gradle plugin and library releases exist; pins move only through the template refresh and all seven targets).

## Added in 1.9.0

- `preflight` (launch-blocking faults in a mod set, last-launch reader), `study` (the measured bar of finished mods), `kit boss` (boss encounters), oriented parts and paint detail in the asset pipeline, tick-function findings in `lag`, failure causes in `verify`.
- Next: a detached client run with a receipt and per-stage timing, a client proof of the boss kit's shake and music.

## Added in 1.8.0

- `lag` and `guide performance`: server tick lag from logs, spark profiles, thread dumps and the instance thread budget.

## Added in 1.7.0

- Builds use the shared Gradle cache by default (`MCFORGE_GRADLE_ISOLATED=1` for a private one); NeoForge jars no longer carry the datagen cache file, so rebuilds are byte-identical.

## Next

- Java kits for the 26.x targets (registration, item properties and equipment assets changed in 26.1+).
- Natural mob spawning, sounds and loot presets; ranged weapons; block entities with GUIs.
- `devshots` for Fabric and Forge targets, and a headless client run for CI.
- More furniture shapes and mob archetypes; animated textures.

Roadmap items have no promised dates. The project does not claim universal modpack compatibility or automatic crash repair.
