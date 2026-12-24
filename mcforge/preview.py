"""Render block models and entity rigs to PNG without the game.

A small orthographic ray caster in pure Python: enough to check proportions,
texture mapping and facing before a client run. It is a preview, not the game's
renderer: no lighting engine, translucency or tinting. GeckoLib geometry can be
posed from an animation file, and `light="vanilla"` shades faces with the game's
entity diffuse lighting so previews match in-game screenshots.

Every preview also returns `measure`: size, ground contact, silhouette and symmetry as numbers, so a claim about the
model rests on them and not on how well the reader sees a picture.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .pixelart import Image, blank, png_bytes, put, read_png
from .shapes import walk_parts

Vector = tuple[float, float, float]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    length = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / length, a[1] / length, a[2] / length)


def _mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _apply(matrix, vector):
    return tuple(_dot(matrix[i], vector) for i in range(3))


def _transpose(matrix):
    return tuple(tuple(matrix[j][i] for j in range(3)) for i in range(3))


IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
# Vanilla entity lighting (com.mojang.blaze3d.platform.Lighting, 1.21.1): two fixed directions,
# shade = min(1, 0.6 * (max(0, n.L0) + max(0, n.L1)) + 0.4).
VANILLA_LIGHT_0 = (0.2 / 1.2369317, 1.0 / 1.2369317, -0.7 / 1.2369317)
VANILLA_LIGHT_1 = (-0.2 / 1.2369317, 1.0 / 1.2369317, 0.7 / 1.2369317)


def vanilla_shade(normal) -> float:
    return min(1.0, 0.6 * (max(0.0, _dot(normal, VANILLA_LIGHT_0)) + max(0.0, _dot(normal, VANILLA_LIGHT_1))) + 0.4)


def _inverse(m):
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    if abs(det) < 1e-12:
        raise ValueError("A bone is scaled to zero; it cannot be rendered")
    return tuple(tuple(((m[(j + 1) % 3][(i + 1) % 3] * m[(j + 2) % 3][(i + 2) % 3]
                         - m[(j + 1) % 3][(i + 2) % 3] * m[(j + 2) % 3][(i + 1) % 3]) / det) for j in range(3)) for i in range(3))


def rotation(axis: str, radians: float):
    c, s = math.cos(radians), math.sin(radians)
    if axis == "x":
        return ((1, 0, 0), (0, c, -s), (0, s, c))
    if axis == "y":
        return ((c, 0, s), (0, 1, 0), (-s, 0, c))
    return ((c, -s, 0), (s, c, 0), (0, 0, 1))


def _texel(texture: Image, u: float, v: float):
    height = len(texture)
    width = len(texture[0]) // 4
    x, y = int(math.floor(u)) % width, int(math.floor(v)) % height
    return tuple(texture[y][x * 4:x * 4 + 4])


def block_boxes(model: dict, textures: dict[str, Image]) -> list[dict]:
    """Ray-cast boxes for a block model's elements (single-axis element rotation supported)."""
    boxes = []
    names = model.get("textures", {})

    def resolve(reference: str) -> Image | None:
        seen = 0
        while reference.startswith("#") and seen < 8:
            reference = names.get(reference[1:], "")
            seen += 1
        return textures.get(reference)

    for element in model.get("elements", []):
        start, end = element["from"], element["to"]
        matrix, offset = IDENTITY, (0.0, 0.0, 0.0)
        turn = element.get("rotation")
        if turn:
            matrix = rotation(turn["axis"], math.radians(turn["angle"]))
            origin = turn.get("origin", [8, 8, 8])
            moved = _apply(matrix, origin)
            offset = (origin[0] - moved[0], origin[1] - moved[1], origin[2] - moved[2])
        faces = element.get("faces", {})

        def sample(face, point, start=start, end=end, faces=faces):
            spec = faces.get(face)
            if spec is None:
                return None
            texture = resolve(spec.get("texture", ""))
            if texture is None:
                return (255, 0, 255, 255)
            x, y, z = point
            size = len(texture[0]) // 4
            if "uv" in spec:
                u1, v1, u2, v2 = spec["uv"]
                fx, fy = {"north": ((end[0] - x) / max(end[0] - start[0], 1e-6), (end[1] - y) / max(end[1] - start[1], 1e-6)),
                          "south": ((x - start[0]) / max(end[0] - start[0], 1e-6), (end[1] - y) / max(end[1] - start[1], 1e-6)),
                          "west": ((z - start[2]) / max(end[2] - start[2], 1e-6), (end[1] - y) / max(end[1] - start[1], 1e-6)),
                          "east": ((end[2] - z) / max(end[2] - start[2], 1e-6), (end[1] - y) / max(end[1] - start[1], 1e-6)),
                          "up": ((x - start[0]) / max(end[0] - start[0], 1e-6), (z - start[2]) / max(end[2] - start[2], 1e-6)),
                          "down": ((x - start[0]) / max(end[0] - start[0], 1e-6), (end[2] - z) / max(end[2] - start[2], 1e-6))}[face]
                u, v = u1 + (u2 - u1) * fx, v1 + (v2 - v1) * fy
            else:
                u, v = {"north": (16 - x, 16 - y), "south": (x, 16 - y), "west": (z, 16 - y), "east": (16 - z, 16 - y),
                        "up": (x, z), "down": (x, 16 - z)}[face]
            return _texel(texture, u * size / 16 - 1e-4 if u == 16 else u * size / 16, v * size / 16 - 1e-4 if v == 16 else v * size / 16)

        boxes.append({"matrix": matrix, "offset": offset, "min": tuple(start), "max": tuple(end), "sample": sample,
                      "names": ("west", "east", "down", "up", "north", "south")})
    return boxes


