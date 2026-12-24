"""Model: mob/model.py parts -> voxel cubes -> GeckoLib geometry, plus build/model_faces.json (the UV map the
painter reads) and build/model_report.json. `model --validate` checks UV bounds, an optional cube budget, that every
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
from .voxel import FACES, Frame, Placer, assign_uv, box_part, dezfight, rest_chains, separate_frames, voxel_blob  # noqa: F401  (Frame re-exported for mob/model.py)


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
    normal_shape: Shape | None = None   # a smoother shape to shade from (e.g. the union the part belongs to); on a box: model space
    hide: tuple = ()                # faces never shown (plate backs)
    geo: str = ""                   # "" = the main geometry; any other name builds <mob>_<geo>.geo.json with the same bones
    local: bool = False             # authored in its bone's unrotated frame (a bone with a rest rotation): no AO, not in the body union
    frame: Frame | None = None      # oriented part: authored in this local frame, cubes emitted with its pivot + rotation
    round: float = 0.0              # boxes: shade the faces as if the box were rounded (0..1) and give it contact shadows
    trim: tuple = ()                # plates: (outline in local x/y, margin px); texels of the north/south faces outside it are cut out


def quad_plate(name, bone, mat, tl, tr, bl, br, thick=0.4, tpp=4, hide=("south",)) -> Part:
    """A box plate whose back face spans the quad tl-tr (top edge) / bl-br (bottom edge), four model-space points on
    a surface: leaned about x by the quad's vertical drop along its facing, turned about y by its top edge. Front is
    -Z (the plate's north face shows; its south face lies on the surface and is hidden)."""
    import math
    import numpy as np
    tl, tr, bl, br = (np.asarray(v, float) for v in (tl, tr, bl, br))
    tm, bm = (tl + tr) / 2, (bl + br) / 2
    e = (tr - tl) + (br - bl)
    yaw = math.atan2(-e[2], e[0])
    d = bm - tm
    fwd = np.array([-math.sin(yaw), 0.0, -math.cos(yaw)])
    lean = math.atan2(float(d @ fwd), -float(d[1]))
    length = math.hypot(float(d @ fwd), float(d[1]))
    hw = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)) / 2 + 0.06
    px, py, pz = (float(v) for v in tm)
    return Part(name, bone, "box", mat, lo=(px - hw, py - length, pz - thick), hi=(px + hw, py, pz), tpp=tpp,
                frame=Frame((px, py, pz), (math.degrees(lean), math.degrees(yaw), 0.0)), hide=tuple(hide))


def _surface_z(shape, x, y, z_front, z_back, gap):
    """z where a ray from z_front toward z_back first reaches the level set shape = gap, or None."""
    import numpy as np
    zs = np.linspace(z_front, z_back, 600)
    d = shape(np.full_like(zs, x), np.full_like(zs, y), zs) - gap
    hit = np.nonzero(d <= 0)[0]
    if not len(hit):
        return None
    i = hit[0]
    if i == 0:
        return float(zs[0])
    return float(zs[i - 1] + (zs[i] - zs[i - 1]) * d[i - 1] / (d[i - 1] - d[i]))


def _same_plane(tl, tr, ml, mr, bl, br, tol):
    import numpy as np
    tl, tr, ml, mr, bl, br = (np.asarray(v, float) for v in (tl, tr, ml, mr, bl, br))
    n = np.cross(tr - tl, ml - tl)
    if np.linalg.norm(n) < 1e-9:
        return False
    n /= np.linalg.norm(n)
    return all(abs(float((q - tl) @ n)) < tol for q in (mr, bl, br))


