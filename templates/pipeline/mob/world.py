"""Where this mob lives: structure templates built from code, their worldgen data and natural spawns
(lib/worldgen.py writes them; `build_assets.py world --validate` checks the set is complete).

build() returns a short summary. Pick what the mob needs:
    W.natural_spawns(f"{paths.MOB}_spawns", "#minecraft:is_forest", weight=4)          natural spawns, no structure
    W.write_template(NAME, size, blocks); W.surface_structure(NAME, sink=1)              a surface structure
    W.biome_tag(NAME, [...]); W.structure_set(NAME + "s", [(NAME, 1)], spacing, separation); W.structures_tag(...)
    W.anchored_structure(NAME, "minecraft:lava", min_y, max_y)                           a fluid-anchored home (kit home)
A block of `kit PROJECT home --mob <mob>` (`<mod>:<mob>_home`) placed in a template forms the mob there.
`pipeline PROJECT --mob NAME --example wisp` writes a worked den.
"""
from lib import paths  # noqa: F401
from lib import worldgen as W  # noqa: F401


def build() -> str:
    return "no worldgen yet"
