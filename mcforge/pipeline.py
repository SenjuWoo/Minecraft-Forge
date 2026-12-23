"""`pipeline PROJECT --mob NAME`: scaffold a code-driven asset pipeline next to a mod project.

Every finished GeckoLib mob built with this toolkit generated its model, textures and animations from scripts:
rerunnable, diffable, free of z-fighting by construction, and a fix is "change the generator and rerun". Each
project used to start by copying and reshaping the previous project's scripts; this command ships that kit.

It writes `asset-pipeline/` (default: beside the project folder, so nothing in it is a build input of the mod):
`lib/` the machinery (smooth surfaces, boxes, cards, implicit shapes and voxeliser, painter and brushes, game-lit preview renderer, animation toolkit with
grounding, events and IK, sounds wiring, NBT structures, spring tuner, release staging, plan helpers) and `mob/`
a blockout skeleton (a body and a head, placeholder clips) that runs end to end and carries the rules in its
docstrings but no design: a finished example in the files a builder edits anchors the new mob to its body plan,
part names and palette. `--example [NAME]` writes a complete worked creature (templates/pipeline/examples/NAME) instead,
to read for API usage. The pipeline needs numpy and Pillow; it creates its own virtual environment
on first run. The toolkit core stays standard-library only.

`--force` refreshes `lib/` and the entry script; `mob/`, `palette.json` and `pipeline.json` are never replaced.
`--add` puts another mob into an existing pipeline (`mobs/<name>/`): one shared
`lib/`, per-mob build/ and media/ folders, optional per-mob palette.json and spring gains.
Mobs are discovered from their folders (`mobs/<name>/rig.py`), and scaffolding never edits
`mcforge-project.json`, so several builders can add mobs in parallel without conflicting on one shared file.
`--layout mobs` gives the first mob a folder like the others (`mobs/<name>/`, `build/<name>/`, `media/<name>/`;
pipeline.json "layout": "mobs"): on a new pipeline it writes it there, on an existing flat one it moves `mob/`,
the first mob's spring files, build outputs and media (look/, anim/, preview/, its .bbmodel files) over.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil

from .names import DEFAULT_EXAMPLE, EXAMPLES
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


def _example(name: str | bool | None) -> str | None:
    """The example's folder name: True is the default one, None or False the skeleton."""
    name = DEFAULT_EXAMPLE if name is True else name or None
    if name is not None and name not in EXAMPLES:
        raise ValueError(f"--example takes {', '.join(EXAMPLES)}")
    return name


def _owned_source(name: str, example: str | None) -> Path:
    """The template file for an owned path (mob/... or palette.json): the skeleton, or the worked example's copy."""
    if example:
        candidate = ROOT / TEMPLATE / "examples" / example / (name[len(OWNED[0]):] if name.startswith(OWNED[0]) else name)
        if candidate.is_file():
            return candidate
    return ROOT / TEMPLATE / name


