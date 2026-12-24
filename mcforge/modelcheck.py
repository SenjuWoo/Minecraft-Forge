"""Find z-fighting in a model before texturing it.

Two cube faces flicker when they face the same way, lie on one plane and overlap.
This reads Blockbench projects (.bbmodel), GeckoLib/Bedrock geometry (.geo.json)
and Java block models (.json), compares cubes that share one rigid frame (the same
chain of rotations about the same pivots, so their boxes stay axis-aligned to each
other), and skips an overlap covered by a third cube that contains or touches it from
outside, where nobody sees it.
Cubes in different rotation frames are not compared; the result says how many
frames there were.
"""
from __future__ import annotations

import json
from pathlib import Path

from .shapes import read_bbmodel

# Face names in Blockbench/Java coordinates: +X east, +Y up, +Z south.
NAMES = {(0, 1): "east", (0, -1): "west", (1, 1): "up", (1, -1): "down", (2, 1): "south", (2, -1): "north"}
ALL_FACES = frozenset(NAMES.values())
MAX_FILE = 64 * 1024 * 1024


class _Elementless(ValueError):
    """A block/item model that only names a parent: no elements, so nothing to compare."""


def _turned(rotation) -> bool:
    return any(abs(float(angle)) > 1e-9 for angle in (rotation or (0, 0, 0)))


def _frame(chain: tuple, pivot, rotation) -> tuple:
    if not _turned(rotation):
        return chain
    return chain + ((tuple(round(float(v), 4) for v in pivot or (0, 0, 0)), tuple(round(float(a), 4) for a in rotation)),)


def _box(name, bone, frame, low, high, inflate, faces) -> dict:
    low = [float(v) - inflate for v in low]
    high = [float(v) + inflate for v in high]
    return {"name": name, "bone": bone, "frame": frame, "min": low, "max": high, "faces": faces}


def _bbmodel_boxes(data: dict) -> list[dict]:
    project = read_bbmodel(data)
    boxes = []

    def faces_of(cube):
        faces = cube.get("faces")
        if not faces:
            return ALL_FACES
        # Texture index 0 is a real texture: test identity, since 0 == False in Python.
        return frozenset(name for name, face in faces.items()
                         if name in ALL_FACES and face.get("texture") is not None and face.get("texture") is not False)

    def add(cube, bone, chain):
        if cube.get("export") is False:
            return
        frame = _frame(chain, cube.get("origin"), cube.get("rotation"))
        low, high = cube["from"], cube["to"]
        boxes.append(_box(cube.get("name", "cube"), bone, frame, [min(a, b) for a, b in zip(low, high)],
                          [max(a, b) for a, b in zip(low, high)], float(cube.get("inflate", 0)), faces_of(cube)))

    def walk(nodes, bone, chain):
        for node in nodes:
            if "cube" in node:
                add(node["cube"], bone, chain)
            else:
                group = node["bone"]
                walk(node["children"], group.get("name", bone), _frame(chain, group.get("origin"), group.get("rotation")))

    walk(project["tree"], None, ())
    if not project["tree"]:
        # A project without an outliner: every cube sits at the root.
        for cube in project["cubes"]:
            add(cube, None, ())
    return boxes


def _geo_boxes(data: dict) -> list[dict]:
    geometries = data.get("minecraft:geometry")
    if not isinstance(geometries, list) or not geometries:
        raise ValueError("Not a Bedrock/GeckoLib geometry file: no minecraft:geometry list")
    bones = {bone["name"]: bone for bone in geometries[0].get("bones", [])}
    chains: dict[str, tuple] = {}

    def chain_of(name, seen=()):
        if name in chains:
            return chains[name]
        if name in seen:
            raise ValueError(f"Bone parent cycle at {name!r}")
        bone = bones[name]
        parent = bone.get("parent")
        base = chain_of(parent, seen + (name,)) if parent in bones else ()
        chains[name] = _frame(base, bone.get("pivot"), bone.get("rotation"))
        return chains[name]

    boxes = []
    for name, bone in bones.items():
        for index, cube in enumerate(bone.get("cubes", [])):
            # Bedrock stores x mirrored ([-x1, y0, z0]); flip it back so face names match Blockbench.
            origin, size = cube["origin"], cube["size"]
            low = [-(origin[0] + size[0]), origin[1], origin[2]]
            high = [-origin[0], origin[1] + size[1], origin[2] + size[2]]
            pivot = cube.get("pivot")
            rotation = cube.get("rotation")
            if pivot is not None:
                pivot = [-pivot[0], pivot[1], pivot[2]]
            if rotation is not None:
                rotation = [-rotation[0], -rotation[1], rotation[2]]
            uv = cube.get("uv")
            faces = frozenset(uv) & ALL_FACES if isinstance(uv, dict) else ALL_FACES
            boxes.append(_box(f"{name}#{index}", name, _frame(chain_of(name), pivot, rotation),
                              [min(a, b) for a, b in zip(low, high)], [max(a, b) for a, b in zip(low, high)],
                              float(cube.get("inflate", 0)), faces))
    return boxes


