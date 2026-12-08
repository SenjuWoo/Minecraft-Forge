"""Free, deterministic procedural assets for a generated NeoForge project.

The generator uses only the Python standard library: PNG bytes are written with
zlib/struct, and resource/data JSON follows the Minecraft 1.21.1 layout. It
never downloads art or calls a paid service. Existing files are skipped unless
``force`` is set; the language file is merged instead of replaced.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import re

from . import __version__, pixelart

ASSET_ID = re.compile(r"[a-z0-9_]{2,64}")
STYLES = ("auto", "stone", "wood", "gem", "metal", "organic", "arcane")
KINDS = ("block", "item")

# The palettes, PNG writer, seed and block texture are pixelart's (the `asset` command draws byte for byte what it
# drew before they moved there); `asset` keeps its own six styles and its substring style rule below.
PALETTES = {name: pixelart.PALETTES[name] for name in STYLES if name != "auto"}
_clamp = pixelart.clamp
_seed = pixelart.seed_of


def resolve_style(style: str, asset_id: str) -> str:
    """Resolve ``auto`` from the asset id; an explicit style is never changed."""
    if style != "auto":
        return style
    value = asset_id.lower()
    checks = (
        ("wood", ("wood", "log", "plank", "bark", "beam")),
        ("gem", ("gem", "diamond", "ruby", "emerald", "crystal", "shard", "amethyst")),
        ("metal", ("iron", "steel", "copper", "gold", "metal", "ingot", "silver", "bronze")),
        ("organic", ("leaf", "grass", "seed", "food", "flesh", "meat", "plant", "moss", "berry")),
        ("arcane", ("rune", "arcane", "magic", "ender", "soul", "void", "spirit")),
    )
    for name, words in checks:
        if any(word in value for word in words):
            return name
    return "stone"


def _display_name(asset_id: str) -> str:
    return " ".join(part.capitalize() for part in asset_id.split("_"))


def _block_texture(seed: int, style: str, size: int) -> bytes:
    return pixelart.png_bytes(pixelart.block_texture(seed, style, size))


def _inside(style: str, dx: float, dy: float, radius: float) -> bool:
    if style == "metal":
        return abs(dx) <= radius and abs(dy) <= radius * 0.55
    if style == "organic":
        return (dx / radius) ** 2 + (dy / (radius * 1.15)) ** 2 <= 1
    if style == "arcane":
        return abs(dx) + abs(dy) <= radius * 1.05 or (abs(dx) <= max(1, radius * 0.12) and abs(dy) <= radius)
    return abs(dx) + abs(dy) <= radius * 1.1


def _edge(style: str, dx: float, dy: float, radius: float) -> bool:
    if style == "metal":
        return abs(abs(dx) - radius) < 1.1 or abs(abs(dy) - radius * 0.55) < 1.1
    if style == "organic":
        return (dx / radius) ** 2 + (dy / (radius * 1.15)) ** 2 > 0.78
    return abs(dx) + abs(dy) > radius * 0.92


def _item_texture(seed: int, style: str, size: int) -> bytes:
    rng = random.Random(seed)
    palette = PALETTES[style]
    centre = (size - 1) / 2
    radius = size * 0.38
    rows: list[bytearray] = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            dx, dy = x - centre, y - centre
            if not _inside(style, dx, dy, radius):
                row += b"\x00\x00\x00\x00"
                continue
            if _edge(style, dx, dy, radius):
                index = 0
            elif dx + dy < -radius * 0.45:
                index = 3
            else:
                index = 1 + (1 if (x + y) % 5 == 0 else 0)
            red, green, blue = palette[index]
            shift = rng.randint(-4, 4)
            row += bytes((_clamp(red + shift), _clamp(green + shift), _clamp(blue + shift), 255))
        rows.append(row)
    return pixelart.png_bytes(rows)


def texture_bytes(asset_id: str, kind: str, style: str, size: int) -> bytes:
    """Return a deterministic RGBA PNG for one asset."""
    resolved = resolve_style(style, asset_id)
    seed = _seed(asset_id, kind, resolved, str(size))
    return _block_texture(seed, resolved, size) if kind == "block" else _item_texture(seed, resolved, size)


def _json(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _loot_table(mod_id: str, asset_id: str) -> dict:
    return {
        "type": "minecraft:block",
        "pools": [{
            "rolls": 1,
            "bonus_rolls": 0,
            "entries": [{"type": "minecraft:item", "name": f"{mod_id}:{asset_id}"}],
            "conditions": [{"condition": "minecraft:survives_explosion"}],
        }],
    }


def generate_assets(project: Path, specs: list[tuple[str, str]] | None = None, *,
                    style: str = "auto", size: int = 16, force: bool = False) -> dict:
    """Generate textures, models, blockstates, lang and block loot tables.

    ``specs`` is a list of ``(asset_id, kind)`` pairs. With no specs, the
    generated MDK example block and item are dressed. Existing files are
    skipped unless ``force`` is set; the language file is always merged.
    """
    project = Path(project).resolve()
    from .workbench import guard_output
    guard_output(project)
    if style not in STYLES:
        raise ValueError("style must be one of: " + ", ".join(STYLES))
    if size not in (16, 32):
        raise ValueError("size must be 16 or 32 pixels")
    lock_path = project / "mcforge-project.json"
    if not lock_path.is_file():
        raise ValueError(f"Not a Minecraft Forge project (missing {lock_path.name})")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read project lock: {error}") from error
    mod_id = lock.get("mod_id") if isinstance(lock, dict) else None
    if not isinstance(mod_id, str) or not ASSET_ID.fullmatch(mod_id):
        raise ValueError("Project lock has no valid mod_id")
    specs = list(specs) if specs is not None else [("example_block", "block"), ("example_item", "item")]
    if not specs:
        raise ValueError("At least one asset is required")
    assets_root = project / "src/main/resources/assets" / mod_id
    data_root = project / "src/main/resources/data" / mod_id
    # Folder names follow the project's Minecraft version (plural loot_tables before 1.21, item definitions from 1.21.4).
    from .resources import facts
    layout = facts(str(lock.get("minecraft") or "1.21.1"))["layout"]
    lang_path = assets_root / "lang/en_us.json"
    lang: dict[str, str] = {}
    if lang_path.is_file():
        try:
            existing = json.loads(lang_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as error:
            raise ValueError(f"Existing language file is not valid JSON: {lang_path}") from error
        if not isinstance(existing, dict):
            raise ValueError("Existing language file must contain a JSON object")
        lang = existing
    created: list[str] = []
    skipped: list[str] = []
    generated: list[dict] = []
    # Every spec is checked before the first file is written, so a bad one leaves the project untouched.
    for asset_id, kind in specs:
        if not isinstance(asset_id, str) or not ASSET_ID.fullmatch(asset_id):
            raise ValueError(f"Invalid asset id: {asset_id!r}; use [a-z0-9_] 2-64 characters")
        if kind not in KINDS:
            raise ValueError(f"Invalid asset kind: {kind!r}; use block or item")
    for asset_id, kind in specs:
        resolved = resolve_style(style, asset_id)
        texture = texture_bytes(asset_id, kind, resolved, size)
        files: list[tuple[Path, bytes]] = []
        if kind == "block":
            files.extend([
                (assets_root / "blockstates" / f"{asset_id}.json",
                 _json({"variants": {"": {"model": f"{mod_id}:block/{asset_id}"}}})),
                (assets_root / "models/block" / f"{asset_id}.json",
                 _json({"parent": "minecraft:block/cube_all", "textures": {"all": f"{mod_id}:block/{asset_id}"}})),
                (assets_root / "models/item" / f"{asset_id}.json",
                 _json({"parent": f"{mod_id}:block/{asset_id}"})),
                (assets_root / "textures/block" / f"{asset_id}.png", texture),
                (data_root / layout["loot_table"] / "blocks" / f"{asset_id}.json", _json(_loot_table(mod_id, asset_id))),
            ])
            if layout["item_definitions"]:
                files.append((assets_root / "items" / f"{asset_id}.json",
                              _json({"model": {"type": "minecraft:model", "model": f"{mod_id}:block/{asset_id}"}})))
            if force or f"block.{mod_id}.{asset_id}" not in lang:
                lang[f"block.{mod_id}.{asset_id}"] = _display_name(asset_id)
        else:
            files.extend([
                (assets_root / "models/item" / f"{asset_id}.json",
                 _json({"parent": "minecraft:item/generated", "textures": {"layer0": f"{mod_id}:item/{asset_id}"}})),
                (assets_root / "textures/item" / f"{asset_id}.png", texture),
            ])
            if layout["item_definitions"]:
                files.append((assets_root / "items" / f"{asset_id}.json",
                              _json({"model": {"type": "minecraft:model", "model": f"{mod_id}:item/{asset_id}"}})))
            if force or f"item.{mod_id}.{asset_id}" not in lang:
                lang[f"item.{mod_id}.{asset_id}"] = _display_name(asset_id)
        record = {"id": asset_id, "kind": kind, "style": resolved,
                  "texture_sha256": hashlib.sha256(texture).hexdigest(), "files": [], "skipped": []}
        for path, data in files:
            relative = path.relative_to(project).as_posix()
            if path.exists() and not force:
                skipped.append(relative)
                record["skipped"].append(relative)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            created.append(relative)
            record["files"].append(relative)
        generated.append(record)
    lang_data = _json(lang)
    if not lang_path.is_file() or lang_path.read_bytes() != lang_data:
        lang_path.parent.mkdir(parents=True, exist_ok=True)
        lang_path.write_bytes(lang_data)
        created.append(lang_path.relative_to(project).as_posix())
    manifest_path = project / "mcforge-assets.json"
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as error:
            raise ValueError(f"Existing asset manifest is not valid JSON: {manifest_path}") from error
        if not isinstance(manifest, dict):
            raise ValueError("Existing asset manifest must contain a JSON object")
    manifest["toolkit_version"] = __version__
    manifest["style"] = style
    manifest["size"] = size
    manifest.setdefault("assets", {})
    for record in generated:
        manifest["assets"][f"{record['kind']}:{record['id']}"] = {
            "style": record["style"],
            "texture_sha256": record["texture_sha256"],
            "files": record["files"] + record["skipped"],
        }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "project": str(project),
        "mod_id": mod_id,
        "style": style,
        "size": size,
        "generated": generated,
        "created": created,
        "skipped": skipped,
        "manifest": str(manifest_path),
        "next": "Replace generated placeholder art when the feature is final; then run verify PROJECT.",
    }
