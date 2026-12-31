# Tools and dependency policy

## Included and resolved

| Component | Role | Provisioning |
|---|---|---|
| Minecraft Forge Python CLI and agent guides | Inspect, scaffold, run build workflows, find evidence | Included; Python standard library only |
| Official NeoForge MDK snapshot | Reproducible starting project | Bundled with immutable provenance and checksum |
| Gradle wrapper | Select the project build tool | In the MDK; downloads its pinned distribution on first use |
| Python 3.11+ | Run the CLI | Reuse the user's installed Python; `UABS_PYTHON` can select it |
| JDK 17 / 21 / 25 (and 8) | 17: Forge 1.20.1; 21: NeoForge 1.21.1; 25: 26.x targets and every Fabric build (Loom 1.19 runs on 25); 8: ForgeGradle 7's run tool | Discover/reuse installed JDKs (Program Files vendors, `JAVA_HOME_<n>_*`, `~/.jdks`, `/usr/lib/jvm`, SDKMAN, macOS, launcher runtimes); `setup-java --major N` installs a verified Temurin into the per-user JDK folder (`%LOCALAPPDATA%\Minecraft-Tools\jdks`, `~/.local/share/minecraft-forge-jdks`, or `MCFORGE_JDK_ROOT`), shared by every toolkit copy |
| Blockbench project codec | `.bbmodel` import/export for blocks and entity models | Included; follows Blockbench's own Java-export arithmetic |
| Software previewer | Renders models and textures to PNG without the game | Included |
| Version facts and library catalog | Pack formats, folder names per release; ~70 libraries | `mcforge/data/*.json`, rebuilt by `scripts/build_facts.py` and `scripts/build_libraries.py` |
| Minecraft, NeoForge and library artifacts | Build/runtime dependencies | Resolved by Gradle from the project's repositories and pins |
| `rg`, JDK `javap` | Find source and inspect exact signatures | Reuse installed CLIs; no MCP required |

This is a workbench, not a redistribution of Minecraft, the installed modpack, or every possible asset editor. First-use dependency downloads require internet. Inspect the CLI doctor and vendor manifest for exact bundled identities and locally resolved paths; do not infer a working tool from its directory name.

Use the correct JDK per target. A newer system JDK is not evidence that the 1.21.1 build is using Java 21. Avoid changing global PATH/JAVA_HOME, launcher runtimes or other agents' settings to make one project work.

If no compatible JDK exists, `Minecraft-Forge.ps1 setup-java --plan --major N` resolves the official Temurin release (Windows, Linux or macOS; x64 or aarch64), size and SHA-256. `setup-java --major N` downloads and verifies it into the per-user JDK folder as `jdkN`, where every copy of the toolkit (clone or install) finds it, preserving its notices and provenance. It never edits global Java settings. Every local JDK is offered to Gradle as a toolchain, so a build that needs a second Java version finds it without auto-download.

## Source inspection

Resolve/decompile the target through ModDevGradle and use its prepared sources. `sources --project "<project>"` prints the exact-version source location and target; add a literal query to search it. It prefers `build/moddev/artifacts/neoforge-<version>-sources.jar`, then the same-version merged source artifact. It never scans unrelated global caches, fetches or launches Gradle. Missing sources require `gradle "<project>" createMinecraftArtifacts`; invalid or ambiguous artifacts fail explicitly. ModDevGradle (2.0.136 and later) skips sources with `CI=true`; scope `CI=false` to the preparation command when running in CI. Normal builds can retain their faster CI mode.

Search narrowly by class, event or registry ID. Explicit `sources "<source tree or JAR>" "<symbol>"` is still supported. `javap -classpath "<dependency.jar>" -p <qualified.ClassName>` can establish a compiled signature. Add `-c` when bytecode is necessary. `jar tf "<mod.jar>"` lists archive entries without executing the mod. Never execute a supplied mod merely to read metadata.

Prefer public API/source artifacts from the exact dependency version. Reading a mod JAR reveals its metadata and implementation; it does not grant permission to copy or redistribute its code/assets.

## Project inspection and build diagnostics

`doctor --project "<project>"` reads literal/plain-property Groovy MDK pins offline and compares the complete target to its lock. It does not execute Gradle. Dynamic or ambiguous expressions fail explicitly. New locks include Gradle distribution URL/checksum, wrapper hash, ModDevGradle and mappings; legacy locks retain their older fields with a warning. Builds reject unresolved targets and lock drift.

