"""Procedural geometry: furniture block models and simple mob rigs.

One description of each shape feeds every output: the block model JSON or Java
model class, the collision boxes, the texture layout, the Blockbench project and
the preview render. Mob rigs use Minecraft's model space (Y down, ground at 24).
"""
from __future__ import annotations

import base64
import math
import uuid

# Block-space boxes (0..16, Y up); the front of each piece faces north (-Z).
FURNITURE = {
    "chair": {"boxes": [("seat", (2, 6, 2), (14, 8, 14)), ("leg", (2, 0, 2), (4, 6, 4)), ("leg", (12, 0, 2), (14, 6, 4)),
                        ("leg", (2, 0, 12), (4, 6, 14)), ("leg", (12, 0, 12), (14, 6, 14)), ("back", (2, 8, 12), (14, 16, 14))]},
    "table": {"boxes": [("top", (0, 13, 0), (16, 16, 16)), ("leg", (1, 0, 1), (3, 13, 3)), ("leg", (13, 0, 1), (15, 13, 3)),
                        ("leg", (1, 0, 13), (3, 13, 15)), ("leg", (13, 0, 13), (15, 13, 15))]},
    "stool": {"boxes": [("seat", (3, 7, 3), (13, 9, 13)), ("leg", (4, 0, 4), (6, 7, 6)), ("leg", (10, 0, 4), (12, 7, 6)),
                        ("leg", (4, 0, 10), (6, 7, 12)), ("leg", (10, 0, 10), (12, 7, 12))]},
    "bench": {"boxes": [("seat", (0, 6, 3), (16, 8, 13)), ("support", (1, 0, 4), (3, 6, 12)), ("support", (13, 0, 4), (15, 6, 12))]},
    "shelf": {"boxes": [("back", (0, 0, 14), (16, 16, 16)), ("side", (0, 0, 7), (1, 16, 14)), ("side", (15, 0, 7), (16, 16, 14)),
                        ("board", (1, 3, 7), (15, 4, 14)), ("board", (1, 11, 7), (15, 12, 14))]},
    "cabinet": {"boxes": [("body", (1, 0, 2), (15, 13, 16)), ("top", (0, 13, 1), (16, 15, 16)), ("knob", (7, 7, 1), (9, 8, 2))]},
    "lamp": {"boxes": [("base", (5, 0, 5), (11, 1, 11)), ("pole", (7, 1, 7), (9, 10, 9)), ("shade", (4, 10, 4), (12, 15, 12))], "light": 14},
    "pedestal": {"boxes": [("base", (2, 0, 2), (14, 3, 14)), ("column", (4, 3, 4), (12, 13, 12)), ("cap", (2, 13, 2), (14, 16, 14))]},
}
FACES = ("down", "up", "north", "south", "west", "east")
FACINGS = ("north", "east", "south", "west")


def furniture_model(mod_id: str, asset_id: str, kind: str) -> dict:
    """Block model with position-derived UVs, so one tiling texture covers every face."""
    elements = [{"name": name, "from": list(start), "to": list(end),
                 "faces": {face: {"texture": "#all"} for face in FACES}} for name, start, end in FURNITURE[kind]["boxes"]]
    return {"parent": "minecraft:block/block", "textures": {"all": f"{mod_id}:block/{asset_id}", "particle": f"{mod_id}:block/{asset_id}"},
            "elements": elements}


def furniture_blockstate(mod_id: str, asset_id: str) -> dict:
    return {"variants": {f"facing={facing}": ({"model": f"{mod_id}:block/{asset_id}"} | ({"y": 90 * index} if index else {}))
                         for index, facing in enumerate(FACINGS)}}


def furniture_shapes(kind: str) -> dict[str, list[tuple[float, ...]]]:
    """Collision boxes per facing; each quarter turn maps (x, z) to (16 - z, x)."""
    shapes = {}
    boxes = [(*start, *end) for _, start, end in FURNITURE[kind]["boxes"]]
    for facing in FACINGS:
        shapes[facing] = boxes
        boxes = [(16 - z2, y1, x1, 16 - z1, y2, x2) for x1, y1, z1, x2, y2, z2 in boxes]
    return shapes


def default_uv(face: str, start, end) -> list[float]:
    """The UV rectangle Minecraft derives for a block-model face that declares none."""
    x1, y1, z1 = start
    x2, y2, z2 = end
    return {"down": [x1, 16 - z2, x2, 16 - z1], "up": [x1, z1, x2, z2], "north": [16 - x2, 16 - y2, 16 - x1, 16 - y1],
            "south": [x1, 16 - y2, x2, 16 - y1], "west": [z1, 16 - y2, z2, 16 - y1], "east": [16 - z2, 16 - y2, 16 - z1, 16 - y1]}[face]


