"""Voxelisation, greedy box partition, buried-face culling, cross-blob z-fight avoidance and atlas packing.

A blob's occupied cells are greedy-merged into a partition of boxes (no two same-facing coplanar faces of one
blob overlap). Each blob then tries sub-pixel grid offsets (multiples of 0.03 px) until none of its visible
faces lies within 0.012 px of a visible same-facing face of an earlier blob (the toolkit's model-check flags
0.01 px). Faces whose outside neighbour layer belongs to the same blob get no UV: GeckoLib builds no quad for
them, so they cost neither draw time nor atlas space.

FACE_AXES is the single source of truth for per-face UV direction (model space, seen from outside): the
direction in which u and v grow. It is GeckoLib 4.9.3's mapping, read from its quad builder and proven with a
UV test texture in a client (guide api). face_points() and the preview renderer both derive from it, so a
painter works in 3D and never thinks about UV orientation.

Oriented parts (Frame): a part with a frame is voxelised in its own unrotated local frame and every cube it makes
carries the frame as the GeckoLib cube `pivot` + `rotation`, so its steps follow the limb instead of the world axes.
Cube lo/hi, face names and UV stay local; face_points() and face_normal() return model-space values.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np

FACES = ("north", "south", "east", "west", "up", "down")
NORMALS = {"north": (0, 0, -1), "south": (0, 0, 1), "east": (1, 0, 0), "west": (-1, 0, 0), "up": (0, 1, 0), "down": (0, -1, 0)}
FACE_AXES = {
    "north": ((-1, 0, 0), (0, -1, 0)),
    "south": ((1, 0, 0), (0, -1, 0)),
    "east": ((0, 0, -1), (0, -1, 0)),
    "west": ((0, 0, 1), (0, -1, 0)),
    "up": ((-1, 0, 0), (0, 0, -1)),
    "down": ((-1, 0, 0), (0, 0, 1)),
}
STEP = 0.03
PLANE_WINDOW = 0.012
BUCKET = 0.005
# Two faces of different frames count as facing the same way when their normals differ by less than about 0.26
# degrees: over a 10 px face that tilt stays inside PLANE_WINDOW, so the GPU would still see one plane.
SAME_FACING = 1e-5
AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def rotation_matrix(rx, ry, rz) -> np.ndarray:
    """Rz @ Ry @ Rx for Blockbench degrees: GeckoLib's cube (and bone) rotation order."""
    a, b, c = (math.radians(v) for v in (rx, ry, rz))
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    X = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    Y = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    Z = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])
    return Z @ Y @ X


def euler_zyx(R) -> tuple:
    """Blockbench degrees (rx, ry, rz) with R = Rz @ Ry @ Rx."""
    b = math.asin(max(-1.0, min(1.0, -float(R[2, 0]))))
    if abs(math.cos(b)) > 1e-9:
        return (math.degrees(math.atan2(R[2, 1], R[2, 2])), math.degrees(b), math.degrees(math.atan2(R[1, 0], R[0, 0])))
    return (math.degrees(math.atan2(-R[1, 2], R[1, 1])), math.degrees(b), 0.0)


def _axis_angle(axis, degrees) -> np.ndarray:
    k = np.asarray(axis, float) / np.linalg.norm(axis)
    t = math.radians(degrees)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * (K @ K)


