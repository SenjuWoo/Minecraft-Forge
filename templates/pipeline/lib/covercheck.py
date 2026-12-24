"""`build_assets.py covercheck [--validate]`: parts that must stay under the cloth over them, also while springs swing.

A cloth plate over a sprung part (a strap over a swinging pouch, a top over a chest that bounces) can look right at
rest and still let what is under it poke through when the spring reaches its clamp, or when the cloth rides a smaller
share of the bounce than the part under it. mob/rig.py lists what to check:
    COVERS = [{"under": r"^belly_mark", "over": r"^(apron|sash)"}]      # regex on a cube's part (blob) or material
Optional per row: "depth" (px, default DEPTH) and "springs" (bone names whose extremes to try; default every spring
of the rig). Probe points on every covered cube are tested against every covering cube of every geometry of this mob
(build/<mob>*_faces.json), at rest and with the springs at their clamp extremes (up, down, side, squash), the
followers (FOLLOWS) written the way SpringBones.follow writes them. A thin plate fails on a probe inside its footprint
that reaches past its inner face (the face toward the covered part's hinge); a thick cube fails on a probe inside it. Meshes
are probed at points on their surface; a mesh as the cover fails on a probe beyond its outer side.
Report: build/<mob>/covercheck.json; --validate fails on any probe deeper than the row's depth. No COVERS: nothing to
check, exit 0.
"""
from __future__ import annotations

import json
import re

import numpy as np

from . import animtools as A
from . import mesh, paths, rigtools
from .voxel import Frame

DEPTH = 0.05


def rows() -> list[dict]:
    out = []
    for path in sorted(paths.BUILD.glob(f"{paths.MOB}*_faces.json")):
        faces = json.loads(path.read_text(encoding="utf-8"))
        out += faces["cubes"] + faces.get("meshes", [])
    return out


def _frame(c):
    return Frame(tuple(c.get("pivot", (0.0, 0.0, 0.0))), tuple(c.get("rotation", (0.0, 0.0, 0.0))))


def _side(bone: str) -> int:
    return -1 if bone.endswith("_r") or bone.endswith("_r_phys") or "_r_" in bone else 1


def spring_cases(springs: list[dict], follows: list[dict]) -> dict:
    """{case: pose} with every listed spring at one clamp extreme (mirrored for _r bones), followers as
    SpringBones.follow writes them: weight x half the sum of both sources' offsets."""
    cases = {"rest": {}}
    shapes = {"up": (-1.0, 0.0, 1.0, 1.0), "down": (1.0, 0.0, -1.0, 1.0), "side": (0.0, 1.0, 0.0, 1.0), "squash": (0.5, 0.0, -1.0, -1.0)}
    for name, (rx, rz, py, sc) in shapes.items():
        pose = {}
        for s in springs:
            sx = _side(s["bone"])
            rot, pos, scl = float(s["clamp_rot_deg"]), float(s["clamp_pos_px"]), float(s["clamp_scale"])
            stretch = max(0.05, 1.0 + sc * scl)       # a clamp_scale of 1 or more would squash to nothing
            pose[s["bone"]] = ((rx * rot, 0.0, rz * rot * sx), (0.0, py * pos, 0.0),
                               (1 / np.sqrt(stretch), 1 / np.sqrt(stretch), stretch))
        for f in follows:
            if f["a"] not in pose or f["b"] not in pose:
                continue
            a, b, w = pose[f["a"]], pose[f["b"]], f["weight"] * 0.5
            pose[f["bone"]] = (tuple(w * (a[0][i] + b[0][i]) for i in range(3)), tuple(w * (a[1][i] + b[1][i]) for i in range(3)),
                               tuple(1 + w * (a[2][i] + b[2][i] - 2) for i in range(3)))
        cases[name] = pose
    return cases


