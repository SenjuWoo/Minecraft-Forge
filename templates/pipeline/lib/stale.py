"""Stale generated outputs: `build_assets.py stale` lists the generators whose inputs changed since they last ran.

Every generator of the `all` order records, when it succeeds, one digest of everything a generator reads: lib/*.py,
the mob package (mob/ or mobs/<name>/: rig, model, paint, clips, sounds, palette, edited bbmodels), the top-level
pipeline JSON files (pipeline.json, palette.json, spring_gains.json). A command whose recorded digest differs from
the current one is stale: its outputs in the mod may predate an edit (a palette change re-run through texture and
sheets but not sprites left the item sprite on the old palette, and every validator passed). Re-run `all
--validate`, or the listed commands, before committing generated files. Exit 1 when something is stale.
"""
from __future__ import annotations

import hashlib
import json

from . import paths

STAMPS = paths.BUILD / "stamps.json"
SKIP_DIRS = {"__pycache__", ".venv", "build", "audio", "media"}


def _inputs():
    files = sorted((paths.PIPE / "lib").glob("*.py"))
    files += sorted(p for p in paths.MOB_DIR.rglob("*") if p.is_file() and p.suffix in (".py", ".json", ".bbmodel")
                    and not SKIP_DIRS & set(p.relative_to(paths.MOB_DIR).parts))
    files += sorted(paths.PIPE.glob("*.json"))
    return files


def digest() -> str:
    h = hashlib.sha256()
    for path in _inputs():
        h.update(path.relative_to(paths.PIPE).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def _load() -> dict:
    try:
        return json.loads(STAMPS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record(command: str) -> None:
    stamps = _load()
    stamps[command] = digest()
    paths.write_json(STAMPS, stamps)


def stale(order) -> tuple[list[str], list[str]]:
    """(stale commands, commands never recorded) of the given generator order."""
    stamps, now = _load(), digest()
    return [c for c in order if c in stamps and stamps[c] != now], [c for c in order if c not in stamps]


def run(args) -> int:
    from .cli import _project_commands
    _, order = _project_commands()
    old, never = stale(order)
    for command in old:
        print(f"STALE: {command} ran before the last change to the pipeline inputs: its outputs may be out of date")
    if never:
        print(f"never recorded: {', '.join(never)} (run them once, or `all --validate`)")
    print(f"stale: {len(old)} stale, {len(never)} never recorded")
    return 1 if old else 0