# Model space negates Blockbench's X and Y: the ModelPart face at minimum X is Blockbench's east face, minimum Y its up face.
BLOCKBENCH_FACE = {"west": "east", "east": "west", "down": "up", "up": "down", "north": "north", "south": "south"}
MIRRORED_FACE = {"west": "east", "east": "west"}


def rig_boxes(rig: dict, texture: Image) -> list[dict]:
    """Ray-cast boxes for a rig in model space, with Minecraft's box-UV face mapping.

    A cube carrying ``faces`` (Blockbench per-face UV) samples each face through its own rectangle. UV coordinates
    are in ``rig["texture"]`` units and scaled to the PNG's real size; ``inflate`` grows the box without moving its
    texels, and ``mirror`` flips the cube's texture across X as ModelPart does.
    """
    boxes = []
    pixels_wide, pixels_high = len(texture[0]) // 4, len(texture)
    declared = rig.get("texture") or (pixels_wide, pixels_high)
    scale_u, scale_v = pixels_wide / (declared[0] or pixels_wide), pixels_high / (declared[1] or pixels_high)

    def visit(part, matrix, offset):
        rx, ry, rz = part.get("rotation", (0, 0, 0))
        local = _mul(rotation("z", rz), _mul(rotation("y", ry), rotation("x", rx)))
        moved = _apply(matrix, part["pivot"])
        offset = (offset[0] + moved[0], offset[1] + moved[1], offset[2] + moved[2])
        matrix = _mul(matrix, local)
        for cube in part["cubes"]:
            x0, y0, z0 = cube["origin"]
            width, height, depth = cube["size"]
            u0, v0 = cube["uv"]
            grow = cube.get("inflate") or 0
            mirror = bool(cube.get("mirror"))
            faces = cube.get("faces")

            def sample(face, point, x0=x0, y0=y0, z0=z0, width=width, height=height, depth=depth, u0=u0, v0=v0,
                       grow=grow, mirror=mirror, faces=faces):
                if grow:
                    # Back onto the uninflated box: inflation stretches the same texels over a larger cube.
                    point = tuple(low + (value - low + grow) * size / (size + 2 * grow) if size + 2 * grow else low
                                  for value, low, size in zip(point, (x0, y0, z0), (width, height, depth)))
                if mirror:
                    point = (2 * x0 + width - point[0], point[1], point[2])
                    face = MIRRORED_FACE.get(face, face)
                if faces is not None:
                    name = BLOCKBENCH_FACE[face]
                    rect = faces.get(name)
                    if rect is None:
                        return None
                    fx, fy = _face_fraction(name, (-point[0], -point[1], point[2]),
                                            (-(x0 + width), -(y0 + height), z0), (-x0, -y0, z0 + depth))
                    u, v = rect[0] + (rect[2] - rect[0]) * fx, rect[1] + (rect[3] - rect[1]) * fy
                    return _texel(texture, min(max(u * scale_u, 0), pixels_wide - 1e-4), min(max(v * scale_v, 0), pixels_high - 1e-4))
                x, y, z = point[0] - x0, point[1] - y0, point[2] - z0
                u, v = {"north": (u0 + depth + x, v0 + depth + y), "south": (u0 + 2 * depth + 2 * width - x, v0 + depth + y),
                        "west": (u0 + depth - z, v0 + depth + y), "east": (u0 + depth + width + z, v0 + depth + y),
                        "down": (u0 + depth + x, v0 + depth - z), "up": (u0 + depth + width + x, v0 + depth - z)}[face]
                return _texel(texture, min(u * scale_u, pixels_wide - 1e-4), min(v * scale_v, pixels_high - 1e-4))

            # In model space Y points down: the face at minimum Y is the visual top ("down" in ModelPart terms).
            boxes.append({"matrix": matrix, "offset": offset, "min": (x0 - grow, y0 - grow, z0 - grow),
                          "max": (x0 + width + grow, y0 + height + grow, z0 + depth + grow),
                          "sample": sample, "names": ("west", "east", "down", "up", "north", "south")})
        for child in part["children"]:
            visit(child, matrix, offset)

    for part in rig["parts"]:
        visit(part, IDENTITY, (0.0, 0.0, 0.0))
    return boxes


