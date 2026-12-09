"""Model: mob/model.py parts -> voxel cubes -> GeckoLib geometry, plus build/model_faces.json (the UV map the
painter reads) and build/model_report.json. `model --validate` checks the cube budget, UV bounds, that every
listed bone carries geometry, clashes between rotation frames (which model-check cannot see), runs the optional
mob/model.py validate_extra() and the toolkit's independent model-check (z-fighting must be zero). Before UVs are
assigned, dezfight() inflates the smaller cube of any same-frame coplanar overlapping pair by 0.03 px, so authored
boxes that share a plane come out clean instead of failing the check.

Oriented parts: `Part(..., frame=Frame(pivot, rotation))` or `frame=Frame.along(a, b, axis)`. Everything the part is
authored with (shape, normal_shape, lo/hi, hide face names) is in its own unrotated local frame; GeckoLib turns its
cubes about the pivot. The frame is static rest geometry inside the bone: GeckoLib applies bone rest rotation and
animation on top of it (model point = bone transform . frame . local point). With `local=True` (a bone with a rest
rotation) the frame is relative to the bone's unrotated frame, like the rest of that part. A framed part on a bone
whose chain has a rest rotation must set local=True; anything else would be authored in one frame and drawn in
another, so build() refuses it."""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import paths, rigtools
from .sdf import Shape
from .voxel import FACES, Frame, Placer, assign_uv, box_part, dezfight, voxel_blob  # noqa: F401  (Frame re-exported for mob/model.py)


@dataclass
class Part:
    name: str
    bone: str
    kind: str                       # "blob" (implicit shape) | "box" (lo, hi)
    mat: str                        # material name in mob/paint.py
    shape: Shape | None = None
    lo: tuple = ()
    hi: tuple = ()
    cell: float = 1.0
    tpp: float = 2
    normal_shape: Shape | None = None   # a smoother shape to shade from (e.g. the union the part belongs to)
    hide: tuple = ()                # faces never shown (plate backs)
    geo: str = ""                   # "" = the main geometry; any other name builds <mob>_<geo>.geo.json with the same bones
    local: bool = False             # authored in its bone's unrotated frame (a bone with a rest rotation): no AO, not in the body union
    frame: Frame | None = None      # oriented part: authored in this local frame, cubes emitted with its pivot + rotation


def load_parts() -> list[Part]:
    from mob import model as M
    return M.parts()


def _turned_bones() -> set:
    """Bones whose chain (the bone or any ancestor) has a rest rotation."""
    bones = rigtools.manifest()["bones"]
    parent = {b["name"]: b["parent"] for b in bones}
    own = {b["name"] for b in bones if any(abs(v) > 1e-6 for v in (b.get("rotation") or [0, 0, 0]))}
    out = set()
    for name in parent:
        n = name
        while n:
            if n in own:
                out.add(name)
                break
            n = parent.get(n)
    return out


def check_part(p: Part, turned: set) -> None:
    if p.frame is None:
        return
    if not isinstance(p.frame, Frame):
        raise ValueError(f"part {p.name}: frame must be a lib.voxel.Frame (Frame(pivot, rotation) or Frame.along(a, b))")
    if p.kind not in ("blob", "box"):
        raise ValueError(f"part {p.name}: kind {p.kind!r} cannot carry a frame")
    if p.bone in turned and not p.local:
        raise ValueError(f"part {p.name}: bone {p.bone} (or a parent) has a rest rotation, so a framed part on it must set "
                         "local=True; its frame is then relative to the bone's unrotated frame")


def build(geo: str = ""):
    parts = [p for p in load_parts() if p.geo == geo]
    turned = _turned_bones() if any(p.frame is not None for p in parts) else set()
    placer = Placer()
    cubes, report = [], []
    for p in parts:
        check_part(p, turned)
        if p.kind == "blob":
            if p.frame is None:
                cs, clashes, off = voxel_blob(placer, p.name, p.shape, p.cell, p.bone, p.tpp, p.mat, hide_faces=p.hide)
            else:
                cs, clashes, off = voxel_blob(placer, p.name, p.shape, p.cell, p.bone, p.tpp, p.mat, hide_faces=p.hide, frame=p.frame)
        else:
            faces = [f for f in FACES if f not in p.hide]
            if p.frame is None:
                cs, clashes = box_part(placer, p.name, p.lo, p.hi, p.bone, p.tpp, p.mat, faces=faces)
            else:
                cs, clashes = box_part(placer, p.name, p.lo, p.hi, p.bone, p.tpp, p.mat, faces=faces, frame=p.frame)
            off = 0.0
        cubes += cs
        row = {"part": p.name, "bone": p.bone, "cubes": len(cs), "clashes": clashes, "offset": round(off, 3)}
        # extra keys only where frames are involved, so reports of unframed models stay as they were
        if p.frame is not None:
            row["frame"] = {"pivot": list(p.frame.pivot), "rotation": list(p.frame.rotation),
                            "rotated_cubes": sum(1 for c in cs if c.frame is not None)}
        if p.frame is not None or placer.last_framed:
            row["frame_clashes"] = placer.last_framed
        report.append(row)
    # Authored boxes can share a plane inside one frame (voxel blobs already avoid this by offset):
    # grow the smaller cube of each clashing pair by 0.03 px of inflate instead of failing model-check.
    inflated = dezfight(cubes)
    if inflated:
        report.append({"part": "(dezfight)", "bone": "", "cubes": inflated, "clashes": 0, "offset": 0.0})
    W, H = assign_uv(cubes)
    return parts, cubes, W, H, report


