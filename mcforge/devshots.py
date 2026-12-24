"""Scaffold the development-only client screenshot run (NeoForge 1.21.1 test mod).

`devshots PROJECT` writes the scripted driver `DevShots.java` and a starter scene
script `DevScenes.java` into the test source set and a `devShots` client run into
build.gradle. `verify PROJECT --client [--scenes a,b]` then runs it after the build
and records the screenshots and log in the receipt (client_load tier). The engine
is replaced by `--force`; the scene script belongs to the project and is kept.
The subject is read from mcforge-project.json when the run starts (`devshots.subject`),
so `devshots PROJECT --subject MOD:NAME` or an edit of that key switches it, also
when Gradle reuses its configuration cache.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from .workbench import DEVSHOTS_RUN, GAMETEST_RUN, ROOT, guard_output, ignore_run_folder, read_json

TEMPLATE = "templates/devshots/DevShots.java"
SCENES_TEMPLATE = "templates/devshots/DevScenes.java"
SCENE_NAMES = re.compile(r"[a-z0-9_]+(,[a-z0-9_]+)*")
BEGIN, END = "// mcforge devshots (toolkit: devshots PROJECT; verify PROJECT --client)", "// end mcforge devshots"
SUBJECT = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")


def default_subject(project: Path, mod_id: str) -> str:
    """The subject recorded by the last devshots run, else the project's first mob (add mob, then kit geomob), else a pig."""
    lock_path = project / "mcforge-project.json"
    lock = read_json(lock_path) if lock_path.is_file() else {}
    recorded = (lock.get("devshots") or {}).get("subject") if isinstance(lock.get("devshots"), dict) else None
    if isinstance(recorded, str) and SUBJECT.fullmatch(recorded):
        return recorded
    manifest = project / "mcforge-content.json"
    if manifest.is_file():
        for key in sorted(read_json(manifest).get("content", {})):
            if key.startswith("mob:"):
                return f"{mod_id}:{key[4:]}"
    for key in sorted(lock.get("kits") or {}):
        if key.startswith("geomob:"):
            return f"{mod_id}:{key[len('geomob:'):]}"
    return "minecraft:pig"


def _write_lock(path: Path, lock: dict):
    """Replace the project lock in one step: a temp file in the same folder, then os.replace (same text mode as before)."""
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


# The subject comes from the project lock at run time, not a literal: a literal kept the old subject after the lock
# changed (a multi-mob project: lock subject glare, run subject moobloom). The provider is read when the run task
# executes, so a reused configuration cache still sees the current lock (checked with prepareDevShotsRun).
SUBJECT_PROVIDER = ("systemProperties.put('mcforge.devshots.subject', providers.fileContents("
                    "layout.projectDirectory.file('mcforge-project.json')).asText.map { "
                    "new groovy.json.JsonSlurper().parseText(it).devshots.subject as String })")


def gradle_block(mod_id: str = "") -> str:
    return f"""{BEGIN}
neoForge {{
    runs {{
        devShots {{
            client()
            gameDirectory = project.file('run-devshots')
            sourceSet = sourceSets.gameTest
            loadedMods = [neoForge.mods[project.mod_id], neoForge.mods["${{project.mod_id}}_tests"]]
            systemProperty 'mcforge.devshots', 'true'
            {SUBJECT_PROVIDER}
            systemProperty 'mcforge.devshots.modid', '{mod_id or "{project.mod_id}"}'
            systemProperty 'mcforge.trace', 'true'
            programArguments.addAll('--width', '1280', '--height', '800')
        }}
    }}
}}
{END}
"""


def _write_block(project: Path, mod_id: str):
    """Write or replace the marked devShots run block in build.gradle (a pre-1.17.0 literal subject is replaced too)."""
    build = project / "build.gradle"
    text = build.read_text(encoding="utf-8")
    block = gradle_block(mod_id)
    if BEGIN in text and END in text:
        start, end = text.index(BEGIN), text.index(END) + len(END)
        text = text[:start] + block.rstrip("\n") + text[end:]
    else:
        text = text.rstrip("\n") + "\n\n" + block
    build.write_text(text, encoding="utf-8", newline="\n")
    for run in (DEVSHOTS_RUN, GAMETEST_RUN):                 # devshots needs the test mod, so both game directories exist
        ignore_run_folder(project, *run)


