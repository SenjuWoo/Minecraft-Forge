"""`build_assets.py jointcheck [--validate]`: parts that come apart from the part they hang on, measured, not judged by eye.

posecheck finds parts driven into each other; this finds the opposite: a forearm that leaves its elbow in a clip, a tail
tip that floats behind the tail when its spring reaches its clamp. For every bone with cubes, the nearest bone above it
that also has cubes is its host (a torso beside its hips under one empty root: the earlier bone it touches most). A pair
that touches at rest must still touch
- on sampled frames of every clip, and
- with every spring at its clamp extremes (up, down, side, squash), whatever the clips do.
The gap is the exact separation of the two sets of posed boxes along their best separating axis (it never overstates a
gap), in model pixels: 16 px is one block at renderer scale 1. A pair that does not touch at rest is floating by design
and is not checked. mob/rig.py may set:
    JOINT_GAP = 0.5                                         # px a joint may open (default GAP)
    JOINT_FREE = {"halo", ("death", "head")}                # bones that may leave their host, or (clip, bone)

A spring's position clamp is a translation at the hinge, so it opens the joint by up to that many pixels: hinged parts
(tails, ears, hair, straps) want rotation only, clamps (deg, 0, 0..0.2). The report lists each spring's lever arm
beside the centre of its cubes, seen from the hinge: `r` should point there.
Report: build/<mob>/jointcheck.json. Open joints are printed; with --validate they fail the command.
"""
from __future__ import annotations


import numpy as np

from . import animtools as A
from . import paths, rigtools
from .covercheck import spring_cases

GAP = 0.5             # px
TOUCH = 0.05          # px between two parts that still count as touching at rest
FRAMES = 12           # sampled frames per clip
BLOCK = 4096          # box pairs per batch


def boxes(model, mats, bone):
    """Posed boxes of one bone: centres (n, 3) and half edges as columns (n, 3, 3), in model space."""
    centres, edges = [], []
    for (lo, hi, _), turn in zip(model.bones[bone]["cubes"], model.bones[bone]["cube_mats"]):
        M = mats[bone] if turn is None else mats[bone] @ turn
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        centres.append(M[:3, :3] @ ((lo + hi) / 2) + M[:3, 3])
        edges.append(M[:3, :3] * ((hi - lo) / 2))
    return np.array(centres).reshape(-1, 3), np.array(edges).reshape(-1, 3, 3)


def separation(ca, ea, cb, eb) -> np.ndarray:
    """Separation of box pairs (row by row): the largest gap over the 15 separating-axis candidates, 0 when they meet.
    Face normals are cross products of the edges, so sheared boxes (a scaled bone over a turned cube) are exact too."""
    a, b = np.swapaxes(ea, 1, 2), np.swapaxes(eb, 1, 2)          # (n, 3 edges, xyz)
    faces = [np.cross(e[:, i], e[:, j]) for e in (a, b) for i, j in ((0, 1), (1, 2), (2, 0))]
    axes = np.stack(faces + [np.cross(a[:, i], b[:, j]) for i in range(3) for j in range(3)], axis=1)
    length = np.linalg.norm(axes, axis=2, keepdims=True)
    axes = np.divide(axes, length, out=np.zeros_like(axes), where=length > 1e-9)
    reach = np.abs(np.einsum("nkx,nex->nke", axes, a)).sum(2) + np.abs(np.einsum("nkx,nex->nke", axes, b)).sum(2)
    apart = np.abs(np.einsum("nkx,nx->nk", axes, cb - ca)) - reach
    return np.maximum(apart.max(axis=1), 0.0)


def gap(first, second, pairs=None):
    """(smallest separation, its pair) between two box sets; `pairs` limits it to these index pairs."""
    (ca, ea), (cb, eb) = first, second
    if pairs is None:
        pairs = np.stack(np.meshgrid(np.arange(len(ca)), np.arange(len(cb)), indexing="ij"), -1).reshape(-1, 2)
    best, where = np.inf, None
    for start in range(0, len(pairs), BLOCK):
        i, j = pairs[start:start + BLOCK].T
        found = separation(ca[i], ea[i], cb[j], eb[j])
        k = int(found.argmin())
        if found[k] < best:
            best, where = float(found[k]), (int(i[k]), int(j[k]))
        if best == 0.0:
            break
    return best, where


def hosts(model) -> dict:
    """{bone with cubes: its candidate hosts}: the nearest bone above it that has cubes, else every earlier such bone."""
    out, seen = {}, []
    for name in model.order:
        if not model.bones[name]["cubes"]:
            continue
        above = model.bones[name]["parent"]
        while above and not model.bones[above]["cubes"]:
            above = model.bones[above]["parent"]
        out[name] = [above] if above else list(seen)
        seen.append(name)
    return out