`updates "<project>"` is an explicit network operation against official NeoForge, ModDevGradle, Parchment and Gradle metadata. It reports stable candidates, keeps other NeoForge lines separate as ports, and changes no files. Network failures remain errors, not evidence that pins are current. Candidates require a separate validated upgrade.

Gradle accepts task names plus `--stacktrace`, `--offline`, `--info`, `--all` and `--rerun-tasks`. It rejects arbitrary switches that redirect project execution or inject scripts. Full output is saved to a unique `PROJECT/build/mcforge/logs/gradle-<id>.log`; `--log NEW_FILE` selects another new file. The `gradle` command prints the log path and exit code on stdout; a failure adds the exit code and a bounded tail on stderr. Commands that print JSON (`verify`) keep stdout for the JSON and write progress lines (`Gradle log: ...`) to stderr; `MCFORGE_INFO=off` hides those (the paths are in the receipt). Ctrl+C stops the owned build process group. Use [verification receipts](TESTING.md) for evidence tied to a complete datagen/test/build run.

## Shell pitfalls (Windows PowerShell 5.1)

- When a caller merges streams (`... 2>&1`), Windows PowerShell 5.1 shows every stderr line of a native program as a red `NativeCommandError` record, even on success. The process exit code is the result. `Minecraft-Forge.ps1` no longer stops on those records (it used to abort a successful run at the first progress line); prefer not merging stderr, or set `MCFORGE_INFO=off`.
- `Set-Content -Encoding utf8` and `Out-File -Encoding utf8` write a UTF-8 byte-order mark. Gradle reads `gradle.properties` as ISO-8859-1, so the BOM becomes part of the first line: a first property silently disappears, a first comment becomes a junk property. `doctor --project` warns about a BOM and refuses to read pins when the first line is a property. Write such files with `[IO.File]::WriteAllText(path, text, (New-Object Text.UTF8Encoding $false))`, PowerShell 7's `-Encoding utf8NoBOM`, or an editor set to UTF-8 without BOM.

## External APIs

