"""Measure what a finished mod JAR ships: models, clips, textures, sounds and the code features behind its mobs.

Read-only and bounded like inventory: archive members are parsed in memory, nothing is extracted or executed.
The numbers describe how a mod is built. They are not a target, a budget or a quality verdict: a count says nothing about
how good a model looks, and a popular mod is not automatically a good one."""

from __future__ import annotations

import json
from pathlib import Path
import re
import statistics
import struct
import zipfile
import zlib

from .inventory import MAX_ARCHIVE_BYTES, MAX_ARCHIVE_ENTRIES, inspect_jar
from .links import parse_class

MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_CLASS_BYTES = 4 * 1024 * 1024
MAX_CLASSES = 20_000
READ_ERRORS = (ValueError, OSError, EOFError, KeyError, TypeError, AttributeError, IndexError, UnicodeError, RuntimeError,
               NotImplementedError, zipfile.BadZipFile, zlib.error, RecursionError)

# Vanilla bases a mod's own classes end at. Enough to tell a mob from a projectile from a goal.
MOB_ROOTS = ("net/minecraft/world/entity/Mob", "net/minecraft/world/entity/PathfinderMob", "net/minecraft/world/entity/monster/",
             "net/minecraft/world/entity/animal/", "net/minecraft/world/entity/TamableAnimal", "net/minecraft/world/entity/FlyingMob",
             "net/minecraft/world/entity/AgeableMob", "net/minecraft/world/entity/boss/", "net/minecraft/world/entity/ambient/",
             "net/minecraft/world/entity/raid/", "net/minecraft/world/entity/npc/", "net/minecraft/world/entity/LivingEntity")
PROJECTILE_ROOTS = ("net/minecraft/world/entity/projectile/",)
GOAL_ROOTS = ("net/minecraft/world/entity/ai/goal/", "net/minecraft/world/entity/ai/behavior/")
PARTICLE_ROOTS = ("net/minecraft/client/particle/",)
FEATURES = {
    # label: byte markers found in a class's constant pool
    "boss_bar": (b"net/minecraft/server/level/ServerBossEvent",),
    "geckolib": (b"software/bernie/geckolib/",),
    "azurelib": (b"mod/azure/azurelib/",),
    "animation_controller": (b"geckolib/animation/AnimationController", b"azurelib/core/animation/AnimationController",
                             b"geckolib/core/animation/AnimationController"),
    "triggered_animation": (b"triggerAnim", b"triggerableAnim"),
    "vanilla_animation_state": (b"net/minecraft/world/entity/AnimationState",),
    "synced_data": (b"net/minecraft/network/syncher/EntityDataAccessor",),
    "java_model": (b"net/minecraft/client/model/geom/builders/CubeListBuilder",),
    "camera_shake": (b"ScreenShake", b"CameraShake", b"screenShake", b"cameraShake"),
    "custom_music": (b"net/minecraft/client/resources/sounds/AbstractTickableSoundInstance", b"net/minecraft/sounds/Music"),
    "render_layer": (b"net/minecraft/client/renderer/entity/layers/RenderLayer", b"geckolib/renderer/layer/GeoRenderLayer"),
    "multipart": (b"net/neoforged/neoforge/entity/PartEntity", b"net/minecraftforge/entity/PartEntity"),
    "smart_brain": (b"net/tslat/smartbrainlib/",),
    "explosion": (b"net/minecraft/world/level/Level$ExplosionInteraction",),
    "area_effect": (b"net/minecraft/world/entity/AreaEffectCloud",),
}
ENTITY_TEXTURE_DIRS = {"entity", "entities", "mob", "mobs", "geo", "model", "models"}
OTHER_TEXTURE_DIRS = {"block", "blocks", "item", "items", "gui", "screens", "particle", "particles", "painting", "mob_effect",
                      "environment", "misc", "font", "colormap", "effect", "trims", "map", "armor", "slot", "atlas", "overlay"}