def geo_name(geo: str = "") -> str:
    return paths.MOB + (f"_{geo}" if geo else "")


def _cube_json(c) -> dict:
    e = {"origin": [round(-c.hi[0], 4) + 0.0, c.lo[1], c.lo[2]], "size": [round(c.hi[i] - c.lo[i], 4) for i in range(3)]}
    if c.inflate:
        e["inflate"] = round(c.inflate, 4)
    if c.frame is not None:
        # Bedrock layout, the same as bones: pivot [-x, y, z], rotation [-rx, -ry, rz] (see voxel.Frame)
        px, py, pz = c.frame.pivot
        rx, ry, rz = c.frame.rotation
        e["pivot"] = [-px + 0.0, py, pz]
        e["rotation"] = [-rx + 0.0, -ry + 0.0, rz + 0.0]
    e["uv"] = {f: {"uv": [u, v], "uv_size": [w, h]} for f, (u, v, w, h) in c.uv.items()}
    return e


def geo_json(cubes, W, H, geo: str = "") -> dict:
    from mob import model as M
    m = rigtools.manifest()
    by_bone = {}
    for c in cubes:
        by_bone.setdefault(c.bone, []).append(c)
    bones = []
    for b in m["bones"]:
        e = {"name": b["name"], "pivot": [-b["pivot"][0] + 0.0, b["pivot"][1], b["pivot"][2]]}
        if b["parent"]:
            e["parent"] = b["parent"]
        rt = b.get("rotation") or [0, 0, 0]
        if any(abs(v) > 1e-6 for v in rt):
            # rest rotation, Bedrock layout [-rx, -ry, rz]; the bone's cubes stay in its unrotated frame and GeckoLib
            # turns them about the pivot at load time
            e["rotation"] = [-rt[0] + 0.0, -rt[1] + 0.0, rt[2] + 0.0]
        own = by_bone.pop(b["name"], [])
        if own:
            # Bedrock layout: x mirrored (origin [-x1, y0, z0]); GeckoLib undoes it at load time
            e["cubes"] = [_cube_json(c) for c in own]
        bones.append(e)
    if by_bone:
        raise ValueError(f"cubes on bones missing from the rig: {sorted(by_bone)}")
    bw, bh, by = M.VISIBLE_BOUNDS
    return {"format_version": "1.12.0", "minecraft:geometry": [{
        "description": {"identifier": f"geometry.{geo_name(geo)}", "texture_width": W, "texture_height": H,
                        "visible_bounds_width": bw, "visible_bounds_height": bh, "visible_bounds_offset": [0, by, 0]},
        "bones": bones}]}


def faces_json(cubes, W, H) -> dict:
    rows = []
    for c in cubes:
        row = {"name": c.name, "blob": c.blob, "bone": c.bone, "lo": c.lo, "hi": c.hi, "tpp": c.tpp, "mat": c.material, "uv": c.uv}
        if c.frame is not None:     # Blockbench values (not the Bedrock layout); lo/hi and face names are local to it
            row["pivot"], row["rotation"] = list(c.frame.pivot), list(c.frame.rotation)
        if c.inflate:               # dezfight growth: the Blockbench export carries it so a round trip stays z-fight free
            row["inflate"] = round(c.inflate, 4)
        rows.append(row)
    return {"texture": [W, H], "cubes": rows}


def cube_from_json(c: dict):
    """A Cube from one build/<geo>_faces.json row (frame restored)."""
    from .voxel import Cube
    frame = Frame(tuple(c["pivot"]), tuple(c["rotation"])) if "rotation" in c else None
    return Cube(c["name"], c["blob"], c["bone"], tuple(c["lo"]), tuple(c["hi"]), list(c["uv"]), c["tpp"], c["mat"], c["uv"], frame,
                c.get("inflate", 0.0))


def geos() -> list[str]:
    return sorted({p.geo for p in load_parts()})