The CLI's `search QUERY [--loader neoforge|fabric|forge|quilt] [--minecraft V]` uses [Modrinth project search](https://docs.modrinth.com/api/operations/searchprojects/) with game and loader filters (default NeoForge 1.21.1). Search results are candidates: read the selected project's license, exact version files, dependency declarations and side requirements before adding it. Modrinth requires an identifying User-Agent; observe response rate limits and avoid repeated broad searches. See its [API overview](https://docs.modrinth.com/api/).

For a download, record immutable project/version identity, original URL and the platform's published file hash; verify the bytes before use. Keep this in a project dependency manifest, not in a prompt. Do not scrape another project's private release or invent Gradle coordinates from its filename.

The [CurseForge API](https://docs.curseforge.com/rest-api/) uses an `x-api-key` and third-party access requirements. There is no bundled user key or automatic account setup. Some files restrict third-party distribution. Keep credentials in the caller's environment and honor the file's actual download permissions; never work around an absent download URL by guessing a CDN URL.

## Free asset generation

`asset` is built in and uses only the Python standard library. It writes deterministic 16/32 px RGBA PNG textures, block/item models, blockstates, language entries, block loot tables and a project asset manifest. It downloads no art, calls no paid service and needs no account. See [ASSETS.md](ASSETS.md).

`doctor` reports which optional free tools are on `PATH`; none are required:

| Gap | Free tool | Role |
|---|---|---|
| Paint or replace textures | Krita, GIMP | Layered raster editing and PNG export |
| Complex models/animation | Blockbench | Minecraft model formats and previews |
| Batch image work | ImageMagick | Resize, palette, format conversion |
| OGG audio | FFmpeg, Audacity | Minecraft uses OGG Vorbis |
| 3D assets | Blender | Export for custom pipelines |

## Optional specialist tools

Use an existing image editor for final textures, Blockbench for an appropriate model workflow, Blender for assets that need it, or an audio tool for sound. Resolve the installed tool and exact export format when that task arises. Do not preload editor bridges, cloud APIs or asset-generation services for ordinary Java work. A tool being available does not require using it.

No Minecraft MCP server is registered by the toolkit, and the CLI supplies the current workflows without standing schemas or a background process. Four pinned servers (three MCP, one language server) are available *on demand* for the work the CLI cannot do (editing a model interactively, driving the Blockbench editor, looking sources up across versions); `ai-tools` provisions them, an AI client registers them:

| Tool | Pinned upstream | Role |
|---|---|---|
| `blockbench-headless` | jasonjgardner/blockbench-mcp-plugin 1.11.1 @ `1425da7` (GPL-3.0-only, external) | Create/edit/animate `.bbmodel` files on disk by MCP: bones, cubes, face UVs, textures, keyframes, validation gates, renders, Bedrock/Java/GeckoLib exports. No Blockbench app needed; `--root {project}` confines it to one project folder. Several agents can work at once (writes carry a revision; a stale one is refused). |
| `blockbench-live` | RenasDemirbas/BlockBenchMCP 1.11.2 release assets, sha256-pinned (GPL-3.0-only, external) + Blockbench desktop 5.2.4 | Drives the real Blockbench editor over a local bridge plugin: texture painting/baking/seams/PBR maps, screenshots and multi-view captures, silhouette match against a reference picture, meshes and armatures, GeckoLib projects (the GeckoLib format plugin is installed with it), every Blockbench codec (Bedrock geo + animations, Java block, glTF/OBJ/FBX), `eval_code`. `BB_HEADLESS=1` starts Blockbench with its window hidden when a tool needs it. Paths are absolute. |
| `minecraft-modding` | adhi-jp/minecraft-modding-mcp 9.2.0 @ `6fc9ca3` (MIT, external) | Source/mapping lookup across Minecraft versions, class and version diffs, mod JAR inspection, Mixin/access-widener/access-transformer validation, NBT tools. Complements `sources`, which reads a project's own prepared artifacts. |

```text
ai-tools                                  status of every pin (installed? current? server command? Blockbench app?)
ai-tools blockbench-headless --install    provision one tool
ai-tools --install                        provision all four
```

`ai-tools` uses the network with `--install` only. The `blockbench-headless` server may fetch on its own later: its render packages into `%LOCALAPPDATA%\blockbench-mcp-headless` at the first render, and one of its skill texts from cdn.jsdelivr.net, or raw.githubusercontent.com when that fails (a fixed commit, checked by size and SHA-256), when a client opens it. `minecraft-modding` fetches what a question needs (Minecraft, mappings, library sources), Mojang's own libraries from libraries.minecraft.net. The install clones the pinned commit (never a moving branch) into the per-user ai-tools root (`%LOCALAPPDATA%\Minecraft-Tools\ai-tools`, `~/.local/share/minecraft-forge/ai-tools`, or `MCFORGE_AI_TOOLS_ROOT`), installs/builds it there with npm, probes it over MCP stdio (`initialize` + `tools/list`), and records provenance beside it. It needs git, Node and npm once; running the servers afterwards needs only Node, and the first render of `blockbench-headless` Node 23.6 or newer with npm. `blockbench-live` is a release install instead: its two files are downloaded from the pinned GitHub release and refused unless their sha256 matches, then three live steps follow. (1) Blockbench: an installed copy (per-user, Program Files, `MCFORGE_BLOCKBENCH_EXE`) is used; on Windows an absent one is installed per user from the official 5.2.4 installer, digest-checked, silently, no admin. (2) The bridge plugin is registered the way File > Plugins > Load Plugin from File does it, through Blockbench's devtools port on a fresh start, and the GeckoLib format plugin is installed from the plugin store; Blockbench is then closed normally so it writes its plugin list. (3) A live probe calls the bridge's `get_status` with `BB_HEADLESS=1` and requires `connected: true` and the pinned plugin version, then closes the Blockbench it started. Close Blockbench before installing; Node 22+ is needed for the registration step. An existing folder is refused unless `--force` moves it aside. The GPL-3.0 Blockbench server is **not** redistributed in this toolkit's package; the pin and its licence are recorded in THIRD-PARTY.md.

`ai-tools` output includes a ready `mcp_config` per tool. Register it with the AI client (for Hermes/Claude/Codex/Grok/Kimi chats, the bundle's `game-minecraft` profile wires both servers per project; the toolbox can also start them on demand by describing the task). Fresh chats pick the registration up; this toolkit never edits another app's config itself.

Rules of use:

- Pick the Blockbench server by the job. File-level work (build, rig, animate, validate, export, render a contact sheet; several agents at once) is `blockbench-headless`. Anything that needs the editor itself (paint or bake textures, judge a screenshot, match a reference picture, meshes, a codec the headless one lacks) is `blockbench-live`.
- The two never edit one file at the same time: a model open in the live editor does not reload a headless edit. Save from the live editor (`project_file` save), then let headless tools read it; reopen it in the editor after headless edits.
- `blockbench-live` takes absolute paths (`get_status` returns home/desktop/temp). Write into the project folder, then run the CLI gates on the files.
- Character mobs: the pipeline's generators build the model; blockbench-live opens `media/<mob>.bbmodel` for screenshots and hand painting, saves it back, and `build_assets.py bbimport` makes it the source (`guide mobs blockbench`).
- The CLI stays the evidence path: `preview`, `model-check`, `bbmodel` import, `pipeline` generators and `verify` read the same files the MCP writes, so an MCP-made model still passes through the project's own gates before it ships.
- A modified or older provision shows as installed but not `pin_current`; reinstall with `--force` to move to the pin. Recheck a pin when upstream releases (the modding server is pinned at an RC).

### Spyglass: pack validation (`packcheck`)

`ai-tools spyglass --install` provisions [Spyglass](https://github.com/SpyglassMC/Spyglass) (`@spyglassmc/language-server` 0.4.77 and its packages, MIT) from npm into the same per-user root, at exact versions, and probes it on a two-file pack with known faults. It is a language server, not an MCP server: `ai-tools` lists its stdio command (`--stdio`) for an editor and no `mcp_config`.

```text
packcheck PATH [--minecraft V]
```

`PATH` is a pack folder (version from `pack.mcmeta` or `--minecraft`) or a mod project (`src/main/resources` and `src/generated/resources`, version from `mcforge-project.json`). Spyglass parses every `.mcfunction` command and checks every pack JSON (recipes, loot tables, advancements, tags, worldgen, models, blockstates, ...) against the vanilla registries and mcdoc schemas of that version. Output: `problems` (errors; exit 1), `warnings` (an unknown ID is usually another mod's, which Spyglass cannot see), `own_namespace_refs` (references to the project's own namespace, registered in Java). Vanilla data for a version is fetched once from Spyglass's API and cached per user; later runs work offline (about 8 s for a small mod). It is a static check: load the pack in a server or client for the runtime claim.

### WorldEdit and other published mods in a pack (`mod-add`)

```text
mod-add SLUG --instance INSTANCE              plan: the newest Modrinth release for the instance's loader and version
mod-add SLUG --instance INSTANCE --apply      write it (needs the user's request)
mod-add SLUG --mods-dir DIR --minecraft V --loader L [--apply]   any mods folder (a dev run, a server)
```

The file is refused unless its sha512 matches Modrinth's record. The plan names the version, licence, required dependencies the target lacks (apply refuses them unless `--allow-mismatch`), and the JARs it replaces (same mod id; moved to `mcforge-backups/<time>`). A running game blocks the write; the deploy ledger records it. Run `preflight` on the target afterwards. WorldEdit (`worldedit`, GPL-3.0, EngineHub) is the in-game world editor for builds, structures and test arenas; its `worldedit-mod` JAR carries Fabric and NeoForge code side by side, which `links`/`preflight` count as another loader's platform code, not as a launch failure.

### WorldPainter: worlds from heightmaps (`worldpainter`)

[WorldPainter](https://www.worldpainter.net/) (pepsoft.org, GPL-3.0) is a desktop map editor; its installer adds `worldpainter` and the headless scripting host `wpscript`. `doctor` reports both (`optional_tools.worldpainter`, `.wpscript`; per-user `%LOCALAPPDATA%\Programs\WorldPainter`, Program Files, or `MCFORGE_WORLDPAINTER_HOME`). It is not installed by the toolkit: on Windows the official installer runs silently per user with `-q -dir "%LOCALAPPDATA%\Programs\WorldPainter"`.

```text
worldpainter HEIGHTMAP.png --out DIR --minecraft 1.21.1 [--name N] [--scale 100] [--levels-in 0 255] [--levels-out 0 255]
worldpainter HEIGHTMAP.png --instance INSTANCE --name N [--apply]    a new world in the instance's saves
```

The command writes a wpscript, sets WorldPainter's map format from the game version (WorldPainter otherwise writes the newest format, which an older game cannot open; 1.21.1 gets the 1.20.5+ Anvil format and upgrades it on load), runs it with no window and reports the exported `level.dat` DataVersion. Worlds are never overwritten. Painting, layers, custom biomes, brushes and populating terrain stay in the WorldPainter app: open the exported world there, or script further with wpscript's JavaScript API.

## Tool failure

Read the exact error. Confirm runtime version, executable, permissions, network/repository access and wrapper pins before retrying. Repair the supported setup rather than downloading an unrelated toolchain or silently skipping a required check. Record the last successful command and the exact remaining gap in `STATE.md`.