# Camera directions in a y-up scene whose front faces -Z and whose own right side is +X (Blockbench space, block models),
# with the picture's up axis; rigs in the game's y-down model space use the same table with y negated.
VIEWS = {"front": ((0, 0, 1), (0, 1, 0)), "right": ((-1, 0, 0), (0, 1, 0)), "back": ((0, 0, -1), (0, 1, 0)),
         "left": ((1, 0, 0), (0, 1, 0)), "top": ((0, -1, 0), (0, 0, 1)), "bottom": ((0, 1, 0), (0, 0, 1))}
SHEET = ("front", "right", "back", "left", "top", "quarter")       # two rows of three
GUTTER = 6


def corner_points(boxes: list[dict]) -> list[Vector]:
    """The eight posed corners of every box and the points of every mesh, in scene space."""
    points = []
    for box in boxes:
        if "quads" in box:
            points += [corner[0] for quad in box["quads"] for corner in quad]
            continue
        for x in (box["min"][0], box["max"][0]):
            for y in (box["min"][1], box["max"][1]):
                for z in (box["min"][2], box["max"][2]):
                    world = _apply(box["matrix"], (x, y, z))
                    points.append((world[0] + box["offset"][0], world[1] + box["offset"][1], world[2] + box["offset"][2]))
    return points


def measure(boxes: list[dict], *, y_down: bool = False, ground: float = 0.0, centre_x: float = 0.0, size: int = 96) -> dict:
    """Facts of the posed model as numbers: extents in pixels and blocks, its lowest point against the ground, how much of
    the front rectangle the silhouette fills, how much of that silhouette has no mirrored counterpart, and the colours
    a front view shows. ``centre_x`` is the mirror plane (0 for entities, 8 for block models)."""
    points = corner_points(boxes)
    low, high = [min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]
    extent = [high[i] - low[i] for i in range(3)]
    direction, up = VIEWS["front"]
    # a square frame centred on the mirror plane: pixel columns x and size-1-x are then mirror images
    half = max(high[0] - centre_x, centre_x - low[0], extent[1] / 2, 1e-6) * 1.02
    mask: list[bytearray] = []
    image = render(boxes, size=size, direction=direction, up=(0, -1, 0) if y_down else up, light="soft", mask=mask,
                   frame=(centre_x, (low[1] + high[1]) / 2, 2 * half))
    solid = sum(map(sum, mask))
    lone = sum(1 for row in mask for x in range(size) if row[x] and not row[size - 1 - x])
    area = extent[0] * extent[1] / (2 * half) ** 2 * size * size
    colours = {bytes(row[x * 4:x * 4 + 3]) for y, row in enumerate(image) for x in range(size) if mask[y][x]}
    bottom = ground - high[1] if y_down else low[1] - ground
    return {"size_px": [round(v, 3) for v in extent], "size_blocks": [round(v / 16, 3) for v in extent],
            "lowest_above_ground_px": round(bottom, 3), "front_fill": round(min(1.0, solid / area), 3) if area else 0.0,
            "front_asymmetry": round(lone / solid, 3) if solid else 0.0, "front_colours": len(colours),
            "boxes": sum("quads" not in box for box in boxes)} | mesh_count(boxes)