# A boolean method that switches an inherited boss bar on: hasBossBar, showBossBar, isBoss...
BOSS_GATE = re.compile(rb"(?<![A-Za-z])(?:has|show|is|should|use|display)(?:BossBar|BossInfo|BossEvent|Boss)(?![A-Za-z])")
PHASE_WORDS =re.compile(rb"(?i)phase|enrage|berserk|second_?form|stage_?(?:two|2)|awaken")
ATTACK_WORDS = re.compile(rb"(?i)(?:slam|charge|leap|sweep|smash|roar|summon|beam|laser|breath|dash|stomp|slash|combo|grab|teleport|meteor|shockwave|spin|bite|stab|volley|barrage)")


def _png_size(data: bytes):
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    return None


def _read(archive, info, limit):
    if info.file_size > limit:
        raise ValueError(f"{info.filename} exceeds {limit} bytes")
    with archive.open(info) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{info.filename} exceeds {limit} bytes")
    return data


def _geo(data: dict, name: str) -> list[dict]:
    """Bedrock geometry as GeckoLib and AzureLib read it: one row per geometry in the file."""
    rows = []
    for geometry in data.get("minecraft:geometry", []) if isinstance(data.get("minecraft:geometry"), list) else []:
        bones = [bone for bone in geometry.get("bones", []) if isinstance(bone, dict)]
        cubes = [cube for bone in bones for cube in bone.get("cubes", []) if isinstance(cube, dict)]
        parents = {bone.get("name"): bone.get("parent") for bone in bones}

        def depth(bone, seen=()):
            parent = parents.get(bone)
            return 0 if parent is None or parent in seen else 1 + depth(parent, (*seen, bone))

        description = geometry.get("description", {}) if isinstance(geometry.get("description"), dict) else {}
        volume = 0.0
        for cube in cubes:
            size = cube.get("size")
            if isinstance(size, list) and len(size) == 3 and all(isinstance(v, (int, float)) for v in size):
                volume += abs(size[0] * size[1] * size[2])
        rows.append({
            "model": name, "bones": len(bones), "cubes": len(cubes),
            "depth": max((depth(bone.get("name")) for bone in bones), default=0),
            "rotated_cubes": sum(1 for cube in cubes if cube.get("rotation")),
            "inflated_cubes": sum(1 for cube in cubes if cube.get("inflate")),
            "per_face_uv_cubes": sum(1 for cube in cubes if isinstance(cube.get("uv"), dict)),
            "locators": sum(len(bone.get("locators", {})) for bone in bones if isinstance(bone.get("locators"), dict)),
            "texture": [description.get("texture_width"), description.get("texture_height")],
            "smallest_cube_side": min((min(abs(v) for v in cube["size"]) for cube in cubes
                                       if isinstance(cube.get("size"), list) and len(cube["size"]) == 3
                                       and all(isinstance(v, (int, float)) for v in cube["size"])), default=None),
            "cube_volume": round(volume, 1),
            "mesh_quads": sum(len(bone["poly_mesh"]["polys"]) for bone in bones
                              if isinstance(bone.get("poly_mesh"), dict) and isinstance(bone["poly_mesh"].get("polys"), list)),
        })
    return rows


def _keyframes(channel) -> int:
    if isinstance(channel, dict):
        if any(key in channel for key in ("post", "pre", "vector", "easing", "lerp_mode")):
            return 1
        return sum(_keyframes(value) if isinstance(value, dict) else 1 for value in channel.values())
    return 1 if channel is not None else 0


def _clips(data: dict, name: str) -> list[dict]:
    rows = []
    animations = data.get("animations")
    for clip, body in animations.items() if isinstance(animations, dict) else []:
        if not isinstance(body, dict):
            continue
        bones = body.get("bones") if isinstance(body.get("bones"), dict) else {}
        keys = 0
        smooth = False
        channels = set()
        for bone in bones.values():
            if not isinstance(bone, dict):
                continue
            for channel, value in bone.items():
                channels.add(channel)
                keys += _keyframes(value)
                smooth = smooth or "catmullrom" in json.dumps(value) or '"easing"' in json.dumps(value)
        rows.append({
            "file": name, "clip": clip, "length": body.get("animation_length"), "loop": body.get("loop", False),
            "bones": len(bones), "keyframes": keys, "smooth": smooth, "channels": sorted(channels),
            "sound_keys": len(body.get("sound_effects", {})) if isinstance(body.get("sound_effects"), dict) else 0,
            "particle_keys": len(body.get("particle_effects", {})) if isinstance(body.get("particle_effects"), dict) else 0,
            "event_keys": len(body.get("timeline", {})) if isinstance(body.get("timeline"), dict) else 0,
        })
    return rows


