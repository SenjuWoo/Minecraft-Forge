"""Geometry built from placed pieces: turned boxes, curved chains, smooth faceted surfaces and cut-out planes.

There is no house style. Pick the method per part from what the part is and what the brief asks for, and mix them freely:

| The part | Method |
|---|---|
| Flat or hard-edged: plates, crates, blades, skulls, blocky vanilla-like masses | box, limb, shell |
| Bends or tapers along a line: horns, claws, tines / tails, necks, tentacles, fingers | horn (mitred spike) / chain (one turned box per bone) |
| Round or organic and meant to look smooth: torsos, muscles, bellies, heads, thick limbs | loft (tilted plates trimmed to shape: a low-poly surface without stair-steps) |
| Thin or ragged: fur, manes, cloth, leaves, feathers, fins, wing membranes | card, fringe, panel; tufts (cards rooted all over a loft) |
| A voxel-sculpted look, or a form only an implicit shape describes | lib/sdf.py with Part(kind="blob"): every curve comes out in steps |

Every function returns a list of lib.modeltools.Part, so mob/model.py adds them up:

    p  = loft("torso", "torso", "hide", [(0, 20, 6), (0, 27, 2), (0, 33, -5)], [(12, 11), (17, 15), (13, 12)], sides=10)
    p += limb("thigh_l", "thigh_l", "hide", hip, knee, w=7, d=8)              # one box from joint to joint
    p += horn("antler_l", "head", "bone", [(-4, 44, -8), (-9, 50, -6), (-8, 58, -10)], 3.2, 0.8, segments=6)
    p += chain("tail", ["tail_1", "tail_2", "tail_3"], "hide", points, sizes)  # one box per bone along a line
    p += fringe("mane", "torso", "fur", (-8, 38, 3), (8, 38, 3), length=9, lean=25, rows=2)
    p += tufts("shag", "fur", on=p[:20], length=6, lift=22, where=lambda at, normal: normal[1] > 0)
    p += panel("web_l", "wing_l", "membrane", [shoulder, elbow, tip, hip])     # any flat outline, seen from both sides
    p += mirror(left_parts)                                                    # *_l parts and bones -> *_r

Coordinates are Blockbench pixels (y up, front -Z, +X the model's own right side), rotations Blockbench degrees, sizes
full widths. `tpp` is texels per pixel, free per part. `round` (0..1) bends the shading of a box's faces toward its
corners so a big box reads as a rounded mass; the painter gives all these parts contact shadows from each other. Parts
that share a face plane are separated for you (voxel.separate_frames), so place them where the design wants them.
"""
from __future__ import annotations

import math

import numpy as np

from . import sdf
from .modeltools import Part
from .voxel import AXES, Frame

ROUND = 0.35        # default shading roundness
TPP = 2             # default texels per pixel
CARD_EDGES = {"x": ("north", "south", "up", "down"), "y": ("north", "south", "east", "west"), "z": ("east", "west", "up", "down")}


def _part(name, bone, mat, lo, hi, frame=None, hide=(), round=ROUND, tpp=TPP, **kw) -> Part:
    lo, hi = tuple(float(v) for v in lo), tuple(float(v) for v in hi)
    if frame is not None and not any(frame.rotation):
        frame = None
    return Part(name, bone, "box", mat, lo=lo, hi=hi, frame=frame, hide=tuple(hide), tpp=tpp, round=round, **kw)


def box(name, bone, mat, at, size, rot=(0, 0, 0), pivot=None, **kw) -> list:
    """A box centred on `at`, `size` = (x, y, z), turned by `rot` about `pivot` (default: its own centre)."""
    at, half = np.asarray(at, float), np.asarray(size, float) / 2
    frame = Frame(tuple(at if pivot is None else pivot), tuple(rot))
    return [_part(name, bone, mat, at - half, at + half, frame, **kw)]


def _nearest_axis(d) -> str:
    return max(AXES, key=lambda name: float(np.dot(AXES[name], d)))