# ---- mob rigs -------------------------------------------------------------

def _part(name, pivot, cubes, role=None, face=False, turn=(0, 0, 0), children=()):
    """turn: rest rotation in degrees, Java model space (y down): +x tips the front down and swings a hanging part back.
    A part with a role is posed by the animation every frame, so its rest rotation goes on a child."""
    return {"name": name, "pivot": pivot, "cubes": [{"origin": origin, "size": size} for origin, size in cubes], "role": role, "face": face,
            "turn": turn, "children": list(children)}


def _limb(name, pivot, upper, lower_name, knee, lower, role, bend=0):
    """An animated upper limb with a lower one hanging from its knee or elbow."""
    return _part(name, pivot, [upper], role, children=[_part(lower_name, knee, [lower], turn=(bend, 0, 0))])


RIGS = {
    "quadruped": {"hitbox": (0.9, 1.1), "shadow": 0.6, "parts": [
        _part("head", (0, 9, -9), [((-3, -4, -5), (6, 6, 6))], "head", True, children=[
            _part("snout", (0, 0, -4), [((-2, -1, -5), (4, 3, 5))], turn=(12, 0, 0)),
            _part("ear_right", (-2.5, -3.5, -1), [((-2, -4, 0), (3, 4, 1))], turn=(0, 18, -28)),
            _part("ear_left", (2.5, -3.5, -1), [((-1, -4, 0), (3, 4, 1))], turn=(0, -18, 28))]),
        _part("body", (0, 12, -3), [((-4.5, -5, -5), (9, 9, 9))], children=[
            _part("neck", (0, -2, -4), [((-2.5, -3, -4), (5, 7, 6))], turn=(-24, 0, 0)),
            _part("hips", (0, -0.5, 3), [((-4, -4, 0), (8, 8, 9))], turn=(-5, 0, 0), children=[
                _part("tail", (0, -3, 8), [((-1, 0, -1), (2, 7, 2))], turn=(32, 0, 0), children=[
                    _part("tail_tip", (0, 6.5, 0), [((-1.5, 0, -1.5), (3, 4, 3))], turn=(-14, 0, 0))])])]),
        _limb("leg_front_right", (-3, 14, -5), ((-2, -2, -2), (4, 7, 4)), "shin_front_right", (0, 5, 0), ((-1.5, 0, -1.5), (3, 5, 3)), "leg_a"),
        _limb("leg_front_left", (3, 14, -5), ((-2, -2, -2), (4, 7, 4)), "shin_front_left", (0, 5, 0), ((-1.5, 0, -1.5), (3, 5, 3)), "leg_b"),
        _limb("leg_back_right", (-3, 14, 6), ((-2, -2, -2), (4, 7, 5)), "shin_back_right", (0, 5, 1), ((-1.5, 0, -1), (3, 5, 3)), "leg_b"),
        _limb("leg_back_left", (3, 14, 6), ((-2, -2, -2), (4, 7, 5)), "shin_back_left", (0, 5, 1), ((-1.5, 0, -1), (3, 5, 3)), "leg_a")]},
    "biped": {"hitbox": (0.6, 1.95), "shadow": 0.5, "parts": [
        _part("head", (0, 0, 0), [((-4, -8, -4), (8, 8, 8))], "head", True, children=[
            _part("brow", (0, -6.5, -4), [((-4.5, -1.5, -0.8), (9, 2, 2))], turn=(10, 0, 0)),
            _part("jaw", (0, -1, -2), [((-3, -1, -3), (6, 2, 5))], turn=(10, 0, 0))]),
        _part("body", (0, 0, 0), [((-3.5, 5, -2), (7, 7, 4))], children=[
            _part("chest", (0, 6, 0), [((-4.5, -6.5, -2.5), (9, 7, 5))], turn=(6, 0, 0))]),
        _part("right_arm", (-5.5, 2, 0), [((-3, -1.5, -2), (4, 7, 4))], "leg_b", children=[
            _part("right_shoulder", (-1, -1, 0), [((-3, -2, -2.5), (5, 4, 5))], turn=(0, 0, -14)),
            _part("right_wrist", (-1, 5, 0), [((-1.5, 0, -2), (3, 6, 4))], turn=(-14, 0, 0))]),
        _part("left_arm", (5.5, 2, 0), [((-1, -1.5, -2), (4, 7, 4))], "leg_a", children=[
            _part("left_shoulder", (1, -1, 0), [((-2, -2, -2.5), (5, 4, 5))], turn=(0, 0, 14)),
            _part("left_wrist", (1, 5, 0), [((-1.5, 0, -2), (3, 6, 4))], turn=(-14, 0, 0))]),
        _limb("right_leg", (-2, 12, 0), ((-2, 0, -2), (4, 6, 4)), "right_shin", (0, 6, 0), ((-1.5, 0, -1.5), (3, 6, 3)), "leg_a"),
        _limb("left_leg", (2, 12, 0), ((-2, 0, -2), (4, 6, 4)), "left_shin", (0, 6, 0), ((-1.5, 0, -1.5), (3, 6, 3)), "leg_b")]},
    "blob": {"hitbox": (0.7, 0.8), "shadow": 0.45, "parts": [
        _part("body", (0, 17, 0), [((-5, -4, -5), (10, 8, 10)), ((-4, -6, -4), (8, 2, 8))], "head", True, children=[
            _part("horn_right", (-3, -5.5, -1), [((-1, -4, -1), (2, 4, 2))], turn=(-10, 0, -24)),
            _part("horn_left", (3, -5.5, -1), [((-1, -4, -1), (2, 4, 2))], turn=(-10, 0, 24)),
            _part("tail", (0, 1, 4), [((-1.5, -1.5, 0), (3, 3, 5))], turn=(22, 0, 0))]),
        _part("foot_right", (-3, 21, 0), [((-2, 0, -3), (4, 3, 5))], "leg_a"),
        _part("foot_left", (3, 21, 0), [((-2, 0, -3), (4, 3, 5))], "leg_b")]},
}