def run(args) -> int:
    from . import bbedit
    total = 0
    for geo in geos():
        name = geo_name(geo)
        edit = bbedit.source(name)
        if edit is not None:
            # a Blockbench edit (bbimport) is this geometry's source: the generators in mob/model.py are not run for it
            paths.write_json(paths.GEO / f"{name}.geo.json", geo_json(edit["cubes"], edit["W"], edit["H"], geo), compact=True)
            paths.write_json(paths.BUILD / f"{name}_faces.json", bbedit.faces_rows(edit["cubes"], edit["W"], edit["H"]), compact=True)
            paths.write_json(paths.BUILD / f"{name}_report.json", [])
            total += len(edit["cubes"])
            print(f"model {name}: {len(edit['cubes'])} cubes from the Blockbench edit {edit['path'].relative_to(paths.PIPE)} "
                  "(mob/model.py not used; bbimport drop returns to it)")
            continue
        parts, cubes, W, H, report = build(geo)
        paths.write_json(paths.GEO / f"{name}.geo.json", geo_json(cubes, W, H, geo), compact=True)
        paths.write_json(paths.BUILD / f"{name}_faces.json", faces_json(cubes, W, H), compact=True)
        paths.write_json(paths.BUILD / f"{name}_report.json", report)
        faces = sum(len(c.faces) for c in cubes)
        clashes = sum(r["clashes"] for r in report)
        total += len(cubes)
        rotated = sum(1 for c in cubes if c.frame is not None)
        print(f"model {name}: {len(parts)} parts, {len(cubes)} cubes, {faces} of {len(cubes) * 6} faces kept, atlas {W}x{H}, "
              f"cross-blob clashes {clashes}" + (f", rotated cubes {rotated}" if rotated else ""))
        big = sorted(report, key=lambda r: -r["cubes"])[:6]
        print("  largest:", ", ".join(f"{r['part']}={r['cubes']}" for r in big))
    return 0


def validate(args) -> int:
    from mob import model as M
    errs = []
    for geo in geos():
        name = geo_name(geo)
        geo_path = paths.GEO / f"{name}.geo.json"
        data = json.loads(geo_path.read_text(encoding="utf-8"))["minecraft:geometry"][0]
        n = sum(len(b.get("cubes", [])) for b in data["bones"])
        if not geo:
            if n > M.CAP:
                errs.append(f"cube count {n} over the hard cap {M.CAP}")
            elif n > M.BUDGET:
                print(f"WARNING: cube count {n} over budget {M.BUDGET} (cap {M.CAP})")
            have = {b["name"] for b in data["bones"] if b.get("cubes")}
            for b in sorted(set(M.MUST_HAVE) - have):
                errs.append(f"bone {b} has no geometry")
            if hasattr(M, "validate_extra"):        # mob-specific geometry checks (the mob's own model module)
                errs += M.validate_extra()
        report_path = paths.BUILD / f"{name}_report.json"
        if report_path.is_file():
            # model-check compares cubes of one rotation frame only; clashes across frames are counted by the placer
            for r in json.loads(report_path.read_text(encoding="utf-8")):
                if r.get("frame_clashes"):
                    errs.append(f"{name} part {r['part']}: {r['frame_clashes']} coplanar face overlap(s) with a part of another "
                                "rotation frame (move or resize one; model-check cannot see these)")
        rotated = sum(1 for b in data["bones"] for c in b.get("cubes", []) if any(c.get("rotation") or ()))
        W, H = data["description"]["texture_width"], data["description"]["texture_height"]
        for b in data["bones"]:
            for c in b.get("cubes", []):
                for f, uv in c["uv"].items():
                    u, v = uv["uv"]
                    w, h = uv["uv_size"]
                    if u < 0 or v < 0 or u + w > W or v + h > H:
                        errs.append(f"{name} {b['name']}: {f} UV outside the texture")
        r = paths.forge("model-check", str(geo_path))
        try:
            mc = json.loads(r.stdout)
            zf = mc.get("z_fighting", [])
            print(f"model-check {geo_path.name}: status={mc.get('status')} z_fighting={len(zf)}")
            for z in zf[:6]:
                print("  ", z)
            if zf:
                errs.append(f"{geo_path.name}: {len(zf)} z-fighting pair(s)")
        except (json.JSONDecodeError, AttributeError):
            print((r.stdout or r.stderr or "")[-600:])
            errs.append(f"model-check {geo_path.name} did not run (exit {r.returncode})")
        print(f"model validate {name}: {n} cubes" + (f", {rotated} rotated" if rotated else ""))
    for e in errs[:20]:
        print("MODEL ERROR:", e)
    print(f"model validate: {len(errs)} error(s)")
    return 1 if errs else 0
