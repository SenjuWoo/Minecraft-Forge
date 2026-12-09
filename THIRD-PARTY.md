# Bundled and resolved components

The original toolkit code is MIT licensed. The official NeoForge MDK is an independent MIT-licensed template, copyright 2023 NeoForged project. Its `TEMPLATE_LICENSE.txt` is retained inside `vendor/neoforge-1.21.1-mdk.zip` and every generated project. Immutable source and SHA-256 are recorded in `vendor/manifest.json`.

The MDK includes the Gradle wrapper (Apache-2.0); its official wrapper script notices are retained. The pinned archive's authentic wrapper bytes match Gradle **8.14.3**'s published checksum (byte-identical through 8.14.5, which `vendor/manifest.json` records), while it launches the pinned **9.2.1** distribution. These versions need not match. Sources/checksums: [Gradle wrapper](https://docs.gradle.org/current/userguide/gradle_wrapper.html), [8.14.3 wrapper checksum](https://services.gradle.org/distributions/gradle-8.14.3-wrapper.jar.sha256), [9.2.1 distribution checksum](https://services.gradle.org/distributions/gradle-9.2.1-bin.zip.sha256), [Gradle source license](https://github.com/gradle/gradle/blob/v9.2.1/LICENSE).

Downloaded Gradle distributions, NeoForge, Minecraft, Mojang mappings, Parchment and libraries retain their respective licenses. They are resolved by the project and are not included in the portable toolkit. Read mapping license terms in the actual mapping artifact; upstream reference: [NeoForm Mojang mapping notice](https://github.com/NeoForged/NeoForm/blob/main/Mojang.md).

Optional `setup-java` uses the [official Adoptium API](https://api.adoptium.net/) and official Temurin21 GitHub releases. It resolves an immutable release URL, verifies the published SHA-256 and retains that JDK's license/notices. Java is not included in the portable toolkit. Installed mods are inspected locally and never bundled by the toolkit package command.

Optional `ai-tools` provisions three pinned MCP servers and one language server into the per-user ai-tools root (never into the toolkit package, which keeps their licences and supply chain separate):

- Blockbench headless MCP: [jasonjgardner/blockbench-mcp-plugin](https://github.com/jasonjgardner/blockbench-mcp-plugin) at commit `97a8a80d3a37bf95c5e136d93d2c7da399fff753` (post-v1.10.1 main), GPL-3.0-or-later. Its own LICENSE is retained in the provisioned copy. Because the toolkit is MIT, this server is cloned at install time from the pinned commit and is not redistributed here.
- Minecraft modding MCP: [adhi-jp/minecraft-modding-mcp](https://github.com/adhi-jp/minecraft-modding-mcp) at commit `072d099fbf0babe0f2a01e06fb12968e80ad58cc` (9.0.0-rc.3), MIT. Its LICENSE is retained in the provisioned copy.
- Blockbench live MCP bridge: [RenasDemirbas/BlockBenchMCP](https://github.com/RenasDemirbas/BlockBenchMCP) release v1.11.2 (commit `820d0efc2d964e12a1bd8955a6b6834ab3f1410b`), GPL-3.0-only. The release's `mcp-server.js`, `blockbench_mcp.js`, `LICENSE` and `THIRD_PARTY_LICENSES.txt` are downloaded at install time and checked against sha256 pins in `mcforge/aitools.py`; nothing of it is redistributed here.
- Blockbench desktop: [JannisX11/blockbench](https://github.com/JannisX11/blockbench) 5.2.4, GPL-3.0. Only when absent on Windows, `ai-tools blockbench-live --install` runs the official release installer (`Blockbench_x64_5.2.4.exe`, sha256-pinned) per user; the toolkit never ships it. Its GeckoLib format plugin comes from Blockbench's own plugin store.

- Spyglass: [SpyglassMC/Spyglass](https://github.com/SpyglassMC/Spyglass) npm packages, `@spyglassmc/language-server` 0.4.74 (with `@spyglassmc/core`, `java-edition`, `mcdoc`, `locales`), MIT, installed by `ai-tools spyglass --install` from the npm registry at exact versions. `packcheck` drives its core API through a small MIT script the toolkit writes into that folder. Vanilla data Spyglass fetches (api.spyglassmc.com, derived from Mojang's game data) stays in its per-user cache.

Not provisioned, only used when present: WorldEdit (EngineHub, GPL-3.0) is added to a pack by `mod-add worldedit` straight from Modrinth (sha512-checked; never copied into the toolkit), and WorldPainter (pepsoft.org, GPL-3.0) is found by `doctor` and driven by `worldpainter` through its own `wpscript`.

The two git pins are built with npm in the provisioned folder only; their dependencies retain their own licences. `ai-tools` records the pin, upstream and licence beside each install (`MCFORGE-AI-TOOL.json`) and probes the server over MCP stdio after building.

## Templates added in 1.0.0

Recorded with source URL, commit or version and SHA-256 in `vendor/targets.json` (refresh: `scripts/vendor_templates.py`).

- NeoForge 26.3 MDK: MIT, copyright 2023 NeoForged project; `TEMPLATE_LICENSE.txt` retained in the archive and generated projects.
- Fabric example mod (branches 1.20.1, 1.21.1, 26.3): CC0-1.0 dedication by FabricMC. Generated projects drop the template's CC0 `LICENSE` and mark `fabric.mod.json` as `All-Rights-Reserved` so the author chooses the mod's own licence.
- Minecraft Forge MDKs 1.20.1-47.4.28 and 26.3-66.1.11: Forge's `LICENSE.txt` (LGPL-2.1 with its stated exceptions for mods) is retained in the archives and generated projects.
- Each template's Gradle wrapper (Apache-2.0) matches a published Gradle wrapper checksum; distributions are pinned by their published SHA-256.

`mcforge/data/minecraft_versions.json` holds facts (pack formats, folder names, recipe shape) read from Mojang's client JARs; no game files are included. `mcforge/data/libraries.json` holds titles, licences, links and version ranges from the Modrinth API. Libraries added with `libs` are resolved by Gradle from Modrinth's Maven and keep their own licences.