def mob_rig(archetype: str) -> dict:
    """Return a rig with packed box-UV offsets and a power-of-two texture size."""
    source = RIGS[archetype]
    x = y = shelf = 0

    def packed(part):
        nonlocal x, y, shelf
        cubes = []
        for cube in part["cubes"]:
            width, height, depth = cube["size"]
            footprint = (2 * (width + depth), depth + height)
            if x + footprint[0] > 64:
                x, y, shelf = 0, y + shelf, 0
            cubes.append({"origin": cube["origin"], "size": cube["size"], "uv": (x, y)})
            x += footprint[0]
            shelf = max(shelf, footprint[1])
        return {"name": part["name"], "pivot": part["pivot"], "rotation": tuple(math.radians(v) for v in part["turn"]), "cubes": cubes,
                "role": part["role"], "face": part["face"], "children": [packed(child) for child in part["children"]]}
    rig = {"archetype": archetype, "hitbox": source["hitbox"], "shadow": source["shadow"], "parts": [packed(part) for part in source["parts"]]}
    used = y + shelf
    rig["texture"] = (64, next(size for size in (32, 64, 128, 256) if used <= size))
    return rig


# ---- Blockbench projects ----------------------------------------------------

def _uuid(*parts) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "mcforge:" + ":".join(str(part) for part in parts)))


def _texture_entry(name: str, png: bytes) -> dict:
    return {"name": name + ".png", "id": "0", "uuid": _uuid(name, "texture"), "particle": True,
            "source": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}


def furniture_bbmodel(asset_id: str, kind: str, png: bytes, size: int) -> dict:
    """Blockbench "Java Block/Item" project of a furniture model, texture embedded."""
    elements = []
    for index, (name, start, end) in enumerate(FURNITURE[kind]["boxes"]):
        elements.append({"name": name, "type": "cube", "uuid": _uuid(asset_id, index), "from": list(start), "to": list(end),
                         "origin": [8, 8, 8], "rotation": [0, 0, 0], "box_uv": False, "autouv": 0, "color": index % 8,
                         "faces": {face: {"uv": default_uv(face, start, end), "texture": 0} for face in FACES}})
    return {"meta": {"format_version": "4.10", "model_format": "java_block", "box_uv": False}, "name": asset_id,
            "resolution": {"width": 16, "height": 16}, "elements": elements, "outliner": [element["uuid"] for element in elements],
            "textures": [_texture_entry(asset_id, png)]}


