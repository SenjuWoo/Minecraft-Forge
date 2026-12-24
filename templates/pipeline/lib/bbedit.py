"""Blockbench round trip: an edited .bbmodel becomes this mob's model and texture source.

The generators build the model (mob/model.py) and paint it (mob/paint.py); `texture` writes media/<mob>.bbmodel. Open
that file in Blockbench (or the blockbench-live MCP), move, add or delete cubes, fix UVs and paint, save, then

    python -I asset-pipeline/build_assets.py bbimport [FILE]     # FILE defaults to media/<mob>.bbmodel
    python -I asset-pipeline/build_assets.py all --validate

`bbimport` checks the file and copies it to mob/edited/<mob>.bbmodel. While that file exists, `model` writes the
geometry from it and `texture` takes its painted image (a texture named *glow* becomes the glow mask) instead of
running the generators; rig, clips, sheets, cubes, sounds and every validator run as before. `bbimport drop` deletes
it and the generators are the source again (the edit is kept as mob/edited/<mob>.bbmodel.dropped).

mob/rig.py stays the authority for bones: Java constants, procedural bones, springs and clips are built from it. Every
Blockbench group must be a rig bone with the rig's pivot and rest rotation (to move a joint, change rig.py, rerun
`rig` and `texture`, and edit the new media file). Blockbench formats: the generic model the painter writes and
GeckoLib/Bedrock entity projects; a cube saved without face UVs is refused with a reason. This importer
writes cubes only and refuses meshes (`guide modelling draws` has the mesh route); locators and null objects are skipped.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
from pathlib import Path

from . import paths
from .voxel import FACES, Cube, Frame

TOLERANCE = 0.01


def edited_path(name: str | None = None) -> Path:
    return paths.MOB_DIR / "edited" / f"{name or paths.MOB}.bbmodel"


def media_path(name: str | None = None) -> Path:
    return paths.MEDIA / f"{name or paths.MOB}.bbmodel"


def stamp_path(name: str | None = None) -> Path:
    return paths.BUILD / f"{name or paths.MOB}_bbmodel.sha256"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def media_was_edited(name: str | None = None) -> bool:
    """True when media/<mob>.bbmodel differs from what `texture` last wrote (someone saved it in Blockbench)."""
    media, stamp = media_path(name), stamp_path(name)
    if not media.is_file() or not stamp.is_file():
        return False
    return digest(media.read_bytes()) != stamp.read_text(encoding="utf-8").strip()


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _groups(outliner, parent=None, out=None, table=None):
    """Blockbench outliner -> [(group, parent name)] and element uuid -> group name. Blockbench 5 keeps group data in a
    top-level "groups" list and only {uuid, children} in the outliner; 4.x keeps it all in the outliner."""
    out = out if out is not None else ([], {})
    table = table or {}
    for node in outliner or []:
        if isinstance(node, dict):
            group = {**table.get(node.get("uuid"), {}), **{k: v for k, v in node.items() if k != "children"}}
            group["children"] = node.get("children", [])
            name = group.get("name", "?")
            out[0].append((group, parent))
            for child in group["children"]:
                if isinstance(child, str):
                    out[1][child] = name
            _groups([c for c in group["children"] if isinstance(c, dict)], name, out, table)
    return out


def _image(texture: dict, base: Path):
    from PIL import Image
    source = texture.get("source") or ""
    if source.startswith("data:image"):
        return Image.open(io.BytesIO(base64.b64decode(source.split(",", 1)[1]))).convert("RGBA")
    for key in ("path", "relative_path"):
        candidate = texture.get(key)
        if candidate:
            path = Path(candidate) if Path(candidate).is_absolute() else base / candidate
            if path.is_file():
                return Image.open(path).convert("RGBA")
    return None


def _num(value: float):
    """Whole UV values as ints, the way the generators write them (an untouched round trip is byte-identical)."""
    return int(value) if float(value).is_integer() else value


def convert(bb: dict, manifest: dict, base: Path = Path(".")):
    """(cubes, W, H, base image, glow image or None, notes, errors) from a Blockbench project."""
    errors, notes = [], []
    res = bb.get("resolution") or {}
    W, H = int(res.get("width", 16)), int(res.get("height", 16))
    rig = {b["name"]: b for b in manifest["bones"]}
    groups, owner = _groups(bb.get("outliner"), table={g.get("uuid"): g for g in bb.get("groups") or [] if isinstance(g, dict)})
    for group, parent in groups:
        name = group.get("name")
        bone = rig.get(name)
        if bone is None:
            errors.append(f"group {name!r} is not a bone of mob/rig.py (add it there first: Java constants and clips come from the rig)")
            continue
        if (bone["parent"] or None) != parent:
            errors.append(f"group {name!r} sits under {parent!r}, the rig puts it under {bone['parent']!r}")
        origin = group.get("origin", [0, 0, 0])
        if any(abs(origin[i] - bone["pivot"][i]) > TOLERANCE for i in range(3)):
            errors.append(f"bone {name}: pivot {origin} differs from mob/rig.py {bone['pivot']} (move joints in rig.py, rerun rig and texture)")
        rotation = group.get("rotation", [0, 0, 0])
        rest = bone.get("rotation") or [0, 0, 0]
        if any(abs(rotation[i] - rest[i]) > TOLERANCE for i in range(3)):
            errors.append(f"bone {name}: rest rotation {rotation} differs from mob/rig.py {rest}")
    textures = bb.get("textures") or []
    glow_index = next((i for i, t in enumerate(textures) if "glow" in (t.get("name") or "").lower()), None)
    used = set()
    cubes = []
    for element in bb.get("elements") or []:
        kind = element.get("type", "cube")
        label = element.get("name", "?")
        if kind in ("locator", "null_object"):
            notes.append(f"{kind} {label} skipped")
            continue
        if kind != "cube":
            errors.append(f"element {label!r} is a {kind}; this importer writes cubes only (guide modelling draws has the mesh route)")
            continue
        bone = owner.get(element.get("uuid"))
        if bone is None:
            errors.append(f"cube {label!r} is outside every group (put it in a bone)")
            continue
        lo = tuple(float(v) for v in element["from"])
        hi = tuple(float(v) for v in element["to"])
        uv, faces = {}, []
        for face in FACES:
            data = (element.get("faces") or {}).get(face)
            if not data or data.get("texture") is None:
                continue
            index = int(data["texture"]) if str(data["texture"]).lstrip("-").isdigit() else \
                next((i for i, t in enumerate(textures) if t.get("uuid") == data["texture"] or t.get("id") == data["texture"]), 0)
            if index != glow_index:
                used.add(index)
            u1, v1, u2, v2 = (float(v) for v in data["uv"])
            if u1 == u2 or v1 == v2:
                continue                  # a zero-area face draws nothing
            if (data.get("rotation") or 0) % 360:
                errors.append(f"cube {label!r} face {face}: rotated face UV (GeckoLib geometry has none); unrotate it in Blockbench")
            uv[face] = tuple(_num(x) for x in (u1, v1, u2 - u1, v2 - v1))
            faces.append(face)
        if not uv:
            errors.append(f"cube {label!r} has no face with a UV (box-UV cubes need their face UVs saved; Blockbench: Convert to per-face UV)")
            continue
        rotation = [float(v) for v in element.get("rotation") or [0, 0, 0]]
        frame = Frame(tuple(float(v) for v in element.get("origin", [0, 0, 0])), tuple(rotation)) if any(rotation) else None
        cubes.append(Cube(label, label, bone, lo, hi, faces, 1.0, "edited", uv, frame, float(element.get("inflate", 0) or 0)))
    if len(used) > 1:
        errors.append(f"faces use {len(used)} textures; GeckoLib draws one base texture (merge them in Blockbench)")
    base_index = next(iter(used), next((i for i in range(len(textures)) if i != glow_index), None))
    base_image = _image(textures[base_index], base) if base_index is not None and base_index < len(textures) else None
    glow_image = _image(textures[glow_index], base) if glow_index is not None else None
    if base_image is None:
        errors.append("no base texture image found in the project (embed it: File > Save with textures, or keep the PNG next to it)")
    else:
        for label, image in (("texture", base_image), ("glow texture", glow_image)):
            if image is None:
                continue
            kx, ky = image.width / W, image.height / H
            if kx != ky or kx < 1 or kx != int(kx):
                errors.append(f"{label} is {image.width}x{image.height}; the project UV size is {W}x{H} (use the same size or a whole multiple)")
        if glow_image is not None and glow_image.size != base_image.size:
            errors.append("glow texture size differs from the base texture (GeckoLib rejects it)")
    if not cubes:
        errors.append("no cubes in the project")
    return cubes, W, H, base_image, glow_image, notes, errors


def faces_rows(cubes, W, H) -> dict:
    """build/<mob>_faces.json rows: texel rectangles (mirrored UVs normalised) for the uvtest and UV checks."""
    import math
    rows = []
    for c in cubes:
        rect = {}
        for face, (u, v, w, h) in c.uv.items():
            u0, v0 = min(u, u + w), min(v, v + h)
            rect[face] = [math.floor(u0), math.floor(v0), max(1, math.ceil(abs(w))), max(1, math.ceil(abs(h)))]
        row = {"name": c.name, "blob": c.blob, "bone": c.bone, "lo": list(c.lo), "hi": list(c.hi), "tpp": c.tpp, "mat": c.material, "uv": rect}
        if c.frame is not None:
            row["pivot"], row["rotation"] = list(c.frame.pivot), list(c.frame.rotation)
        if c.inflate:
            row["inflate"] = round(c.inflate, 4)
        rows.append(row)
    return {"texture": [W, H], "cubes": rows, "edited": True}


def source(name: str | None = None):
    """The edited project for this geometry, converted, or None while the generators are the source."""
    path = edited_path(name)
    if not path.is_file():
        return None
    from . import rigtools
    cubes, W, H, base_image, glow_image, notes, errors = convert(load(path), rigtools.manifest(), path.parent)
    if errors:
        raise SystemExit(f"{path} no longer fits the rig or GeckoLib:\n  " + "\n  ".join(errors)
                         + "\n(fix it in Blockbench and bbimport again, or bbimport drop to go back to the generators)")
    return {"path": path, "cubes": cubes, "W": W, "H": H, "base": base_image, "glow": glow_image, "notes": notes}


def run(args) -> int:
    rest = list(args.rest)
    target = edited_path()
    if rest[:1] == ["drop"]:
        if not target.is_file():
            print(f"bbimport: no edit to drop ({target} does not exist); the generators are the source")
            return 0
        kept = target.with_suffix(".bbmodel.dropped")
        shutil.move(str(target), str(kept))
        print(f"bbimport: dropped; the generators are the source again (edit kept as {kept}). Next: build_assets.py all --validate")
        return 0
    files = [r for r in rest if not r.startswith("-")]
    path = Path(files[0]).resolve() if files else media_path()
    if not path.is_file():
        print(f"bbimport: no Blockbench project at {path} (run texture first, then edit and save it in Blockbench)")
        return 1
    from . import rigtools
    cubes, W, H, base_image, glow_image, notes, errors = convert(load(path), rigtools.manifest(), path.parent)
    for note in notes:
        print("bbimport:", note)
    for error in errors:
        print("BBIMPORT ERROR:", error)
    if errors:
        print(f"bbimport: {len(errors)} error(s); nothing changed")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    if path != target:
        shutil.copyfile(path, target)
    if path == media_path():
        # the media file is now the imported source, not an unimported Blockbench save
        paths.write_text(stamp_path(), digest(path.read_bytes()) + "\n")
    bones = len({c.bone for c in cubes})
    print(f"bbimport: {len(cubes)} cubes on {bones} bones, UV {W}x{H}, texture {base_image.width}x{base_image.height}"
          f"{', glow mask' if glow_image is not None else ''} -> {target.relative_to(paths.PIPE)}")
    print("bbimport: model and texture now come from this file (mob/model.py and mob/paint.py are not used for it); "
          "next: build_assets.py all --validate")
    return 0


def validate(args) -> int:
    path = edited_path()
    if not path.is_file():
        print("bbimport validate: no edit; the generators are the source")
        return 0
    source()
    print(f"bbimport validate: {path.name} fits the rig and GeckoLib")
    return 0