@dataclass(frozen=True)
class Frame:
    """Static rest orientation of one part: GeckoLib cube `pivot` (Blockbench px) and `rotation` (Blockbench degrees).

    Convention (GeckoLib 4.9.3, read from its bytecode: BakedModelFactory.Builtin.constructCube stores the JSON pivot
    as (-x, y, z) and the JSON rotation as radians(-rx, -ry, rz); GeoRenderer.renderCube multiplies the pose by
    T(pivot) Rz Ry Rx T(-pivot), RenderUtil.rotateMatrixAroundCube applying z, then y, then x): a local point p of the
    part lands at model-space point  pivot + Rz(rz) Ry(ry) Rx(rx) (p - pivot),  inside its bone, before the bone's own
    rest rotation and animation. The geometry JSON stores pivot [-x, y, z] and rotation [-rx, -ry, rz]
    (Bedrock layout, the same as bones). Values are rounded to 4 decimals on construction, so what the pipeline
    computes with is exactly what it writes.
    """
    pivot: tuple = (0.0, 0.0, 0.0)
    rotation: tuple = (0.0, 0.0, 0.0)

    def __post_init__(self):
        object.__setattr__(self, "pivot", tuple(round(float(v), 4) + 0.0 for v in self.pivot))
        object.__setattr__(self, "rotation", tuple(round(float(v), 4) + 0.0 for v in self.rotation))
        if len(self.pivot) != 3 or len(self.rotation) != 3:
            raise ValueError("Frame pivot and rotation need three values each")

    @property
    def R(self) -> np.ndarray:
        return rotation_matrix(*self.rotation)

    def to_world(self, P):
        """Local positions (..., 3) to model space."""
        p = np.asarray(self.pivot, float)
        return p + (np.asarray(P, float) - p) @ self.R.T

    def to_local(self, P):
        """Model-space positions (..., 3) to the part's local frame."""
        p = np.asarray(self.pivot, float)
        return p + (np.asarray(P, float) - p) @ self.R

    def vec_to_world(self, V):
        return np.asarray(V, float) @ self.R.T

    def vec_to_local(self, V):
        return np.asarray(V, float) @ self.R

    def local(self, point) -> tuple:
        """A model-space point (a knee, a tail tip) expressed in this frame: author the shape between local points.

        Frame coordinates are model coordinates turned about the pivot (local(pivot) == pivot), not offsets from it: a
        framed shape sits near the pivot, and one centred on the origin lands far from its bone."""
        return tuple(round(float(v), 6) + 0.0 for v in self.to_local(point))

    def mirror(self) -> "Frame":
        """The frame on the other side of the model (x -> -x): pivot x negated, rotation (rx, -ry, -rz), as rig
        mirroring does. Pair it with sdf.mirror_x on the local shape."""
        px, py, pz = self.pivot
        rx, ry, rz = self.rotation
        return Frame((-px, py, pz), (rx, -ry, -rz))

    def quarter_turns(self) -> bool:
        """True when every angle is a multiple of 90 degrees: the part's cubes are emitted axis-aligned instead."""
        return all(abs(a / 90.0 - round(a / 90.0)) < 1e-9 for a in self.rotation)

    def key(self) -> tuple:
        return (self.pivot, self.rotation)

    @classmethod
    def along(cls, a, b, axis: str = "+y", roll: float = 0.0) -> "Frame":
        """The frame pivoting at a whose local `axis` ("+y", "-y", "+x", "-x", "+z", "-z") runs from a toward b,
        turned by the smallest rotation, then rolled about that axis by `roll` degrees. Author the part straight along
        the axis from a and use frame.local(b) for its far end: a thigh hanging from the hip is
        `f = Frame.along(hip, knee, "-y")`, `capsule(hip, f.local(knee), r1, r2)`. Pick the axis closest to the
        direction (a leg "-y", an ear "+y", a tail "+z"): the turn is then small and continuous."""
        if axis not in AXES:
            raise ValueError(f"Frame.along axis must be one of {', '.join(AXES)}")
        u = np.asarray(AXES[axis], float)
        d = np.asarray(b, float) - np.asarray(a, float)
        if np.linalg.norm(d) < 1e-9:
            raise ValueError("Frame.along needs two different points")
        d = d / np.linalg.norm(d)
        v, c = np.cross(u, d), float(u @ d)
        s = float(np.linalg.norm(v))
        if s < 1e-12:
            # parallel: identity, or half a turn about an axis perpendicular to u
            R = np.eye(3) if c > 0 else _axis_angle((0, 0, 1) if abs(u[2]) < 0.5 else (0, 1, 0), 180.0)
        else:
            K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            R = np.eye(3) + K + (K @ K) * ((1 - c) / (s * s))
        if roll:
            R = R @ _axis_angle(u, roll)
        return cls(tuple(a), euler_zyx(R))


@dataclass
class Cube:
    name: str
    blob: str
    bone: str
    lo: tuple
    hi: tuple
    faces: list
    tpp: float
    material: str = ""
    uv: dict = field(default_factory=dict)
    frame: Frame | None = None      # oriented part: lo/hi and face names are in this frame
    inflate: float = 0.0            # grown by dezfight() to separate coplanar faces; geometry and UVs do not move

    def size(self):
        return tuple(self.hi[i] - self.lo[i] for i in range(3))


_FACE_PLANE = {"north": (2, -1), "south": (2, 1), "east": (0, 1), "west": (0, -1), "up": (1, 1), "down": (1, -1)}