def rig_bbmodel(asset_id: str, rig: dict, png: bytes) -> dict:
    """Blockbench "Modded Entity" project of a rig.

    Blockbench mirrors X and measures Y up from the ground, the inverse of its
    own Java export: origin = (-pivot.x, 24 - pivot.y, pivot.z).
    """
    elements = []

    def group(part, parent):
        px, py, pz = part["pivot"]
        origin = [parent[0] - px, parent[1] - py, parent[2] + pz]
        children = []
        for index, cube in enumerate(part["cubes"]):
            x, y, z = cube["origin"]
            width, height, depth = cube["size"]
            high = [origin[0] - x, origin[1] - y, origin[2] + z + depth]
            low = [high[0] - width, high[1] - height, origin[2] + z]
            element = {"name": part["name"], "type": "cube", "uuid": _uuid(asset_id, part["name"], index), "from": low, "to": high,
                       "origin": origin, "rotation": [0, 0, 0], "box_uv": True, "uv_offset": list(cube["uv"]), "autouv": 0, "color": 0}
            elements.append(element)
            children.append(element["uuid"])
        children += [group(child, origin) for child in part["children"]]
        rx, ry, rz = (round(math.degrees(v), 4) + 0.0 for v in part["rotation"])
        return {"name": part["name"], "uuid": _uuid(asset_id, part["name"], "group"), "origin": origin,
                "rotation": [-rx + 0.0, -ry + 0.0, rz], "isOpen": True, "children": children}
    outliner = [group(part, [0, 24, 0]) for part in rig["parts"]]
    width, height = rig["texture"]
    return {"meta": {"format_version": "4.10", "model_format": "modded_entity", "box_uv": True}, "name": asset_id,
            "modded_entity_version": "1.17", "modded_entity_flip_y": True,
            "resolution": {"width": width, "height": height}, "elements": elements, "outliner": outliner,
            "textures": [_texture_entry(asset_id, png)]}


def read_bbmodel(model: dict) -> dict:
    """Normalise a Blockbench project: format, texture bytes, cubes by uuid and the bone tree.

    Accepts both project layouts: bones inline in the outliner (4.x) and bones
    stored in ``groups`` with the outliner holding only their uuids (5.x).
    """
    meta = model.get("meta") or {}
    cubes = {element["uuid"]: element for element in model.get("elements", []) if element.get("type", "cube") == "cube"}
    groups = {group["uuid"]: group for group in model.get("groups", []) if isinstance(group, dict) and "uuid" in group}

    def walk(nodes):
        result = []
        for node in nodes:
            if isinstance(node, str):
                if node in cubes:
                    result.append({"cube": cubes[node]})
                continue
            merged = groups.get(node.get("uuid"), {}) | node
            result.append({"bone": merged, "children": walk(node.get("children", []))})
        return result

    textures = []
    for index, texture in enumerate(model.get("textures", [])):
        source = texture.get("source", "")
        if source.startswith("data:image/png;base64,"):
            # "index" is the position in the project's texture list, which is what a face's "texture" names.
            textures.append({"name": texture.get("name", "texture.png"), "png": base64.b64decode(source.split(",", 1)[1]),
                             "index": index, "id": texture.get("id"), "uuid": texture.get("uuid")})
    resolution = model.get("resolution") or {}
    return {"format": meta.get("model_format", "java_block"), "box_uv": bool(meta.get("box_uv")), "name": model.get("name", "model"),
            "resolution": (resolution.get("width", 16), resolution.get("height", 16)), "tree": walk(model.get("outliner", [])),
            "cubes": list(cubes.values()), "textures": textures,
            "meshes": sum(element.get("type") == "mesh" for element in model.get("elements", []))}


def need_cubes(project: dict) -> None:
    """A clear error for a project that holds meshes and nothing a cube-only reader could take."""
    if project.get("meshes") and not project["cubes"]:
        raise ValueError(f"The Blockbench project holds only meshes ({project['meshes']}), and this command reads its cubes. A GeckoLib mob "
                         "keeps meshes: the pipeline's bbimport takes this file, and preview draws the exported .geo.json (guide modelling meshes)")


def skipped_meshes(project: dict, what: str) -> dict:
    """{"skipped_meshes", "warning"} when the project has mesh elements a cube-only reader leaves out, else {}."""
    count = project.get("meshes", 0)
    return {"skipped_meshes": count, "warning": f"{count} mesh element(s) of the Blockbench project are not in {what}"} if count else {}


def _texture_refs(project: dict) -> set:
    """The distinct texture references the exported cubes' faces use."""
    return {face["texture"] for cube in project["cubes"] if cube.get("export") is not False
            for name, face in (cube.get("faces") or {}).items() if name in FACES and face.get("texture") is not None}


