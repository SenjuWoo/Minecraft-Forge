"""`helpers [WORD]`: every function a mob's files can call, with its signature and first sentence, from the code itself."""
from __future__ import annotations

import importlib
import inspect
import re

MODULES = ("boxes", "brushes", "sdf", "animtools", "ik")
# Modules that are mostly machinery: only what a mob's files call. A class stands for its constructor and public methods.
PICKED = {"mesh": ("surface", "tube", "lathe", "sheet", "load_obj", "merged", "Mesh"), "modeltools": ("Part", "quad_plate", "surface_plates"), "voxel": ("Frame",), "painter": ("Ctx",),
          "palette": ("ramp_from_image", "ramp_from_bands", "hsv_filter")}


def _callables():
    for name in MODULES:
        module = importlib.import_module(f"lib.{name}")
        for key, fn in vars(module).items():
            if not key.startswith("_") and inspect.isfunction(fn) and fn.__module__ == module.__name__ and key not in ("run", "validate"):
                yield f"{name}.{key}", fn
    for name, keys in PICKED.items():
        module = importlib.import_module(f"lib.{name}")
        for key in keys:
            item = getattr(module, key)
            yield f"{name}.{key}", item
            if inspect.isclass(item):
                for method in vars(item):
                    if not method.startswith("_") and callable(getattr(item, method)):
                        yield f"{name}.{key}.{method}", getattr(item, method)


def rows(word: str = "") -> list[str]:
    out = []
    for key, fn in _callables():
        text = " ".join((inspect.getdoc(fn) or "").split())
        first = re.split(r"(?<=[.:]) (?=[A-Z(`])", text)[0]
        signature = str(inspect.signature(fn)).split(" -> ")[0].replace("(self, ", "(").replace("(self)", "()")
        line = f"{key}{signature}" + (f"  {first}" if first else "")
        if word.lower() in f"{line} {text}".lower():
            out.append(line)
    return out


def run(args) -> int:
    word = " ".join(getattr(args, "rest", None) or [])
    found = rows(word)
    print("\n".join(found) if found else f"no helper matches {word!r}; `helpers` alone lists all")
    return 0 if found else 1