def dezfight(cubes, eps: float = 0.01, bone_chains: dict | None = None) -> int:
    """Separate same-facing coplanar overlapping faces by inflating the smaller cube.

    Procedural generators produce coplanar faces in one rigid frame (authored boxes
    that share a plane), which model-check flags as z-fighting. Groups use model-check's
    rigid-frame key: the rest rotations of the bone chain (bone_chains: bone -> key, from
    the rig) plus the cube's own frame, so cubes of different unrotated bones (swap-group
    variants in one place) are compared like model-check compares them. Without
    bone_chains each bone is its own group (the old behaviour). Per group, every pair of same-facing faces within eps whose rectangles overlap gets
    resolved by growing the smaller cube's inflate to the bigger one's + 0.03 px,
    iterating until stable: no geometry or UV moves, and clean models are untouched
    (no cube gains inflate, so their geometry stays byte-identical). Returns how
    many cubes were inflated.
    """
    groups: dict = {}
    for cube in cubes:
        chain = bone_chains.get(cube.bone, cube.bone) if bone_chains is not None else cube.bone
        key = (chain, None if cube.frame is None else (cube.frame.pivot, cube.frame.rotation))
        groups.setdefault(key, []).append(cube)
    inflated = set()
    for _ in range(10):
        changed = False
        for members in groups.values():
            if len(members) < 2:
                continue
            for axis in range(3):
                sides = [b for b in range(3) if b != axis]
                for sign in (1, -1):
                    face = next((n for n, (a, s) in _FACE_PLANE.items() if a == axis and s == sign), None)
                    planes = sorted(((c.hi[axis] + c.inflate if sign > 0 else c.lo[axis] - c.inflate), i)
                                    for i, c in enumerate(members) if face in c.faces)
                    for pos, (plane, first) in enumerate(planes):
                        for other_plane, second in planes[pos + 1:]:
                            if other_plane - plane > eps:
                                break
                            a, b = members[first], members[second]
                            overlap = [min(a.hi[s] + a.inflate, b.hi[s] + b.inflate)
                                       - max(a.lo[s] - a.inflate, b.lo[s] - b.inflate) for s in sides]
                            if any(v <= 1e-3 for v in overlap):
                                continue
                            # equal planes within eps: grow the smaller cube (by inflated volume) past the bigger one
                            va = math.prod(a.size()[i] + 2 * a.inflate for i in range(3))
                            vb = math.prod(b.size()[i] + 2 * b.inflate for i in range(3))
                            small, big = (a, b) if va <= vb else (b, a)
                            grown = round(big.inflate + STEP, 4)
                            if grown > small.inflate:
                                small.inflate = grown
                                inflated.add(id(small))
                                changed = True
        if not changed:
            break
    return len(inflated)


def separate_frames(cubes, rounds: int = 12) -> tuple:
    """Separate coplanar overlapping faces between cubes of different rotation frames, the pairs dezfight() and
    model-check cannot compare: the smaller cube of each pair grows by STEP. Bones with rest rotations are compared in
    their unrotated frame, as the placer does. Returns (cubes inflated, {part: clashes left})."""
    grown = set()
    for turn in range(rounds + 1):
        rows = []
        for i, c in enumerate(cubes):
            lo = [v - c.inflate for v in c.lo]
            hi = [v + c.inflate for v in c.hi]
            for f in c.faces:
                q, n = _quad(lo, hi, f, c.frame)
                rows.append((i, q, n))
        N = np.array([n for _, _, n in rows])
        D = np.array([float(q[0] @ n) for _, q, n in rows])
        turned = [k for k, (i, _, _) in enumerate(rows) if cubes[i].frame is not None]
        pairs = set()
        for k in turned:
            near = np.nonzero((N @ N[k] > 1 - SAME_FACING) & (np.abs(D - D[k]) <= PLANE_WINDOW * 2))[0]
            for m in near:
                a, b = rows[k][0], rows[m][0]
                fa, fb = cubes[a].frame, cubes[b].frame
                if a == b or (fb is not None and fa.key() == fb.key()) or (min(a, b), max(a, b)) in pairs:
                    continue
                if _coplanar_overlap(rows[k][1], rows[k][2], rows[m][1], rows[m][2]):
                    pairs.add((min(a, b), max(a, b)))
        if not pairs or turn == rounds:
            break
        done = set()
        for a, b in sorted(pairs):
            size = [math.prod(v + 2 * cubes[i].inflate for v in cubes[i].size()) for i in (a, b)]
            small = a if size[0] <= size[1] else b
            if small not in done:                    # one step per round, or a cube in several pairs overshoots
                cubes[small].inflate = round(cubes[small].inflate + STEP, 4)
                done.add(small)
                grown.add(small)
    left: dict = {}
    for a, b in pairs:
        left[cubes[a].blob] = left.get(cubes[a].blob, 0) + 1
    return len(grown), left