def add_mob(target: Path, mob: str, example: str | None = None) -> list[str]:
    """Copy the mob skeleton (or with example the worked example) to mobs/<mob>/; returns the created paths.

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
        destination.write_bytes(_owned_source(name, example).read_bytes())
        created.append(destination.relative_to(target).as_posix())
    if example:
        palette = package / mob / "palette.json"
        palette.write_bytes(_owned_source("palette.json", example).read_bytes())
        created.append(palette.relative_to(target).as_posix())
    return created


def _discovered(target: Path) -> set[str]:
    return {p.parent.name for p in (target / "mobs").glob("*/rig.py")} if (target / "mobs").is_dir() else set()


def move_to_mobs_layout(target: Path) -> dict:
    """Move the first mob of a flat pipeline into mobs/<name>/ (and build/<name>/, media/<name>/); set layout "mobs"."""
    config_path = target / "pipeline.json"
    config = read_json(config_path)
    first = config["mob"]
    if config.get("layout") == "mobs" or (not (target / "mob" / "rig.py").is_file() and (target / "mobs" / first / "rig.py").is_file()):
        return {"pipeline": str(target), "layout": "mobs", "status": "already_mobs", "moved": []}
    if not (target / "mob").is_dir():
        raise ValueError(f"{target} has no mob/ folder to move")
    home = target / "mobs" / first
    if home.exists():
        raise ValueError(f"{home} already exists; move it away first")
    others = _discovered(target) - {first}
    moved = []

    def move(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        moved.append(f"{source.relative_to(target.parent).as_posix()} -> {destination.relative_to(target.parent).as_posix()}")

    (target / "mobs").mkdir(exist_ok=True)
    if not (target / "mobs" / "__init__.py").is_file():
        (target / "mobs" / "__init__.py").write_text('"""Mob packages, one folder per mob; see lib/paths.py."""\n', encoding="utf-8", newline="\n")
    move(target / "mob", home)
    for name in ("spring_gains.json", "spring_history.json"):
        if (target / name).is_file():
            move(target / name, home / name)
    build = target / "build"
    if build.is_dir():
        for entry in sorted(build.iterdir()):
            if entry.name not in others and entry.name != first:
                move(entry, build / first / entry.name)
    media = (target / config.get("media", "../media")).resolve()
    left = []
    if media.is_dir():
        for entry in sorted(media.iterdir()):
            if entry.name in others or entry.name == first:
                continue
            if entry.name in ("look", "anim", "preview") or (entry.suffix == ".bbmodel" and entry.name.startswith(first)):
                move(entry, media / first / entry.name)
            else:
                left.append(entry.name)
    config["layout"] = "mobs"
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"pipeline": str(target), "layout": "mobs", "status": "moved", "moved": moved,
            "left_in_media": left, "next": [f"python -I \"{target / 'build_assets.py'}\" all --validate  (outputs must not change)"]}


def add_pipeline(project: Path, mob: str, directory: Path | None = None, *, force: bool = False, add: bool = False,
                 example: str | bool | None = None, layout: str | None = None) -> dict:
    example = _example(example)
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
    if layout not in (None, "mobs", "primary"):
        raise ValueError("--layout takes mobs (one folder per mob) or primary (the first mob in mob/)")
    if add:
        if not config_path.is_file():
            raise ValueError(f"--add needs an existing pipeline in {target}; run pipeline PROJECT --mob FIRST first")
        if layout == "primary":
            raise ValueError("--layout primary applies to a new pipeline only")
        relaid = move_to_mobs_layout(target) if layout == "mobs" else None
        created = add_mob(target, mob, example)
        script = target / "build_assets.py"
        config = read_json(config_path)
        flat = config.get("layout") != "mobs" and (target / "mob" / "rig.py").is_file()
        result = {"project": str(project), "pipeline": str(target), "mob": mob, "created": created, "refreshed": [], "kept": [],
                  "next": [f"python -I \"{script}\" all --validate --mob {mob}",
                           f"kit PROJECT geomob --mob {mob}",
                           f"build the design in mobs/{mob}/ from the brief (look.py checklist first, then rig, model, paint, clips); "
                           f"mobs/{mob}/palette.json (optional) replaces the shared palette for it"]
                  + ([f"one folder per mob: pipeline PROJECT --mob {config['mob']} --layout mobs moves the first mob from mob/ to "
                      f"mobs/{config['mob']}/ (with its build and media files)"] if flat else [])}
        if relaid:
            result["layout"] = relaid
        return result
    if config_path.is_file():
        existing = read_json(config_path)
        # --force refreshes lib/ only; it never turns the pipeline into another mob's.
        # A mob discovered from its folder (the current way to add one) counts as known, as does a legacy list entry.
        if (existing.get("mob") != mob and mob not in existing.get("mobs", [])
                and not (target / "mobs" / mob / "rig.py").is_file()):
            raise ValueError(f"{target} already holds the pipeline of {existing.get('mob')!r}; pass --add to build {mob!r} "
                             "as a second mob with the same lib, or --dir DIR for a separate pipeline")
        if layout == "primary":
            raise ValueError("--layout primary applies to a new pipeline only")
        if layout == "mobs":
            if existing.get("mob") != mob:
                raise ValueError(f"--layout mobs moves the first mob: pass --mob {existing.get('mob')}")
            return {"project": str(project), **move_to_mobs_layout(target)}
    if config_path.is_file():
        existing = read_json(config_path)
        # a pipeline already in the mobs layout keeps its first mob in mobs/<name>/: --force never recreates mob/
        all_in_mobs = existing.get("layout") == "mobs" or (existing.get("layout") != "primary" and not (target / "mob" / "rig.py").is_file()
                                                           and (target / "mobs" / existing["mob"] / "rig.py").is_file())
        mob = existing["mob"] if all_in_mobs else mob
    else:
        all_in_mobs = layout == "mobs"
    created, kept, refreshed = [], [], []
    for relative in template_files():
        name = relative[len(TEMPLATE) + 1:]
        if name.startswith("examples/"):
            continue                        # the worked example only replaces owned files, with --example
        destination = target / (".gitignore" if name == "gitignore.txt" else name)
        owned = name.startswith(OWNED[0]) or name == OWNED[1]
        if all_in_mobs and name.startswith(OWNED[0]):
            destination = target / "mobs" / mob / name[len(OWNED[0]):]
        if destination.exists():
            if owned or not force:
                kept.append(destination.relative_to(target).as_posix())
                continue
            refreshed.append(destination.relative_to(target).as_posix())
        else:
            created.append(destination.relative_to(target).as_posix())
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((_owned_source(name, example) if owned else ROOT / relative).read_bytes())
    if not config_path.is_file():
        config = {"mod_id": lock["mod_id"], "mob": mob, "package": lock["package"],
                  "project": _rel_or_abs(project, target), "media": "../media", "toolkit": "minecraft-forge"}
        if all_in_mobs:
            config["layout"] = "mobs"
            init = target / "mobs" / "__init__.py"
            if not init.is_file():
                init.write_text('"""Mob packages, one folder per mob; see lib/paths.py."""\n', encoding="utf-8", newline="\n")
                created.append("mobs/__init__.py")
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
        created.append("pipeline.json")
    # The project manifest is not edited: nothing in the toolkit reads a pipelines list from it,
    # and one shared file is exactly what parallel builders conflict on.
    script = target / "build_assets.py"
    return {"project": str(project), "pipeline": str(target), "mob": mob, "created": created, "refreshed": refreshed, "kept": kept,
            "next": [f"python -I \"{script}\" check", f"python -I \"{script}\" all --validate",
                     f"kit PROJECT geomob --mob {mob}  (entity, model, renderer, registration)",
                     f"devshots PROJECT --subject {lock['mod_id']}:{mob}, then verify PROJECT --client and devlog PROJECT",
                     (f"read the worked example in {'mobs/' + mob if all_in_mobs else 'mob'}/ for API usage, then replace it with the design" if example else
                      f"build the design in {'mobs/' + mob if all_in_mobs else 'mob'}/ from the brief and the owner's references: "
                      "look.py (the checklist) first, then rig, model, paint, clips; the files hold a blockout and the rules, no design")]}
