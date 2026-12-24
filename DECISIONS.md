# Decisions

## 1.22.0

- A mesh is one extra `GeoCube` at the end of its bone's cube list, not a new render path. Hidden bones, clips, springs, layers and the cube filter of the glow passes then work without knowing about it. The corner normals live beside it, because a `GeoQuad` holds one.
- The kit class wraps the namespace's baker instead of replacing it, so cubes are still baked by GeckoLib and another mod's models are not touched.
- UVs are straight views along one axis on the cubes' own texel grid, not a minimal-stretch unwrap. A texel can cover up to 1.7 times its length on a slanted face, and up to 2.9 times on a speck joined to the chart beside it; in return every material, face name, UV test and mirrored part works as on cubes, and charts line up without seams in the pattern.
- Whether a surface has an inside is decided per connected piece. One open-ended spike on a trunk made the whole bone count as open and hid everything pushed into it.
- Meshes are one more entry in the inventory of constructions, with what they leave (straight outline segments, puffy forms). They are not the default and no text ties them to a body part: that was the lock of 1.19 and of 1.20.

## 1.21.0

- No default construction. 1.20.0 replaced "everything goes to the voxeliser" with a table that sent every organic part to `loft`; the next mobs were plated tubes, and one project's plan quoted the guide as its design decision. A cure that names the other method is the same lock. The helpers are now an inventory with the artefact each one leaves, no text maps a body part to a function, and a test scans for it.
- No finished creature ships. "Read it for API use" did not hold: its body plan, part list and construction came back in new mobs. The two creatures are test fixtures in the repository only (`tests/pipeline_fixture.py`; the tests skip in a package); `helpers` prints the signatures an example was needed for.
- Corrected: "GeckoLib geometry has cubes only" (1.20.0 below, `guide mobs`) was wrong. GeckoLib 4.9.3 parses `poly_mesh` and its default baker ignores it; its quads take any four vertices and the baker can be replaced per namespace. The guides say so. A mesh path in the pipeline is not built.

## 1.20.0

- No house style. Every guide, template and example used to lead to the voxeliser, so every mob came out terraced whatever the brief said. The skeleton now offers methods per part with their costs and no default look; two examples in different styles show that neither is the standard.
- No quality ceiling. A number or a named mod written down as the bar becomes the most an agent aims for, and models improve faster than guides. Guides keep engine facts, traps and costs; `study` describes, it does not grade. A test scans the shipped text for the old phrasings.
- `loft` surfaces are trimmed plates, not meshes: the default baker takes cubes only (see 1.21.0), and a mesh in Blockbench does not export. Plates are cut by texture alpha, so the outline is as fine as the texel density; the trim margin of half a texel is the measured value that leaves almost no pinholes.
- A card keeps one face. The client proved it: two opposite faces at zero thickness z-fight under a no-cull render type, and model-check compares same-facing faces only. In other people's models it is counted, not failed.
- The culling box comes from the measured model instead of a hand-written constant: the hitbox is gameplay and is rightly smaller than the antlers.
- Long guides open as an outline. A 50 KB guide read whole pushed the task out of an agent's context; a section answers the question at hand.

## 1.15.1

- The kit model hides swap variants itself rather than leaving it to each mob: every rig with a swap group drew all variants until someone noticed, and the offline sheets could not show it because the renderer hides variants. Projects keep their copied model class (kits are owned source); the changelog names the loop to add.
- Plate piercing is a model gate, not a paint rule: the offending cube belongs to another part, and the fix is geometry. Plates are recognised by thickness (0.5 px or less), so no naming convention is needed; swap siblings are exempt because they share their space by design.
- Mirrored-part paint is compared by palette ramp, not exact colour: lighting differs between sides by design, a different material does not.

## 1.15.0

