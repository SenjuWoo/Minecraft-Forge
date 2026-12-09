"""`worldpainter`: a Minecraft Java world from a heightmap image, through WorldPainter's headless scripting host.

WorldPainter (pepsoft.org, GPL-3.0) is a desktop map editor; its ``wpscript`` runs JavaScript against the same
engine with no window. This command writes a small script, picks WorldPainter's map format for the target
Minecraft version (by default it writes the newest one, which an older game cannot open), runs it, and checks
the exported ``level.dat``. The world goes to a folder of your choice, or with ``--instance`` and ``--apply`` into
that instance's ``saves`` as a new world (never over an existing one). Painting, layers, custom biomes and
brushes stay in the WorldPainter app: open the exported world there or start from its own .world file.
"""
from __future__ import annotations

import gzip
import json
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

# WorldPainter platform constants (org.pepsoft.worldpainter.DefaultPlugin) by the first Minecraft version each covers.
PLATFORMS = (((26, 1), "JAVA_ANVIL_26_1"), ((1, 21, 11), "JAVA_ANVIL_1_21_11"), ((1, 20, 5), "JAVA_ANVIL_1_20_5"),
             ((1, 19), "JAVA_ANVIL_1_19"), ((1, 18), "JAVA_ANVIL_1_18"), ((1, 17), "JAVA_ANVIL_1_17"),
             ((1, 13), "JAVA_ANVIL_1_15"), ((1, 2), "JAVA_ANVIL"))
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$")

SCRIPT = """
var heightMap = wp.getHeightMap().fromFile(arguments[0]).go();
var world = wp.createWorld().fromHeightMap(heightMap).scale(%(scale)d)
    .fromLevels(%(low_in)d, %(high_in)d).toLevels(%(low_out)d, %(high_out)d).go();
world.setName(arguments[2]);
world.setPlatform(org.pepsoft.worldpainter.DefaultPlugin.%(platform)s);
wp.exportWorld(world).toDirectory(arguments[1]).go();
print('mcforge-export-done');
"""


def _version(text: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", text or "")
    if not parts:
        raise ValueError(f"not a Minecraft version: {text!r}")
    return tuple(int(part) for part in parts[:3])


def platform_for(minecraft: str) -> str:
    wanted = _version(minecraft)
    for first, constant in PLATFORMS:
        if wanted >= first:
            return constant
    raise ValueError(f"WorldPainter exports Minecraft 1.2 and newer, not {minecraft}")


def data_version(level_dat: Path) -> int | None:
    raw = gzip.decompress(level_dat.read_bytes())
    at = raw.find(b"\x03\x00\x0bDataVersion")
    return struct.unpack(">i", raw[at + 14:at + 18])[0] if at >= 0 else None


def export_world(heightmap: Path, *, minecraft: str | None = None, name: str = "worldpainter-map", out: Path | None = None,
                 instance: Path | None = None, apply: bool = False, scale: int = 100, levels_in: tuple[int, int] = (0, 255),
                 levels_out: tuple[int, int] = (0, 255)) -> dict:
    from .__main__ import _worldpainter
    script_host = _worldpainter().get("wpscript")
    heightmap = Path(heightmap).resolve()
    if not heightmap.is_file():
        raise ValueError(f"No heightmap image at {heightmap}")
    if not NAME.match(name):
        raise ValueError("--name: letters, digits, space, _ . - (up to 64), starting with a letter or digit")
    if bool(out) == bool(instance):
        raise ValueError("Give exactly one destination: --out DIR or --instance INSTANCE")
    if instance:
        from .launchers import describe
        summary = describe(Path(instance))
        minecraft = minecraft or summary.get("minecraft")
        destination = Path(summary["game_dir"]) / "saves"
    else:
        destination = Path(out).resolve()
    if not minecraft:
        raise ValueError("--minecraft is required with --out (the map format follows the game version)")
    platform = platform_for(minecraft)
    world_dir = destination / name
    plan = {"heightmap": str(heightmap), "minecraft": minecraft, "platform": platform, "world": str(world_dir),
            "scale": scale, "levels_in": list(levels_in), "levels_out": list(levels_out), "wpscript": script_host,
            "applied": False}
    if world_dir.exists():
        raise ValueError(f"{world_dir} already exists; pick another --name (worlds are never overwritten)")
    if instance and not apply:
        plan["next"] = "Review the plan, then repeat with --apply to write the new world into the instance's saves"
        return plan
    if not script_host:
        raise ValueError("WorldPainter's wpscript was not found; install WorldPainter (worldpainter.net) or set "
                         "MCFORGE_WORLDPAINTER_HOME to its folder")
    if instance:
        from .launchers import running_games
        if running_games(Path(summary["game_dir"])):
            raise ValueError("The game is running from this instance; close it first")
    with tempfile.TemporaryDirectory(prefix="mcforge-wp-") as scratch:
        script = Path(scratch) / "export.js"
        script.write_text(SCRIPT % {"scale": scale, "low_in": levels_in[0], "high_in": levels_in[1], "low_out": levels_out[0],
                                    "high_out": levels_out[1], "platform": platform}, encoding="utf-8")
        staged = Path(scratch) / "out"
        staged.mkdir()
        done = subprocess.run([script_host, str(script), str(heightmap), str(staged), name], cwd=scratch,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=1800)
        level = staged / name / "level.dat"
        if done.returncode != 0 or "mcforge-export-done" not in done.stdout or not level.is_file():
            raise ValueError(f"wpscript failed (exit {done.returncode}): {(done.stderr or done.stdout)[-1500:]}")
        destination.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged / name), str(world_dir))
    regions = sorted(world_dir.rglob("*.mca"))
    plan.update(applied=True, data_version=data_version(world_dir / "level.dat"), region_files=len(regions),
                next="Open it from the game's world list, or in the WorldPainter app to paint layers, biomes and detail")
    return plan