def _root_kind(name, supers):
    seen = set()
    while name and name not in seen:
        seen.add(name)
        if name.startswith(GOAL_ROOTS):
            return "goal"
        if name.startswith(PROJECTILE_ROOTS):
            return "projectile"
        if name.startswith(PARTICLE_ROOTS):
            return "particle"
        if name.startswith(MOB_ROOTS):
            return "mob"
        name = supers.get(name)
    return None


def _extends(name, supers, root: str) -> bool:
    seen = set()
    name = supers.get(name)
    while name and name not in seen:
        if name == root:
            return True
        seen.add(name)
        name = supers.get(name)
    return False


def study_jar(path: Path) -> dict:
    """Content and code-feature counts of one mod JAR."""
    path = Path(path)
    meta = inspect_jar(path)
    result = {"file": path.name, "mods": [{"mod_id": mod["mod_id"], "version": mod["version"], "name": mod["name"]} for mod in meta["mods"]],
              "size_bytes": meta["size_bytes"], "opened": False, "errors": list(meta["errors"]), "models": [], "clips": [],
              "textures": {"entity": 0, "unsorted": 0, "largest": None, "glow": 0, "sizes": {}}, "sounds": {"events": 0, "files": 0, "music_events": 0},
              "particles": {"definitions": 0, "classes": 0}, "data": {}, "code": {}, "mobs": []}
    try:
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("archive exceeds inspection limit")
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise ValueError("archive has too many entries")
            result["opened"] = True
            # Per class only facts derived from its bytes (the bytes themselves are dropped); the mob classes and
            # their ancestors are read a second time once every superclass is known (see below).
            supers, facts, entries = {}, {}, {}
            truncated = oversize = 0
            data_counts = {"structures": 0, "loot_tables": 0, "advancements": 0, "recipes": 0, "worldgen": 0, "shaders": 0, "tags": 0,
                           "functions": 0, "tick_tags": 0}
            for info in infos:
                name = info.filename
                lower = name.lower()
                try:
                    if lower.endswith(".class"):
                        if len(facts) >= MAX_CLASSES:
                            truncated += 1
                        elif info.file_size > MAX_CLASS_BYTES:
                            oversize += 1
                        else:
                            data = _read(archive, info, MAX_CLASS_BYTES)
                            parsed = parse_class(data)
                            supers[parsed[0]] = parsed[2]
                            facts[parsed[0]] = {"size": len(data), "bar": FEATURES["boss_bar"][0] in data,
                                                "gates": set(BOSS_GATE.findall(data)),
                                                "features": [label for label, markers in FEATURES.items()
                                                             if any(marker in data for marker in markers)]}
                            entries[parsed[0]] = info
                    elif lower.startswith("assets/") and lower.endswith(".json"):
                        parts = lower.split("/")
                        if len(parts) > 3 and parts[2] in ("geo", "geckolib") and (parts[2] == "geo" or {"models", "geo", "animations"} & set(parts)):
                            if "animations" in parts:
                                result["clips"].extend(_clips(json.loads(_read(archive, info, MAX_JSON_BYTES)), "/".join(parts[3:])))
                            else:
                                result["models"].extend(_geo(json.loads(_read(archive, info, MAX_JSON_BYTES)), "/".join(parts[3:])))
                        elif len(parts) > 3 and parts[2] == "animations":
                            result["clips"].extend(_clips(json.loads(_read(archive, info, MAX_JSON_BYTES)), "/".join(parts[3:])))
                        elif len(parts) > 3 and parts[2] == "particles":
                            result["particles"]["definitions"] += 1
                        elif len(parts) == 3 and parts[2] == "sounds.json":
                            sounds = json.loads(_read(archive, info, MAX_JSON_BYTES))
                            if isinstance(sounds, dict):
                                result["sounds"]["events"] += len(sounds)
                                result["sounds"]["music_events"] += sum(1 for key in sounds if re.search(r"music|theme|bgm|ost", key))
                        elif len(parts) > 3 and parts[2] == "shaders":
                            data_counts["shaders"] += 1
                    elif lower.startswith("assets/") and lower.endswith(".ogg"):
                        result["sounds"]["files"] += 1
                    elif lower.startswith("assets/") and lower.endswith(".png") and "/textures/" in lower:
                        textures = result["textures"]
                        folder = lower.split("/textures/", 1)[1].split("/")
                        if len(folder) == 1 or folder[0] not in ENTITY_TEXTURE_DIRS | OTHER_TEXTURE_DIRS:
                            # Generator-made mods drop entity skins beside the folders or in ones of their own: counted apart.
                            textures["unsorted"] += 1
                            continue
                        if folder[0] not in ENTITY_TEXTURE_DIRS or "armor" in folder[:-1]:
                            continue
                        textures["entity"] += 1
                        if re.search(r"(?:glow|emissive|_e\.png|eyes|_light)", lower):
                            textures["glow"] += 1
                        with archive.open(info) as handle:
                            size = _png_size(handle.read(32))
                        if size:
                            key = f"{size[0]}x{size[1]}"
                            textures["sizes"][key] = textures["sizes"].get(key, 0) + 1
                            if textures["largest"] is None or size[0] * size[1] > textures["largest"][0] * textures["largest"][1]:
                                textures["largest"] = list(size)
                    elif lower.startswith("data/"):
                        parts = lower.split("/")
                        if len(parts) > 3:
                            kind = parts[2]
                            if kind in ("structure", "structures") and lower.endswith(".nbt"):
                                data_counts["structures"] += 1
                            elif kind in ("loot_table", "loot_tables"):
                                data_counts["loot_tables"] += 1
                            elif kind in ("advancement", "advancements"):
                                data_counts["advancements"] += 1
                            elif kind in ("recipe", "recipes"):
                                data_counts["recipes"] += 1
                            elif kind == "worldgen":
                                data_counts["worldgen"] += 1
                            elif kind == "tags":
                                data_counts["tags"] += 1
                                # Only the minecraft:tick function tag runs every tick.
                                if re.fullmatch(r"data/minecraft/tags/functions?/tick\.json", lower):
                                    data_counts["tick_tags"] += 1
                            elif kind in ("function", "functions") and lower.endswith(".mcfunction"):
                                data_counts["functions"] += 1
                except READ_ERRORS as error:
                    if len(result["errors"]) < 20:
                        result["errors"].append(f"{name}: {error}")
            result["data"] = data_counts
            if truncated:
                result["errors"].append(f"truncated at {MAX_CLASSES} classes ({truncated} more not read)")
            if oversize:
                result["errors"].append(f"skipped {oversize} classes over the {MAX_CLASS_BYTES} byte size limit")
            code = {label: 0 for label in FEATURES}
            kinds = {"mob": [], "goal": [], "projectile": [], "particle": []}
            for name, fact in facts.items():
                for label in fact["features"]:
                    code[label] += 1
                kind = _root_kind(supers.get(name), supers)
                if kind and "$" not in name.rsplit("/", 1)[-1]:
                    kinds[kind].append(name)
                elif kind == "goal":
                    kinds["goal"].append(name)
            code.update({"classes": len(facts), "mob_classes": len(kinds["mob"]), "goal_classes": len(kinds["goal"]),
                         "projectile_classes": len(kinds["projectile"])})
            result["particles"]["classes"] = len(kinds["particle"])
            # A boss bar is often a small subclass of the vanilla one, held by a base class the bosses share: follow both.
            bar = FEATURES["boss_bar"][0]
            wrappers = [name.encode() for name in facts if _extends(name, supers, bar.decode())]
            every_gate = set().union(*(fact["gates"] for fact in facts.values())) if facts else set()
            # Second read, one class at a time: the mob classes and their ancestors, for the checks that need other
            # classes' names (wrappers, the gates their holders declare) and the per-mob counts.
            mobs = set(kinds["mob"])
            chained: list[str] = []
            for name in kinds["mob"]:
                current, walked = name, []
                while current in facts and current not in walked:
                    walked.append(current)
                    current = supers.get(current)
                chained.extend(walked)
            for name in dict.fromkeys(chained):
                fact = facts[name]
                fact.update(wrapped=False, gates_in=set())
                try:
                    data = _read(archive, entries[name], MAX_CLASS_BYTES)
                except READ_ERRORS as error:
                    if len(result["errors"]) < 20:
                        result["errors"].append(f"{entries[name].filename}: {error}")
                    continue
                fact["wrapped"] = any(wrapper in data for wrapper in wrappers)
                fact["gates_in"] = {gate for gate in every_gate if gate in data}
                if name in mobs:
                    fact["synced"] = data.count(b"EntityDataAccessor") and len(re.findall(rb"DATA_[A-Z_0-9]+|[A-Z_]{3,}_ID\b", data))
                    fact["phase"] = len(set(m.lower() for m in PHASE_WORDS.findall(data)))
                    fact["attacks"] = sorted({m.decode().lower() for m in ATTACK_WORDS.findall(data)})[:14]

            def has_bar(name):
                # Direct, or inherited from the nearest ancestor that holds one. A holder that also declares a boolean
                # gate (hasBossBar, showBossBar, isBoss...) shows the bar only for subclasses that override the gate:
                # one family keeps the bar on the base every mob extends, so inheritance alone overcounts.
                chain, current = [], name
                while current in facts and current not in chain:
                    fact = facts[current]
                    if fact["bar"] or fact.get("wrapped"):
                        if not chain:
                            return True
                        gates = fact["gates"]
                        return not gates or any(gate in facts[below].get("gates_in", ()) for below in chain for gate in gates)
                    chain.append(current)
                    current = supers.get(current)
                return False

            inner_of: dict[str, list[str]] = {}
            for other in facts:
                if "$" in other.rsplit("/", 1)[-1]:
                    inner_of.setdefault(other.split("$", 1)[0], []).append(other)
            code["boss_bar_mobs"] = sum(1 for name in kinds["mob"] if has_bar(name))
            result["code"] = code
            for name in kinds["mob"]:
                fact = facts[name]
                inner = inner_of.get(name, [])
                goals = sum(1 for other in inner if _root_kind(supers.get(other), supers) == "goal")
                result["mobs"].append({
                    "class": name.rsplit("/", 1)[-1], "bytes": fact["size"] + sum(facts[other]["size"] for other in inner),
                    "boss_bar": has_bar(name), "synced_fields": fact.get("synced", 0),
                    "inner_goals": goals, "phase_words": fact.get("phase", 0),
                    "attack_words": fact.get("attacks", []),
                })
            result["mobs"].sort(key=lambda row: -row["bytes"])
    except READ_ERRORS as error:
        if str(error) not in result["errors"]:
            result["errors"].append(str(error))
    result["summary"] = summarise(result)
    return result