def _block_boxes(data: dict) -> list[dict]:
    boxes = []
    for index, element in enumerate(data.get("elements", [])):
        rotation = element.get("rotation")
        frame = ()
        if rotation and float(rotation.get("angle", 0)):
            frame = ((tuple(rotation.get("origin", (8, 8, 8))), (rotation.get("axis"), float(rotation["angle"]))),)
        low, high = element["from"], element["to"]
        boxes.append(_box(element.get("name", f"element#{index}"), None, frame, [min(a, b) for a, b in zip(low, high)],
                          [max(a, b) for a, b in zip(low, high)], 0.0, frozenset(element.get("faces", {})) & ALL_FACES))
    return boxes


def load_boxes(path: Path) -> tuple[str, list[dict]]:
    path = Path(path)
    if path.stat().st_size > MAX_FILE:
        raise ValueError("Model file exceeds 64 MiB")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Model file is not a JSON object")
    if "minecraft:geometry" in data:
        return "geo", _geo_boxes(data)
    if "outliner" in data or "meta" in data:
        return "bbmodel", _bbmodel_boxes(data)
    if "elements" in data:
        return "block", _block_boxes(data)
    if "parent" in data:
        raise _Elementless(f"block/item model without elements (parent {data['parent']!r}): nothing to compare")
    raise ValueError("Unknown model format: expected .bbmodel, .geo.json or a block model with elements")


def _hidden(plane: float, axis: int, sign: int, rect: list[tuple[float, float]], others: list[dict], eps: float) -> bool:
    """True when another cube fills the space just outside the overlap rectangle (it contains or touches the face)."""
    sides = [b for b in range(3) if b != axis]
    for box in others:
        if sign > 0 and not (box["min"][axis] <= plane + eps and box["max"][axis] > plane + eps):
            continue
        if sign < 0 and not (box["max"][axis] >= plane - eps and box["min"][axis] < plane - eps):
            continue
        if all(box["min"][b] <= low + eps and high <= box["max"][b] + eps for b, (low, high) in zip(sides, rect)):
            return True
    return False


def _mesh_quads(path: Path) -> int:
    """Quads in the file's poly_mesh lists; a layout GeckoLib cannot read is an error."""
    from .geckopose import mesh_quads
    total = 0
    for geometry in json.loads(path.read_text(encoding="utf-8-sig")).get("minecraft:geometry") or []:
        for bone in geometry.get("bones", []):
            if bone.get("poly_mesh"):
                total += len(mesh_quads(bone["poly_mesh"], 1, 1))
    return total