- `pipeline` starts from a skeleton, not a finished creature. An agent that edits a worked example in place keeps its proportions, part list and palette and calls the result a new design; a skeleton with the rules in its docstrings carries the conventions without a look to imitate. The example stays available behind `--example` for reading API use, and `study` stays because it reports numbers only.
- The per-run receipt is the evidence to cite. `verification.json` remains the latest run (scripts read it), but a client tier is no longer lost when a headless run follows: the client result is kept beside the build and reported while the inputs match.
- Deferred to the backlog, lessons kept: a pet/companion kit (follow, sit, feed, owner filters), a locate/hand-off kit, and an auto-levelling `audio-check --level`. Each needs a design across loaders or an audio dependency beyond this release; the guides carry the verified recipes meanwhile.
- `springs --validate` only reads. Validation that retunes gains made two runs of the same tree disagree; tuning is the plain command, now over the mean of several logs because one bone varied by 0.17 between identical runs.

## 1.14.1

- Model making stays code-first; Blockbench is the review and finishing tool, not the builder. An agent writes shapes, rigs, mirrored limbs, UVs and clips exactly and reruns them in seconds; placing 1000+ voxel cubes through editor calls is slower, unrepeatable and harder to diff. What Blockbench does better (seeing the model from every side, painting by hand, matching a reference, owner touch-ups) is now a step in the route, and its result is kept: before 1.14.1 the generated `.bbmodel` was look-only and the next `texture` run threw edits away.
- The imported edit replaces `model`/`texture` output wholesale instead of being merged into `mob/model.py`: a cube edited in an editor has no shape function to go back into. The rig stays code (`mob/rig.py`): Java constants, procedural bones, springs and clips are generated from it, so groups must match it and joint moves go through it.
- The edit lives in `mob/edited/` (owned by the project, never refreshed), not in `media/` (review output), and `texture` detects a hand-saved media file by a digest it writes beside the build, so nothing the owner saved is overwritten silently.

## 1.14.0

- Spyglass is driven through its core `Service` API, not its language server: the server published no diagnostics to a headless client even after its progress ended, while the core API returns every document's errors in one run. Its npm packages are installed at exact versions per user (MIT, but kept outside the package like the other servers so npm's tree never ships here). There is no Spyglass CLI on npm (`@spyglassmc/cli` does not exist; mcdoc-cli checks mcdoc only).
- `packcheck` sorts warnings by namespace: Spyglass knows vanilla only, so a mod project's own IDs (registered in Java) and other mods' IDs would otherwise drown real errors.
- WorldEdit goes into packs through a general `mod-add` (Modrinth, sha512) instead of a WorldEdit-specific step, and not into the library catalog: it is a runtime tool for a pack or a dev run (`--mods-dir runs/client/mods`), not a compile dependency.
- WorldEdit's single JAR for Fabric and NeoForge exposed a false blocking row in `links`: its Fabric classes extend Fabric API types nested for Fabric only. Platform code of the other loader inside a JAR that carries both metadata files is unresolved, not blocking; confirmed by a client launch of a 113-mod NeoForge 1.21.1 pack (WorldEdit 7.3.8 loaded, main menu reached).
- WorldPainter is used, not provisioned: a GUI map editor with a Java runtime of its own, GPL-3.0, an install4j installer. `worldpainter` wraps its headless `wpscript` for the one step agents need (heightmap to world in the right map format); painting stays in the app. It sets the platform from the game version because the default writes the newest format (DataVersion 4786 here) that a 1.21.1 game cannot open.

## 1.13.0

