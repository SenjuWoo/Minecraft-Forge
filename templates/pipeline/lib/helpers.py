"""`helpers [WORD]`: every function a mob's files can call, with its signature and first sentence, from the code itself."""
from __future__ import annotations

import importlib
import inspect
import re

MODULES = ("boxes", "brushes", "sdf", "animtools", "ik")


def rows(word: str = "") -> list[str]:
    out = []
    for name in MODULES:
        module = importlib.import_module(f"lib.{name}")
        for key, fn in vars(module).items():
            if key.startswith("_") or not inspect.isfunction(fn) or fn.__module__ != module.__name__ or key in ("run", "validate"):
                continue
            text = " ".join((inspect.getdoc(fn) or "").split())
            first = re.split(r"(?<=[.:]) (?=[A-Z(`])", text)[0]
            line = f"{name}.{key}{str(inspect.signature(fn)).split(' -> ')[0]}" + (f"  {first}" if first else "")
            if word.lower() in f"{line} {text}".lower():
                out.append(line)
    return out


def run(args) -> int:
    word = " ".join(getattr(args, "rest", None) or [])
    found = rows(word)
    print("\n".join(found) if found else f"no helper matches {word!r}; `helpers` alone lists all")
    return 0 if found else 1
