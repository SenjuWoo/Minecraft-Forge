"""Glow-mask check for entity textures (GeckoLib's AutoGlowingGeoLayer).

GeckoLib's glow layer reads ``<texture>_glowmask.png`` beside the entity texture and draws the texels where the
mask is opaque at full brightness. A mask without its base texture, of another size, or without one opaque texel
fails at load or glows nowhere; a renderer that adds a glow layer while the project ships no mask at all renders
nothing extra. GeckoLib 4.9.x takes the glow colour from the base texture, not the mask, so a base texel darker
than the mask texel painted over it glows dimmer than painted: that is reported as a warning.
"""
from __future__ import annotations

from pathlib import Path
import re

from .pixelart import read_png

SUFFIX = "_glowmask"
# Constructing a glow layer (comments are stripped first, so a commented-out example does not count).
GLOW_LAYER = re.compile(r"\bnew\s+(?:[\w.]+\.)?(?:AutoGlowingGeoLayer|GlowLayer)\s*[<(]")
COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
# Base luminance this far (0-255 scale) below the mask's counts as darker: rounding in painted textures is not a finding.
DARKER_BY = 4.0


def _luminance(pixel, alpha: bool = False) -> float:
    value = 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2]
    # A transparent base texel gives the glow nothing to take its colour from.
    return value * pixel[3] / 255 if alpha else value


def _uses_glow_layer(project: Path) -> list[str]:
    # Every source set: Fabric's split environment keeps renderers in src/client/java.
    found = []
    for source in sorted(path for root in sorted((project / "src").glob("*/java")) for path in root.rglob("*.java")):
        text = COMMENTS.sub("", source.read_text(encoding="utf-8", errors="replace"))
        if GLOW_LAYER.search(text):
            found.append(source.relative_to(project).as_posix())
    return found


def check_textures(project: Path) -> dict:
    """Walk src/*/resources/assets/*/textures/entity/**/*.png (every source set) and check every glow mask against its
    base texture.

    ``textures`` counts the entity textures that are not masks. ``glow_texels`` counts mask texels with alpha > 0.
    """
    project = Path(project).resolve()
    if not project.is_dir():
        raise ValueError(f"No such project folder: {project}; texture-check PATH takes the mod project's folder")
    files = sorted(path for path in (project / "src").glob("*/resources/assets/*/textures/entity/**/*.png") if path.is_file())
    relative = {path: path.relative_to(project).as_posix() for path in files}
    masks = [path for path in files if path.stem.endswith(SUFFIX)]
    bases = [path for path in files if not path.stem.endswith(SUFFIX)]
    problems: list[dict] = []
    warnings: list[dict] = []
    glowmasks: list[dict] = []
    decoded: dict[Path, list | None] = {}

    def load(path: Path, check: str):
        if path not in decoded:
            try:
                decoded[path] = read_png(path.read_bytes())
            except ValueError as error:
                decoded[path] = None
                problems.append({"check": check, "file": relative[path], "cause": f"not a decodable RGBA PNG: {error}"})
        return decoded[path]

    for mask_path in masks:
        base_path = mask_path.with_name(mask_path.stem[:-len(SUFFIX)] + ".png")
        mask = load(mask_path, "mask-unreadable")
        if not base_path.is_file():
            problems.append({"check": "mask-without-base", "file": relative[mask_path],
                             "cause": f"no {base_path.name} beside it; GeckoLib reads the mask of an existing texture only"})
        if mask is None:
            continue
        width, height = len(mask[0]) // 4, len(mask)
        glow = [(x, y) for y in range(height) for x in range(width) if mask[y][x * 4 + 3] > 0]
        entry = {"base": relative.get(base_path) if base_path.is_file() else None, "mask": relative[mask_path],
                 "size": [width, height], "glow_texels": len(glow)}
        glowmasks.append(entry)
        if not glow:
            problems.append({"check": "mask-empty", "file": relative[mask_path],
                             "cause": "no texel has alpha above 0, so nothing glows (GeckoLib refuses an empty glow layer)"})
        if not base_path.is_file():
            continue
        base = load(base_path, "texture-unreadable")
        if base is None:
            continue
        base_size = [len(base[0]) // 4, len(base)]
        if base_size != [width, height]:
            problems.append({"check": "mask-size", "file": relative[mask_path],
                             "cause": f"mask is {width}x{height}, {base_path.name} is {base_size[0]}x{base_size[1]}; "
                                      "GeckoLib throws on mismatched dimensions"})
            continue
        darker = [(x, y) for x, y in glow
                  if _luminance(base[y][x * 4:x * 4 + 4], alpha=True) + DARKER_BY < _luminance(mask[y][x * 4:x * 4 + 4])]
        if darker:
            x, y = darker[0]
            warnings.append({"check": "glow-dimmer-than-mask", "file": relative[mask_path], "texels": len(darker), "first": [x, y],
                             "cause": f"{len(darker)} glow texel(s) are darker in {base_path.name} than in the mask (first at "
                                      f"{x},{y}); GeckoLib 4.9.x takes the glow colour from the base texture, so these glow "
                                      "dimmer than painted: paint the glow colour into the base texture too"})
    users = _uses_glow_layer(project)
    if users and not masks:
        problems.append({"check": "glow-layer-without-mask", "file": users[0],
                         "cause": f"{len(users)} source file(s) add a glow layer, but no textures/entity/**/*{SUFFIX}.png exists"})
    return {"project": str(project), "textures": len(bases), "glowmasks": glowmasks, "problems": problems, "warnings": warnings}