def _median(values):
    values = [value for value in values if isinstance(value, (int, float))]
    return round(statistics.median(values), 2) if values else None


def summarise(result: dict) -> dict:
    models, clips = result["models"], result["clips"]
    by_file: dict[str, list] = {}
    for clip in clips:
        by_file.setdefault(clip["file"], []).append(clip)
    top = sorted(models, key=lambda row: -(row["cubes"] + row["mesh_quads"]))[:8]
    return {
        "geo_models": len(models), "cubes_total": sum(row["cubes"] for row in models),
        "cubes_median": _median([row["cubes"] for row in models]), "cubes_max": max((row["cubes"] for row in models), default=0),
        "models_with_meshes": sum(1 for row in models if row["mesh_quads"]),
        "bones_median": _median([row["bones"] for row in models]), "bones_max": max((row["bones"] for row in models), default=0),
        "largest_models": [{key: row[key] for key in ("model", "bones", "cubes", "mesh_quads", "depth", "rotated_cubes", "texture")} for row in top],
        "animation_files": len(by_file), "clips_total": len(clips),
        "clips_per_file_median": _median([len(rows) for rows in by_file.values()]),
        "clips_per_file_max": max((len(rows) for rows in by_file.values()), default=0),
        "keyframes_per_clip_median": _median([clip["keyframes"] for clip in clips]),
        "clip_length_median": _median([clip["length"] for clip in clips]),
        "smooth_clips": sum(1 for clip in clips if clip["smooth"]),
        "clips_with_sound_or_particle_keys": sum(1 for clip in clips if clip["sound_keys"] or clip["particle_keys"] or clip["event_keys"]),
        "richest_files": [{"file": name, "clips": len(rows), "keyframes": sum(clip["keyframes"] for clip in rows)}
                          for name, rows in sorted(by_file.items(), key=lambda item: -len(item[1]))[:8]],
        "entity_textures": result["textures"]["entity"], "largest_texture": result["textures"]["largest"], "glow_textures": result["textures"]["glow"],
        "sound_events": result["sounds"]["events"], "sound_files": result["sounds"]["files"], "music_events": result["sounds"]["music_events"],
        "particle_definitions": result["particles"]["definitions"],
    }