- The live Blockbench bridge is adopted, reversing 1.11.0's "needs the app": the app is now installed and wired by `ai-tools` itself, and the bridge starts it hidden on demand, so no person has to open anything. Headless file editing stays the default route; the live bridge is for what needs the editor (painting, screenshots, reference matching, meshes, Blockbench's codecs).
- RenasDemirbas/BlockBenchMCP over sosadly/blockbench-mcp. Renas: hidden-window launch on demand (`BB_HEADLESS`), the socket on the MCP side (Blockbench asks for no network permission; websites are refused since 1.6.1), a prebuilt single-file server with release digests, Blockbench 5.2 features, several clients through one bridge, an upstream verify suite against real Blockbench. sosadly: the app must already be open and the plugin started by hand, the plugin opens a listener inside Blockbench, and the server is built from source. sosadly's quality gates (cube budget, animation travel) overlap `study`, `model-check`, `devlog` and the bridge's own `validate_model`/`compare_reference`; its MIT licence would allow adapting code, but nothing it has fills a gap here.
- Plugin registration goes through Blockbench's devtools port and its own `Plugin.loadFromFile`, not by writing its LevelDB storage: Blockbench writes its own plugin list, the same record File > Plugins makes. Blockbench is closed normally afterwards; a forced kill lost a store plugin installed in that session (seen here once).
- Release assets are pinned by sha256, the app installer too. A release can be replaced under the same tag; a digest cannot.
- The install probe for a live bridge makes a real call that needs the app (`get_status` must say connected with the pinned plugin version); `initialize` + `tools/list` succeed with no Blockbench at all.

## 1.10.0

- A wrong call is answered with the right one: usage errors are JSON with a working example, because the caller is usually a program that will retry from that text. The exit codes did not change.
- Progress lines are for a terminal. A captured stderr stays empty on success: one shell turns any stderr line into an error record, and a caller cannot tell progress from failure.
- A failed `verify` keeps exit 2 and its one-line error, and adds the report on stdout. Changing the exit code to 1 would have broken callers that treat 1 as "ran, found problems in the mod set".
- `self-test` runs one process per test module in parallel. The modules share no state; the full run stays the gate and `--quick` is only the loop.
- Packages ship tracked files only and are built twice. The allowlist alone let any stray file in a product folder ship; the receipt names the commit so an archive can be rebuilt and compared.
- `install` keeps one rollback. Twelve had piled up on one machine; a backup that still holds a `local/` cache is never removed.
- A new project is a Git repository by default: the first diff then shows only the user's work. It never happens inside an existing work tree and never invents an identity from the machine.
- The machine lock is optional and probed. No lock tool is a note in the receipt, not a failure; a held lock stops the client with the holder's name and the way to override it.
- Parser choice lists live in `mcforge/names.py` as literals with a test against their owners: importing the generators for three lists cost a quarter of every start.
- Pins were left alone. Newer loader, plugin and library releases exist; a pin moves only through the template refresh and all seven CI targets, as its own increment.

## 1.9.0

- `preflight` exits 1 only for rows predicted to stop the launch. Mixin collisions behind a config plugin and link rows that fail only when their code runs are risk: a pack that plays carries dozens of them, and a gate that fails on them would be ignored. A row becomes blocking when the last launch's log confirms it; a failure older than the last change to `mods/` is stale.
- A nested JAR counts as a provider only when the loader would load it. Counting every nested archive hid a real `NoClassDefFoundError` behind a copy inside another loader's nesting.
- Quality is budgeted from measurement (`study`), not from cube counts: the measured boss mods differ from an ordinary mob in the encounter (bar, phases, attack count, shake, music, arena), with small models of rotated cubes and painted detail. So the kit covers the encounter and the pipeline covers rotated parts and paint, and neither raises voxel resolution.
- `lag` charges a sample to the nearest mod frame and reports inclusive time separately: inclusive time alone named a wrapper mod for work a datapack function asked for.
- The boss kit's damage is timed by server tick constants exported from the clips, never by client animation events, so a dedicated server and a lagging client agree on when a hit lands.

## 1.8.0

- `lag` reads evidence and never changes a pack: tick-lag fixes are per pack and per mod, and the one that mattered (a worldgen feature asking the server level from a generation thread) needed a mod patch, not a setting. Configuration rows are printed as leads, not findings.
- Freezes are judged from the vanilla warning rule (2 s behind, 300 completed ticks between warnings), read in the 1.21.1 sources, not from a fixed TPS threshold: the same 21 s backlog is a steady 8 TPS after 300 ticks and a freeze after 800.
- Thread dumps over a second profiler: a sampling profile of the server thread shows that it waits for a chunk, only the other threads' stacks show who asked. `jstack` ships with every JDK and attaches read-only.

