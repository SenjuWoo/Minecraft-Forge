"""Item, particle, block and GUI textures of this mob, drawn in code (lib/pixel.py). Each entry maps a path under
assets/<mod>/textures/ to a function that returns an RGBA array. `build_assets.py sprites` writes them and, for
item/ paths, a generated item model when none exists.

Register the item, particle or screen in Java yourself; this file only keeps the art rerunnable and on palette.
"""
from lib import paths  # noqa: F401
from lib import pixel as px  # noqa: F401

# path under assets/<mod>/textures/ -> function returning an RGBA array, e.g.
#   f"item/{paths.MOB}_drop.png": drop,        (name them after the mob: a second mob does not overwrite them)
SPRITES = {}