def mesh_count(boxes: list[dict]) -> dict:
    quads = sum(len(box["quads"]) for box in boxes if "quads" in box)
    return {"mesh_quads": quads} if quads else {}


def _mesh_layer(quads, texture: Image, size: int, axes, frame, light: str, light_direction) -> list[dict]:
    """The nearest mesh texel of every pixel, one {column: (depth, colour)} per picture row. Both sides of a face show, with the
    light of its own normals, as the kit's no-cull render type draws them."""
    right, upward, forward = axes
    centre_x, centre_y, span, near = frame
    scale, width, height = size / span, len(texture[0]) // 4, len(texture)
    rows = [{} for _ in range(size)]
    for quad in quads:
        corners = []
        for point, normal, (u, v) in quad:
            shade = vanilla_shade(normal) if light == "vanilla" else 0.58 + 0.42 * max(0.0, _dot(normal, light_direction))
            corners.append(((_dot(point, right) - centre_x) * scale + size / 2 - 0.5, size / 2 - 0.5 - (_dot(point, upward) - centre_y) * scale,
                            _dot(point, forward) - near, u, v, shade))
        for a, b, c in ((corners[0], corners[1], corners[2]), (corners[0], corners[2], corners[3])):
            area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(area) < 1e-9:
                continue
            low, high = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
            for py in range(max(0, math.ceil(low)), min(size - 1, math.floor(high)) + 1):
                cut = []
                for p, q in ((a, b), (b, c), (c, a)):
                    if p[1] != q[1] and min(p[1], q[1]) <= py <= max(p[1], q[1]):
                        cut.append(p[0] + (q[0] - p[0]) * (py - p[1]) / (q[1] - p[1]))
                if not cut:
                    continue
                row = rows[py]
                for px in range(max(0, math.ceil(min(cut) - 1e-6)), min(size - 1, math.floor(max(cut) + 1e-6)) + 1):
                    wb = ((px - a[0]) * (c[1] - a[1]) - (py - a[1]) * (c[0] - a[0])) / area
                    wc = ((b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])) / area
                    wa = 1 - wb - wc
                    depth = wa * a[2] + wb * b[2] + wc * c[2]
                    if px in row and row[px][0] <= depth:
                        continue
                    u, v = wa * a[3] + wb * b[3] + wc * c[3], wa * a[4] + wb * b[4] + wc * c[4]
                    pixel = _texel(texture, min(max(u, 0), width - 1e-4), min(max(v, 0), height - 1e-4))
                    if pixel is None or pixel[3] < 16:
                        continue
                    shade = wa * a[5] + wb * b[5] + wc * c[5]
                    row[px] = (depth, (pixel[0] * shade, pixel[1] * shade, pixel[2] * shade))
    return rows