def rest_chains(bones: list[dict]) -> dict:
    """bone -> rigid-frame key of its rest pose (model-check's): the (pivot, rotation) of every rotated bone on the
    path from the root; bones with no rotated ancestor share the model frame ()."""
    by = {b["name"]: b for b in bones}
    out: dict = {}

    def key(name):
        if name in out:
            return out[name]
        b = by[name]
        base = key(b["parent"]) if b.get("parent") in by else ()
        rot = tuple(round(float(v), 4) for v in (b.get("rotation") or (0, 0, 0)))
        out[name] = base + (((tuple(round(float(v), 4) for v in b["pivot"]), rot),) if any(rot) else ())
        return out[name]
    for name in by:
        key(name)
    return out


def voxelize(shape, cell: float, offset: float = 0.0):
    lo, hi = np.asarray(shape.bounds[0]), np.asarray(shape.bounds[1])
    n = np.maximum(1, np.ceil((hi - lo) / cell - 1e-6).astype(int))
    if int(np.prod(n)) > 4_000_000:
        raise ValueError(f"grid {n} too large; raise the cell size")
    origin = (lo + hi) / 2 - n * cell / 2 + offset
    xs = origin[0] + (np.arange(n[0]) + 0.5) * cell
    ys = origin[1] + (np.arange(n[1]) + 0.5) * cell
    zs = origin[2] + (np.arange(n[2]) + 0.5) * cell
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    return shape(X, Y, Z) < 0, origin


def partition(occ: np.ndarray, order: str = "yxz"):
    axes = ["xyz".index(ch) for ch in order]
    left = occ.copy()
    n = occ.shape
    boxes = []
    for i, j, k in np.argwhere(occ):
        if not left[i, j, k]:
            continue
        lo, hi = [i, j, k], [i + 1, j + 1, k + 1]
        for ax in axes:
            while hi[ax] < n[ax]:
                sl = [slice(lo[0], hi[0]), slice(lo[1], hi[1]), slice(lo[2], hi[2])]
                sl[ax] = slice(hi[ax], hi[ax] + 1)
                if left[tuple(sl)].all():
                    hi[ax] += 1
                else:
                    break
        left[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]] = False
        boxes.append((lo, hi))
    return boxes


def buried(occ: np.ndarray, lo, hi) -> set:
    names = {(0, -1): "west", (0, 1): "east", (1, -1): "down", (1, 1): "up", (2, -1): "north", (2, 1): "south"}
    out = set()
    n = occ.shape
    for ax in range(3):
        for side in (-1, 1):
            layer = lo[ax] - 1 if side < 0 else hi[ax]
            if layer < 0 or layer >= n[ax]:
                continue
            sl = [slice(lo[0], hi[0]), slice(lo[1], hi[1]), slice(lo[2], hi[2])]
            sl[ax] = slice(layer, layer + 1)
            if occ[tuple(sl)].all():
                out.add(names[(ax, side)])
    return out


def _face_planes(lo, hi, faces):
    for f in faces:
        ax = {"west": 0, "east": 0, "down": 1, "up": 1, "north": 2, "south": 2}[f]
        sign = 1 if f in ("east", "up", "south") else -1
        plane = hi[ax] if sign > 0 else lo[ax]
        rect = tuple((lo[b], hi[b]) for b in range(3) if b != ax)
        yield ax, sign, plane, rect


def _quad(lo, hi, face, frame=None):
    """Model-space corners (4, 3) and unit normal of one cube face."""
    q = np.array([c for c, _ in face_corners(lo, hi, face)], float)
    n = np.asarray(NORMALS[face], float)
    if frame is None:
        return q, n
    return frame.to_world(q), frame.vec_to_world(n)