def joints(model) -> dict:
    """{bone: (host, index pairs that touch at rest)} for every pair in contact at rest."""
    mats, out = model.matrices({}), {}
    for bone, candidates in hosts(model).items():
        for host in candidates:
            a, b = boxes(model, mats, bone), boxes(model, mats, host)
            pairs = np.stack(np.meshgrid(np.arange(len(a[0])), np.arange(len(b[0])), indexing="ij"), -1).reshape(-1, 2)
            apart = np.concatenate([separation(a[0][i], a[1][i], b[0][j], b[1][j])
                                    for i, j in (pairs[s:s + BLOCK].T for s in range(0, len(pairs), BLOCK))])
            touching = pairs[apart <= TOUCH]
            if len(touching) > (len(out[bone][1]) if bone in out else 0):
                out[bone] = (host, touching)
    return out


def open_joints(model, pairs, pose, limit) -> dict:
    """{bone: gap px} of the joints that open by more than `limit` in this pose."""
    mats, out = model.matrices(pose), {}
    for bone, (host, touching) in pairs.items():
        a, b = boxes(model, mats, bone), boxes(model, mats, host)
        if gap(a, b, touching)[0] <= limit:      # the contacts of the rest pose still hold: the usual case, and cheap
            continue
        apart = gap(a, b)[0]
        if apart > limit:
            out[bone] = apart
    return out


def levers(model, springs) -> dict:
    """Each spring's lever arm r next to the volume centre of its cubes (its children's too), both from the hinge."""
    mats, out = model.matrices({}), {}
    for s in springs:
        parts = [boxes(model, mats, b) for b in model.descendants([s["bone"]]) if model.bones[b]["cubes"]]
        if not parts:
            continue
        centres = np.concatenate([p[0] for p in parts])
        volume = np.abs(np.linalg.det(np.concatenate([p[1] for p in parts])))
        centre = (centres * volume[:, None]).sum(0) / max(volume.sum(), 1e-9) - np.asarray(model.bones[s["bone"]]["pivot"], float)
        out[s["bone"]] = {"r": s["r"], "centre_of_cubes": [round(float(v), 2) for v in centre]}
    return out


def run(args) -> int:
    strict = bool(getattr(args, "validate", False))
    limit = float(getattr(rigtools.R, "JOINT_GAP", GAP))
    free = set(getattr(rigtools.R, "JOINT_FREE", ()))
    manifest, model = rigtools.manifest(), A.model()
    pairs = {bone: row for bone, row in joints(model).items() if bone not in free}
    jobs = [("springs: " + name, [0.0], [pose]) for name, pose in spring_cases(manifest["springs"], manifest.get("follows", [])).items()
            if name != "rest" and manifest["springs"]]
    for c in A.load_clips().values():
        times, sampled = A.sample(c)
        ks = np.unique(np.linspace(0, len(sampled) - 1, FRAMES).astype(int))
        jobs.append((c.name, [times[k] for k in ks], [A.as_tuples(sampled[k]) for k in ks]))
    worst = {}
    for name, times, poses in jobs:
        for t, pose in zip(times, poses):
            for bone, apart in open_joints(model, pairs, pose, limit).items():
                if (name, bone) not in free and apart > worst.get((name, bone), (0.0, 0.0))[0]:
                    worst[(name, bone)] = (apart, float(t))
    clamps = {s["bone"]: s["clamp_pos_px"] for s in manifest["springs"]}
    rows = [{"clip": name, "bone": bone, "host": pairs[bone][0], "gap_px": round(apart, 2), "t": round(t, 2)}
            for (name, bone), (apart, t) in sorted(worst.items(), key=lambda row: -row[1][0])]
    out = paths.BUILD / "jointcheck.json"
    paths.write_json(out, {"mob": paths.MOB, "limit_px": limit, "joints": {b: h for b, (h, _) in pairs.items()}, "open": rows,
                           "levers": levers(model, manifest["springs"])})
    for row in rows[:40]:
        why = (f" (its position clamp is {clamps[row['bone']]} px: a hinged part wants 0)"
               if row["clip"].startswith("springs") and clamps.get(row["bone"]) else "")
        print(f"jointcheck {paths.MOB}: {row['clip']} t={row['t']}: {row['bone']} leaves {row['host']} by {row['gap_px']:.2f} px{why}")
    print(f"jointcheck {paths.MOB}: {len(pairs)} joints, {len(jobs)} clips and spring extremes, {len(rows)} open by more than "
          f"{limit} px; report {out}")
    return 1 if (strict and rows) else 0
