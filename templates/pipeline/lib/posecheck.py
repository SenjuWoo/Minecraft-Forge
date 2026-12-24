"""`build_assets.py posecheck [--validate]`: body parts driven into each other by the clips, frame by frame.

`model --validate` proves the rest pose has no z-fighting. Animation can still push one part into another: a hand
through the chest, a thigh through the other thigh, a held prop through a hip. This poses every cube of the built
geometry (and of any `<mob>_*.geo.json` overlay that shares the skeleton) on sampled frames of every clip and counts
the cube centres of one body group lying more than DEPTH px inside a cube of another group. The rest pose is its own
row and nothing is subtracted from it: a hand sunk into a thigh at rest stays sunk through every clip that keeps it
there, so a rest baseline would hide the clipping that is on screen longest. A mesh counts by spots about 2 px apart on
its surface, inside another group's cubes or closed mesh.

Groups are the subtrees hanging from the trunk: by default the root bones and their children are the trunk, so a
`root > body > arm_l > ...` rig gets the groups arm_l, leg_l, head... (a trailing `_phys` dropped). Every group meets
the trunk at its joint, so group-to-trunk contacts are allowed. mob/rig.py may set:
    POSE_TRUNK = {"root", "body", "chest"}                  # bones that make up the trunk
    POSE_JOINTS = [("leg_l", "leg_r")]                      # group pairs that touch by design (thighs together)
    POSE_CONTACTS = {("sit", "arm_l", "leg_l"): (4, "the hand rests on the knee")}   # clip-specific, with a limit
    POSE_OVERLAYS = ["sheer"]                               # overlay geometries to include (default: all)
    POSE_DEPTH, POSE_ALLOW, POSE_FRAMES                     # the constants below

Report: build/<mob>/posecheck.json. Pairs over ALLOW buried cubes are printed; with --validate they fail the command.
A rig that opens its bind pose a little (arms 10-15 degrees off the body) usually clears most rest findings at once.
"""
from __future__ import annotations


import numpy as np

from . import animtools as A
from . import mesh, paths, rigtools

DEPTH = 0.75          # px a cube centre must be inside another group's cube to count as buried
ALLOW = 2             # buried cubes per pair per frame tolerated (a palm pressed flat squashes a little)
FRAMES = 12           # sampled frames per clip


def _setting(name, default):
    return getattr(rigtools.R, name, default)


def grouping(bones, trunk=None) -> dict:
    """{bone: group name}: the trunk bones map to "trunk", every other bone to the top bone of its subtree."""
    parent = {name: p for name, p, *_ in bones}
    if trunk is None:
        roots = {name for name, p, *_ in bones if p is None}
        trunk = roots | {name for name, p, *_ in bones if p in roots}
    out = {}
    for name in parent:
        top = name
        while top not in trunk and parent.get(top) is not None and parent[top] not in trunk:
            top = parent[top]
        out[name] = "trunk" if top in trunk else (top[:-5] if top.endswith("_phys") else top)
    return out


def _cubes(model, mats, hidden, group_of):
    """Posed cubes: inverse matrices (n,4,4), local lo/hi (n,3), centres in model space (n,3), group names (n,)."""
    inv, lo, hi, cen, grp = [], [], [], [], []
    hid = model.hidden_closure(hidden)
    for name in model.order:
        if name in hid or name not in group_of:
            continue
        for (l, h, _), C in zip(model.bones[name]["cubes"], model.bones[name]["cube_mats"]):
            M = mats[name] if C is None else mats[name] @ C
            inv.append(np.linalg.inv(M))
            lo.append(l)
            hi.append(h)
            c = (np.asarray(l, float) + np.asarray(h, float)) / 2.0
            cen.append((M @ np.append(c, 1.0))[:3])
            grp.append(group_of[name])
    if not inv:
        return np.zeros((0, 4, 4)), np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3)), np.array([], dtype=object)
    return np.array(inv), np.array(lo, float), np.array(hi, float), np.array(cen), np.array(grp, dtype=object)


def buried(inv, lo, hi, cen, grp, depth=DEPTH) -> dict:
    """(penetrating group, host group) -> number of cube centres more than `depth` px inside a host cube."""
    out = {}
    if len(cen) == 0:
        return out
    hosts = np.nonzero((hi - lo).min(axis=1) > 2 * depth)[0]      # a host thinner than twice the depth buries nothing
    P = np.concatenate([cen, np.ones((len(cen), 1))], axis=1)
    for start in range(0, len(hosts), 256):
        h = hosts[start:start + 256]
        loc = np.einsum("hij,nj->hni", inv[h], P)[..., :3]
        inside = np.all((loc > lo[h, None, :] + depth) & (loc < hi[h, None, :] - depth), axis=2)
        inside &= grp[h][:, None] != grp[None, :]
        for host, point in zip(*np.nonzero(inside)):
            out.setdefault((grp[point], grp[h[host]]), set()).add(int(point))
    return {k: len(v) for k, v in out.items()}