def _coplanar_overlap(qa, na, qb, nb) -> bool:
    """Two convex face quads face the same way, lie within PLANE_WINDOW of one plane and overlap by more than
    1e-3 px across every separating axis (the same threshold as the axis-aligned rectangle test)."""
    if float(na @ nb) < 1 - SAME_FACING:
        return False
    if np.abs((qb - qa[0]) @ na).max() > PLANE_WINDOW or np.abs((qa - qb[0]) @ nb).max() > PLANE_WINDOW:
        return False
    u = np.cross(na, (1.0, 0.0, 0.0) if abs(na[0]) < 0.9 else (0.0, 1.0, 0.0))
    u /= np.linalg.norm(u)
    v = np.cross(na, u)
    A = np.stack([qa @ u, qa @ v], -1)
    B = np.stack([qb @ u, qb @ v], -1)
    for poly in (A, B):
        for i in range(2):
            e = poly[i + 1] - poly[i]
            axis = np.array([-e[1], e[0]])
            if not axis.any():
                continue
            pa, pb = A @ axis, B @ axis
            if (min(pa.max(), pb.max()) - max(pa.min(), pb.min())) / np.linalg.norm(axis) <= 1e-3:
                return False
    return True


class Placer:
    """Tracks visible faces of placed blobs to pick a clash-free sub-pixel offset for each new blob.

    Axis-aligned cubes use plane buckets per (axis, sign). Faces of oriented parts are kept as model-space quads and
    compared by normal and plane with every face, axis-aligned ones included: a rotation about one axis leaves the two
    faces normal to that axis world-aligned (a limb tilted forward keeps its east and west faces parallel to the
    pelvis sides), so "rotated faces are never coplanar with axis-aligned ones" is false and is not assumed. The
    toolkit's model-check only compares cubes of one rotation frame, so these cross-frame clashes are counted here
    (`frame_clashes` in the model report) and fail `model --validate`. Frames whose angles are all multiples of 90
    degrees never reach this path: their cubes are emitted axis-aligned (see _orient)."""

    def __init__(self):
        self.placed = {}
        self._quads = []        # (corners (4, 3), normal (3,)) of oriented faces
        self._arrays = None
        self.last_framed = 0    # clashes of the last placed candidate that involve an oriented face

    def _oriented_arrays(self):
        if self._arrays is None:
            N = np.array([n for _, n in self._quads], float)
            D = np.array([float(q[0] @ n) for q, n in self._quads])
            self._arrays = (N, D)
        return self._arrays

    def _hits_oriented(self, q, n) -> int:
        if not self._quads:
            return 0
        N, D = self._oriented_arrays()
        near = np.nonzero((N @ n > 1 - SAME_FACING) & (np.abs(D - float(q[0] @ n)) <= PLANE_WINDOW * 2))[0]
        return sum(1 for i in near if _coplanar_overlap(q, n, self._quads[i][0], self._quads[i][1]))

    def _hits_axis(self, q, n) -> int:
        """An oriented face against the axis-aligned buckets (only when its normal is world-aligned)."""
        ax = int(np.argmax(np.abs(n)))
        if abs(n[ax]) < 1 - SAME_FACING:
            return 0
        sign = 1 if n[ax] > 0 else -1
        plane = float(q[:, ax].mean())
        span = int(np.ceil(PLANE_WINDOW * 2 / BUCKET)) + 1
        unit = np.zeros(3)
        unit[ax] = sign
        sides = [b for b in range(3) if b != ax]
        count = 0
        for key in ((ax, sign, round(plane / BUCKET) + d) for d in range(-span, span + 1)):
            for op, orect in self.placed.get(key, ()):
                lo, hi = [0.0] * 3, [0.0] * 3
                lo[ax] = hi[ax] = op
                for b, (r0, r1) in zip(sides, orect):
                    lo[b], hi[b] = r0, r1
                face = NAMES_BY_NORMAL[(ax, sign)]
                if _coplanar_overlap(q, n, _quad(lo, hi, face)[0], unit):
                    count += 1
        return count

    def count(self, cand) -> tuple:
        """(all clashes, clashes involving an oriented face) of a candidate placement."""
        count = framed = 0
        span = int(np.ceil(PLANE_WINDOW / BUCKET)) + 1
        for entry in cand:
            lo, hi, faces = entry[:3]
            frame = entry[3] if len(entry) > 3 else None
            if frame is None:
                for ax, sign, plane, rect in _face_planes(lo, hi, faces):
                    b = round(plane / BUCKET)
                    for key in ((ax, sign, b + d) for d in range(-span, span + 1)):
                        for op, orect in self.placed.get(key, ()):
                            if abs(op - plane) <= PLANE_WINDOW and all(min(a[1], c[1]) - max(a[0], c[0]) > 1e-3 for a, c in zip(rect, orect)):
                                count += 1
                if self._quads:
                    for f in faces:
                        hit = self._hits_oriented(*_quad(lo, hi, f))
                        count += hit
                        framed += hit
            else:
                for f in faces:
                    q, n = _quad(lo, hi, f, frame)
                    hit = self._hits_oriented(q, n) + self._hits_axis(q, n)
                    count += hit
                    framed += hit
        return count, framed

    def conflicts(self, cand) -> int:
        return self.count(cand)[0]

    def add(self, cand):
        for entry in cand:
            lo, hi, faces = entry[:3]
            frame = entry[3] if len(entry) > 3 else None
            if frame is None:
                for ax, sign, plane, rect in _face_planes(lo, hi, faces):
                    self.placed.setdefault((ax, sign, round(plane / BUCKET)), []).append((plane, rect))
            else:
                for f in faces:
                    self._quads.append(_quad(lo, hi, f, frame))
                self._arrays = None