def add_devshots(project: Path, subject: str | None = None, *, force: bool = False) -> dict:
    project = Path(project).resolve()
    guard_output(project)
    lock_path = project / "mcforge-project.json"
    lock = read_json(lock_path)
    if lock.get("family", "neoforge-mdg") != "neoforge-mdg" or lock.get("minecraft") != "1.21.1":
        raise ValueError("devshots targets NeoForge 1.21.1 projects (the driver's client API is checked on that version); "
                         "on other targets follow guide testing, \"Client screenshot automation\"")
    if not lock.get("with_tests") or not (project / "src/gameTest").is_dir():
        raise ValueError("The screenshot driver lives in the test mod: run tests PROJECT (or init --with-tests) first")
    requested = subject
    subject = subject or default_subject(project, lock["mod_id"])
    if not SUBJECT.fullmatch(subject):
        raise ValueError("--subject must be an entity id such as minecraft:pig or mymod:cave_boar")
    target = project.joinpath("src/gameTest/java", *lock["package"].split("."), "testing", "DevShots.java")
    if target.exists() and not force:
        if not requested:
            raise ValueError(f"{target.name} exists; pass --subject MOD:NAME to switch the subject, or --force to replace "
                             "the engine")
        # Switching the subject of a multi-mob project: the lock and the run block only; the engine and scenes stay.
        _write_block(project, lock["mod_id"])
        lock["devshots"] = {**(lock.get("devshots") if isinstance(lock.get("devshots"), dict) else {}), "subject": subject}
        _write_lock(lock_path, lock)
        current = (ROOT / TEMPLATE).read_text(encoding="utf-8").replace("@PACKAGE@", lock["package"])
        stale = {} if target.read_text(encoding="utf-8").splitlines() == current.splitlines() else {
            "note": f"{target.name} differs from this toolkit's driver (an older version, or edited): devshots PROJECT --subject {subject} "
                    "--force replaces it; DevScenes.java is kept"}
        return {"project": str(project), "status": "subject_switched", "subject": subject, "run": "runDevShots", **stale,
                "next": "verify PROJECT --client [--scenes a,b] (the run reads the subject from mcforge-project.json)"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text((ROOT / TEMPLATE).read_text(encoding="utf-8").replace("@PACKAGE@", lock["package"]),
                      encoding="utf-8", newline="\n")
    scenes = target.with_name("DevScenes.java")
    scenes_written = not scenes.exists()
    if scenes_written:
        # The scene script is project-owned: written once, never replaced (also not by --force).
        scenes.write_text((ROOT / SCENES_TEMPLATE).read_text(encoding="utf-8").replace("@PACKAGE@", lock["package"]),
                          encoding="utf-8", newline="\n")
    _write_block(project, lock["mod_id"])
    lock["devshots"] = {"subject": subject}
    _write_lock(lock_path, lock)
    return {"project": str(project), "driver": str(target), "scenes": str(scenes), "scenes_written": scenes_written,
            "subject": subject, "run": "runDevShots",
            "screenshots": str(project / "run-devshots" / "screenshots"),
            "next": "edit DevScenes.java (one scene per feature), then verify PROJECT --client [--scenes a,b] "
                    "(builds, runs the client, records the screenshots) and devlog PROJECT; "
                    "a display is required, so this does not run on headless CI"}


WORLDS = ("flat", "normal")


def set_world(project: Path, world: str | None) -> str:
    """Write run-devshots/world.txt: "flat" (default; structures off) or "normal" (normal terrain, structures on)."""
    value = world or "flat"
    if value not in WORLDS:
        raise ValueError("--world is flat or normal")
    folder = Path(project) / "run-devshots"
    guard_output(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "world.txt").write_text(value + "\n", encoding="utf-8", newline="\n")
    return value


def set_early_window(project: Path) -> bool:
    """Turn NeoForge's early loading window off for the devShots game directory (run-devshots/config/fml.toml).

    Under GPU load the early window can fail to hand over to the game window ("trouble handing off the window"); it
    then shows an error dialog nobody answers and the run hangs until it is killed. An unattended run has no use for
    the loading window. Only the `earlyWindowControl` line is changed; a missing file gets that one line and the
    loader fills in the rest. Returns True when the file was changed.
    """
    folder = Path(project) / "run-devshots" / "config"
    guard_output(folder)
    path = folder / "fml.toml"
    line = "earlyWindowControl = false"
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        new, count = re.subn(r"(?m)^[ \t]*earlyWindowControl[ \t]*=.*$", line, text)
        if not count:
            new = text + ("" if text.endswith("\n") or not text else "\n") + line + "\n"
        if new == text:
            return False
    else:
        folder.mkdir(parents=True, exist_ok=True)
        new = line + "\n"
    path.write_text(new, encoding="utf-8", newline="\n")
    return True


def set_scenes(project: Path, scenes: str | None) -> str:
    """Write (or clear) run-devshots/scenes.txt, the filter the driver reads; returns the normalised filter."""
    value = (scenes or "").replace(" ", "")
    if value and not SCENE_NAMES.fullmatch(value):
        raise ValueError("--scenes is a comma-separated list of scene names (lowercase letters, digits, underscores)")
    folder = Path(project) / "run-devshots"
    guard_output(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scenes.txt").write_text(value + "\n" if value else "", encoding="utf-8", newline="\n")
    return value