def check(model, mats, probes, covers, depth) -> dict:
    """{cover part: [worst depth px, probes deeper than depth]} for one set of bone matrices."""
    pts, hinges = [], []
    for c in probes:
        if "V" in c:
            P, _ = mesh.spots(np.asarray(c["V"], float), np.asarray(c["Q"]), 1.0)
            M = mats[c["bone"]]
            pts.append(P @ M[:3, :3].T + M[:3, 3])
            hinges.append((M @ np.append(np.asarray(model.bones[c["bone"]]["pivot"], float), 1.0))[:3])
            continue
        lo, hi = np.array(c["lo"], float), np.array(c["hi"], float)
        g = np.stack(np.meshgrid(*[np.linspace(lo[i], hi[i], 3) for i in range(3)], indexing="ij"), -1).reshape(-1, 3)
        w = _frame(c).to_world(g) if "rotation" in c else g
        M = mats[c["bone"]]
        pts.append((M @ np.c_[w, np.ones(len(w))].T).T[:, :3])
        hinges.append((M @ np.append(np.asarray(model.bones[c["bone"]]["pivot"], float), 1.0))[:3])
    if not pts:
        return {}
    Pw = np.concatenate(pts)
    hinges = np.array(hinges)
    out = {}
    for c in covers:
        if "V" in c:
            d = beyond(c, mats[c["bone"]], Pw, hinges)
            row = out.setdefault(re.sub(r"_\d+$", "", c["blob"]), [0.0, 0])
            row[0] = max(row[0], round(float(d.max()), 3))
            row[1] += int((d > depth).sum())
            continue
        lo, hi = np.array(c["lo"], float), np.array(c["hi"], float)
        f = _frame(c)
        M = mats[c["bone"]]
        inv = np.linalg.inv(M)
        P = (inv @ np.c_[Pw, np.ones(len(Pw))].T).T[:, :3]
        q = f.to_local(P) if "rotation" in c else P
        ext = hi - lo
        if ext.min() < 0.8 and np.sort(ext)[1] >= 1.5:        # a cloth plate: the inner face is toward the hinge
            t = int(ext.argmin())
            inplane = np.all([(q[:, i] > lo[i]) & (q[:, i] < hi[i]) for i in range(3) if i != t], axis=0)
            mid = (lo + hi) / 2.0
            centre = (M @ np.append(f.to_world(mid[None])[0] if "rotation" in c else mid, 1.0))[:3]
            hinge = hinges[int(np.argmin(np.linalg.norm(hinges - centre, axis=1)))]
            hq = (inv @ np.append(hinge, 1.0))[:3]
            hq = f.to_local(hq[None])[0] if "rotation" in c else hq
            d = (q[:, t] - lo[t]) if hq[t] < lo[t] else (hi[t] - q[:, t])
            d = np.where(inplane & (d > 0), d, 0.0)
        else:
            inside = np.all((q > lo) & (q < hi), axis=1)
            d = np.where(inside, np.minimum(q - lo, hi - q).min(1), 0.0)
        key = re.sub(r"_\d+$", "", c["blob"])
        row = out.setdefault(key, [0.0, 0])
        row[0] = max(row[0], round(float(d.max()), 3))
        row[1] += int((d > depth).sum())
    return out


def beyond(c, M, P, hinges) -> np.ndarray:
    """How far each point lies outside a covering mesh, past the side that looks away from the covered part's hinge."""
    V, Q = np.asarray(c["V"], float), np.asarray(c["Q"])
    single = mesh.open_quads(V, Q)
    groups = [(side, mesh.spots(V, Q[single == side], 0.75)) for side in (True, False) if (single == side).any()]
    layer = np.concatenate([np.full(len(found[0]), side) for side, found in groups])
    S, N = (np.concatenate([found[i] for _, found in groups]) for i in range(2))
    S = S @ M[:3, :3].T + M[:3, 3]
    N = N @ np.linalg.inv(M[:3, :3])
    N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    hinge = hinges[int(np.argmin(np.linalg.norm(hinges - S.mean(0), axis=1)))]
    out = ((S - hinge) * N).sum(1)
    N = np.where((layer & (out < 0))[:, None], -N, N)           # a single layer: its outside is the far side
    S, N = S[layer | (out > 0)], N[layer | (out > 0)]
    d = np.zeros(len(P))
    if not len(S):
        return d
    for start in range(0, len(P), 512):
        gap = P[start:start + 512, None] - S[None]
        near = (gap * gap).sum(-1).argmin(1)
        g = gap[np.arange(len(near)), near]
        up = (g * N[near]).sum(1)
        aside = np.sqrt(np.maximum((g * g).sum(1) - up ** 2, 0))
        d[start:start + 512] = np.where((up > 0) & (aside < 0.75), up, 0.0)
    return d


def run(args) -> int:
    strict = bool(getattr(args, "validate", False))
    wanted = getattr(rigtools.R, "COVERS", [])
    if not wanted:
        print(f"covercheck {paths.MOB}: no COVERS in mob/rig.py, nothing to check")
        return 0
    manifest = rigtools.manifest()
    cubes = rows()
    model = A.model()
    report, fails = {"mob": paths.MOB, "checks": []}, []
    for spec in wanted:
        under, over = re.compile(spec["under"]), re.compile(spec["over"])
        depth = float(spec.get("depth", DEPTH))
        probes = [c for c in cubes if under.search(c["blob"]) or under.search(c["mat"])]
        covers = [c for c in cubes if (over.search(c["blob"]) or over.search(c["mat"])) and c not in probes]
        names = spec.get("springs")
        springs = [s for s in manifest["springs"] if names is None or s["bone"] in names]
        entry = {"under": spec["under"], "over": spec["over"], "depth": depth, "probes": len(probes), "covers": len(covers), "cases": {}}
        if not probes or not covers:
            fails.append((0.0, "-", f"{spec['under']} under {spec['over']}: no {'covered' if not probes else 'covering'} cubes match", 0))
        for name, pose in spring_cases(springs, manifest.get("follows", [])).items():
            result = check(model, model.matrices(pose), probes, covers, depth)
            entry["cases"][name] = {k: {"worst_px": v[0], "probes": v[1]} for k, v in sorted(result.items())}
            fails += [(v[0], name, f"{spec['under']} through {k}", v[1]) for k, v in result.items() if v[1]]
        report["checks"].append(entry)
    out = paths.BUILD / "covercheck.json"
    paths.write_json(out, report)
    for depth, case, what, n in sorted(fails, reverse=True)[:20]:
        print(f"covercheck {paths.MOB}: {case}: {what}" + (f": {depth:.2f} px ({n} probes)" if n else ""))
    print(f"covercheck {paths.MOB}: {len(wanted)} check(s), {len(fails)} failure(s); report {out}")
    return 1 if (strict and fails) else 0