## 1.0.0

- One provider layer driven by data (`vendor/targets.json`), not a class per loader: every family differs only in template rewrites, pin reading and verification steps. Official templates stay the source of truth; the toolkit never reimplements loader build logic.
- Exact pins over ranges: Loom `1.19-SNAPSHOT` and ForgeGradle `[6.0,6.2)` / `[7.0.17,8)` are replaced at scaffold time by the newest matching release, recorded in the registry, so a project builds the same next month.
- Gradle's JDK per family: Loom 1.19 needs Java 25 whatever the mod targets; ForgeGradle 7 run tasks need a Java 8 toolchain. All local JDKs are offered as toolchains instead of enabling auto-download.
- Server-load evidence only from a log that shows the server started: NeoForge 1.21.1 exits 0 after refusing to start a zero-test server, so exit codes alone were a false pass.
- Java kits only where CI compiles them. 26.x targets get assets and data, and say plainly that Java is not generated, rather than shipping unverified code.
- Facts read from the game, not remembered: pack formats, folder names and recipe JSON shape come from each release's client JAR (range requests, nothing executed). Library metadata comes from each project's Modrinth record.
- Modrinth version ids in Gradle coordinates: version numbers are ambiguous across loaders and Minecraft versions (a real 1.20.1 build resolved a 1.21.4 file).
- `deploy` is the only write into a launcher instance: plan by default, `--apply` to write, receipt required, backups kept.

## 0.2.0

- Testable starters are opt-in (`init --with-tests`); existing callers and plain scaffolds are preserved.
- Keep providers, GameTests, metadata and empty structures in a separate `gameTest` source set and development mod, loaded only by datagen and the test server. The production JAR continues to use main output alone.
- Datagen selects only the provider's development mod ID; selecting two mod IDs introduces per-mod output folders and breaks the main resource layout. Generated recipes explicitly use the production namespace.
- Run datagen in its own invocation before tests/build so generated resources enter the runtime and final JAR. Validate XML testcase nodes and real recipe/JAR contents; task exit alone does not prove test coverage.
- Use a suffix-based development mod ID and enforce the58-character production ID limit only for this optional path. No new dependency, MCP or global configuration is needed.

## 0.1.0

- CLI + Python standard library, not a custom server: the required workflows are foreground file/build/API operations. No MCP/global provider configuration or standing schema cost is justified.
- NeoForge 1.21.1 first, matching installed reality. Newer 26.x lines have separate Java/API requirements. Fabric and Forge remain future providers, without placeholder abstractions now.
- Immutable official ModDevGradle MDK, not a reimplementation of loader build logic. Pinned commit, wrapper hash, Gradle distribution checksum and original template license are retained. Generated projects override NeoForge 21.1.264 to the installed 21.1.265.
- Reuse installed Python/JDK21. Disable silent JDK auto-download and persistent Gradle daemons in generated projects; optional explicit Temurin provisioning uses verified official metadata and hashes. The first Gradle run downloads its pinned toolchain inputs into the Gradle user home: since 1.7.0 the shared one (`GRADLE_USER_HOME` or `~/.gradle`), with `MCFORGE_GRADLE_ISOLATED=1` (CI) or a shared home that has its own properties/init scripts using the toolkit's `local/gradle`. Gradle keys its caches by content, so the location does not change outputs; a private 6 GB copy per toolkit did.
- Metadata declarations are inspection evidence, never a homegrown compatibility solver. Installed mods, configs, saves and launcher runtimes remain read-only. Inventory reports and the pack context stay local and are excluded from packages.
- Keep output focused: JAR source search and directory search cap matches at 50; full inventories are saved to files. Skill/agent references load by task phase. External APIs are optional, and publication remains a separate user action.
