"""`plan`: route a plain-language request to commands, guides and pitfalls before any file is written.

Routing is keyword based and deliberately conservative: it names the first
commands and the one guide to read, never edits anything, and says when the
request belongs in a pack instead of a compiled mod.
"""
from __future__ import annotations

import re

ADD_MOD = "add a published mod to a pack"
CUSTOM_MAP = "custom map from a heightmap"
ROUTES = [
    (("tps", "tickrate", "tick rate", "tick lag", "ticks behind", "can't keep up", "cant keep up", "mspt", "server lag",
      "server overloaded", "mobs freeze", "mobs lag", "mob lag", "ai lags", "ai lag", "lag spike", "low tps"), "server tick lag",
     ["lag --log LOG  (latest.log or the launcher console: freezes vs steady overload, average TPS per warning window)",
      "lag --profile FILE.sparkprofile  (spark profiler start --thread *, stop --save-to-file)",
      "lag --dumps DIR  (jstack PID taken every few seconds during a freeze: names the mod that blocks the server thread)",
      "lag --instance INSTANCE  (thread budget, distances, tick-heavy mods)", "guide performance"], "performance",
     ["High FPS with slow mobs is the server thread, not rendering; frame-rate settings do not touch it",
      "Average MSPT hides freezes: chunk waits between ticks are outside the tick time",
      "An off-thread getChunk makes the server thread generate that chunk synchronously; the caller is in the thread dump",
      "Measure before and after on a copy of the affected world with the player where the lag happens"]),
    (("shader", "shaderpack", "iris", "optifine", "glsl"), "shader pack",
     ["pack NEW_PATH --kind shader --name NAME --minecraft VERSION"], "packs",
     ["Shader packs are not mods: no loader, no Gradle", "The toolkit cannot compile GLSL; load the pack in a client and read the log"]),
    (("resource pack", "resourcepack", "retexture", "texture pack"), "resource pack",
     ["pack NEW_PATH --kind resource --name NAME --minecraft VERSION --retexture block/stone"], "packs",
     ["A resource pack replaces vanilla files at the same path; no Java needed"]),
    (("datapack", "data pack", "mcfunction", "function", "loot table tweak", "spyglass", "packcheck", "validate pack",
      "validate json", "validate recipe", "validate datapack", "worldgen json"), "data pack",
     ["pack NEW_PATH --kind data --name NAME --minecraft VERSION",
      "packcheck PATH  (Spyglass: every command and pack JSON against vanilla for that version; a mod project's resources too)",
      "ai-tools spyglass --install  (once: pinned Spyglass from npm)"], "packs",
     ["Recipes, tags, loot and functions need no compiled mod; KubeJS covers pack-level scripting",
      "packcheck knows vanilla only: another mod's IDs are warnings, the project's own namespace is listed apart"]),
    # Words that name something published to fetch; "to my instance" alone is also how a project's own JAR is deployed.
    (("modrinth", "worldedit", "published mod", "mod-add", "download a mod", "download mod", "add a mod to", "install a mod",
      "install mod"), ADD_MOD,
     ["instances  (the pack's loader and Minecraft version)", "mod-add SLUG --instance INSTANCE  (plan: Modrinth release for that "
      "loader and version, sha512, required dependencies, what it replaces)", "mod-add SLUG --instance INSTANCE --apply",
      "preflight --instance INSTANCE"], "launchers",
     ["Only on the user's request: it writes into the instance (replaced JARs go to mcforge-backups, the deploy ledger records it)",
      "Close the game first; the mod loads on the next launch", "A missing required dependency is named; add it first"]),
    (("worldpainter", "heightmap", "height map", "terrain map", "custom map", "custom terrain", "map making", "mapmaking"), CUSTOM_MAP,
     ["doctor  (optional_tools.worldpainter / wpscript)", "worldpainter HEIGHTMAP.png --out DIR --minecraft VERSION",
      "worldpainter HEIGHTMAP.png --instance INSTANCE --name WORLD  (plan), then --apply  (a new world in its saves)", "guide tools"], "tools",
     ["WorldPainter writes the newest map format unless told the game version; the command picks the platform from it",
      "Painting layers, biomes and brushes is WorldPainter app work; the command covers heightmap to world",
      "In-game edits of a built world are WorldEdit's job (mod-add worldedit)"]),
    (("blockbench", "bbmodel"), "Blockbench model",
     ["bbmodel PROJECT FILE.bbmodel --block ID", "bbmodel PROJECT FILE.bbmodel --entity ID", "preview PROJECT FILE.bbmodel",
      "ai-tools  (MCP: blockbench-headless edits the file, blockbench-live drives the editor to paint, screenshot and match a reference)"], "content",
     ["Block models: one rotation axis per cube; vanilla Java entity models: rotate bones, not cubes (GeckoLib models may rotate cubes freely)", "Embed the texture in the .bbmodel before importing"]),
    (("blockbench mcp", "bbmodel mcp", "minecraft mcp", "modding mcp", "mcp server", "ai tools", "ai-tools", "blockbench live",
      "live blockbench", "paint texture", "paint a texture", "texture painting", "reference image", "reference picture"), "AI MCP tools",
     ["ai-tools  (pinned optional servers and their status)", "ai-tools blockbench-headless --install  (edit/animate .bbmodel files by MCP, no Blockbench app needed)",
      "ai-tools blockbench-live --install  (drive the Blockbench editor: paint/bake textures, screenshots, reference silhouette match, meshes, GeckoLib projects; installs Blockbench when absent)",
      "ai-tools minecraft-modding --install  (source/mapping lookup across versions)", "guide tools"], "tools",
     ["The servers are provisioned per user at pinned versions and registered by the AI client, never bundled: "
      "both Blockbench servers are GPL-3.0 and ship outside this MIT toolkit",
      "blockbench-live starts Blockbench hidden on demand (BB_HEADLESS=1); its file paths are absolute; close Blockbench before "
      "reinstalling it (the bridge plugin is registered on a fresh start)",
      "Headless Blockbench MCP edits files on disk inside its --root; reopen a model in Blockbench after headless "
      "edits and never edit the same file both ways at once",
      "The CLI stays the evidence path: preview, model-check, bbmodel import and verify read the same files"]),
    (("animation", "animated", "geckolib", "keyframe", "physics", "boss fight", "custom model", "character", "companion", "wobble", "soft body",
      "spring", "high quality", "detailed", r"re:boss(?:es)?\b(?!-)", r"re:(?:boss|health) phases?\b", "camera shake", "screen shake", "attack pattern"),
     "character mob (GeckoLib)",
     ["study REFERENCE.jar  (optional: how a mod the owner names is built; not a level to reach)",
      "libs --add geckolib --project PROJECT --version PACK_VERSION", "pipeline PROJECT --mob NAME  (stand-in files; build the design from the brief and references; then: python -I asset-pipeline/build_assets.py all --validate)",
      "ai-tools blockbench-live --install  (review and hand-paint media/NAME.bbmodel in Blockbench: open, screenshots, paint, save)",
      "python -I asset-pipeline/build_assets.py bbimport  (the saved Blockbench file becomes the model and texture source; then all --validate)",
      "kit PROJECT geomob --mob NAME", "kit PROJECT boss --mob NAME  (a boss: bar, health phases, attack table, shake, music)",
      "devshots PROJECT --subject MOD:NAME", "verify PROJECT --client [--scenes a,b]  (also compiles and runs the GameTests: the milestone gate)",
      "devlog PROJECT", "python -I asset-pipeline/build_assets.py shots  (contact sheets of that run)", "verify PROJECT --repeat 20  (before a behaviour milestone closes)",
      "guide mobs", "guide modelling  (model and texture)", "guide animation", "guide behaviour", "guide boss", "guide api"], "mobs",
     ["Design first: forms, silhouette, materials from the brief and references; the helpers are an inventory, none belongs to a body part or is the default",
      "If a render shows how the model was built (steps, slabs, seams, tubes) before it shows the creature and the brief did not ask for that look, change the construction of that part, not its settings",
      "The brief decides the look and how far it goes; earlier mobs and measured mods are not a style, a construction or a level to match",
      "Order by risk: blockout and orientation proof, then the mob's defining mechanic in a real client, then final art",
      "Scripts build the model (exact, rerunnable); Blockbench reviews and paints it; bbimport makes the edit the source. Keep group names and pivots = mob/rig.py",
      "Scripted .geo.json/animation JSON: rotation [-x,-y,z], pivot [-x,y,z]; animation rotation adds to rest",
      "Procedural bones (look, springs) must not be keyed by any animation; write them absolutely from the rest snapshot",
      "The server decides effects from tick constants; animation predicates and timeline events run on the client",
      "Goals' canUse runs every other tick (tickCount + entity id even): throttle with a game-time deadline, never tickCount % N",
      "A second geometry on the same bones comes from GeckoLibCache, not GeoModel.getBakedModel (kit PROJECT layer)",
      "model-check must report zero before texturing; gate numbers with MCFORGE-TRACE lines and devlog rules",
      "all --validate also runs posecheck (a clip burying one body group in another), jointcheck (a part leaving the part it hangs on in a clip or at a spring clamp) and covercheck (COVERS in mob/rig.py: parts poking through the cloth over them at the springs' clamps)",
      "Judge shape and pose by numbers first (preview's measure, jointcheck, posecheck, devlog traces), then by picture (preview --view sheet, sheets, shots)",
      "guide list shows private guides kept on this machine; read the relevant one before designing"]),
    (("structure", "worldgen", "spawn in", "spawns in", "lives in", "nether", "biome", "village", "dungeon", r"re:homes?\b", "lair", r"re:dens?\b"),
     "homes, structures and spawns",
     ["kit PROJECT home --mob NAME", "python -I asset-pipeline/build_assets.py world --validate",
      "verify PROJECT --client --world normal  (normal terrain, structures on)", "devlog PROJECT", "guide worldgen"], "worldgen",
     ["Do not store the mob in the template: a home block's block entity forms it, adopts it and re-forms it",
      "A structure needs the template, the structure JSON, a structure set that lists it and its biome tag; a missing one fails silently",
      "Test worlds are created with structures off unless asked: prove worldgen in a normal world with structures on",
      "The starter DevScenes has no normal-world steps: add a locate/snap scene in its NORMAL_WORLD branch before --world normal",
      "A structure add_spawns modifier replaces the biome's spawns of that category inside the pieces; list the mobs that stay",
      "Lakes generate after structures: anchor to natural lava or water through the generator's base column",
      "Bound every structure search; an unbounded locate stalls the server where none is near"]),
    (("glow", "glowmask", "emissive", "glowing"), "glow masks",
     ["texture-check PROJECT", "guide assets"], "assets",
     ["A glow mask needs its base texture, the same size and a lit texel; a glow layer without a mask fails at render time",
      "Keep the base texel under a glow texel bright: a dark base under a bright mask reads as a flat patch in daylight"]),
    (("sound", "sfx", "voice", "music", "audio", "subtitle", "loudness", "lufs"), "sounds",
     ["audio-check PROJECT", "audio-check PROJECT --level (loudness against a LUFS target; needs FFmpeg)", "guide audio"], "audio",
     ["sounds.json keys, SoundEvent ids and OGG paths must agree; positional sounds are mono OGG Vorbis",
      "Single-speaker TTS spells interjections letter by letter; use non-verbal tags and a reference voice",
      "Packaged is not heard: report audio unverified unless someone listened"]),
    (("mob", "entity", "creature", "monster", "boss", "animal", "pet"), "mob",
     ["add PROJECT mob NAME [--shape quadruped|biped|blob] [--hostile]", "preview PROJECT blockbench/NAME.bbmodel --view sheet"], "content",
     ["Spawning in the world needs biome modifiers or spawn placements; the spawn egg works immediately",
      "add mob writes a simple vanilla-style starter; for a designed creature (own silhouette, custom model, keyframed animation) use pipeline and kit: guide mobs",
      "GameTests in the arena: stand mobs at ArenaTests.STAND (y = 2); relative y = 1 is the floor and suffocates them"]),
    (("armor", "armour", "helmet", "chestplate", "leggings", "boots"), "armor set",
     ["add PROJECT armor NAME --tier iron --repair ITEM"], "content",
     ["1.21.2+ moved armor textures to equipment assets; the generator follows the project's version"]),
    (("sword", "pickaxe", "axe", "shovel", "hoe", "tool", "weapon"), "tools or weapons",
     ["add PROJECT toolset NAME --tier iron --repair ITEM", "add PROJECT sword NAME"], "content",
     ["Ranged weapons (bows, guns) are custom Item subclasses: start from add item, then follow guide content"]),
    (("furniture", "chair", "table", "lamp", "shelf", "cabinet", "bench", "stool", "decor"), "furniture",
     ["add PROJECT furniture NAME --shape chair|table|stool|bench|shelf|cabinet|lamp|pedestal"], "content",
     ["Sitting needs an invisible seat entity; the generated block handles shape, facing and drops"]),
    (("food", r"re:eat(?:s|en|ing|able)?\b", "snack", "meal"), "food", ["add PROJECT food NAME"], "content", []),
    (("block", "ore", "brick", "stone"), "block", ["add PROJECT block NAME --style stone|metal|gem|wood|organic|arcane"], "content",
     ["Ore generation needs worldgen JSON (configured/placed features plus a biome modifier)"]),
    (("item", "ingot", "gem", "material"), "item", ["add PROJECT item NAME [--shape ingot|gemstone|orb]"], "content", []),
    (("library", "dependency", "api", "geckolib", "curios", "trinkets", "jei", "architectury", "cloth"), "library",
     ["libs --loader LOADER --minecraft VERSION", "libs --resolve SLUG --project PROJECT", "libs --add SLUG --project PROJECT"], "libraries",
     ["A resolved release is a candidate: build and test it", "Declare the dependency in your mod metadata too"]),
    (("deploy", "install into", "my pack", "atlauncher", "prism", "curseforge", "modrinth app", "instance"), "deploy to an instance",
     ["instances", "deploy PROJECT --instance INSTANCE", "deploy PROJECT --instance INSTANCE --apply"], "launchers",
     ["Close the game first; deploy keeps a backup of any replaced JAR", "Deploying is not a runtime test"]),
    (("crash on startup", "crashes on startup", "crash at startup", "crashes at startup", "crash on launch", "crashes on launch",
      "crashing on startup", "crashing on launch", "crash after adding", "crashes after adding", "crashing after adding",
      "after adding mods", "after adding a mod", "mod loading has failed", "mod loading failed", "mod loading failure",
      "failed to load mods", "mixin conflict", "redirect conflict", "injection failure", "injection check", "mixin apply",
      "mixintransformererror", "missing dependency", "missing dependencies", "is not installed", "is incompatible with"),
     "launch failure", ["preflight --instance INSTANCE  (dependencies incl. nested JARs, mixin collisions, last launch, links)",
                        "preflight --instance INSTANCE --json", "inventory --instance INSTANCE --output NEW_FILE"], "launchers",
     ["FML fails a launch on every dependency problem at once; nested (jar-in-jar) mods provide dependencies too",
      "A crash report older than logs/latest.log belongs to an earlier launch: the log holds the newest failure",
      "Two @Redirect of one call: the lower priority one (either at equal priority) is skipped and fails its require check",
      "Remove one of two colliding mods, or switch the mixin off in its owner's config (Lithium: config/lithium.properties)"]),
    (("crash", r"re:logs?\b", "broken pack", "won't start", "nosuchmethoderror", "abstractmethoderror", "noclassdeffounderror",
      "updated a mod", "mod update"), "pack diagnosis",
     ["instances", "preflight --instance INSTANCE", "inventory --instance INSTANCE --output NEW_FILE", "links --instance INSTANCE"], "workflow",
     ["Read the matching crash report and debug.log; a named class is not proof of the culprit",
      "Satisfied version ranges are not binary compatibility: run links after every mod update, before launching"]),
    (("backport", "newer version content", "content from a newer", "newer minecraft content", "content of a newer",
      "into an older pack", "into my older pack"), "backport newer content into an older pack",
     ["instances  (the pack's Minecraft, loader and Java decide the target)",
      "quickstart NEW_PATH --mod-id ID --package dev.you.mod --name NAME --loader neoforge --minecraft PACK_VERSION --no-examples",
      "setup-java --major 25  (newer, unobfuscated versions need JDK 25 for their reference project)",
      "quickstart REF_PATH --mod-id ref --package dev.you.ref --name Ref --minecraft NEWER_VERSION --no-examples  (throwaway: sources only)",
      "sources --project PROJECT \"SYMBOL\"", "verify PROJECT", "links --instance INSTANCE",
      "packcompat PACK.zip --minecraft PACK_VERSION --instance INSTANCE"], "backport",
     ["Scope comes from diffing the two versions' data-generator reports, not from memory or a changelog",
      "Every converter needs an oracle: convert the newer files that also exist in the older jar and diff them against the older jar's own copy",
      "Shared generated files (tags, lang, sounds.json) are rebuilt from the union of every module's content list, never merged by hand",
      "Vanilla bug fixes and data-driven components have no list a mod can apply; keep them out of scope and say so"]),
    (("missing model", "purple-black", "purple and black", "pink and black", "black and purple", "unable to load model",
      "newer model format", "resource pack update", "after a pack update", "after pack update"), "resource pack models the game cannot read",
     ["packcompat PACK.zip --minecraft VERSION --out NEW_DIR [--mod-jar MOD.jar]",
      "packcompat PACK.zip --minecraft VERSION --instance INSTANCE  (plan; --apply writes resourcepacks/<pack>-compat)"], "packs",
     ["Packs for several releases can ship models in a newer format; the older game rejects the whole file and shows the missing model",
      "Count `Unable to load model` lines in the client log before and after enabling the overlay directly above the pack",
      "Every pack's blockstate is still parsed: a hidden newer blockstate keeps logging warnings even when a higher pack overrides it"]),
    (("closes silently", "exits silently", "silently at load", "silent exit", "closes without a crash", "exits without a crash",
      "no crash report", "game just closes", "unsupportedclassversionerror", "class file version"), "silent exit while loading",
     ["links --instance INSTANCE  (JAVA-TOO-NEW: classes compiled for a newer Java than the instance runs)",
      "inventory --instance INSTANCE --links"], "launchers",
     ["A mod or jar-in-jar module compiled for a newer Java can end the game during loading without a crash report",
      "A loader service class is loaded at startup; a module whose mixin plugin runs on this Java is reported as guarded",
      "links reads the instance's own Java setting; pass --java N to check another runtime"]),
    ((r"re:port(?:s|ed|ing)?\b", "update to", "upgrade"), "port or update",
     ["doctor --project PROJECT", "updates PROJECT"], "workflow",
     ["Another Minecraft version is a port: new template, new API, new tests", "Update candidates are not compatibility proof"]),
]
MISSING_MODELS = "resource pack models the game cannot read"
LAUNCH_FAILURE = "launch failure"
CHARACTER_MOB = "character mob (GeckoLib)"
PET_PITFALL = ("Tame, follow, sit and ride come from the vanilla base class: extend TamableAnimal (owner, FollowOwnerGoal, "
               "SitWhenOrderedToGoal) or AbstractHorse (riding) in the generated entity; the generators write a wild mob")
