# Launchers and instances

ATLauncher is the reference launcher, and the toolkit reads the others the same way: **ATLauncher**, **Prism Launcher** (and PolyMC/MultiMC-format folders), **CurseForge**, **Modrinth App** and the **official launcher**'s `.minecraft`. Only instance metadata is read; accounts, tokens and launcher settings are never opened.

```powershell
.\Minecraft-Forge.ps1 instances                       # every launcher found in its default location
.\Minecraft-Forge.ps1 instances --launcher prism --root "E:\PrismLauncher"
.\Minecraft-Forge.ps1 inventory --instance "<instance folder>" --hash --output pack.json
.\Minecraft-Forge.ps1 links --instance "<instance folder>"                 # binary compatibility between the installed mods
.\Minecraft-Forge.ps1 deploy D:\Mods\MyMod --instance "<instance folder>"            # plan only
.\Minecraft-Forge.ps1 deploy D:\Mods\MyMod --instance "<instance folder>" --apply    # copy, with backup
```

| Launcher | Metadata read | Mods folder |
|---|---|---|
| ATLauncher | `instances/<name>/instance.json` | `<instance>/mods` |
| Prism / MultiMC | `instances/<name>/mmc-pack.json`, `instance.cfg` | `<instance>/.minecraft/mods` (or `minecraft/`) |
| CurseForge | `Instances/<name>/minecraftinstance.json` | `<instance>/mods` |
| Modrinth App | `profiles/<name>/profile.json` or the app's `app.db` (read-only) | `<profile>/mods` |
| Official | `.minecraft/launcher_profiles.json` | `.minecraft/mods` |

Each instance gets a `suggested_project`: the `init` options that build a mod for it, and whether that target is bundled or needs `--fetch`. A Quilt instance suggests Fabric; a vanilla instance suggests a data or resource pack (`pack`).

## Deploy

`deploy` is the only command that writes into an instance, and only with `--apply`.

1. It requires a fresh verification receipt (`verify PROJECT`) whose hashes still match the sources; `--unverified` uses the newest built JAR instead and says so.
2. It refuses an instance whose loader or Minecraft version differs from the project (`--allow-mismatch` overrides).
3. It checks the JAR's required dependencies against the instance (missing, or installed outside the declared range, counts as a mismatch) and lists them under `dependencies`.
4. `--apply` refuses while a game runs from that instance (Java process whose command line names its folder; `--allow-running` overrides): moving files under a running game left a pack half-changed.
5. It moves any JAR that provides the same mod id, and any file already at the destination name, into `<game dir>/mcforge-backups/<timestamp>/`, copies the new JAR and checks its hash. Nothing in `mods/` is overwritten.
6. It records the deploy in `<game dir>/mcforge-deployed.json`. `inventory` lists `deployed_missing`: mods deploy put there that no enabled JAR provides any more. A launcher reinstall or pack update can drop hand-added JARs without a word (seen: ten deployed mods gone after a pack update); redeploy them from each project's release JAR.

`inventory` also reports `dependency_problems` for the whole pack, from the same resolver as `preflight` (`missing`, `outside_range`, `incompatible`, `discouraged`; `nested?` = a nested JAR whose name matches could not be read) and `fml` for a JAR that FML loads through its manifest (`FMLModType`) or a loader service, so a multi-loader library with only `fabric.mod.json` is not called foreign.

Close the game first. Deploying is not a runtime test: launch the pack and read `logs/latest.log`. For a pack you care about, deploy into a copy of the instance first. Project folders are refused inside any launcher instance (`init`, `pack` and logs never write there).

Two launcher behaviours that bite automated pack work (seen on ATLauncher, 2026-11-24):

- The launcher rewrites `instance.json` from memory, so it can re-enable a mod you disabled on disk and can overwrite edits made while it runs. Close it before editing an instance; its own `disabledmods/` folder plus `"disabled": true` in `instance.json` is the supported way to turn a mod off.
- A running game keeps its JARs locked (Windows); moving or deleting `mods/` then fails halfway. Wait for the process to exit, and verify the mod set by hash afterwards.

### A published mod (WorldEdit and others)