def surface_plates(name, bone, mat, shape, bands, half_width, cols=(-1.0, -0.5, 0.0, 0.5, 1.0), z_range=(-16.0, 2.0),
                   gap=0.3, thick=0.4, tpp=4, merge_tol=0.06) -> list[Part]:
    """Flat plates laid over the front of a shape, following it.

    bands: y values from top to bottom; half_width(y) -> half width of the cover at that height; cols: column
    fractions of that width (-1 left edge .. 1 right edge); z_range: (front, back) of the ray search (front is -Z).
    Each grid point sits on the surface offset by `gap`, held at the outermost reachable x where a column hangs past
    the shape's side and never tucked behind the cloth above it. One quad_plate per cell; consecutive rows that lie
    in one plane (within merge_tol px) merge into one plate, so a flat hang has no coplanar seams; the interior
    up/down faces of stacked rows are hidden.
    Mirrors nothing: cols spans both sides."""
    grid = {}
    for i, y in enumerate(bands):
        above = [b for b in bands if b > y]
        w = half_width(y)
        for c in cols:
            x = c * w
            xx = x
            z = _surface_z(shape, xx, y, *z_range, gap)
            while z is None and abs(xx) > 0:
                xx = 0.0 if abs(xx) <= 0.2 else xx - 0.2 * (1 if xx > 0 else -1)
                z = _surface_z(shape, xx, y, *z_range, gap)
            if z is None:
                raise ValueError(f"surface_plates {name}: no surface at y={y} along the ray {z_range} (widen z_range)")
            for ya in above:                  # hang: never behind the cloth higher up the same column
                za = _surface_z(shape, xx, ya, *z_range, gap)
                if za is not None:
                    z = min(z, za)
            grid[i, c] = (x, y, z)
    parts, rows = [], len(bands) - 1
    for j in range(len(cols) - 1):
        a, b = cols[j], cols[j + 1]
        i = 0
        while i < rows:
            k = i + 1
            while k < rows and _same_plane(grid[i, a], grid[i, b], grid[k, a], grid[k, b], grid[k + 1, a], grid[k + 1, b], merge_tol):
                k += 1
            hide = ("south", "up" if i else None, "down" if k < rows else None)
            # the visible top and hem edges of neighbouring columns overlap sideways (0.06 px each) and turning about y
            # keeps them level: stagger them 0.03 px per column so no two share a plane across frames
            lift = 0.03 * j
            tl, tr = grid[i, a], grid[i, b]
            bl, br = grid[k, a], grid[k, b]
            if i == 0:
                tl, tr = (tl[0], tl[1] + lift, tl[2]), (tr[0], tr[1] + lift, tr[2])
            if k == rows:
                bl, br = (bl[0], bl[1] - lift, bl[2]), (br[0], br[1] - lift, br[2])
            parts.append(quad_plate(f"{name}_r{i}_c{j}", bone, mat, tl, tr, bl, br,
                                    thick=thick, tpp=tpp, hide=tuple(h for h in hide if h)))
            i = k
    return parts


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


FLAT_PAIRS = (("west", "east"), ("down", "up"), ("north", "south"))


def one_side(p: Part, faces: list) -> list:
    """A box of zero thickness shows both sides from one face (the renderer does not cull): two faces in the same place
    flicker in hatched stripes in game. Keeps the face that looks away from the model's axis, or up."""
    from .voxel import NORMALS
    for axis, pair in enumerate(FLAT_PAIRS):
        if p.hi[axis] - p.lo[axis] > 1e-6 or not set(pair) <= set(faces):
            continue
        centre = [(a + b) / 2 for a, b in zip(p.lo, p.hi)]
        normal = tuple(float(v) for v in NORMALS[pair[1]])
        if p.frame is not None:
            centre, normal = p.frame.to_world(centre), p.frame.vec_to_world(normal)
        reach = (centre[0] ** 2 + centre[2] ** 2) ** 0.5 or 1.0
        outward = (normal[0] * centre[0] + normal[2] * centre[2]) / reach + 0.5 * normal[1]
        drop = pair[0] if outward >= -1e-6 else pair[1]
        faces = [f for f in faces if f != drop]
    return faces