def block_texture(project: dict) -> bytes:
    """PNG bytes of the one texture a "Java Block/Item" project's faces use (the first embedded one if none is named)."""
    refs = _texture_refs(project)
    if len(refs) > 1:
        raise ValueError(f"The Blockbench project's faces use {len(refs)} textures; a block import takes one: "
                         "in Blockbench, merge them into one texture first")
    if not project["textures"]:
        raise ValueError("The Blockbench project embeds no texture; in Blockbench, save the texture into the project first")
    if not refs:
        return project["textures"][0]["png"]
    ref = next(iter(refs))
    for texture in project["textures"]:
        if ref in (texture.get("index"), texture.get("id"), texture.get("uuid")) or str(ref) == str(texture.get("index")):
            return texture["png"]
    raise ValueError(f"The faces use texture {ref!r}, which the Blockbench project does not embed; save it into the project first")


BLOCK_ANGLES = (0.0, 22.5, 45.0)


def bbmodel_to_block_model(project: dict, texture_ref: str) -> dict:
    """Convert a "Java Block/Item" project to a block model (per-face UV, one texture).

    Vanilla block models only load elements within -16..32 on every axis, rotated on at most one axis by
    0, 22.5 or 45 degrees either way; anything else is refused here instead of failing in the game.
    """
    if project.get("format", "java_block") != "java_block":
        raise ValueError(f"--block needs a Blockbench \"Java Block/Item\" project (model_format java_block); this one is "
                         f"{project.get('format')!r}: use --entity for a modded_entity project, or convert it in Blockbench")
    refs = _texture_refs(project)
    if len(refs) > 1:
        raise ValueError(f"The Blockbench project's faces use {len(refs)} textures; a block import takes one: "
                         "in Blockbench, merge them into one texture first")
    width, height = project["resolution"]
    elements = []
    for cube in project["cubes"]:
        if cube.get("export") is False:
            continue
        for corner in (cube["from"], cube["to"]):
            if any(not -16 <= value <= 32 for value in corner):
                raise ValueError(f"Cube {cube.get('name')!r} reaches {corner}; block model elements must stay within -16..32")
        faces = {}
        for name, face in (cube.get("faces") or {}).items():
            if face.get("texture") is None or name not in FACES:
                continue
            u1, v1, u2, v2 = face.get("uv", [0, 0, 16, 16])
            entry = {"uv": [round(u1 * 16 / width, 4), round(v1 * 16 / height, 4), round(u2 * 16 / width, 4), round(v2 * 16 / height, 4)],
                     "texture": "#all"}
            if face.get("rotation"):
                entry["rotation"] = face["rotation"]
            faces[name] = entry
        element = {"from": [round(value, 4) for value in cube["from"]], "to": [round(value, 4) for value in cube["to"]], "faces": faces}
        turned = [(axis, angle) for axis, angle in zip("xyz", cube.get("rotation", [0, 0, 0])) if angle]
        if len(turned) > 1:
            raise ValueError(f"Cube {cube.get('name')!r} is rotated on two axes; block models allow one axis per element")
        if turned and not any(abs(abs(turned[0][1]) - angle) < 1e-6 for angle in BLOCK_ANGLES):
            raise ValueError(f"Cube {cube.get('name')!r} is rotated {turned[0][1]} degrees; block models allow 0, 22.5 or 45 "
                             "degrees either way")
        if turned:
            element["rotation"] = {"angle": turned[0][1], "axis": turned[0][0], "origin": cube.get("origin", [8, 8, 8])}
        elements.append(element)
    if not elements:
        raise ValueError("The Blockbench project contains no exportable cubes")
    return {"parent": "minecraft:block/block", "textures": {"all": texture_ref, "particle": texture_ref}, "elements": elements}