`mod-add SLUG --instance INSTANCE` plans the newest Modrinth release for the instance's loader and Minecraft version (`--version` for another, `--allow-prerelease` for betas): the file is refused unless its sha512 matches Modrinth's record, required dependencies the instance lacks are named, and JARs with the same mod id are listed as replaced. `--apply` (on the user's request) moves those into `mcforge-backups/<time>`, copies the new JAR, records it in the deploy ledger and refuses while the game runs. `--mods-dir DIR --minecraft V --loader L` targets any mods folder, such as a dev run's `runs/client/mods` for building test arenas with WorldEdit. Run `preflight` afterwards.

## Preflight (a pack that crashes, or a mod set about to change)

```powershell
.\Minecraft-Forge.ps1 preflight --instance "<instance folder>"            # exit 1 only when something is predicted to stop the launch
.\Minecraft-Forge.ps1 preflight --mods-dir "<copy of mods with the change>" --minecraft 1.21.1 --loader-version 21.1.x
.\Minecraft-Forge.ps1 preflight --instance "<instance folder>" --json     # every row; --all prints every row as text
```

Read-only over `mods/` (class headers, mixin configs, metadata; nothing is extracted or run): one pass for metadata and
mixins, then the class scan for links, split across worker processes; about 13 s for 311 JARs. It reports, in the
order the game fails:

| Part | What it reads | Rows |
|---|---|---|
| Last launch | the newest `logs/latest.log` and crash reports | the verdict of that launch (crash, mod-loading failure, failed world join with the channel and the first mod frame) and which older crash reports are stale. A failure older than the last change to `mods/` is reported as stale, not blocking (read from modification times: a JAR replaced under the same name by a copy that keeps an older date is not seen, so launch once after such a swap) |
| Dependencies | every mod's declared dependencies, nested JARs included, resolved the way the loader does | missing, wrong version, declared incompatible, a malformed version range (`bad_range`: the loader rejects it). Fabric and Quilt: `depends` and unconditional `breaks`, with `provides` ids counted as installed; version predicates are not evaluated |
| Mixins | every mixin config and class | `redirect-conflict` (two @Redirect on one call), `constant-conflict` (two @ModifyConstant on one constant), `overwrite-conflict`, `overwrite-shadowed` (an injector into a method another mod overwrites), `refmap-intermediary` (a Fabric-named refmap in a NeoForge/Forge JAR), `target-missing` (a config whose every target class is absent), `crash-handler-hook` (a mod that hooks the crash handler: expect no crash report) |
| Links | the `links` check below | member, class and abstract-method gaps between mods, plus `class-not-loaded` |
| Unreadable | every JAR and nested JAR that could not be opened | the file and the error. Nothing in it was checked, so the result is never "clean" |

**Blocking and risk.** A row blocks when the launch cannot survive it: a dependency the loader refuses, an unguarded
mixin crash, a required config with an intermediary refmap, a class whose supertype no loaded JAR provides, classes
too new for the instance's Java, or a row the last launch's log confirms. Everything else is risk: `CRASH?` and
`SKIPPED?` rows are collisions between mixins whose configs have a plugin that may switch one of them off (most
optimisation mods do exactly that for each other), and link rows fail only when their code runs. A pack that plays
fine usually carries dozens of risk rows; read them when a crash names one of the two mods.

**Nested JARs the loader does not load.** NeoForge and Forge load a nested JAR only when the parent's
`META-INF/jarjar/metadata.json` lists it; Fabric and Quilt only when `jars` in the mod JSON lists it. A JAR merged
for several loaders carries the other loader's nested libraries as dead weight. Measured: a mod extended a Fabric API
class whose only loaded copy lived inside another mod; when that mod was removed the class still "existed" in a
merged JAR's Fabric-side nesting and the game died in mod loading with `NoClassDefFoundError`. `class-not-loaded`
names the class, the supertype and the unloaded copy.

**Working a crash chain.** A pack with many new mods usually has several faults and shows one per launch.

1. `preflight` first; fix every blocking row.
2. Launch, read the first fault (`preflight` again reads the log for you), disable the JAR it names with the
   evidence line as the recorded reason, relaunch. Move JARs to the launcher's disabled folder; delete nothing.
3. Before disabling a library, run `preflight --mods-dir` on a copy without it: `class-not-loaded` and the
   dependency rows show which mods fall with it.
4. Stop when the game joins a world, then measure (`guide performance`).

What no static read predicts, from a measured chain: an injector addressed by position (`@At("RETURN")` with an
`ordinal`) into a loader class. A loader update that adds a `return` moves the position without breaking the
injection; the mixin applies cleanly and does the wrong thing (a network layer left a placeholder codec in place and
every world join disconnected with "Failed encoding custom payload"). The log names the mod; the fix is a build of
that mod for the installed loader, or the previous loader version.

## Link check (binary compatibility)

Declared version ranges say which versions a mod accepts, not which members it calls. A mod compiled against one release of a library calls exact methods and fields (owner class, name, JVM descriptor). When an update renames or re-signs one of them while every range is still satisfied, `inventory` sees nothing wrong and the game crashes at the first call: `NoSuchMethodError`, `NoSuchFieldError`, `AbstractMethodError` (a class implements an interface that gained or renamed an abstract method) or `NoClassDefFoundError`. Seen: a rendering library's beta renamed one interface method, and a closed-source mod compiled against the previous release crashed on the first entity render.

```powershell
.\Minecraft-Forge.ps1 links --instance "<instance folder>"          # summary, problems first; exit 1 when any are found
.\Minecraft-Forge.ps1 links --mods-dir "<copy of mods with the update>" --json
.\Minecraft-Forge.ps1 inventory --instance "<instance folder>" --links   # adds a links report to the inventory JSON
```

`links` reads the class files of every JAR in `mods/` and of their nested JARs (`META-INF/jarjar/`, `META-INF/jars/`) from memory; nothing is extracted and no installed code runs. For each member reference from one JAR to a class another JAR defines, it walks the owner and its supertypes:

| Kind | Meaning |
|---|---|
| `missing` | the member exists nowhere in the owner's fully scanned type hierarchy: `NoSuchMethodError` / `NoSuchFieldError` when called |
| `abstract-missing` | a concrete class implements another JAR's interface without one of its abstract methods: `AbstractMethodError` when called |
| `class-missing` | a referenced class is absent while another JAR ships classes in that same package: `NoClassDefFoundError` when reached |
| `class-not-loaded` | a class extends or implements a type whose only copy sits in a nested JAR the loader does not load (see Preflight): `NoClassDefFoundError` when the class loads |
| `mixin-missing`, `mixin-class-missing` | the same, but only mixin classes make the reference; a mixin config plugin may skip that mixin for other versions of the target mod, so read its rules before acting |

Anything the JARs cannot decide is counted as `unresolved` (with a reason and a few examples), never reported as a problem: a hierarchy that reaches a game, loader or JDK class, a member a mixin aimed at that class declares, or a class in a package no scanned JAR ships (usually optional compatibility code for a mod that is not installed).

Limits: it checks mod-to-mod references only. Calls into Minecraft, the loader and their bundled libraries are not checked (those classes are not in `mods/`), and neither are mixin injection targets, reflection, method handles or a mod's own version guards. A reported problem in code the mod only runs for a matching version of the other mod is real but latent; the `from_class` field shows where it lives. A clean result is not a runtime test.

**Classes too new for the instance's Java.** A class file compiled for a newer Java than the game runs cannot be loaded (`UnsupportedClassVersionError`). When that class is a loader service or a mod entry point, the game can close during loading without a crash report. `links` compares every class's file version with the instance's Java: the instance's own Java path (its `release` file; nothing is run), else the Java its launcher metadata or Minecraft version requires (`--java N` overrides; `--mods-dir` assumes 21). Each JAR or jar-in-jar module with such classes is a `JAVA-TOO-NEW` row (`java_too_new` in JSON) and exits 1, with `loaded_at_startup` naming any Java service (`META-INF/services`) it registers. Seen: a chunk-engine OpenCL module compiled for Java 25 in a Java 21 pack registers an FML mod-file locator; the game exited at load. A low-code module whose every mixin config names a plugin that runs on this Java is reported as **guarded** and does not fail the check: such a plugin can turn the mixins off, but the JARs cannot prove it does. Confirm in the log ("Disabling ... due to incompatible Java version" for C2ME modules). Multi-release copies above the running Java (`META-INF/versions/N`) are never loaded and are ignored.

Run it after every mod update, before launching: copy `mods/` to a scratch folder, apply the update there, run `links --mods-dir` on the copy and compare with the current set. A new `missing` or `abstract-missing` line between the updated JAR and a mod that depends on it means roll back that update or wait for the dependent mod to rebuild against it.