def study(paths) -> dict:
    paths = [Path(path) for path in paths]
    for path in paths:
        if not path.exists() and not path.is_symlink():
            raise ValueError(f"No such file: {path}")
    return {"jars": [study_jar(path) for path in paths]}


def summary_lines(report: dict, mobs: int = 6) -> list[str]:
    lines = []
    for jar in report["jars"]:
        s, code = jar["summary"], jar["code"]
        ids = ", ".join(mod["mod_id"] for mod in jar["mods"]) or "-"
        if not jar.get("opened"):
            lines.append(f"{jar['file']}  not read: {(jar['errors'] or ['unreadable'])[0][:160]}")
            continue
        lines.append(f"{jar['file']}  [{ids}]  {jar['size_bytes'] // 1024} KiB, {code.get('classes', 0)} classes")
        lines.append(f"  models   {s['geo_models']} geo, cubes median {s['cubes_median']} max {s['cubes_max']}, bones median {s['bones_median']} max {s['bones_max']}; "
                     f"{code.get('java_model', 0)} Java model classes")
        lines.append(f"  clips    {s['clips_total']} in {s['animation_files']} files, per file median {s['clips_per_file_median']} max {s['clips_per_file_max']}, "
                     f"keyframes/clip median {s['keyframes_per_clip_median']}, length median {s['clip_length_median']} s, smooth {s['smooth_clips']}, "
                     f"with sound/particle keys {s['clips_with_sound_or_particle_keys']}")
        lines.append(f"  textures {s['entity_textures']} entity (+{jar['textures']['unsorted']} outside the usual folders), largest {s['largest_texture']}, glow {s['glow_textures']}; "
                     f"sounds {s['sound_events']} events / {s['sound_files']} files ({s['music_events']} music); particles {s['particle_definitions']} json / {jar['particles']['classes']} classes")
        lines.append(f"  code     mobs {code.get('mob_classes', 0)}, goals {code.get('goal_classes', 0)}, projectiles {code.get('projectile_classes', 0)}, "
                     f"mobs with a boss bar {code.get('boss_bar_mobs', 0)}, animation controllers {code.get('animation_controller', 0)}, triggered anims {code.get('triggered_animation', 0)}, "
                     f"render layers {code.get('render_layer', 0)}, multipart {code.get('multipart', 0)}, camera shake {code.get('camera_shake', 0)}, music classes {code.get('custom_music', 0)}")
        data = jar["data"]
        lines.append(f"  data     structures {data.get('structures', 0)}, loot tables {data.get('loot_tables', 0)}, advancements {data.get('advancements', 0)}, "
                     f"worldgen {data.get('worldgen', 0)}, shaders {data.get('shaders', 0)}, functions {data.get('functions', 0)}"
                     + (" (runs every tick: `lag --instance` measures what it costs)" if data.get("tick_tags") else ""))
        for row in s["largest_models"][:mobs]:
            lines.append(f"    model {row['model']}: {row['cubes']} cubes, {row['bones']} bones, depth {row['depth']}, rotated {row['rotated_cubes']}, texture {row['texture']}")
        for row in s["richest_files"][:mobs]:
            lines.append(f"    clips {row['file']}: {row['clips']} clips, {row['keyframes']} keyframes")
        for row in jar["mobs"][:mobs]:
            lines.append(f"    mob {row['class']}: {row['bytes'] // 1024} KiB code, boss bar {'yes' if row['boss_bar'] else 'no'}, inner goals {row['inner_goals']}, "
                         f"phase words {row['phase_words']}, attacks {', '.join(row['attack_words']) or '-'}")
        if jar["errors"]:
            lines.append(f"  read errors: {len(jar['errors'])} ({jar['errors'][0][:120]})")
    return lines