def bbmodel_to_rig(project: dict, *, java: bool = False) -> dict:
    """Convert a Blockbench project to a rig, using Blockbench's own Java-export arithmetic.

    For the preview any format is accepted: a cube without box UV keeps its per-face ``faces`` UV (in project
    resolution pixels), cubes outside every group go into a synthetic root bone, and a rotated cube becomes a child
    bone at its own origin with its rotation. ``java=True`` (the entity import) needs what a Java ModelPart can
    express: a "Modded Entity" project, box UV, every cube in a bone and no rotated cube.
    """
    if java and project.get("format") != "modded_entity":
        raise ValueError(f"--entity needs a Blockbench \"Modded Entity\" project (model_format modded_entity); this one is "
                         f"{project.get('format')!r}: use --block for a java_block project; for GeckoLib write a .geo.json (voxel)")
    default_box_uv = bool(project.get("box_uv"))

    def bone(node, parent_origin):
        data = node["bone"]
        origin = data.get("origin", [0, 0, 0])
        rotation = data.get("rotation", [0, 0, 0])
        pivot = [origin[0] - parent_origin[0], origin[1] - parent_origin[1], origin[2] - parent_origin[2]] if parent_origin else list(origin)
        pivot = (-pivot[0], -pivot[1] + (0 if parent_origin else 24), pivot[2])
        part = {"name": _java_name(data.get("name", "bone")), "pivot": pivot,
                "rotation": (math.radians(-rotation[0]), math.radians(-rotation[1]), math.radians(rotation[2])),
                "cubes": [], "role": None, "face": False, "children": []}
        for child in node["children"]:
            if "cube" in child:
                cube = child["cube"]
                if cube.get("export") is False:
                    continue
                if any(cube.get("rotation", [0, 0, 0])):
                    if java:
                        raise ValueError(f"Cube {cube.get('name')!r} is rotated; in Blockbench, move its rotation onto a bone")
                    # Preview: a rotated cube turns about its own origin, which is a bone of its own with that rotation.
                    turned = {"bone": {"name": f"{data.get('name', 'bone')}_{cube.get('name', 'cube')}",
                                       "origin": cube.get("origin", origin), "rotation": cube["rotation"]},
                              "children": [{"cube": dict(cube, rotation=[0, 0, 0])}]}
                    part["children"].append(bone(turned, origin))
                    continue
                size = [cube["to"][index] - cube["from"][index] for index in range(3)]
                entry = {"origin": (origin[0] - cube["to"][0], -cube["from"][1] - size[1] + origin[1], cube["from"][2] - origin[2]),
                         "size": tuple(size), "uv": tuple(cube.get("uv_offset", [0, 0])), "inflate": cube.get("inflate", 0),
                         "mirror": bool(cube.get("mirror_uv"))}
                if not cube.get("box_uv", default_box_uv):
                    if java:
                        raise ValueError(f"Cube {cube.get('name')!r} uses per-face UV, which a Java entity model (texOffs) cannot "
                                         "express: switch the project to box UV in Blockbench, or build the mob for GeckoLib "
                                         "(voxel / a .geo.json keeps per-face UV)")
                    # Blockbench face names and [u1, v1, u2, v2] rectangles; a face without a texture is not drawn.
                    entry["faces"] = {name: list(face.get("uv", [0, 0, 0, 0])) for name, face in (cube.get("faces") or {}).items()
                                      if name in FACES and face.get("texture") is not None}
                part["cubes"].append(entry)
            else:
                part["children"].append(bone(child, origin))
        return part

    loose = [node for node in project["tree"] if "cube" in node and node["cube"].get("export") is not False]
    if loose and java:
        raise ValueError(f"Cube {loose[0]['cube'].get('name')!r} is outside every group; a Java entity model needs each cube "
                         "in a bone: group it in the Blockbench outliner")
    tree = [node for node in project["tree"] if "bone" in node]
    if loose:
        tree.append({"bone": {"name": "root", "origin": [0, 0, 0], "rotation": [0, 0, 0]}, "children": loose})
    parts = [bone(node, None) for node in tree]
    if not parts:
        raise ValueError("The Blockbench project has no bones; group its cubes in the outliner first")
    from .javagen import _camel
    names: set[str] = set()
    variables: set[str] = set()

    def unique(part):
        # A bone name must be unique as written and as the Java variable it becomes (leg_2 and leg2 are both leg2);
        # a renamed bone is registered too, so a later bone already called leg_2 is renamed in turn.
        base, number, name = part["name"], 1, part["name"]
        while name in names or _camel(name) in variables:
            number += 1
            name = f"{base}_{number}"
        names.add(name)
        variables.add(_camel(name))
        part["name"] = name
        for child in part["children"]:
            unique(child)
    for part in parts:
        unique(part)
    return {"archetype": "imported", "hitbox": (0.8, 1.0), "shadow": 0.5, "parts": parts, "texture": project["resolution"]}


def _java_name(name: str) -> str:
    cleaned = "".join(char if char.isalnum() else "_" for char in name.strip().lower()).strip("_") or "bone"
    return ("part_" + cleaned) if cleaned[0].isdigit() else cleaned


def walk_parts(parts: list[dict]):
    for part in parts:
        yield part
        yield from walk_parts(part["children"])