def buried_spots(model, mats, hidden, group_of, depth=DEPTH) -> dict:
    """The same count for the pairs that involve a mesh: surface spots of one bone more than `depth` px inside another
    group's bone, spots of a mesh in cubes or a mesh, and cube centres in a mesh."""
    hid = model.hidden_closure(hidden)
    bones = [b for b in model.order if b in group_of and b not in hid and model.shaped(b)]
    if not any(model.bones[b]["mesh"] is not None for b in bones):
        return {}
    points, reach = {}, {}
    for b in bones:
        bone = model.bones[b]
        P = [np.array([(np.asarray(l, float) + h) / 2 if C is None else (C @ np.append((np.asarray(l, float) + h) / 2, 1))[:3]
                       for (l, h, _), C in zip(bone["cubes"], bone["cube_mats"])]).reshape(-1, 3)]
        own = 0 if bone["mesh"] is None else 1
        if own:
            P.append(mesh.spots(bone["mesh"]["V"], bone["mesh"]["Q"])[0])
        points[b] = (np.concatenate(P) @ mats[b][:3, :3].T + mats[b][:3, 3], len(P[0]))
        box = (model.corners(b) @ mats[b].T)[:, :3]
        reach[b] = (box.min(0), box.max(0))
    out = {}
    for host in bones:
        closed = model.bones[host]["mesh"] is not None and not model.bones[host]["mesh"]["open"].all()
        inverse = np.linalg.inv(mats[host])
        for b in bones:
            if group_of[b] == group_of[host] or (reach[b][0] > reach[host][1]).any() or (reach[b][1] < reach[host][0]).any():
                continue
            P, cubes = points[b]
            if not closed:                     # cube centres in cubes are counted above
                P = P[cubes:]
            if not len(P):
                continue
            near = ((P > reach[host][0]) & (P < reach[host][1])).all(1)
            n = int((model.solid(host).distance(P[near] @ inverse[:3, :3].T + inverse[:3, 3]) < -depth).sum()) if near.any() else 0
            if n:
                key = (group_of[b], group_of[host])
                out[key] = out.get(key, 0) + n
    return out


def models():
    """The main geometry plus overlays (<mob>_*.geo.json) whose bones all belong to the rig."""
    from .render import Model
    found = [A.model()]
    names = {b[0] for b in rigtools.bones()}
    wanted = _setting("POSE_OVERLAYS", None)
    for path in sorted(paths.GEO.glob(f"{paths.MOB}_*.geo.json")):
        if wanted is not None and path.name[len(paths.MOB) + 1:-len(".geo.json")] not in wanted:
            continue
        overlay = Model(path)
        if set(overlay.order) <= names:
            found.append(overlay)
    return found


def run(args) -> int:
    strict = bool(getattr(args, "validate", False))
    depth, allow, frames = _setting("POSE_DEPTH", DEPTH), _setting("POSE_ALLOW", ALLOW), _setting("POSE_FRAMES", FRAMES)
    trunk = _setting("POSE_TRUNK", None)
    group_of = grouping(rigtools.bones(), set(trunk) if trunk else None)
    joints = {frozenset(pair) for pair in _setting("POSE_JOINTS", [])}
    contacts = {(clip, frozenset((a, b))): v for (clip, a, b), v in _setting("POSE_CONTACTS", {}).items()}
    hidden = A.default_hidden()
    geos = models()

    def count(pose):
        parts = [_cubes(m, m.matrices(pose), hidden, group_of) for m in geos]
        inv, lo, hi, cen, grp = (np.concatenate([p[i] for p in parts]) for i in range(5))
        found = buried(inv, lo, hi, cen, grp, depth)
        for m in geos:
            for key, n in buried_spots(m, m.matrices(pose), hidden, group_of, depth).items():
                found[key] = found.get(key, 0) + n
        return found

    report = {"mob": paths.MOB, "depth": depth, "allow": allow, "groups": sorted(set(group_of.values())), "clips": {}}
    worst = []
    jobs = [("(rest)", [0.0], [{}])]
    for c in A.load_clips().values():
        times, sampled = A.sample(c)
        ks = np.unique(np.linspace(0, len(sampled) - 1, frames).astype(int))
        jobs.append((c.name, [times[k] for k in ks], [A.as_tuples(sampled[k]) for k in ks]))
    for name, times, poses in jobs:
        rows = {}
        for t, pose in zip(times, poses):
            for (a, b), n in count(pose).items():
                key = f"{a}>{b}"
                if n > rows.get(key, (0, 0))[0]:
                    rows[key] = (n, round(float(t), 2))
        report["clips"][name] = {k: {"buried": v[0], "t": v[1]} for k, v in sorted(rows.items(), key=lambda kv: -kv[1][0])}
        for key, (n, t) in rows.items():
            a, b = key.split(">")
            pair = frozenset((a, b))
            if n <= allow or "trunk" in pair or pair in joints:
                continue
            limit, why = contacts.get((name, pair), (None, None))
            if limit is not None and n <= limit:
                report["clips"][name][key]["contact"] = why
                continue
            worst.append((n, name, key, t))
    out = paths.BUILD / "posecheck.json"
    paths.write_json(out, report)
    worst.sort(reverse=True)
    for n, clip, key, t in worst[:40]:
        print(f"posecheck {paths.MOB}: {clip} t={t}: {key} {n} buried cubes" + (" or mesh spots" if any(m.bones[b]["mesh"] is not None for m in geos for b in m.order) else ""))
    print(f"posecheck {paths.MOB}: {len(report['groups'])} groups, rest pose and {len(jobs) - 1} clips x {frames} frames, {len(worst)} pair(s) over {allow} "
          f"outside joints and contacts; report {out}")
    return 1 if (strict and worst) else 0
