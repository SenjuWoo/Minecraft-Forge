"""`kit PROJECT NAME`: copy a proven Java kit for GeckoLib mobs into the project (NeoForge 1.21.1).

Kits are source the project owns afterwards; nothing is rewritten unless --force is given.

    bonemath  kit/BoneMath.java          same-frame bone transforms, model <-> world, chain segments
    trace     kit/DevTrace.java          MCFORGE-TRACE lines for devlog
    springs   kit/SpringBones.java       data-driven secondary motion (adds bonemath and trace)
    layer     kit/SharedBoneLayer.java   a second geometry that follows the main bones
    passes    kit/CubePasses.java        glow and overlay passes that redraw only the cubes carrying their texels
    mesh      kit/MeshModels.java        real meshes (`poly_mesh`) in this mod's GeckoLib models, with smooth normals
    actions   kit/ActionMachine.java     one-shot actions (clip + server effects at event ticks) ticked from tick(),
              ended on death, with a 24-entry transition history for GameTest messages
    geomob    a GeckoLib mob skeleton: entity, model, renderer, registration, spawn egg (adds all of the above but actions)
    home      a home for a geomob: a block whose block entity forms the mob and re-forms it, plus a structure
              type that anchors a template to a natural fluid surface (cave lava, the Nether lava sea, water)
    boss      a boss encounter for a geomob: boss bar, health phases, a data-driven attack table on clip contact
              ticks, camera shake and fight music (client), advancement, loot and GameTests

`kit PROJECT geomob --mob NAME` names the mob. The generated classes read `gen/<Name>Rig.java` and
`gen/<Name>Clips.java`; placeholders are written when they do not exist and the asset pipeline
(`pipeline PROJECT`) regenerates them with the real springs and clip timings.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re

from .workbench import ROOT, guard_output, read_json

COMMON = {"bonemath": ["BoneMath.java"], "trace": ["DevTrace.java"],
          "springs": ["BoneMath.java", "DevTrace.java", "SpringBones.java"], "layer": ["SharedBoneLayer.java"],
          "passes": ["CubePasses.java"], "mesh": ["MeshModels.java"], "actions": ["ActionMachine.java"],
          "geomob": ["BoneMath.java", "DevTrace.java", "SpringBones.java", "SharedBoneLayer.java", "CubePasses.java",
                     "MeshModels.java"], "home": [],
          "boss": []}
HOME = ("HomeBlock", "HomeBlockEntity", "HomeStructure", "HomePiece", "HomeContent")
# kit boss: shared classes for every boss of the project (<package>/kit, <package>/kit/client), then the per-mob files.
BOSS_COMMON = ("BossFight", "AttackMachine", "BossAttackGoal", "BossShake", "BossMusicSource")
BOSS_CLIENT = ("ScreenShake", "BossMusic")
BOSS_MOB = ("Entity", "Attacks", "BossContent", "Clips", "BossTests")
# Clip constants the boss entity and its attack table read from gen/<Pascal>Clips.java.
BOSS_CLIP_CONSTANTS = ("ATTACK", "ATTACK_TICKS", "ATTACK_CONTACT", "HURT", "DEATH", "DEATH_TICKS", "IDLE", "WALK",
                       "SLAM", "SLAM_TICKS", "SLAM_CONTACT", "LEAP", "LEAP_TICKS", "LEAP_CONTACT",
                       "CAST", "CAST_TICKS", "CAST_CONTACT", "PHASE", "PHASE_TICKS")
# mob/clips.py lines whose exported ticks equal the placeholder's (X_TICKS = round(seconds * 20)).
BOSS_CLIP_LINES = (
    ('@clip("slam", 1.6, loop=False, ground=None, events={"contact": [0.85]}, group="action")', "SLAM_TICKS 32, SLAM_CONTACT {17}"),
    ('@clip("leap", 1.4, loop=False, ground=None, events={"contact": [0.4, 1.1]}, group="action")',
     "LEAP_TICKS 28, LEAP_CONTACT {8, 22}: take-off, landing"),
    ('@clip("cast", 1.2, loop=False, ground=None, events={"contact": [0.6]}, group="action")', "CAST_TICKS 24, CAST_CONTACT {12}"),
    ('@clip("phase", 2.0, loop=False, ground=None, group="action")', "PHASE_TICKS 40: the invulnerable phase transition"),
)
EMPTY_LOOT = {"type": "minecraft:entity", "pools": []}
KITS = tuple(COMMON)
NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
GECKOLIB_DEPENDENCY = '''
[[dependencies.${mod_id}]]
    modId="geckolib"
    type="required"
    versionRange="[4.5,)"
    ordering="AFTER"
    side="BOTH"
'''


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def template_files() -> list[str]:
    """Every template the kits copy (relative to the toolkit root); packaging ships exactly these."""
    names = sorted({name for files in COMMON.values() for name in files})
    return [f"templates/kit/common/{name}" for name in names] + [
        f"templates/kit/geomob/{name}.java" for name in ("Entity", "Model", "Renderer", "Content", "Client", "Rig", "Clips")] + [
        f"templates/kit/home/{name}.java" for name in HOME + ("HomeTests",)] + [
        f"templates/kit/boss/{name}.java" for name in BOSS_COMMON + BOSS_CLIENT + BOSS_MOB]


def _fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)
    return text


def _boss_integration(cls: str) -> str:
    """Numbered steps for wiring the boss kit into an entity the project already changed (the kit leaves it untouched)."""
    steps = (
        f"{cls}Entity was changed since kit geomob, so it was left as it is; wire the boss in by hand "
        f"(the complete reference is the toolkit's templates/kit/boss/Entity.java). {cls}Attacks and the boss GameTests call "
        f"machine() and fight(), so the project does not compile until these steps are done:",
        "1. implements BossMusicSource (and Enemy); import the kit classes from <package>.kit",
        f"2. fields: private static final EntityDataAccessor<Boolean> ENGAGED = SynchedEntityData.defineId({cls}Entity.class, "
        "EntityDataSerializers.BOOLEAN); "
        f"private final AttackMachine<{cls}Entity> machine = new AttackMachine<>(this, {cls}Attacks.table(), {cls}Attacks.GAP); "
        "private final BossFight fight = new BossFight(this, BossEvent.BossBarColor.RED, BossEvent.BossBarOverlay.NOTCHED_6, "
        f"new float[] {{0.66f, 0.33f}}, {cls}Clips.PHASE_TICKS, this::onPhase, ENGAGED);",
        "3. constructor, after super(...): goalSelector.addGoal(2, new BossAttackGoal<>(this, machine, 1.1, () -> !fight.isTransitioning())); "
        "remove MeleeAttackGoal and the doHurtTarget/attackTick swing (the table's swipe row replaces it)",
        "4. defineSynchedData: super.defineSynchedData(builder); builder.define(ENGAGED, false);",
        "5. tick(): super.tick(); if (!level().isClientSide()) { fight.tick(); if (!isDeadOrDying()) machine.tick(); } "
        "(not in customServerAiStep: a NoAI subject never runs it)",
        "6. hurt(): first if (fight.blocks(source)) return false; trigger the HURT clip only when !machine.isBusy() && !fight.isTransitioning()",
        "7. remove(reason): super.remove(reason); fight.end();  startSeenByPlayer / stopSeenByPlayer: call super, then "
        "fight.startSeenByPlayer(player) / fight.stopSeenByPlayer(player);  setCustomName: super, then fight.syncName();",
        "8. addAdditionalSaveData: fight.save(tag);  readAdditionalSaveData: fight.load(tag); machine.setPhase(fight.phase());",
        "9. handleEntityEvent(byte id): if (!BossShake.handle(this, id)) super.handleEntityEvent(id);",
        "10. registerControllers: on the \"action\" controller add the base controller's setCustomInstructionKeyframeHandler(...) "
        "when it has none, and triggerableAnim(clip, RawAnimation.begin().thenPlay(clip)) for "
        f"{cls}Clips.HURT, {cls}Clips.PHASE and every attack.clip() of {cls}Attacks.table()",
        f"11. public AttackMachine<{cls}Entity> machine(), public BossFight fight() (the attack table and the GameTests call them), "
        f"protected void onPhase(int phase) {{ machine.interrupt(); machine.setPhase(phase); machine.pause({cls}Clips.PHASE_TICKS); "
        f"triggerAnim(\"action\", {cls}Clips.PHASE); BossShake.send(this, BossShake.HEAVY); }}, "
        f"bossMusic() returning {cls}BossContent.MUSIC.get(), bossMusicEngaged() returning entityData.get(ENGAGED), "
        "removeWhenFarAway returning false",
    )
    return "\n".join(steps)


# Kit geomob before 1.16.4 gave the "action" controller no custom-instruction handler; an entity left as that version
# wrote it is untouched too.
ACTION_HANDLER_LINE = ("                .setCustomInstructionKeyframeHandler(event -> instructionSink.accept(this, "
                       "event.getKeyframeData().getInstructions()))\n")


# What 1.20.0 changed in the geomob entity, new text -> the text of 1.16.4 to 1.19.0 (tests check the result by hash).
ENTITY_BEFORE_1_20 = (
    ("import @PACKAGE@.gen.@PASCAL@Rig;\n", ""),
    ("import net.minecraft.world.phys.AABB;\n", ""),
    ("        // Not during a swing: both clips share the controller, and the hit would land with nothing to see.\n", ""),
    ("if (hurt && attackTick < 0 && !level()", "if (hurt && !level()"),
    ("        // The legs' own speed, not state.isMoving(): GeckoLib's 0.015 motion threshold leaves a slow walker in its idle clip.\n", ""),
    ("walkAnimation.speed() > 0.05F ? WALK", "state.isMoving() ? WALK"),
)


# What 1.22.1 changed in it: the text of 1.20.0 to 1.22.0.
ENTITY_BEFORE_1_22_1 = (
    ("DEATH_TICKS + BASE_BLEND &&", "DEATH_TICKS &&"),
    ('(this, "base", BASE_BLEND, this::baseState)', '(this, "base", 4, this::baseState)'),
)


def entity_before_1_22_1(template: str) -> str:
    for new, old in ENTITY_BEFORE_1_22_1:
        template = template.replace(new, old)
    start, constant = template.index("    /** Ticks the base controller blends"), "BASE_BLEND = 4;\n"
    return template[:start] + template[template.index(constant) + len(constant):]


def entity_before_1_20(template: str) -> str:
    template = entity_before_1_22_1(template)
    for new, old in ENTITY_BEFORE_1_20:
        template = template.replace(new, old)
    return template[:template.index("\n    /** The model reaches past the hitbox:")] + "}\n"


def _untouched_geomob_entities(geomob: Path, values: dict[str, str]) -> set[str]:
    """The geomob entity exactly as this and earlier kit versions wrote it."""
    template = (geomob / "Entity.java").read_text(encoding="utf-8")
    known = {_fill(template, values), _fill(entity_before_1_22_1(template), values)}
    old = _fill(entity_before_1_20(template), values)
    head, action, tail = old.partition('"action", 2, state -> PlayState.STOP)\n' + ACTION_HANDLER_LINE)
    return known | {old, head + action.removesuffix(ACTION_HANDLER_LINE) + tail}


def _refresh_rig(project: Path, java: Path, mob: str, values: dict[str, str], created: list[str], notes: list[str]) -> None:
    """Model.java (1.18.0) reads <Mob>Rig.FOLLOWS, the entities (1.20.0) REACH_RADIUS: beside a class just written, an older
    placeholder is replaced and older pipeline output gets a note to rerun."""
    cls = values["PASCAL"]
    rig = java / "gen" / f"{cls}Rig.java"
    if not rig.is_file() or not any(file.endswith((f"/{cls}Model.java", f"/{cls}Entity.java")) for file in created):
        return
    text = rig.read_text(encoding="utf-8")
    follows = any(file.endswith(f"/{cls}Model.java") for file in created)        # only the model class reads FOLLOWS
    missing = [name for name in ("FOLLOWS", "REACH_RADIUS") if name not in text and (follows or name != "FOLLOWS")]
    if not missing:
        return
    placeholder = text.startswith("// Placeholder written by the Minecraft Forge toolkit")
    springs = java / "kit/SpringBones.java"
    old_springs = springs.is_file() and "record Follow(" not in springs.read_text(encoding="utf-8")
    if old_springs and (follows or not placeholder):
        notes.append("kit/SpringBones.java predates SpringBones.Follow, which a current Rig class names: kit PROJECT springs --force "
                     "replaces it (an edited one: carry your changes over)")
    if placeholder:
        new = _fill((ROOT / "templates/kit/geomob/Rig.java").read_text(encoding="utf-8"), values)
        if "FOLLOWS" not in missing:                         # the constants alone: the rest may name classes this project lacks
            new = text.rstrip().removesuffix("}") + "\n" + new[new.index("    /** The model's reach at rest"):]
        rig.write_text(new, encoding="utf-8", newline="\n")
        created.append(rig.relative_to(project).as_posix())
    else:
        notes.append(f"gen/{rig.name} predates {' and '.join(missing)} (read by the new {cls} classes): refresh the pipeline lib "
                     f"(pipeline PROJECT --mob {mob} --force) and rerun its build_assets.py all")


def _boss_files(project: Path, java: Path, mob: str, values: dict[str, str], force: bool,
                created: list[str], kept: list[str], notes: list[str]) -> None:
    """kit boss: the entity and the clip constants (replaced only while untouched), then data that is never overwritten."""
    cls, mod_id = values["PASCAL"], values["MODID"]
    geomob, boss = ROOT / "templates/kit/geomob", ROOT / "templates/kit/boss"

    def write(path: Path, text: str) -> None:
        guard_output(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        created.append(path.relative_to(project).as_posix())

    def write_json(path: Path, value) -> None:
        write(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")

    # The entity: an untouched geomob entity becomes the boss variant; a changed one is the project's (numbered steps instead).
    entity = java / mob / f"{cls}Entity.java"
    boss_entity = _fill((boss / "Entity.java").read_text(encoding="utf-8"), values)
    current = entity.read_text(encoding="utf-8") if entity.is_file() else None
    if current is None or force or current in _untouched_geomob_entities(geomob, values):
        write(entity, boss_entity)
    else:
        kept.append(entity.relative_to(project).as_posix())
        if current != boss_entity and "BossFight" not in current:
            notes.append(_boss_integration(cls))
    # The clip constants: the geomob placeholder becomes the boss placeholder; pipeline output is never touched.
    clips = java / "gen" / f"{cls}Clips.java"
    current = clips.read_text(encoding="utf-8") if clips.is_file() else None
    boss_clips = _fill((boss / "Clips.java").read_text(encoding="utf-8"), values)
    if current is None or current == _fill((geomob / "Clips.java").read_text(encoding="utf-8"), values):
        write(clips, boss_clips)
        current = boss_clips
    else:
        kept.append(clips.relative_to(project).as_posix())
    missing = [name for name in BOSS_CLIP_CONSTANTS if not re.search(rf"\b{name}\s*=", current)]
    if current == boss_clips or missing:
        lines = "\n".join(f"  {line}    -> {result}" for line, result in BOSS_CLIP_LINES)
        state = (f"gen/{cls}Clips.java lacks {', '.join(missing)}: the boss does not compile until " if missing
                 else f"gen/{cls}Clips.java is a placeholder with these timings; ")
        notes.append(f"{state}the asset pipeline writes these clips. In mob/clips.py add (seconds in multiples of 0.05: "
                     "X_TICKS = round(seconds * 20), X_CONTACT comes from events={\"contact\": [...]}, one entry per hit) "
                     f"and keep attack (contact) and death:\n{lines}\nthen build_assets.py anim regenerates gen/{cls}Clips.java; "
                     f"if the timings change, the attack table and the GameTests follow the new constants.")
    # Data: written only where nothing of the project's is in the way.
    data = project / "src/main/resources/data" / mod_id
    assets = project / "src/main/resources/assets" / mod_id
    title = " ".join(part.capitalize() for part in mob.split("_"))
    advancement = data / "advancement" / f"slay_{mob}.json"
    if advancement.exists():
        kept.append(advancement.relative_to(project).as_posix())
    else:
        write_json(advancement, {
            "parent": "minecraft:adventure/kill_a_mob",
            "criteria": {"slay": {"trigger": "minecraft:player_killed_entity", "conditions": {"entity": [
                {"condition": "minecraft:entity_properties", "entity": "this", "predicate": {"type": f"{mod_id}:{mob}"}}]}}},
            "display": {"icon": {"id": f"{mod_id}:{mob}_spawn_egg"},
                        "title": {"translate": f"advancements.{mod_id}.slay_{mob}.title"},
                        "description": {"translate": f"advancements.{mod_id}.slay_{mob}.description"},
                        "frame": "challenge"},
            "rewards": {"experience": 100},
            "requirements": [["slay"]]})
    loot = data / "loot_table/entities" / f"{mob}.json"
    try:
        placeholder = not loot.exists() or json.loads(loot.read_text(encoding="utf-8-sig")) == EMPTY_LOOT
    except ValueError:
        placeholder = False
    if placeholder:
        write_json(loot, {"type": "minecraft:entity", "pools": [
            {"rolls": 1, "conditions": [{"condition": "minecraft:killed_by_player"}], "entries": [
                {"type": "minecraft:item", "name": "minecraft:diamond", "functions": [
                    {"function": "minecraft:set_count", "count": {"type": "minecraft:uniform", "min": 2, "max": 5}},
                    {"function": "minecraft:enchanted_count_increase", "enchantment": "minecraft:looting",
                     "count": {"type": "minecraft:uniform", "min": 0, "max": 1}}]}]},
            {"rolls": 1, "entries": [
                {"type": "minecraft:item", "name": "minecraft:experience_bottle", "functions": [
                    {"function": "minecraft:set_count", "count": {"type": "minecraft:uniform", "min": 4, "max": 8}}]}]}]})
    else:
        kept.append(loot.relative_to(project).as_posix())
    sounds_path = assets / "sounds.json"
    key = f"music.{mob}"
    try:
        sounds = json.loads(sounds_path.read_text(encoding="utf-8-sig")) if sounds_path.is_file() else {}
    except ValueError:
        sounds = None
        notes.append(f"{sounds_path.relative_to(project).as_posix()} is not valid JSON: add the {key} entry by hand "
                     f"(\"sounds\": [{{\"name\": \"{mod_id}:music/{mob}\", \"stream\": true}}])")
    if sounds is not None and key not in sounds:
        sounds[key] = {"sounds": [{"name": f"{mod_id}:music/{mob}", "stream": True}], "subtitle": f"subtitles.{mod_id}.{key}"}
        existed = sounds_path.is_file()
        guard_output(sounds_path)
        sounds_path.parent.mkdir(parents=True, exist_ok=True)
        sounds_path.write_text(json.dumps(sounds, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        if not existed:
            created.append(sounds_path.relative_to(project).as_posix())
    elif sounds is not None:
        kept.append(sounds_path.relative_to(project).as_posix())
    if not (assets / "sounds/music" / f"{mob}.ogg").is_file():
        notes.append(f"the fight music is assets/{mod_id}/sounds/music/{mob}.ogg (a loop, mono or stereo OGG Vorbis); until it "
                     f"exists the client logs a missing sound and plays nothing; check it with audio-check PROJECT")
    lang_path = assets / "lang/en_us.json"
    lang = json.loads(lang_path.read_text(encoding="utf-8-sig")) if lang_path.is_file() else {}
    before = dict(lang)
    lang.setdefault(f"advancements.{mod_id}.slay_{mob}.title", f"{title} Defeated")
    lang.setdefault(f"advancements.{mod_id}.slay_{mob}.description", f"Defeat the {title}")
    lang.setdefault(f"subtitles.{mod_id}.{key}", f"{title} battle music")
    if lang != before:
        lang_path.parent.mkdir(parents=True, exist_ok=True)
        lang_path.write_text(json.dumps(lang, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _write_lock(path: Path, lock: dict):
    """Replace the project lock in one step: a temp file in the same folder, then os.replace (same text mode as before)."""
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _mesh_calls(java: Path, rewritten: set) -> list[str]:
    """What an existing GeckoLib renderer and its registration still need before a poly_mesh shows; files are left alone."""
    notes, sources = [], []
    for path in sorted(java.rglob("*.java")) if java.is_dir() else []:
        if path not in rewritten:
            sources.append((path, path.read_text(encoding="utf-8", errors="replace")))
    for path, text in sources:
        if re.search(r"extends\s+Geo\w*Renderer\b", text) and "MeshModels.render(" not in text:
            notes.append(f"{path.relative_to(java).as_posix()}: make this the first line of renderCube, for smooth light on meshes: "
                         "if (MeshModels.render(poseStack, cube, buffer, packedLight, packedOverlay, colour)) return; "
                         "(inside the cube filter if there is one; override renderCube if there is none)")
        if "EntityRenderersEvent.RegisterRenderers" in text and "MeshModels.register(" not in text:
            notes.append(f"{path.relative_to(java).as_posix()}: call MeshModels.register(MOD_ID) in the RegisterRenderers handler; "
                         "GeckoLib skips every poly_mesh without it")
    return notes


def add_kit(project: Path, kit: str, mob: str | None = None, *, force: bool = False, hitbox: tuple[float, float] = (0.7, 1.9)) -> dict:
    project = Path(project).resolve()
    guard_output(project)
    if kit not in COMMON:
        raise ValueError(f"Unknown kit {kit!r}: use one of {', '.join(KITS)}")
    lock = read_json(project / "mcforge-project.json")
    if lock.get("family", "neoforge-mdg") != "neoforge-mdg" or lock.get("minecraft") != "1.21.1":
        raise ValueError("kit targets NeoForge 1.21.1 with GeckoLib 4.9 (the classes are compiled and client-run on that "
                         "version); on other targets read the templates under templates/kit and adapt them")
    package, mod_id = lock["package"], lock["mod_id"]
    java = project.joinpath("src/main/java", *package.split("."))
    values = {"PACKAGE": package, "MODID": mod_id}
    plan: list[tuple[Path, str, bool]] = []   # target, text, placeholder (never overwritten)
    for name in COMMON[kit]:
        plan.append((java / "kit" / name, _fill((ROOT / "templates/kit/common" / name).read_text(encoding="utf-8"), values), False))
    notes = []
    if kit == "geomob":
        if not mob or not NAME.fullmatch(mob):
            raise ValueError("kit geomob needs --mob NAME (lowercase id such as cave_stalker)")
        width, height = hitbox
        if not all(isinstance(value, (int, float)) and math.isfinite(value) and value > 0 for value in (width, height)):
            raise ValueError(f"--hitbox needs a finite width and height above 0, such as 0.7x1.9 (got {width!r}x{height!r})")
        values |= {"NAME": mob, "PASCAL": pascal(mob), "WIDTH": f"{width:g}", "HEIGHT": f"{height:g}", "EYE": f"{height * 0.85:.2f}",
                   "EGG_A": "5B6C7A", "EGG_B": "D9C27E"}
        source = ROOT / "templates/kit/geomob"
        cls = values["PASCAL"]
        for name, folder in (("Entity", mob), ("Content", mob), ("Model", f"{mob}/client"), ("Renderer", f"{mob}/client"),
                             ("Client", f"{mob}/client")):
            plan.append((java / folder / f"{cls}{name}.java", _fill((source / f"{name}.java").read_text(encoding="utf-8"), values), False))
        for name in ("Rig", "Clips"):
            plan.append((java / "gen" / f"{cls}{name}.java", _fill((source / f"{name}.java").read_text(encoding="utf-8"), values), True))
    if kit == "home":
        if not mob or not NAME.fullmatch(mob):
            raise ValueError("kit home needs --mob NAME (the geomob that lives there)")
        cls = pascal(mob)
        if not (java / mob / f"{cls}Content.java").is_file():
            raise ValueError(f"kit home builds on the mob's registration class: run kit PROJECT geomob --mob {mob} first")
        values |= {"NAME": mob, "PASCAL": cls}
        for name in HOME:
            plan.append((java / mob / "home" / f"{cls}{name}.java",
                         _fill((ROOT / "templates/kit/home" / f"{name}.java").read_text(encoding="utf-8"), values), False))
        # The server-side proof goes into the test mod when the project has one (tests PROJECT / init --with-tests).
        tests = project.joinpath("src/gameTest/java", *package.split("."), "testing")
        if (tests / "ArenaTests.java").is_file():
            plan.append((tests / f"{cls}HomeTests.java",
                         _fill((ROOT / "templates/kit/home/HomeTests.java").read_text(encoding="utf-8"), values), False))
        else:
            notes.append("no test mod with ArenaTests: run tests PROJECT, then kit PROJECT home again for the GameTests")
    if kit == "boss":
        if not mob or not NAME.fullmatch(mob):
            raise ValueError("kit boss needs --mob NAME (the geomob that becomes the boss)")
        cls = pascal(mob)
        if not (java / mob / f"{cls}Content.java").is_file():
            raise ValueError(f"kit boss builds on the mob's registration class: run kit PROJECT geomob --mob {mob} first")
        values |= {"NAME": mob, "PASCAL": cls}
        source = ROOT / "templates/kit/boss"
        for name in BOSS_COMMON:
            plan.append((java / "kit" / f"{name}.java", _fill((source / f"{name}.java").read_text(encoding="utf-8"), values), False))
        for name in BOSS_CLIENT:
            plan.append((java / "kit/client" / f"{name}.java", _fill((source / f"{name}.java").read_text(encoding="utf-8"), values), False))
        for name in ("Attacks", "BossContent"):
            plan.append((java / mob / f"{cls}{name}.java", _fill((source / f"{name}.java").read_text(encoding="utf-8"), values), False))
        tests = project.joinpath("src/gameTest/java", *package.split("."), "testing")
        if (tests / "ArenaTests.java").is_file():
            plan.append((tests / f"{cls}BossTests.java", _fill((source / "BossTests.java").read_text(encoding="utf-8"), values), False))
        else:
            notes.append("no test mod with ArenaTests: run tests PROJECT, then kit PROJECT boss again for the GameTests")
    if kit in ("mesh", "geomob"):
        notes += _mesh_calls(java, {target for target, _, _ in plan} if kit == "geomob" and force else set())
    created, kept = [], []
    for target, text, placeholder in plan:
        guard_output(target)
        if target.exists() and (placeholder or not force):
            kept.append(str(target.relative_to(project).as_posix()))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        created.append(str(target.relative_to(project).as_posix()))
    if kit == "geomob":
        _refresh_rig(project, java, mob, values, created, notes)
        assets = project / "src/main/resources/assets" / mod_id
        egg = assets / "models/item" / f"{mob}_spawn_egg.json"
        if not egg.exists():
            egg.parent.mkdir(parents=True, exist_ok=True)
            egg.write_text(json.dumps({"parent": "minecraft:item/template_spawn_egg"}, indent=2) + "\n", encoding="utf-8", newline="\n")
            created.append(egg.relative_to(project).as_posix())
        lang_path = assets / "lang/en_us.json"
        lang = json.loads(lang_path.read_text(encoding="utf-8-sig")) if lang_path.is_file() else {}
        title = " ".join(part.capitalize() for part in mob.split("_"))
        before = dict(lang)
        lang.setdefault(f"entity.{mod_id}.{mob}", title)
        lang.setdefault(f"item.{mod_id}.{mob}_spawn_egg", f"{title} Spawn Egg")
        if lang != before:
            lang_path.parent.mkdir(parents=True, exist_ok=True)
            lang_path.write_text(json.dumps(lang, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        loot = project / "src/main/resources/data" / mod_id / "loot_table/entities" / f"{mob}.json"
        if not loot.exists():
            loot.parent.mkdir(parents=True, exist_ok=True)
            loot.write_text(json.dumps({"type": "minecraft:entity", "pools": []}, indent=2) + "\n", encoding="utf-8", newline="\n")
            created.append(loot.relative_to(project).as_posix())
        toml = project / "src/main/templates/META-INF/neoforge.mods.toml"
        if toml.is_file():
            text = toml.read_text(encoding="utf-8")
            if 'modId="geckolib"' not in text.replace(" ", ""):
                toml.write_text(text.rstrip("\n") + "\n" + GECKOLIB_DEPENDENCY, encoding="utf-8", newline="\n")
                notes.append("declared geckolib as a required dependency in neoforge.mods.toml")
        if "geckolib" not in (project / "build.gradle").read_text(encoding="utf-8"):
            notes.append("GeckoLib is not on the classpath yet: libs --add geckolib --project PROJECT "
                         "(pin the build the target pack ships: inventory --instance PATH)")
        geo = assets / "geo/entity" / f"{mob}.geo.json"
        if not geo.is_file():
            notes.append(f"no geometry yet: pipeline PROJECT --mob {mob}, then run its build_assets.py all "
                         "(writes the geo, texture, animations and the real gen/ classes)")
        lock.setdefault("kits", {})[f"geomob:{mob}"] = {"hitbox": [width, height]}
    elif kit == "home":
        assets = project / "src/main/resources/assets" / mod_id
        block = f"{mob}_home"
        files = {assets / "blockstates" / f"{block}.json": {"variants": {"": {"model": f"{mod_id}:block/{block}"}}},
                 # A vanilla texture until the project paints its own (asset-pipeline sprites: block/<name>.png).
                 assets / "models/block" / f"{block}.json": {"parent": "minecraft:block/cube_all", "textures": {"all": "minecraft:block/chiseled_deepslate"}},
                 assets / "models/item" / f"{block}.json": {"parent": f"{mod_id}:block/{block}"},
                 project / "src/main/resources/data" / mod_id / "loot_table/blocks" / f"{block}.json": {
                     "type": "minecraft:block", "pools": [{"rolls": 1, "entries": [{"type": "minecraft:item", "name": f"{mod_id}:{block}"}],
                                                           "conditions": [{"condition": "minecraft:survives_explosion"}]}]}}
        for path, value in files.items():
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")
                created.append(path.relative_to(project).as_posix())
        lang_path = assets / "lang/en_us.json"
        lang = json.loads(lang_path.read_text(encoding="utf-8-sig")) if lang_path.is_file() else {}
        title = " ".join(part.capitalize() for part in mob.split("_"))
        if f"block.{mod_id}.{block}" not in lang:
            lang[f"block.{mod_id}.{block}"] = f"{title} Home"
            lang_path.parent.mkdir(parents=True, exist_ok=True)
            lang_path.write_text(json.dumps(lang, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        notes.append(f"structure type {mod_id}:{mob}_home and block {mod_id}:{block} are registered; write the template, structure, "
                     "structure set and biome tag with the pipeline (build_assets.py world --validate), then prove generation in a "
                     "world with structures on: verify PROJECT --client --world normal (guide worldgen)")
        lock.setdefault("kits", {})[f"home:{mob}"] = {}
    elif kit == "boss":
        _boss_files(project, java, mob, values, force, created, kept, notes)
        _refresh_rig(project, java, mob, values, created, notes)
        lock.setdefault("kits", {})[f"boss:{mob}"] = {}
    else:
        lock.setdefault("kits", {})[kit] = {}
    _write_lock(project / "mcforge-project.json", lock)
    return {"project": str(project), "kit": kit, "mob": mob, "created": created, "kept": kept, "notes": notes,
            "next": "devshots PROJECT --subject %s:%s, then verify PROJECT --client" % (mod_id, mob) if kit == "geomob"
                    else "guide worldgen" if kit == "home"
                    else "verify PROJECT (the boss GameTests), then verify PROJECT --client for shake and music" if kit == "boss"
                    else "tick the machine from the entity's tick() on the server and start actions from goals (guide mobs); verify PROJECT" if kit == "actions"
                    else "call the kit from GeoModel.setCustomAnimations (guide entities); verify PROJECT"}
