"""`build_assets.py posecheck [--validate]`: body parts driven into each other by the clips, frame by frame.

`model --validate` proves the rest pose has no z-fighting. Animation can still push one part into another: a hand
through the chest, a thigh through the other thigh, a held prop through a hip. This poses every cube of the built
geometry (and of any `<mob>_*.geo.json` overlay that shares the skeleton) on sampled frames of every clip and counts
the cube centres of one body group lying more than DEPTH px inside a cube of another group. The rest pose is its own
row and nothing is subtracted from it: a hand sunk into a thigh at rest stays sunk through every clip that keeps it
there, so a rest baseline would hide the clipping that is on screen longest.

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
from . import paths, rigtools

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
        return buried(inv, lo, hi, cen, grp, depth)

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
        print(f"posecheck {paths.MOB}: {clip} t={t}: {key} {n} buried cubes")
    print(f"posecheck {paths.MOB}: {len(report['groups'])} groups, rest pose and {len(jobs) - 1} clips x {frames} frames, {len(worst)} pair(s) over {allow} "
          f"outside joints and contacts; report {out}")
    return 1 if (strict and worst) else 0