def limb(name, bone, mat, a, b, w, d=None, over=(0.75, 0.75), roll=0.0, end=None, **kw) -> list:
    """One box from joint a to joint b, turned to follow it. Cross-section `w` (across x; across z when it runs along x)
    by `d` (the other side, default w). `over` runs it past both joints so a bend opens no gap. `end` = (w, d) at b
    makes it taper in two boxes."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = w if d is None else d
    axis = _nearest_axis(b - a)
    ax, sign = "xyz".index(axis[1]), (1 if axis[0] == "+" else -1)
    frame = Frame.along(tuple(a), tuple(b), axis, roll)
    length = float(np.linalg.norm(b - a))
    first, second = {0: (2, 1), 1: (0, 2), 2: (0, 1)}[ax]

    def piece(tag, start, stop, sides, **more):
        lo, hi = a.copy(), a.copy()
        lo[ax], hi[ax] = sorted((a[ax] + sign * start, a[ax] + sign * stop))
        for side, width in zip((first, second), sides):
            lo[side], hi[side] = a[side] - width / 2, a[side] + width / 2
        return _part(name + tag, bone, mat, lo, hi, frame, **{**kw, **more})
    if end is None:
        return [piece("", -over[0], length + over[1], (w, d))]
    middle = length * 0.5
    return [piece("_a", -over[0], middle + 0.5, (w, d)), piece("_b", middle, length + over[1], end)]


def curve(points, n) -> list:
    """n + 1 points along a smooth (Catmull-Rom) line through `points`, evenly spaced by length."""
    P = np.asarray(points, float)
    if len(P) < 2:
        raise ValueError("curve needs two or more points")
    Q = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    dense = []
    for i in range(1, len(Q) - 2):
        t = np.linspace(0, 1, 24, endpoint=False)[:, None]
        p0, p1, p2, p3 = Q[i - 1:i + 3]
        dense.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2 + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
    D = np.vstack(dense + [P[-1:]])
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(D, axis=0), axis=1))])
    at = np.linspace(0, s[-1], n + 1)
    return [tuple(float(np.interp(v, s, D[:, k])) for k in range(3)) for v in at]


def _sizes(sizes, n):
    """n cross-sections from one size, a (first, last) pair of sizes, or a list of n; each a number or (w, d)."""
    pair = lambda v: (float(v), float(v)) if np.isscalar(v) else (float(v[0]), float(v[1]))  # noqa: E731
    rows = [pair(sizes)] if np.isscalar(sizes) else [pair(v) for v in sizes]
    if len(rows) == n:
        return rows
    at = np.linspace(0, len(rows) - 1, n)
    return [tuple(float(np.interp(t, range(len(rows)), [r[k] for r in rows])) for k in (0, 1)) for t in at]


def chain(name, bones, mat, points, sizes, over=0.75, **kw) -> list:
    """One turned box per segment of points[0] -> points[1] -> ...: tails, necks, tentacles, spines, fingers. `bones` is
    one bone or one per segment (pivot each at its segment's first point); `sizes` is one size, (first, last), or one
    per segment, each a number or (w, d). Bend the line with curve(points, n)."""
    n = len(points) - 1
    bones = [bones] * n if isinstance(bones, str) else list(bones)
    if len(bones) != n:
        raise ValueError(f"chain {name}: {n} segments need {n} bones, got {len(bones)}")
    tag = name[-2:] if name[-2:] in ("_l", "_r") else ""
    stem = name[:-2] if tag else name
    out = []
    for i, size in enumerate(_sizes(sizes, n)):
        out += limb(f"{stem}_{i}{tag}", bones[i], mat, points[i], points[i + 1], *size, over=(over if i else 0.0, over), **kw)
    return out


def horn(name, bone, mat, points, thick, tip, segments=4, sides=4, **kw) -> list:
    """A curved, tapering spike on one bone: horns, antler tines, claws, thorns, hooked blades. `sides` corners with
    mitred joints (4 a square bar, 6-8 round); sides=0 stacks one turned box per segment instead."""
    line = curve(points, segments)
    if not sides:
        kw.setdefault("over", 0.4)
        return chain(name, bone, mat, line, (thick, tip), **kw)
    return loft(name, bone, mat, line, (thick, tip), sides=sides, square=60.0 if sides == 4 else 2.0, caps=(False, True), **kw)


def card(name, bone, mat, at, size, rot=(0, 0, 0), pivot=None, **kw) -> list:
    """A cut-out plane (one entry of `size` is 0): fur tufts, fringe, torn cloth, leaves, wing membranes, manes. Its
    material returns RGBA and leaves the texels outside the outline transparent (lib/brushes.py ragged, blades,
    outline). Seen from both sides."""
    if sorted(size)[0] != 0:
        raise ValueError(f"card {name}: one of the three sizes is 0")
    kw.setdefault("round", 0.0)
    return box(name, bone, mat, at, size, rot, pivot, hide=CARD_EDGES["xyz"[list(size).index(0)]], **kw)


def fringe(name, bone, mat, a, b, length, lean=20.0, rows=1, step=None, out=None, **kw) -> list:
    """Rows of cut-out cards hanging from the edge a -> b and leaning `lean` degrees away from the body: fur collars,
    skirts of moss or cloth, feathers. `out` is the way they lean (default: horizontally across the edge, away from the
    model's axis). Further rows hang `step` px lower (default half the length) and lean a little more."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if np.linalg.norm(b - a) < 1e-6:
        raise ValueError(f"fringe {name}: the edge needs two different ends")
    along = (b - a) / np.linalg.norm(b - a)
    width = float(np.linalg.norm(b - a))
    mid = (a + b) / 2
    if out is None:
        out = np.cross(along, (0, 1, 0))
        if np.linalg.norm(out) < 1e-6:
            raise ValueError(f"fringe {name}: a vertical edge needs out=(x, y, z)")
        if out @ (mid * (1, 0, 1)) < 0:
            out = -out
    out = np.asarray(out, float)
    out = out - along * (out @ along)
    out = out / np.linalg.norm(out)
    step = length / 2 if step is None else step
    tag = name[-2:] if name[-2:] in ("_l", "_r") else ""
    stem = name[:-2] if tag else name
    parts = []
    from .voxel import euler_zyx
    for i in range(rows):
        angle = math.radians(lean + 6.0 * i)
        drop = np.cross(along, out)
        drop = drop if drop[1] < 0 else -drop
        hang = drop * math.cos(angle) + out * math.sin(angle)
        x = along if along[0] > 0 or (abs(along[0]) < 1e-9 and along[2] < 0) else -along
        y = -hang
        R = np.stack([x, y, np.cross(x, y)], axis=1)
        top = mid + drop * step * i + out * 0.15 * i
        frame = Frame(tuple(top), euler_zyx(R))
        lo, hi = top + (-width / 2, -length, 0), top + (width / 2, 0, 0)
        parts.append(_part(f"{stem}_{i}{tag}" if rows > 1 else name, bone, mat, lo, hi, frame, hide=CARD_EDGES["z"],
                           **{"round": 0.0, **kw}))
    return parts


def tufts(name, mat, on, length, along=(0, -1, 0), lift=20.0, width=1.15, where=None, bone=None, **kw) -> list:
    """Cut-out cards rooted on the surface of a loft, one per plate: shaggy fur, feathers, moss, scales that stand off.
    on: the parts a loft() returned; each card hangs along `along` laid into its plate and stands `lift` degrees off it.
    length: px, or a function of the plate's centre; width: share of the plate's width; where(centre, normal) picks the
    plates (points and directions in model space)."""
    along = np.asarray(along, float) / np.linalg.norm(along)
    from .voxel import euler_zyx
    out = []
    for i, p in enumerate(p for p in on if p.trim and "_cap" not in p.name):
        frame, local = p.frame or Frame((0, 0, 0), (0, 0, 0)), np.asarray(p.trim[0], float)
        corners = np.asarray([frame.to_world(np.array((x, y, p.lo[2]))) for x, y in local])
        centre, n = corners.mean(0), np.asarray(frame.vec_to_world(np.array((0.0, 0.0, -1.0))), float)
        if where is not None and not where(centre, n):
            continue
        t = along - n * (along @ n)
        if np.linalg.norm(t) < 0.2:
            continue
        t = t / np.linalg.norm(t)
        x = np.cross(t, n)
        reach, spread = (corners - centre) @ t, (corners - centre) @ x
        long = float(length(centre) if callable(length) else length)
        half = float(spread.max() - spread.min()) * width / 2
        hang = t * math.cos(math.radians(lift)) + n * math.sin(math.radians(lift))
        root = centre + t * float(reach.min()) * 0.8 + x * float(spread.max() + spread.min()) / 2 - n * 0.2
        x = x if x[0] > 0 or (abs(x[0]) < 1e-9 and x[2] < 0) else -x
        turn = Frame(tuple(root), euler_zyx(np.stack([x, -hang, np.cross(x, -hang)], axis=1)))
        tag = p.name[-2:] if p.name[-2:] in ("_l", "_r") else ""
        out.append(_part(f"{name}_{i}{tag}", bone or p.bone, mat, root + (-half, -long, 0), root + (half, 0, 0), turn,
                         hide=CARD_EDGES["z"], **{"round": 0.0, "normal_shape": p.normal_shape, **kw}))
    return out


def _plane_frame(origin, x, y) -> Frame:
    """The frame at `origin` whose local x and y run along these directions (y is made square to x)."""
    x = np.asarray(x, float) / np.linalg.norm(x)
    y = np.asarray(y, float) - x * (np.asarray(y, float) @ x)
    y = y / np.linalg.norm(y)
    from .voxel import euler_zyx
    return Frame(tuple(origin), euler_zyx(np.stack([x, y, np.cross(x, y)], axis=1)))


def _plate(name, bone, mat, outline, x, y, thick, margin, hide, lift=0.0, **kw) -> Part:
    """A plate through the 3D points `outline`, its local x and y along the given directions, trimmed to the outline."""
    outline = np.asarray(outline, float)
    frame = _plane_frame(outline.mean(0), x, y)
    local = np.asarray([frame.local(p) for p in outline])
    margin = margin + float(np.abs(local[:, 2] - frame.pivot[2]).max())       # a twisted outline is not quite flat
    lo, hi = local.min(0) - margin, local.max(0) + margin
    z = frame.pivot[2] - lift
    return _part(name, bone, mat, (lo[0], lo[1], z), (hi[0], hi[1], z + thick), frame, hide=hide,
                 trim=(tuple(map(tuple, local[:, :2].round(4))), round(margin, 4)), **kw)


def panel(name, bone, mat, points, up=None, **kw) -> list:
    """A flat cut-out plane with any outline (3 or more points, in order, concave allowed): wing membranes, fins, capes,
    banners, big leaves. Seen from both sides; the outline is cut into the texture for you."""
    P = np.asarray(points, float)
    normal = np.zeros(3)
    for a, b in zip(P, np.roll(P, -1, axis=0)):
        normal += np.cross(a - P[0], b - P[0])
    if np.linalg.norm(normal) < 1e-6:
        raise ValueError(f"panel {name}: the points lie on one line, or the outline crosses itself (list the corners in order around it)")
    normal /= np.linalg.norm(normal)
    up = np.asarray((0, 1, 0) if up is None else up, float)
    if np.linalg.norm(np.cross(up, normal)) < 0.05:
        up = np.array((0, 0, -1.0))
    y = up - normal * (up @ normal)
    kw = {"round": 0.0, **kw}
    return [_plate(name, bone, mat, P, np.cross(y, normal), y, 0.0, 0.0, CARD_EDGES["z"], **kw)]


def blade(name, bone, mat, points, width, tip=None, face=None, **kw) -> list:
    """One flat strip along a line: a feather, a strand of kelp or hair, a ribbon, a grass blade. points: root to tip, two
    or more (bend it with curve()); width at the root, `tip` at the end (default the same); face: the direction the flat
    side looks (default away from the model's axis). One card per segment, edges shared; its texture runs root to tip, so a
    cut-out material (brushes.ragged, blades) tears the edge."""
    if len(points) < 2:
        raise ValueError(f"blade {name}: two or more points")
    P, T = _tangents(f"blade {name}", points)
    if face is None:
        face = P.mean(0) * (1, 0, 1)
        face = face if np.linalg.norm(face) > 1e-6 else np.array((0, 0, -1.0))
    side = np.cross(T, np.asarray(face, float))
    if np.linalg.norm(side, axis=1).min() < 1e-6:
        raise ValueError(f"blade {name}: it runs straight along `face`; pass a face=(x, y, z) across the line")
    side /= np.linalg.norm(side, axis=1, keepdims=True)
    w = np.linspace(width, width if tip is None else max(tip, 0.05), len(P))[:, None] / 2
    left, right = P - side * w, P + side * w
    tag = name[-2:] if name[-2:] in ("_l", "_r") else ""
    stem = name[:-2] if tag else name
    out = []
    for i in range(len(P) - 1):
        out += panel(name if len(P) == 2 else f"{stem}_{i}{tag}", bone, mat, [left[i], right[i], right[i + 1], left[i + 1]],
                     up=P[i] - P[i + 1], **kw)
    return out


def _tangents(what, points):
    """The points as an array and the line's direction at each, or a clear error for a line that has none."""
    P = np.asarray(points, float)
    steps = np.linalg.norm(np.diff(P, axis=0), axis=1)
    if steps.min() < 1e-6:
        i = int(steps.argmin())
        raise ValueError(f"{what}: points {i} and {i + 1} are the same place {tuple(P[i].tolist())}")
    T = np.gradient(P, axis=0) if len(P) > 2 else np.repeat((P[1] - P[0])[None], len(P), 0)
    length = np.linalg.norm(T, axis=1, keepdims=True)
    ways = np.diff(P, axis=0) / steps[:, None]
    turns = (ways[1:] * ways[:-1]).sum(1)
    if len(turns) and turns.min() < -0.9999:
        raise ValueError(f"{what}: the line folds straight back at point {int(turns.argmin()) + 1}; bend it over one more point")
    return P, T / length


def _section(what, points):
    """Per point: the unit tangent, the across axis (model x where it can be, else z) and the third axis. A line that runs
    along both somewhere carries the axis of its first point along instead, turned by each bend and no more."""
    P, T = _tangents(what, points)
    for ref in ((1.0, 0, 0), (0, 0, 1.0)):
        if np.abs(T @ ref).max() < 0.9:
            S = np.asarray(ref) - T * (T @ ref)[:, None]
            break
    else:
        first = np.array((1.0, 0, 0)) if abs(T[0, 0]) < 0.9 else np.array((0, 0, 1.0))
        S = [first - T[0] * (T[0] @ first)]
        for a, b in zip(T, T[1:]):
            axis, cos = np.cross(a, b), float(a @ b)                  # the smallest turn that takes a to b
            v = S[-1]
            S.append(v * cos + np.cross(axis, v) + axis * float(axis @ v) / max(1 + cos, 1e-9))
        S = np.asarray(S)
        S = S - T * (S * T).sum(1, keepdims=True)
    S = S / np.linalg.norm(S, axis=1, keepdims=True)
    return P, T, S, np.cross(T, S)


def _loft_shape(P, S, O, half) -> sdf.Shape:
    """The smooth body the plates approximate: shading normals and contact shadows come from it."""
    def f(X, Y, Z):
        Q = np.stack([X, Y, Z], -1)
        best = None
        for i in range(len(P) - 1):
            d = P[i + 1] - P[i]
            t = np.clip(((Q - P[i]) @ d) / float(d @ d), 0, 1)[..., None]
            s, o = S[i] * (1 - t) + S[i + 1] * t, O[i] * (1 - t) + O[i + 1] * t
            h = half[i] * (1 - t) + half[i + 1] * t
            q = Q - (P[i] + d * t)
            a, b = (q * s).sum(-1), (q * o).sum(-1)
            along = q - s * a[..., None] - o * b[..., None]
            low = h.min(-1)
            v = (np.sqrt((a / h[..., 0]) ** 2 + (b / h[..., 1]) ** 2 + (along ** 2).sum(-1) / low ** 2) - 1) * low
            best = v if best is None else np.minimum(best, v)
        return best
    reach = half.max()
    return sdf.Shape(f, (tuple(P.min(0) - reach), tuple(P.max(0) + reach)))


def loft(name, bone, mat, points, sizes, sides=8, square=2.0, caps=(True, True), turn=0.0, thick=0.5, **kw) -> list:
    """A smooth, low-poly surface around a line: torsos, muscles, bellies, skulls, thick limbs, necks. One tilted plate
    per side and segment, trimmed to its exact outline, so slopes stay straight instead of climbing in steps.

    points: ring centres along the line (bend it with curve()); sizes: the full width of each ring, a number or
    (across, other), one per ring or fewer (interpolated); sides: corners per ring (6 angular, 8-12 round, more is
    smoother); square: 2 an ellipse, 3-6 a rounder-cornered box; caps: close the (first, last) ring; turn: degrees the
    rings are turned (0 puts a flat side to the front when sides is a multiple of 4). `across` is model x unless the
    line itself runs along x, then z. Plates cost sides x (rings - 1) cubes."""
    if len(points) < 2 or sides < 3:
        raise ValueError(f"loft {name}: two or more points and three or more sides")
    P, T, S, O = _section(f"loft {name}", points)
    half = np.array(_sizes(sizes, len(P))) / 2
    if half.min() < 0 or half.max() < 0.05:
        raise ValueError(f"loft {name}: ring sizes are full widths in px, 0 or more, and not all 0")
    at = np.radians(turn) + (np.arange(sides) + 0.5) * 2 * math.pi / sides
    c, s = np.cos(at), np.sin(at)
    reach = (np.abs(c) ** square + np.abs(s) ** square) ** (-1.0 / square)
    ring = P[:, None] + (S * half[:, :1])[:, None] * (c * reach)[None, :, None] + (O * half[:, 1:])[:, None] * (s * reach)[None, :, None]
    kw = {"tpp": TPP, "round": ROUND, "normal_shape": _loft_shape(P, S, O, half), **kw}
    margin = 0.5 / kw["tpp"]                               # less lets the background through at the seams
    tag = name[-2:] if name[-2:] in ("_l", "_r") else ""
    stem = name[:-2] if tag else name
    one = ("south", "east", "west", "up", "down")           # only the outer face of a plate is ever seen
    out = []
    for i in range(len(P) - 1):
        for k in range(sides):
            m = (k + 1) % sides
            quad = np.array([ring[i, k], ring[i, m], ring[i + 1, m], ring[i + 1, k]])
            up = (quad[2] + quad[3]) - (quad[0] + quad[1])
            side = (quad[1] + quad[2]) - (quad[0] + quad[3])
            if np.linalg.norm(np.cross(up, side)) < 1e-6:    # no area: a ring drawn to a point, or a segment lying in its rings' plane
                continue
            if np.cross(side, up) @ (quad.mean(0) - (P[i] + P[i + 1]) / 2) > 0:
                side = -side                                 # local -z (north) looks outward
            out.append(_plate(f"{stem}_{i}_{k}{tag}", bone, mat, quad, side, up, thick, margin, one, lift=0.03 * (i % 2), **kw))
    for end, wanted, sign in ((0, caps[0], -1), (len(P) - 1, caps[1], 1)):
        if wanted and half[end].min() > 0.3:
            side, other = S[end], O[end]
            if np.cross(side, other) @ T[end] * sign > 0:
                side = -side
            # the side plates run past the ring by the margin: the cap lies level with their ends, or they show as lines on it
            out.append(_plate(f"{stem}_cap{end}{tag}", bone, mat, ring[end], side, other, thick, margin, one, lift=margin, **kw))
    return out


def _grown_outlines(plates, grow) -> list:
    """The outlines of loft plates (local x/y) for a surface `grow` px further out: every edge moves by what the corner with
    the plate beside it asks for, more round a sharp corner and inward in a hollow one, so the grown plates meet again."""
    flat = Frame((0, 0, 0), (0, 0, 0))
    info = []
    for p in plates:
        f = p.frame or flat
        corners = np.asarray(f.to_world(np.array([(x, y, p.lo[2]) for x, y in p.trim[0]], float)))
        info.append((corners, np.asarray(f.vec_to_world(np.array((0.0, 0.0, -1.0))))))
    out = []
    for i, p in enumerate(plates):
        W, n = info[i]
        L = np.asarray(p.trim[0], float)
        count, moves = len(L), []
        for e in range(count):
            a, b = W[e], W[(e + 1) % count]
            near = min(0.6, 0.45 * float(np.linalg.norm(b - a)))
            move = 0.0
            for j, (V, m) in enumerate(info):
                if j == i or near < 1e-6:
                    continue
                ends = [int(np.linalg.norm(V - q, axis=1).argmin()) for q in (a, b)]
                if ends[0] != ends[1] and all(np.linalg.norm(V[k] - q) < near for k, q in zip(ends, (a, b))):
                    half = float(np.arccos(np.clip(n @ m, -1, 1))) / 2
                    hollow = (V.mean(0) - (a + b) / 2) @ n > 1e-6
                    move = grow * float(np.tan(min(half, 1.3))) * (-1 if hollow else 1)
                    break
            moves.append(move)
        ahead = np.roll(L, -1, axis=0)
        turn = np.sign((L[:, 0] * ahead[:, 1] - ahead[:, 0] * L[:, 1]).sum())
        ways = ahead - L
        size = np.linalg.norm(ways, axis=1, keepdims=True)
        ways = np.divide(ways, size, out=np.zeros_like(ways), where=size > 1e-9)
        off = np.stack([ways[:, 1], -ways[:, 0]], axis=1) * turn          # outward normals of the edges
        new = []
        for k in range(count):
            u, v, du, dv = off[k - 1], off[k], moves[k - 1], moves[k]
            det = u[0] * v[1] - u[1] * v[0]
            if abs(det) < 0.05:                              # nearly one straight edge
                new.append(L[k] + (u * du + v * dv) / 2)
            else:                                            # where the two moved edges cross
                new.append(L[k] + np.array((du * v[1] - dv * u[1], u[0] * dv - v[0] * du)) / det)
        out.append(np.asarray(new))
    return out


def shell(part, name, mat, grow=0.5, **kw) -> list:
    """A second skin around `part`, `grow` px bigger on every side, for armour, clothing or a fur coat whose material cuts
    holes in it (RGBA). Pass a Part or the list a function above returned: a box gets a bigger box, a loft a bigger loft."""
    out = []
    parts = part if isinstance(part, list) else [part]
    if any(p.kind != "box" for p in parts):
        raise ValueError(f"shell {name}: pass boxes or a loft; grow a voxel part by its shape instead (sdf.inflate)")
    plates = [p for p in parts if p.trim]
    grown = dict(zip(map(id, plates), _grown_outlines(plates, grow)))
    for i, p in enumerate(parts):
        lo, hi = np.asarray(p.lo, float), np.asarray(p.hi, float)
        more = {"tpp": p.tpp, "round": p.round, "local": p.local}
        if (hi - lo).min() < 1e-6:
            raise ValueError(f"shell {name}: {p.name} is a flat card and has no inside; pass boxes or a loft")
        if p.trim:                                           # a loft's plate moves outward (local -z) with its outline grown
            line, margin = grown[id(p)], p.trim[1]
            lo = np.array((*(line.min(0) - margin), lo[2] - grow))
            hi = np.array((*(line.max(0) + margin), hi[2] - grow))
            more |= {"hide": p.hide, "trim": (tuple(map(tuple, line.round(4))), margin),
                     "normal_shape": sdf.inflate(p.normal_shape, grow) if p.normal_shape else None}
        else:
            lo, hi = lo - grow, hi + grow
        out.append(_part(name if i == 0 else f"{name}_{i}", p.bone, mat, lo, hi, p.frame, **{**more, **kw}))
    return out


def _swap(name: str) -> str:
    """arm_l -> arm_r, arm_l_phys -> arm_r_phys; a name without a side is returned unchanged."""
    words = name.split("_")
    return "_".join("r" if w == "l" else w for w in words)


def mirror(parts) -> list:
    """The right side of left-side parts (x -> -x): `l` in part and bone names becomes `r`; a bone without a side keeps
    its name (horns on one head)."""
    import dataclasses
    out = []
    flip = {"east": "west", "west": "east"}
    shapes: dict = {}
    for p in parts:
        if p.kind != "box":
            raise ValueError(f"mirror takes box parts; {p.name} is a {p.kind} (use both() of the sculpt style)")
        name = _swap(p.name)
        out.append(dataclasses.replace(
            p, name=name if name != p.name else p.name + "_r", bone=_swap(p.bone), lo=(-p.hi[0], p.lo[1], p.lo[2]),
            hi=(-p.lo[0], p.hi[1], p.hi[2]), frame=p.frame.mirror() if p.frame is not None else None,
            hide=tuple(flip.get(f, f) for f in p.hide), trim=((tuple((-x, y) for x, y in p.trim[0]), p.trim[1]) if p.trim else ()),
            normal_shape=shapes.setdefault(id(p.normal_shape), sdf.mirror_x(p.normal_shape)) if p.normal_shape else None))
    return out