NAMES_BY_NORMAL = {(0, 1): "east", (0, -1): "west", (1, 1): "up", (1, -1): "down", (2, 1): "south", (2, -1): "north"}


def _orient(cand, frame):
    """Attach the frame to local candidate boxes. A frame of quarter turns is normalised away: each box becomes the
    axis-aligned box it lands on, with its faces renamed to the model-space directions they point in, so it joins
    the ordinary plane buckets and model-check compares it with the rest of the bone."""
    if frame is None:
        return cand
    if not frame.quarter_turns():
        return [(lo, hi, faces, frame) for lo, hi, faces in cand]
    R = np.rint(frame.R)
    out = []
    for lo, hi, faces in cand:
        corners = frame.to_world(np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]))
        low = tuple(round(float(v), 4) + 0.0 for v in corners.min(0))
        high = tuple(round(float(v), 4) + 0.0 for v in corners.max(0))
        named = set()
        for f in faces:
            n = R @ np.asarray(NORMALS[f], float)
            ax = int(np.argmax(np.abs(n)))
            named.add(NAMES_BY_NORMAL[(ax, 1 if n[ax] > 0 else -1)])
        out.append((low, high, [f for f in FACES if f in named]))
    return out


def _cubes(name, bone, tpp, material, cand, single=False):
    cubes = []
    for i, entry in enumerate(cand):
        lo, hi, faces = entry[:3]
        if not faces and not single:
            continue
        cname = name if single else f"{name}_{i}"
        if len(entry) > 3:
            cubes.append(Cube(cname, name, bone, lo, hi, faces, tpp, material, frame=entry[3]))
        else:
            cubes.append(Cube(cname, name, bone, lo, hi, faces, tpp, material))
    return cubes


def voxel_blob(placer: Placer, name, shape, cell, bone, tpp, material="", orders=("yxz", "xyz", "zyx"), hide_faces=(), frame=None):
    """Voxelise one blob; returns (cubes, clashes, offset). Tries three greedy orders and keeps the fewest boxes.
    With a frame the shape is voxelised in the part's local frame (hide_faces name local faces) and its cubes carry
    the frame; placer.last_framed holds the clashes that involve oriented faces."""
    best = None
    # fine cells search finer offsets (still wider than PLANE_WINDOW), or a small part runs out of clash-free shifts
    step = max(PLANE_WINDOW * 1.1, min(STEP, cell / 12))
    for attempt in range(max(1, int(cell / step))):
        off = step * attempt
        occ, origin = voxelize(shape, cell, off)
        if not occ.any():
            raise ValueError(f"blob {name} is empty at cell {cell}")
        bestp = None
        for order in orders:
            parts = partition(occ, order)
            if bestp is None or len(parts) < len(bestp):
                bestp = parts
        cand = []
        for lo, hi in bestp:
            low = tuple(round(float(origin[a] + lo[a] * cell), 4) for a in range(3))
            high = tuple(round(float(origin[a] + hi[a] * cell), 4) for a in range(3))
            b = buried(occ, lo, hi) | set(hide_faces)
            cand.append((low, high, [f for f in FACES if f not in b]))
        cand = _orient(cand, frame)
        clashes, framed = placer.count(cand)
        if best is None or clashes < best[0]:
            best = (clashes, off, cand, framed)
        if clashes == 0:
            break
    clashes, off, cand, placer.last_framed = best
    placer.add(cand)
    return _cubes(name, bone, tpp, material, cand), clashes, off