def model_bounds(cubes, bones) -> dict:
    """The rest pose's reach in blocks around the feet: radius (any yaw), bottom, top. The kit's entity uses it for culling."""
    from .voxel import CORNERS
    by, chains = {b["name"]: b for b in bones}, {}
    for b in bones:
        chain, n = [], b["name"]
        while n:
            if any(by[n].get("rotation") or ()):
                chain.append(Frame(tuple(by[n]["pivot"]), tuple(by[n]["rotation"])))
            n = by[n].get("parent")
        chains[b["name"]] = chain
    radius, low, high = 0.0, 0.0, 0.0
    for c in cubes:
        for corner in CORNERS:
            q = tuple(c.hi[i] if corner[i] else c.lo[i] for i in range(3))
            for frame in ([c.frame] if c.frame is not None else []) + chains.get(c.bone, []):
                q = frame.to_world(q)
            radius, low, high = max(radius, (q[0] ** 2 + q[2] ** 2) ** 0.5), min(low, q[1]), max(high, q[1])
    return {"radius": round(float(radius) / 16, 2), "bottom": round(float(low) / 16, 2), "top": round(float(high) / 16, 2)}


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
            faces = one_side(p, [f for f in FACES if f not in p.hide])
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
    inflated = dezfight(cubes, bone_chains=rest_chains(rigtools.manifest()["bones"]))
    # Boxes of different rotation frames can share a plane too (a turn about x keeps the side faces world-aligned).
    if any(r.get("frame_clashes") for r in report):
        grown, left = separate_frames(cubes)
        inflated += grown
        for row in report:
            if "frame_clashes" in row:
                row["frame_clashes"] = left.get(row["part"], 0)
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
    total, everything = 0, []
    for geo in geos():
        name = geo_name(geo)
        edit = bbedit.source(name)
        if edit is not None:
            # a Blockbench edit (bbimport) is this geometry's source: the generators in mob/model.py are not run for it
            paths.write_json(paths.GEO / f"{name}.geo.json", geo_json(edit["cubes"], edit["W"], edit["H"], geo), compact=True)
            paths.write_json(paths.BUILD / f"{name}_faces.json", bbedit.faces_rows(edit["cubes"], edit["W"], edit["H"]), compact=True)
            paths.write_json(paths.BUILD / f"{name}_report.json", [])
            total += len(edit["cubes"])
            everything += edit["cubes"]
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
        everything += cubes
        rotated = sum(1 for c in cubes if c.frame is not None)
        print(f"model {name}: {len(parts)} parts, {len(cubes)} cubes, {faces} of {len(cubes) * 6} faces kept, atlas {W}x{H}, "
              f"overlapping planes moved apart {sum(r['cubes'] for r in report if r['part'] == '(dezfight)')}, cross-blob clashes {clashes}" + (f", rotated cubes {rotated}" if rotated else ""))
        big = sorted(report, key=lambda r: -r["cubes"])[:6]
        print("  largest:", ", ".join(f"{r['part']}={r['cubes']}" for r in big))
    rigtools.write_bounds(model_bounds(everything, rigtools.manifest()["bones"]))
    return 0


PLATE_THICKNESS = 0.5     # a cube thinner than this on one axis is a plate (eyes, mouths, decals); 0.5 px voxels and loft plates are not


def pierced_plates(bones: list, swap_groups: dict, joints=()) -> list[str]:
    """Plates (unrotated cubes under 0.5 px thick) that another bone's cube passes through: an eye plate with the snout's top
    cube inside it shows the snout through the eyes in game, and model-check (coplanar faces only) cannot see it.
    Swap-group siblings (eyes_open / eyes_closed) share their space on purpose and are skipped, and so are the bone pairs in
    joints (PLATE_JOINTS in mob/model.py): a thin part that starts inside its host by design."""
    meant = {frozenset(pair) for pair in joints}
    sibling = {m: set(group) for group in swap_groups.values() for m in group}
    flat = [(b["name"], c) for b in bones for c in b.get("cubes", []) if not any(c.get("rotation") or ())]
    out, seen = [], set()
    for plate_bone, plate in flat:
        if min(plate["size"]) >= PLATE_THICKNESS - 1e-4:
            continue
        plo = [o for o in plate["origin"]]
        phi = [o + s for o, s in zip(plate["origin"], plate["size"])]
        for bone, cube in flat:
            if bone == plate_bone or bone in sibling.get(plate_bone, ()) or frozenset((plate_bone, bone)) in meant:
                continue
            lo, hi = cube["origin"], [o + s for o, s in zip(cube["origin"], cube["size"])]
            depth = [min(phi[i], hi[i]) - max(plo[i], lo[i]) for i in range(3)]
            key = frozenset((id(plate), id(cube)))
            if min(depth) > 0.02 and key not in seen:
                seen.add(key)
                out.append(f"plate on {plate_bone} at {[round(v, 2) for v in plate['origin']]} is pierced by a cube of {bone} "
                           f"at {[round(v, 2) for v in cube['origin']]} (it shows through: move the plate in front of it; a thin part "
                           f"that starts inside its host on purpose: PLATE_JOINTS = [({plate_bone!r}, {bone!r})] in mob/model.py)")
    return out


def validate(args) -> int:
    from mob import model as M
    errs = []
    for geo in geos():
        name = geo_name(geo)
        geo_path = paths.GEO / f"{name}.geo.json"
        data = json.loads(geo_path.read_text(encoding="utf-8"))["minecraft:geometry"][0]
        n = sum(len(b.get("cubes", [])) for b in data["bones"])
        if not geo:
            budget, cap = getattr(M, "BUDGET", None), getattr(M, "CAP", None)
            if cap and n > cap:
                errs.append(f"cube count {n} over this mob's CAP {cap} (mob/model.py)")
            elif budget and n > budget:
                print(f"note: {n} cubes, over this mob's BUDGET {budget} (mob/model.py); the frame time in a client decides")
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
        swaps = rigtools.manifest().get("swap_groups", {})
        errs += [f"{name}: {e}" for e in pierced_plates(data["bones"], swaps, getattr(M, "PLATE_JOINTS", ()))]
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