BOSS_WORDS = re.compile(r"\bboss|\bphases?\b|attack pattern")
PET_WORDS = re.compile(r"\b(?:pets?|tame\w*|companions?|followers?|follows? me|mounts?|rid(?:e|eable|ing))\b")
CRASH_WORDS = re.compile(r"\b(?:crash|won't start|broken pack|freez|lag\b|tps\b)")
PACK_FIXES = {MISSING_MODELS, "silent exit while loading", "server tick lag", LAUNCH_FAILURE}
NO_PROJECT = {ADD_MOD, CUSTOM_MAP}  # pack work that needs no mod project
# "make a mod that ..." names something to build: symptom words in it do not turn the request into a pack fix.
BUILD_INTENT = re.compile(r"\b(?:create|make|build|write|code|develop)\b(?:\s+\w+){0,4}?\s+(?:new\s+)?(?:\w+\s+)?mod\b"
                          r"|\bnew (?:neoforge |fabric |forge )?mod\b")
LOADER_WORDS = {"neoforge": "neoforge", "neo forge": "neoforge", "fabric": "fabric", "quilt": "fabric", "forge": "forge"}


def plan(request: str) -> dict:
    text = request.lower()
    # Minecraft versions only: 1.7-1.29 and the year scheme from 25.x on; "1.5 damage" and "20.5 players" are not.
    versions = re.findall(r"(?<![\d.])(1\.(?:[7-9]|[12]\d)(?:\.\d{1,2})?|(?:2[5-9]|3\d)\.\d(?:\.\d)?)(?!\d)", text)
    loader = next((value for word, value in LOADER_WORDS.items() if re.search(r"\b" + word + r"\b", text)), None)
    matched = []
    for words, label, commands, guide, pitfalls in ROUTES:
        # A word matches as a prefix at a word start; "re:" entries are regular expressions, also anchored at a word start.
        if any(re.search(r"\b" + (word[3:] if word.startswith("re:") else re.escape(word)), text) for word in words):
            matched.append({"route": label, "commands": commands, "guide": guide, "pitfalls": pitfalls})
    for route in matched:
        if route["route"] == CHARACTER_MOB and PET_WORDS.search(text) and not BOSS_WORDS.search(text):
            route["commands"] = [command for command in route["commands"] if not command.startswith("kit PROJECT boss")]
        if route["route"] in (CHARACTER_MOB, "mob") and PET_WORDS.search(text):
            route["pitfalls"] = [PET_PITFALL, *route["pitfalls"]]
    # A backport names two versions; the project targets the older one (the pack's), not the first one mentioned.
    backport = any(route["guide"] == "backport" for route in matched)
    version = None
    if versions:
        from .resources import version_key
        version = (None, min(versions, key=version_key) if backport else versions[0])
    # Symptom phrasings the keyword list misses: a resource pack plus missing/purple/black models or "after update".
    symptom = (re.search(r"\b(?:missing|purple|pink|unable to load)\b", text)
               or re.search(r"\bblack (?:models?|textures?|blocks?)\b", text)
               or (re.search(r"\bmodels?\b", text) and re.search(r"\bafter (?:the |a )?(?:pack |resource pack )?update", text)))
    if symptom and re.search(r"\b(?:resource ?pack|texture pack)", text) \
            and not any(route["route"] == MISSING_MODELS for route in matched):
        matched += [{"route": label, "commands": commands, "guide": guide, "pitfalls": pitfalls}
                    for _, label, commands, guide, pitfalls in ROUTES if label == MISSING_MODELS]
    if BUILD_INTENT.search(text):
        matched = [route for route in matched if route["route"] not in (LAUNCH_FAILURE, ADD_MOD)]
    elif CRASH_WORDS.search(text):
        # "my pack crashes when a boss spawns" is a pack fix: no character-mob build route in front of the diagnosis.
        matched = [route for route in matched if route["route"] != CHARACTER_MOB]
    if any(route["route"] == ADD_MOD for route in matched) and not re.search(r"\b(?:deploy|my (?:own )?mod)\b", text):
        # a published mod goes in with mod-add; deploy is for a project's own JAR
        matched = [route for route in matched if route["route"] != "deploy to an instance"]
    # Fixing an existing pack needs no new project: drop routes that only matched words like "block" or
    # "resource pack" (creating a pack) in the symptom.
    if any(route["route"] in PACK_FIXES for route in matched):
        matched = [route for route in matched if route["route"] in PACK_FIXES]
    packs_only = matched and all(route["guide"] == "packs" or route["route"] in PACK_FIXES | NO_PROJECT for route in matched)
    steps = []
    if not packs_only:
        init = "quickstart NEW_PATH --mod-id ID --package dev.you.mod --name NAME"
        if loader or version:
            init += f" --loader {loader or 'neoforge'}" + (f" --minecraft {version[1]}" if version else "")
        steps.append({"step": "create or open the project", "commands": ["instances (to match an existing pack)", init, "targets"],
                      "guide": loader or "neoforge"})
    steps += matched or [{"route": "general mod", "commands": ["add PROJECT KIND NAME"], "guide": "content", "pitfalls": []}]
    if not packs_only:
        steps.append({"step": "prove it", "commands": ["verify PROJECT  (NeoForge before 1.21.5: tests PROJECT first)", "verify PROJECT --check"],
                      "guide": "testing", "pitfalls": ["Build, server load, client rendering and gameplay are separate claims"]})
    result = {"request": request, "loader": loader, "minecraft": version[1] if version else None, "mod_needed": not packs_only, "steps": steps,
              "note": "Routing only; nothing was written. Read the named guide before writing code (guide NAME)."}
    from .__main__ import local_guides
    private = sorted(local_guides())
    if private:
        result["local_guides"] = private
        result["note"] += " This machine also has private guides: " + ", ".join(f"guide {name}" for name in private) + "."
    return result
