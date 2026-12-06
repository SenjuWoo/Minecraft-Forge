"""`pipeline PROJECT --mob NAME`: scaffold a code-driven asset pipeline next to a mod project.

Every finished GeckoLib mob built with this toolkit generated its model, textures and animations from scripts:
rerunnable, diffable, free of z-fighting by construction, and a fix is "change the generator and rerun". Each
project used to start by copying and reshaping the previous project's scripts; this command ships that kit.

It writes `asset-pipeline/` (default: beside the project folder, so nothing in it is a build input of the mod):
`lib/` the machinery (implicit shapes, voxeliser, painter, game-lit preview renderer, animation toolkit with
grounding, events and IK, sounds wiring, NBT structures, spring tuner, release staging, plan helpers) and `mob/`
a small example creature to replace. The pipeline needs numpy and Pillow; it creates its own virtual environment
on first run. The toolkit core stays standard-library only.

`--force` refreshes `lib/` and the entry script; `mob/`, `palette.json` and `pipeline.json` are never replaced.
`--add` puts another mob into an existing pipeline (`mobs/<name>/`): one shared
`lib/`, per-mob build/ and media/ folders, optional per-mob palette.json and spring gains.
Mobs are discovered from their folders (`mobs/<name>/rig.py`), and scaffolding never edits
`mcforge-project.json`, so several builders can add mobs in parallel without conflicting on one shared file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from .workbench import ROOT, guard_output, read_json

TEMPLATE = "templates/pipeline"
OWNED = ("mob/", "palette.json")           # written once, never replaced
NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")


def template_files() -> list[str]:
    """Every pipeline template file (relative to the toolkit root); packaging ships exactly these."""
    root = ROOT / TEMPLATE
    return sorted(path.relative_to(ROOT).as_posix() for path in root.rglob("*")
                  if path.is_file() and "__pycache__" not in path.parts and path.suffix in (".py", ".json", ".md", ".txt"))


def _rel_or_abs(target: Path, start: Path) -> str:
    """Path from start to target, relative when both are on one drive, absolute otherwise.

    os.path.relpath raises on Windows when the pipeline lives on another drive than
    the project (a scratch folder on C: beside a project on Z:), which refused a
    perfectly usable layout. An absolute path is stored instead; readers join it
    the same way (a leading drive discards the left side of the join).
    """
    try:
        return Path(os.path.relpath(target, start)).as_posix()
    except ValueError:
        return Path(target).resolve().as_posix()


def add_mob(target: Path, mob: str) -> list[str]:
    """Copy the example mob package to mobs/<mob>/; returns the created paths.

    Nothing central is rewritten: lib/paths.py discovers mobs from their folders, so
    several builders adding mobs at once never conflict on pipeline.json (or on the
    project manifest, which scaffolding does not edit at all).
    """
    config = read_json(target / "pipeline.json")
    package = target / "mobs"
    if mob == config["mob"]:
        raise ValueError(f"{mob!r} is already a mob of {target}")
    if (package / mob).is_dir():
        raise ValueError(f"{mob!r} is already a mob of {target} (mobs/{mob} already exists); "
                         "move it away or choose another id")
    if mob in ("look", "anim", "lookdev"):
        raise ValueError(f"{mob!r} would collide with a media folder; choose another id")
    created = []
    if (package / mob).exists():
        raise ValueError(f"{(package / mob).relative_to(target).as_posix()} already exists; "
                         "move it away or choose another id")
    if not (package / "__init__.py").is_file():
        package.mkdir(parents=True, exist_ok=True)
        (package / "__init__.py").write_text('"""Mob packages beside the first one (mob/); see lib/paths.py."""\n',
                                             encoding="utf-8", newline="\n")
        created.append("mobs/__init__.py")
    for relative in template_files():
        name = relative[len(TEMPLATE) + 1:]
        if not name.startswith(OWNED[0]):
            continue
        destination = package / mob / name[len(OWNED[0]):]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / relative).read_bytes())
        created.append(destination.relative_to(target).as_posix())
    return created


def add_pipeline(project: Path, mob: str, directory: Path | None = None, *, force: bool = False, add: bool = False) -> dict:
    project = Path(project).resolve()
    guard_output(project)
    lock = read_json(project / "mcforge-project.json")
    if not mob or not NAME.fullmatch(mob):
        raise ValueError("--mob must be a lowercase id such as cave_stalker")
    target = Path(directory).resolve() if directory else project.parent / "asset-pipeline"
    guard_output(target)
    if target == project or project in target.parents and target.parent == project and target.name in ("src", "build", "gradle"):
        raise ValueError("Choose a pipeline folder that is not part of the Gradle project layout")
    config_path = target / "pipeline.json"
    if add:
        if not config_path.is_file():
            raise ValueError(f"--add needs an existing pipeline in {target}; run pipeline PROJECT --mob FIRST first")
        created = add_mob(target, mob)
        script = target / "build_assets.py"
        return {"project": str(project), "pipeline": str(target), "mob": mob, "created": created, "refreshed": [], "kept": [],
                "next": [f"python -I \"{script}\" all --validate --mob {mob}",
                         f"kit PROJECT geomob --mob {mob}",
                         f"replace the example in mobs/{mob}/ with your design; mobs/{mob}/palette.json (optional) replaces the shared palette for it"]}
    if config_path.is_file():
        existing = read_json(config_path)
        # --force refreshes lib/ only; it never turns the pipeline into another mob's.
        # A mob discovered from its folder (the current way to add one) counts as known, as does a legacy list entry.
        if (existing.get("mob") != mob and mob not in existing.get("mobs", [])
                and not (target / "mobs" / mob / "rig.py").is_file()):
            raise ValueError(f"{target} already holds the pipeline of {existing.get('mob')!r}; pass --add to build {mob!r} "
                             "as a second mob with the same lib, or --dir DIR for a separate pipeline")
    created, kept, refreshed = [], [], []
    for relative in template_files():
        name = relative[len(TEMPLATE) + 1:]
        destination = target / (".gitignore" if name == "gitignore.txt" else name)
        owned = name.startswith(OWNED[0]) or name == OWNED[1]
        if destination.exists():
            if owned or not force:
                kept.append(destination.relative_to(target).as_posix())
                continue
            refreshed.append(destination.relative_to(target).as_posix())
        else:
            created.append(destination.relative_to(target).as_posix())
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / relative).read_bytes())
    if not config_path.is_file():
        config = {"mod_id": lock["mod_id"], "mob": mob, "package": lock["package"],
                  "project": _rel_or_abs(project, target), "media": "../media", "toolkit": "minecraft-forge"}
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
        created.append("pipeline.json")
    # The project manifest is not edited: nothing in the toolkit reads a pipelines list from it,
    # and one shared file is exactly what parallel builders conflict on.
    script = target / "build_assets.py"
    return {"project": str(project), "pipeline": str(target), "mob": mob, "created": created, "refreshed": refreshed, "kept": kept,
            "next": [f"python -I \"{script}\" check", f"python -I \"{script}\" all --validate",
                     f"kit PROJECT geomob --mob {mob}  (entity, model, renderer, registration)",
                     f"devshots PROJECT --subject {lock['mod_id']}:{mob}, then verify PROJECT --client and devlog PROJECT",
                     "replace the example in mob/ with your design: start with mob/look.py (the checklist), then rig, model, paint, clips"]}