def picture(boxes: list[dict], view: str, size: int, *, quarter: Vector, y_down: bool = False, light: str = "soft") -> Image:
    """One named view, or "sheet": front, right, back / left, top, quarter at one shared scale."""
    if not boxes:
        raise ValueError("Nothing to render")

    def camera(name):
        if name == "quarter":
            return quarter, ((0, -1, 0) if y_down else (0, 1, 0))
        direction, up = VIEWS[name]
        if y_down:      # the game's model space: half a turn around z from Blockbench space, so x flips too
            return (-direction[0], -direction[1], direction[2]), (-up[0], -up[1], up[2])
        return direction, up

    if view != "sheet":
        direction, up = camera(view)
        return render(boxes, size=size, direction=direction, up=up, light=light)
    points = corner_points(boxes)
    span = math.dist([min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]) * 1.02 or 1.0
    width = size * 3 + GUTTER * 2
    sheet = [bytearray(bytes((90, 94, 108, 255)) * width) for _ in range(size * 2 + GUTTER)]
    for index, name in enumerate(SHEET):
        direction, up = camera(name)
        tile = render(boxes, size=size, direction=direction, up=up, light=light, span=span)
        left, top = (index % 3) * (size + GUTTER) * 4, (index // 3) * (size + GUTTER)
        for y, row in enumerate(tile):
            sheet[top + y][left:left + size * 4] = row
    return sheet


def _finish(boxes: list[dict], output: Path, size: int, view: str, *, quarter: Vector, light: str = "soft",
            y_down: bool = False, ground: float = 0.0, centre_x: float = 0.0) -> dict:
    image = picture(boxes, view, size, quarter=quarter, y_down=y_down, light=light)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(png_bytes(image))
    return {"preview": str(output), "view": list(SHEET) if view == "sheet" else view,
            "measure": measure(boxes, y_down=y_down, ground=ground, centre_x=centre_x)}


def render(boxes: list[dict], *, size: int = 256, direction: Vector = (-0.62, -0.5, 0.6), up: Vector = (0, 1, 0),
           background=(34, 36, 44), light: str = "soft", span: float | None = None,
           frame: tuple[float, float, float] | None = None, mask: list[bytearray] | None = None) -> Image:
    """Orthographic render. ``direction`` is the way the camera looks; ``up`` is the scene's up axis.

    ``span`` fixes the scene width of the picture (several views at one scale) instead of fitting the model; ``frame``
    (x, y, span) also fixes the centre of a front view. ``mask`` receives one row per line, 1 where the model is.

    ``light``: "soft" (a key light from the camera side) or "vanilla" (the game's entity lighting, y-up scenes).
    """
    forward = _unit(direction)
    right = _unit(_cross(forward, up))
    upward = _cross(right, forward)
    corners = corner_points(boxes)
    if not corners:
        raise ValueError("Nothing to render")
    horizontal = [_dot(corner, right) for corner in corners]
    vertical = [_dot(corner, upward) for corner in corners]
    depth = [_dot(corner, forward) for corner in corners]
    span = span or max(max(horizontal) - min(horizontal), max(vertical) - min(vertical)) * 1.12 or 1.0
    centre_x, centre_y = (max(horizontal) + min(horizontal)) / 2, (max(vertical) + min(vertical)) / 2
    if frame is not None:
        centre_x, centre_y, span = _dot((frame[0], frame[1], 0.0), right), _dot((frame[0], frame[1], 0.0), upward), frame[2]
    near = min(depth) - 10.0
    prepared, layers = [], []
    light_direction = _unit((-forward[0] + upward[0] * 0.9 - right[0] * 0.35, -forward[1] + upward[1] * 0.9 - right[1] * 0.35,
                             -forward[2] + upward[2] * 0.9 - right[2] * 0.35))
    for box in boxes:
        if "quads" in box:
            layers.append(_mesh_layer(box["quads"], box["texture"], size, (right, upward, forward), (centre_x, centre_y, span, near),
                                      light, light_direction))
            continue
        inverse = box.get("inverse") or _transpose(box["matrix"])
        points = corner_points([box])
        # Screen rectangle of the box: each pixel only tests the boxes that can cover it.
        rect = (min(_dot(p, right) for p in points), max(_dot(p, right) for p in points),
                min(_dot(p, upward) for p in points), max(_dot(p, upward) for p in points))
        prepared.append((box, inverse, _apply(inverse, forward), box["offset"], rect))
    image = blank(size, size)
    for py in range(size):
        sy = centre_y + (0.5 - (py + 0.5) / size) * span
        row = [entry for entry in prepared if entry[4][2] <= sy <= entry[4][3]]
        hits = bytearray(size)
        for px in range(size):
            sx = centre_x + ((px + 0.5) / size - 0.5) * span
            origin = (right[0] * sx + upward[0] * sy + forward[0] * near, right[1] * sx + upward[1] * sy + forward[1] * near,
                      right[2] * sx + upward[2] * sy + forward[2] * near)
            best, colour = None, None
            for layer in layers:
                hit = layer[py].get(px)
                if hit is not None and (best is None or hit[0] < best):
                    best, colour = hit
            for box, inverse, local_direction, offset, rect in row:
                if not rect[0] <= sx <= rect[1]:
                    continue
                local_origin = _apply(inverse, (origin[0] - offset[0], origin[1] - offset[1], origin[2] - offset[2]))
                t_near, t_far, hit_axis, hit_side = -1e30, 1e30, 0, 0
                for axis in range(3):
                    if abs(local_direction[axis]) < 1e-9:
                        if not box["min"][axis] <= local_origin[axis] <= box["max"][axis]:
                            t_near = 1e30
                            break
                        continue
                    first = (box["min"][axis] - local_origin[axis]) / local_direction[axis]
                    second = (box["max"][axis] - local_origin[axis]) / local_direction[axis]
                    side = 0
                    if first > second:
                        first, second, side = second, first, 1
                    if first > t_near:
                        t_near, hit_axis, hit_side = first, axis, side
                    t_far = min(t_far, second)
                if t_near > t_far or t_near >= 1e29 or (best is not None and t_near >= best):
                    continue
                point = tuple(local_origin[i] + local_direction[i] * t_near for i in range(3))
                pixel = box["sample"](box["names"][hit_axis * 2 + hit_side], point)
                if pixel is None and box["max"][hit_axis] - box["min"][hit_axis] < 1e-6:
                    # a zero-thickness card with one face: the game does not cull it, so it shows from behind too
                    pixel = box["sample"](box["names"][hit_axis * 2 + 1 - hit_side], point)
                if pixel is None or pixel[3] < 16:
                    continue
                normal = [0.0, 0.0, 0.0]
                normal[hit_axis] = 1.0 if hit_side else -1.0
                world_normal = _unit(_apply(box["matrix"], normal))
                if light == "vanilla":
                    shade = vanilla_shade(world_normal)
                else:
                    shade = 0.58 + 0.42 * max(0.0, _dot(world_normal, light_direction))
                best, colour = t_near, (pixel[0] * shade, pixel[1] * shade, pixel[2] * shade)
            hits[px] = colour is not None
            put(image, px, py, colour if colour else background)
        if mask is not None:
            mask.append(hits)
    return image


def _load_texture(project: Path, mod_id: str, reference: str) -> Image | None:
    namespace, _, path = reference.partition(":")
    if not path:
        namespace, path = "minecraft", namespace
    for root in ("src/main/resources", "src/client/resources", "src/generated/resources"):
        candidate = project / root / "assets" / namespace / "textures" / (path + ".png")
        if candidate.is_file():
            return read_png(candidate.read_bytes())
    return None


# The vanilla full-cube parents and the texture variable each face reads.
_SIDES = ("north", "south", "west", "east")
CUBE_PARENTS = {
    "block/cube_all": {face: "#all" for face in ("down", "up", *_SIDES)},
    "block/cube_column": {"down": "#end", "up": "#end"} | {face: "#side" for face in _SIDES},
    "block/cube_bottom_top": {"down": "#bottom", "up": "#top"} | {face: "#side" for face in _SIDES},
    "block/cube": {face: "#" + face for face in ("down", "up", *_SIDES)},
}


def preview_block_model(project: Path, mod_id: str, model_path: Path, output: Path, size: int = 256, view: str = "quarter") -> dict:
    model = json.loads(model_path.read_text(encoding="utf-8-sig"))
    if "elements" not in model:
        parent = model.get("parent", "")
        refs = CUBE_PARENTS.get(parent.split(":")[-1])
        if refs:
            model = {"textures": dict(model.get("textures", {})), "elements": [{"from": [0, 0, 0], "to": [16, 16, 16],
                     "faces": {face: {"texture": refs[face]} for face in ("down", "up", "north", "south", "west", "east")}}]}
        else:
            raise ValueError(f"Model has no elements and parent {parent or '(none)'} is not a cube; preview the parent model instead")
    textures = {}
    missing = []
    for reference in set(model.get("textures", {}).values()):
        if reference.startswith("#"):
            continue
        loaded = _load_texture(project, mod_id, reference)
        if loaded is None:
            missing.append(reference)
        else:
            textures[reference] = loaded
    return finish_block(model, textures, output, size, view) | {
            "elements": len(model["elements"]), "missing_textures": sorted(missing),
            "note": "Software preview: geometry and UV mapping only; magenta marks a texture the project does not contain."}


def finish_block(model: dict, textures: dict[str, Image], output: Path, size: int, view: str) -> dict:
    return _finish(block_boxes(model, textures), output, size, view, quarter=(-0.62, -0.5, 0.6), centre_x=8.0)


def _face_fraction(face: str, point, low, high):
    """(u, v) fractions across a face in Blockbench space, as GeckoLib 4.9.3 maps per-face UV (guide api): on the
    side faces u runs left to right and v top to bottom seen from outside; on the top face u grows toward -X and v
    toward -Z, on the bottom face u toward -X and v toward +Z."""
    x, y, z = point
    w, h, d = (max(high[i] - low[i], 1e-6) for i in range(3))
    return {"north": ((high[0] - x) / w, (high[1] - y) / h), "south": ((x - low[0]) / w, (high[1] - y) / h),
            "west": ((z - low[2]) / d, (high[1] - y) / h), "east": ((high[2] - z) / d, (high[1] - y) / h),
            "up": ((high[0] - x) / w, (high[2] - z) / d), "down": ((high[0] - x) / w, (z - low[2]) / d)}[face]


def geo_boxes(geometry: dict, texture: Image, texture_size, matrices: dict) -> list[dict]:
    """Ray-cast boxes for GeckoLib geometry (geckopose.load_geometry) posed by bone matrices.

    A face missing from a per-face UV map is skipped, as GeckoLib builds no quad for it.
    """
    width, height = len(texture[0]) // 4, len(texture)
    scale_u, scale_v = width / texture_size[0], height / texture_size[1]
    boxes = []
    for name in geometry["order"]:
        bone_matrix = matrices[name]
        for cube in geometry["bones"][name]["cubes"]:
            m = [[sum(bone_matrix[i][k] * cube["matrix"][k][j] for k in range(4)) for j in range(4)] for i in range(4)]
            matrix = tuple(tuple(m[i][j] for j in range(3)) for i in range(3))
            low, high = cube["min"], cube["max"]
            sx, sy, sz = cube["size"]

            def sample(face, point, cube=cube, low=low, high=high, sx=sx, sy=sy, sz=sz):
                fx, fy = _face_fraction(face, point, low, high)
                if cube["faces"] is not None:
                    spec = cube["faces"].get(face)
                    if spec is None:
                        return None
                    u0, v0 = spec["uv"]
                    du, dv = spec.get("uv_size", [0, 0])
                else:
                    u, v = cube["box_uv"] or (0, 0)
                    du, dv = {"north": (sx, sy), "south": (sx, sy), "east": (sz, sy), "west": (sz, sy), "up": (sx, sz), "down": (sx, sz)}[face]
                    u0, v0 = {"east": (u, v + sz), "north": (u + sz, v + sz), "west": (u + sz + sx, v + sz),
                              "south": (u + 2 * sz + sx, v + sz), "up": (u + sz, v), "down": (u + sz + sx, v)}[face]
                tu = (u0 + du * fx) * scale_u
                tv = (v0 + dv * fy) * scale_v
                return _texel(texture, min(max(tu, 0), width - 1e-4), min(max(tv, 0), height - 1e-4))

            boxes.append({"matrix": matrix, "inverse": _inverse(matrix), "offset": (m[0][3], m[1][3], m[2][3]),
                          "min": low, "max": high, "sample": sample, "names": ("west", "east", "down", "up", "north", "south")})
        mesh = geometry["bones"][name].get("mesh")
        if mesh:
            turn = tuple(tuple(bone_matrix[i][j] for j in range(3)) for i in range(3))
            normal_turn = _transpose(_inverse(turn))
            boxes.append({"texture": texture, "quads": [
                tuple((tuple(_apply(turn, p)[i] + bone_matrix[i][3] for i in range(3)), _unit(_apply(normal_turn, n)), (u * scale_u, v * scale_v))
                      for p, n, (u, v) in quad) for quad in mesh]})
    return boxes


def preview_geo(geo_path: Path, texture: Image, output: Path, size: int = 256, *, light: str = "vanilla",
                animation: Path | None = None, clip: str | None = None, time: float = 0.0,
                view: str = "quarter") -> dict:
    """Render GeckoLib geometry (rest pose, or one frame of an animation clip)."""
    from . import geckopose
    data = json.loads(Path(geo_path).read_text(encoding="utf-8-sig"))
    description = data["minecraft:geometry"][0].get("description", {})
    texture_size = (description.get("texture_width") or len(texture[0]) // 4, description.get("texture_height") or len(texture))
    geometry = geckopose.load_geometry(geo_path)
    pose, clip_name = None, None
    if animation is not None:
        if not clip:
            raise ValueError("--clip names the animation to pose")
        clip_name, clip_data = geckopose.find_clip(geckopose.load_animations(animation), clip)
        pose = geckopose.pose_at(clip_data, time)
    boxes = geo_boxes(geometry, texture, texture_size, geckopose.bone_matrices(geometry, pose))
    # Blockbench space: y up, the model faces north (-Z); look at its front from above and to one side.
    done = _finish(boxes, output, size, view, quarter=(-0.55, -0.45, 0.7), light=light)
    uv = "box (Blockbench layout, approximate)" if any(c["box_uv"] is not None for b in geometry["bones"].values() for c in b["cubes"]) else "per-face"
    return done | mesh_count(boxes) | {
            "bones": len(geometry["order"]), "cubes": sum("quads" not in box for box in boxes), "light": light, "uv": uv,
            "pose": {"clip": clip_name, "time": time} if clip_name else "rest",
            "note": "Software preview: no translucency, tint or glow layers; missing faces are skipped as GeckoLib skips them."}


def preview_rig(rig: dict, texture: Image, output: Path, size: int = 256, view: str = "quarter") -> dict:
    # Model space has Y down (the ground is y = 24) and the front at -Z: look from in front, above and to one side.
    return _finish(rig_boxes(rig, texture), output, size, view, quarter=(0.55, 0.5, 0.67), y_down=True, ground=24.0) | {
            "bones": sum(1 for _ in walk_parts(rig["parts"])),
            "note": "Software preview of the rest pose; no animation, lighting engine or translucency."}


def _skin_cube(origin, size, uv, inflate=0.0, mirror=False):
    return {"origin": tuple(origin), "size": tuple(size), "uv": tuple(uv), "inflate": inflate, "mirror": mirror}


def player_skin_rig(slim: bool = False) -> dict:
    """The vanilla player as a rig dict for a 64x64 skin: preview a skin and its second layers without the game.

    Pivots, boxes and texture offsets are PlayerModel.createMesh's: head 8x8x8 at (0,0,0), body, arms at x=+-5,
    legs at x=+-1.9, y=12; the hat inflated 0.5 and jacket/sleeves/pants 0.25. The left limbs read their own 64x64
    regions unmirrored, so an asymmetric skin previews as it wears. ``slim`` narrows the arms to 3 px and lowers
    their pivots to y=2.5 as the game does. Costume pieces are more cubes on a part (their own origin/size/uv on the
    same skin texture): append them to a part's ``cubes`` before rendering, e.g. a crest on the head part. A 64x32
    legacy skin has no left limbs or second layers to show; pad it to 64x64 first.
    """
    arm_w = 3 if slim else 4
    arm_r = (-2, -2, -2) if slim else (-3, -2, -2)
    arm_l = (-1, -2, -2)
    arm_y = 2.5 if slim else 2

    def part(name, pivot, *cubes):
        return {"name": name, "pivot": tuple(pivot), "rotation": (0.0, 0.0, 0.0),
                "cubes": list(cubes), "role": None, "face": False, "children": []}

    return {"texture": (64, 64), "parts": [
        part("head", (0, 0, 0),
             _skin_cube((-4, -8, -4), (8, 8, 8), (0, 0)),
             _skin_cube((-4, -8, -4), (8, 8, 8), (32, 0), inflate=0.5)),
        part("body", (0, 0, 0),
             _skin_cube((-4, 0, -2), (8, 12, 4), (16, 16)),
             _skin_cube((-4, 0, -2), (8, 12, 4), (16, 32), inflate=0.25)),
        part("arm_right", (-5, arm_y, 0),
             _skin_cube(arm_r, (arm_w, 12, 4), (40, 16)),
             _skin_cube(arm_r, (arm_w, 12, 4), (40, 32), inflate=0.25)),
        part("arm_left", (5, arm_y, 0),
             _skin_cube(arm_l, (arm_w, 12, 4), (32, 48)),
             _skin_cube(arm_l, (arm_w, 12, 4), (48, 48), inflate=0.25)),
        part("leg_right", (-1.9, 12, 0),
             _skin_cube((-2, 0, -2), (4, 12, 4), (0, 16)),
             _skin_cube((-2, 0, -2), (4, 12, 4), (0, 32), inflate=0.25)),
        part("leg_left", (1.9, 12, 0),
             _skin_cube((-2, 0, -2), (4, 12, 4), (16, 48)),
             _skin_cube((-2, 0, -2), (4, 12, 4), (0, 48), inflate=0.25)),
    ]}