def check_model(path: Path, eps: float = 0.01) -> dict:
    """Report same-facing coplanar overlapping faces (z-fighting) in a model file.

    An elementless block/item model (only a parent) is reported as skipped with an
    empty finding list: it has no boxes to compare, which is not a failure. Naming
    it directly or finding it while walking a folder gives the same answer.
    """
    if not 0 < eps <= 1:
        raise ValueError("--eps must be between 0 and 1 pixel")
    try:
        kind, boxes = load_boxes(path)
    except _Elementless as skipped:
        return {"file": str(path), "format": "block", "cubes": 0, "frames": 0, "eps": eps,
                "z_fighting": [], "status": "skipped", "reason": str(skipped)}
    quads = _mesh_quads(path) if kind == "geo" else 0
    if kind == "bbmodel":
        quads = sum(len(element.get("faces") or {}) for element in json.loads(path.read_text(encoding="utf-8-sig")).get("elements", [])
                    if element.get("type") == "mesh")
    frames: dict[tuple, list[dict]] = {}
    for box in boxes:
        frames.setdefault(box["frame"], []).append(box)
    findings = []
    # Both sides of a zero-thickness cube: entity render types do not cull, so the two faces flicker against each other.
    doubled = [] if kind == "block" else [
        {"cube": box["name"], "bone": box["bone"], "faces": list(pair)} for box in boxes for axis, pair in enumerate(
            ((NAMES[(0, -1)], NAMES[(0, 1)]), (NAMES[(1, -1)], NAMES[(1, 1)]), (NAMES[(2, -1)], NAMES[(2, 1)])))
        if box["max"][axis] - box["min"][axis] < 1e-6 and set(pair) <= set(box["faces"])]
    for members in frames.values():
        for axis in range(3):
            sides = [b for b in range(3) if b != axis]
            for sign in (1, -1):
                face = NAMES[(axis, sign)]
                planes = sorted(((box["max"][axis] if sign > 0 else box["min"][axis]), index)
                                for index, box in enumerate(members) if face in box["faces"])
                for position, (plane, first) in enumerate(planes):
                    for other_plane, second in planes[position + 1:]:
                        if other_plane - plane > eps:
                            break
                        a, b = members[first], members[second]
                        rect = [(max(a["min"][s], b["min"][s]), min(a["max"][s], b["max"][s])) for s in sides]
                        if any(high - low <= 1e-3 for low, high in rect):
                            continue
                        rest = [box for index, box in enumerate(members) if index not in (first, second)]
                        if _hidden((plane + other_plane) / 2, axis, sign, rect, rest, eps):
                            continue
                        findings.append({"cubes": [a["name"], b["name"]], "bones": [a["bone"], b["bone"]], "face": face,
                                         "plane": round(plane, 4), "gap": round(other_plane - plane, 4),
                                         "overlap": [round(high - low, 4) for low, high in rect]})
    return {"file": str(path), "format": kind, "cubes": len(boxes), "frames": len(frames), "eps": eps,
            "z_fighting": findings, "status": "z_fighting" if findings else "clean",
            **({"double_sided_planes": len(doubled), "double_sided_examples": doubled[:5],
                "double_sided_note": "zero-thickness cubes with both faces: they flicker in game under a no-cull render type; "
                                     "delete one face of each"} if doubled else {}),
            **({"mesh_quads": quads} if quads else {}),
            "note": ("Meshes are not compared: the asset pipeline's model step reports quads lying on a cube face. " if quads else "") +
                    "Cubes are compared within one rigid frame (same rotations about the same pivots) at the rest pose; "
                    "posed frames and cubes in different frames are not checked. Every cube counts as opaque, so an overlap "
                    "covered by another cube is skipped."}


SKIP_DIRS = {"build", "run", "bin", "out", ".gradle", ".git", "node_modules"}


def _model_files(folder: Path) -> list[Path]:
    """Model files under a folder: every .bbmodel and .geo.json, plus .json under a models/ or geo/ folder. Build
    output and run folders (copies of the sources) are skipped, so a built project does not report each model twice."""
    found = []
    for path in folder.rglob("*"):
        if not path.is_file() or SKIP_DIRS & set(path.relative_to(folder).parts[:-1]):
            continue
        if path.suffix == ".bbmodel" or path.name.endswith(".geo.json"):
            found.append(path)
        elif path.suffix == ".json" and {"models", "geo"} & set(path.relative_to(folder).parts[:-1]):
            found.append(path)
    return sorted(found)


def check_path(path: Path, eps: float = 0.01) -> dict:
    """model-check a file, or every model under a folder (``model-check .`` beside audio-check/texture-check).

    A folder result carries the per-file results, the elementless models it skipped (with the reason) and any
    file it could not read as a problem: one unreadable model never hides the rest, and the overall status is
    "error" while a problem stands. ``z_fighting`` is the total finding count; ``findings`` flattens them.
    """
    path = Path(path)
    if not path.is_dir():
        return check_model(path, eps)
    candidates = _model_files(path)
    if not candidates:
        raise ValueError(f"No model files under {path}: expected .bbmodel, .geo.json or models under models/ or geo/")
    results, skipped, problems, findings = [], [], [], []
    for candidate in candidates:
        try:
            result = check_model(candidate, eps)
        except Exception as error:   # one malformed model must not hide the rest of the folder
            problems.append({"file": str(candidate), "error": str(error)})
            continue
        if result["status"] == "skipped":
            skipped.append({"file": result["file"], "reason": result["reason"]})
            continue
        results.append(result)
        findings.extend({**finding, "file": result["file"]} for finding in result["z_fighting"])
    status = "error" if problems else "z_fighting" if findings else "clean"
    return {"file": str(path), "format": "folder", "eps": eps, "models": len(results), "results": results,
            "skipped": skipped,
            "problems": problems, "cubes": sum(result["cubes"] for result in results),
            "z_fighting": len(findings), "findings": findings, "status": status,
            "note": "Folder check over .bbmodel/.geo.json files and .json under models/ or geo/; elementless "
                    "block/item models are skipped, not failed. Per-file notes are in models."}