def box_part(placer: Placer, name, lo, hi, bone, tpp, material="", faces=FACES, frame=None):
    """One hand-placed box (plates, eyes, buckles). Returns (cubes, clashes). With a frame, lo/hi and faces are
    local to it."""
    cand = _orient([(tuple(map(float, lo)), tuple(map(float, hi)), list(faces))], frame)
    clashes, placer.last_framed = placer.count(cand)
    placer.add(cand)
    return _cubes(name, bone, tpp, material, cand, single=True), clashes


CORNERS = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]


def face_dims(face, size):
    w, h, d = size
    return {"north": (w, h), "south": (w, h), "east": (d, h), "west": (d, h), "up": (w, d), "down": (w, d)}[face]


def face_corners(lo, hi, face):
    """The four corners of a face as (point, (s, t)) for (0,0), (1,0), (1,1), (0,1): s along u, t along v."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    n = np.asarray(NORMALS[face], float)
    u, v = (np.asarray(d, float) for d in FACE_AXES[face])
    origin = np.where(n > 0, hi, lo).astype(float)
    for d in (u, v):
        ax = int(np.argmax(np.abs(d)))
        origin[ax] = lo[ax] if d[ax] > 0 else hi[ax]
    su = float(np.abs(u) @ (hi - lo))
    sv = float(np.abs(v) @ (hi - lo))
    return [(tuple(origin + u * su * s + v * sv * t), (s, t)) for s, t in ((0, 0), (1, 0), (1, 1), (0, 1))]


def face_points(cube: Cube, face: str, w: int, h: int):
    """Rest-pose 3D positions (h, w, 3) of the texel centres of one face."""
    lo, hi = np.asarray(cube.lo, float), np.asarray(cube.hi, float)
    n = np.asarray(NORMALS[face], float)
    u, v = (np.asarray(d, float) for d in FACE_AXES[face])
    origin = np.where(n > 0, hi, lo).astype(float)
    for d in (u, v):
        ax = int(np.argmax(np.abs(d)))
        origin[ax] = lo[ax] if d[ax] > 0 else hi[ax]
    su = float(np.abs(u) @ (hi - lo))
    sv = float(np.abs(v) @ (hi - lo))
    S, T = np.meshgrid((np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h)
    pts = origin + S[..., None] * (u * su) + T[..., None] * (v * sv)
    if cube.frame is not None:
        return cube.frame.to_world(pts)
    return pts


def face_normal(cube: Cube, face: str) -> np.ndarray:
    """Model-space unit normal of one face (rotated with the cube's frame)."""
    n = np.asarray(NORMALS[face], float)
    return n if cube.frame is None else cube.frame.vec_to_world(n)


def pack(rects, max_size=4096):
    """Shelf-pack (w, h) rectangles into a power-of-two square-ish atlas."""
    area = sum(w * h for w, h in rects)
    width = 64
    while width * width < area * 1.18 or width < max((w for w, _ in rects), default=1):
        width *= 2
    while True:
        order = sorted(range(len(rects)), key=lambda i: (-rects[i][1], -rects[i][0]))
        pos = [None] * len(rects)
        x = y = shelf = 0
        for i in order:
            w, h = rects[i]
            if x + w > width:
                x, y, shelf = 0, y + shelf, 0
            pos[i] = (x, y)
            x += w
            shelf = max(shelf, h)
        height = 64
        while height < y + shelf:
            height *= 2
        if height <= width:
            break
        width *= 2
        if width > max_size:
            raise ValueError("atlas overflow: lower texels per pixel or raise the cell size")
    return pos, width, height


def assign_uv(cubes, charts=()):
    """Place every cube face, and every mesh chart (lib/mesh.py unwrap), in one atlas. Returns its size."""
    rects, owners = [], []
    for c in cubes:
        for f in c.faces:
            fw, fh = face_dims(f, c.size())
            rects.append((max(1, round(fw * c.tpp)), max(1, round(fh * c.tpp))))
            owners.append((c, f))
    pos, W, H = pack(rects + [c["size"] for c in charts])
    for (c, f), (x, y), (w, h) in zip(owners, pos, rects):
        c.uv[f] = (x, y, w, h)
    for chart, at in zip(charts, pos[len(rects):]):
        chart["at"] = at
    return W, H
