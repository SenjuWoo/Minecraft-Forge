"""Real surfaces for Part(kind="mesh"): quads with any corners, smooth or creased light, on the same bones as cubes.

A mesh part takes a Mesh (`mesh=`) or an implicit shape (`shape=`, meshed at `cell`). Makers here: surface (any
lib/sdf.py shape), tube, lathe, sheet, load_obj (a model made in Blender or another editor). Mesh methods move, turn,
mirror, bend (mapped) and smooth (subdivided) what they return, and a Mesh you fill with your own V and Q is as good.
Coordinates are model pixels, y up, front -Z; corners run counter-clockwise seen from outside; a triangle repeats its last
corner.

UVs and paint need nothing from the author. unwrap() cuts the surface into charts by the direction it faces, so
Ctx.face, the texel grid and the materials work as on cubes; the painter fills every texel from its 3D position. GeckoLib
draws the result through the kit's MeshModels class, which must be in the mod (kit geomob writes it).

What a mesh costs: four vertices a quad, drawn every frame like a cube face. What it does not do: bend inside itself. A part
is rigid on one bone, so a limb that bends is still two parts that overlap at the joint, or a chain of short ones.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .voxel import FACE_AXES, FACES, NORMALS

CREASE = 40.0          # degrees between neighbouring faces from which an edge is drawn hard
MAX_GRID = 3_000_000
PAD = 1                # texels around every chart: the game samples the nearest texel without mipmaps
_AXES = np.array([NORMALS[f] for f in FACES], float)
_U = np.array([FACE_AXES[f][0] for f in FACES], float)
_V = np.array([FACE_AXES[f][1] for f in FACES], float)


def _unit(a):
    a = np.asarray(a, float)
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


@dataclass
class Mesh:
    """Points V (n, 3) and faces Q of 3 or 4 point numbers. N (m, 4, 3): a normal per corner, which surface, tube, lathe and OBJ
    files bring; None works them out from the faces, with edges sharper than CREASE left hard. A part's `crease` replaces
    either."""
    V: np.ndarray
    Q: np.ndarray
    N: np.ndarray | None = None

    def __post_init__(self):
        self.V = np.asarray(self.V, float).reshape(-1, 3)
        rows = [list(q) for q in self.Q]
        if any(len(q) not in (3, 4) for q in rows):
            raise ValueError("Mesh: every row of Q names 3 or 4 points; split larger polygons")
        self.Q = np.asarray([q + q[-1:] * (4 - len(q)) for q in rows], np.int64).reshape(-1, 4)
        if not np.isfinite(self.V).all():
            raise ValueError(f"Mesh: point {int(np.argwhere(~np.isfinite(self.V))[0, 0])} is not a finite number")
        if self.N is not None:
            self.N = np.asarray(self.N, float).reshape(-1, 4, 3)
            if len(self.N) != len(self.Q):
                raise ValueError(f"N has {len(self.N)} quads, Q has {len(self.Q)}")
        if len(self.Q) and (self.Q.min() < 0 or self.Q.max() >= len(self.V)):
            raise ValueError("Q names a point that V does not have")

    def bounds(self):
        """((x0, y0, z0), (x1, y1, z1)) of the points the quads use."""
        P = self.V[np.unique(self.Q)]
        return tuple(float(v) for v in P.min(0)), tuple(float(v) for v in P.max(0))

    def mapped(self, fn) -> "Mesh":
        """Every point through fn(V) -> V: bend, twist, taper, sag, swell. Normals are worked out again."""
        return Mesh(np.asarray(fn(self.V.copy()), float), self.Q)

    def moved(self, by) -> "Mesh":
        """The mesh shifted by (x, y, z)."""
        return replace(self, V=self.V + np.asarray(by, float))

    def turned(self, frame) -> "Mesh":
        """The mesh authored in a lib.voxel.Frame, in model space."""
        return replace(self, V=frame.to_world(self.V), N=None if self.N is None else frame.vec_to_world(self.N))

    def mirror_x(self) -> "Mesh":
        """The same surface on the other side of the model (x -> -x), still facing outward."""
        flip = np.array([-1.0, 1.0, 1.0])
        triangle = self.Q[:, 2] == self.Q[:, 3]
        order = np.where(triangle[:, None], (0, 2, 1, 1), (0, 3, 2, 1))      # turned round on the diagonal the game splits it by
        N = None if self.N is None else np.take_along_axis(self.N, order[..., None], 1) * flip
        return Mesh(self.V * flip, np.take_along_axis(self.Q, order, 1), N)

    def flipped(self) -> "Mesh":
        """Inside out."""
        out = self.mirror_x()
        return Mesh(self.V, out.Q)

    def subdivided(self, times: int = 1) -> "Mesh":
        """Catmull-Clark smoothing: a coarse cage of quads becomes a rounded surface through four times as many each time.
        Open edges stay open and are smoothed along themselves."""
        out = self
        for _ in range(times):
            out = _catmull_clark(out)
        return out


def merged(*meshes: Mesh) -> Mesh:
    """Several meshes as one part. Their surfaces are not cut where they cross; union the shapes for that (lib/sdf.py)."""
    base, V, Q, N = 0, [], [], []
    for m in meshes:
        V.append(m.V)
        Q.append(m.Q + base)
        N.append(corner_normals(m))
        base += len(m.V)
    return Mesh(np.concatenate(V), np.concatenate(Q), np.concatenate(N))


# ------------------------------------------------------------------ measures
def face_normals(V, Q):
    """(unit normals (m, 3), areas (m,)) of the quads."""
    a, b, c, d = (V[Q[:, i]] for i in range(4))
    n = np.cross(c - a, d - b)
    length = np.linalg.norm(n, axis=1)
    return n / np.maximum(length, 1e-12)[:, None], length / 2


def corner_normals(mesh: Mesh, crease: float = CREASE):
    """(m, 4, 3): the area-weighted mean of the faces around each corner that lie within `crease` degrees of its own."""
    if mesh.N is not None:
        return _unit(mesh.N)
    fn, area = face_normals(mesh.V, mesh.Q)
    m = len(mesh.Q)
    face = np.repeat(np.arange(m), 4)
    vert = mesh.Q.reshape(-1)
    order = np.argsort(vert, kind="stable")
    count = np.bincount(vert, minlength=len(mesh.V))
    start = np.concatenate([[0], np.cumsum(count)[:-1]])
    slot = np.arange(len(vert)) - start[vert[order]]
    table = np.full((len(mesh.V), max(int(count.max(initial=1)), 1)), -1, np.int64)
    table[vert[order], slot] = face[order]
    near = table[vert]
    use = (near >= 0) & (np.einsum("ckx,cx->ck", fn[near], fn[face]) >= math.cos(math.radians(crease)) - 1e-9)
    total = (fn[near] * (area[near] * use)[..., None]).sum(1)
    weak = np.linalg.norm(total, axis=1) < 1e-9
    total[weak] = fn[face][weak]
    return _unit(total).reshape(m, 4, 3)


def _edges(Q):
    """Directed edges (k, 2) and the quad each belongs to, without the closing edge of a triangle."""
    e = np.stack([Q, np.roll(Q, -1, axis=1)], -1).reshape(-1, 2)
    own = np.repeat(np.arange(len(Q)), 4)
    keep = e[:, 0] != e[:, 1]
    return e[keep], own[keep]


def _welded(V, Q):
    """Q with points in the same place counted as one."""
    _, same = np.unique(np.round(np.asarray(V, float), 4), axis=0, return_inverse=True)
    return same.reshape(-1)[np.asarray(Q, np.int64)]


def open_edges(mesh: Mesh) -> int:
    """How many edges belong to one quad only (points in the same place count as one): 0 is a closed surface."""
    e, _ = _edges(_welded(mesh.V, mesh.Q))
    _, count = np.unique(np.sort(e, axis=1), axis=0, return_counts=True)
    return int((count == 1).sum())


def pieces(V, Q) -> np.ndarray:
    """Which connected piece every quad belongs to: (m,) numbers from 0. Quads that share an edge are one piece."""
    e, own = _edges(_welded(V, Q))
    key = np.sort(e, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    k, o = key[order], own[order]
    twin = (k[1:] == k[:-1]).all(1)
    return _components(len(Q), np.stack([o[:-1][twin], o[1:][twin]], 1))


def open_quads(V, Q) -> np.ndarray:
    """(m,) True for the quads of a piece with an open edge: a single layer, or a shell with a hole."""
    Q, piece = np.asarray(Q, np.int64), pieces(V, Q)
    gaps = np.array([open_edges(Mesh(V, Q[piece == p])) > 0 for p in range(piece.max() + 1)])
    return gaps[piece]


def volume(mesh: Mesh) -> float:
    """Signed volume: negative when a closed surface is inside out."""
    a, b, c, d = (mesh.V[mesh.Q[:, i]] for i in range(4))
    return float((np.einsum("ij,ij->i", a, np.cross(b, c)) + np.einsum("ij,ij->i", a, np.cross(c, d))).sum() / 6)


def curvature(V, Q, N):
    """(m, 4) mean curvature per corner in 1/px, positive on bumps, from how the normals turn along the edges."""
    a, b = Q, np.roll(Q, -1, axis=1)
    d = V[b] - V[a]
    turn = ((np.roll(N, -1, axis=1) - N) * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-6)
    turn = np.where(a == b, 0.0, turn)
    total, count = np.zeros(len(V)), np.zeros(len(V))
    for ends in (a, b):
        np.add.at(total, ends.reshape(-1), turn.reshape(-1))
        np.add.at(count, ends.reshape(-1), (a != b).reshape(-1))
    return (total / np.maximum(count, 1))[Q]


# ------------------------------------------------------------------ makers
def _gradient(shape, P, h):
    g = []
    for i in range(3):
        d = np.zeros(3)
        d[i] = h
        a, b = P + d, P - d
        g.append((shape(a[:, 0], a[:, 1], a[:, 2]) - shape(b[:, 0], b[:, 1], b[:, 2])) / (2 * h))
    return np.stack(g, -1)


def surface(shape, cell: float = 1.0, crease: float = CREASE) -> Mesh:
    """The surface of an implicit shape (lib/sdf.py) as quads about `cell` px wide. Round forms come out round, cut edges
    (intersect, subtract, a plain union) stay sharp. Detail thinner than one cell is lost: lower cell for it, or give fine
    detail a part of its own."""
    if not cell > 0:
        raise ValueError(f"surface: cell is {cell}, it has to be above 0 px")
    lo, hi = np.asarray(shape.bounds[0], float), np.asarray(shape.bounds[1], float)
    if not np.isfinite(hi - lo).all():
        raise ValueError("surface: the shape has no bounds (a halfspace needs intersect with a bounded shape)")
    n = np.ceil((hi - lo) / cell - 1e-6).astype(int) + 4         # grid points, at least one cell of air on every side
    if int(np.prod(n.astype(float))) > MAX_GRID:
        raise ValueError(f"surface: a grid of {n.tolist()} points is too large; raise cell, or bound the shape (intersect)")
    origin = (lo + hi) / 2 - (n - 1) * cell / 2
    axes = [origin[i] + np.arange(n[i]) * cell for i in range(3)]
    inside = shape(*np.meshgrid(*axes, indexing="ij")) < 0
    if not inside.any():
        raise ValueError(f"surface: nothing of the shape is found at cell {cell} (it is thinner than one cell)")
    rim = [np.take(inside, side, axis=ax).any() for ax in range(3) for side in (0, -1)]
    if any(rim):
        raise ValueError("surface: the shape reaches past its bounds (a halfspace needs intersect with a bounded shape)")
    h = 0.02 * cell
    points, normals, cells, quads = [], [], [], []
    size = n - 1                                                 # cells per axis
    base = 0
    for ax in range(3):
        b, c = (ax + 1) % 3, (ax + 2) % 3
        first = np.take(inside, range(0, n[ax] - 1), axis=ax)
        second = np.take(inside, range(1, n[ax]), axis=ax)
        at = np.argwhere(first != second)
        if not len(at):
            continue
        a_in = first[tuple(at.T)]
        P0 = origin + at * cell
        step = np.zeros(3)
        step[ax] = cell
        near, far = np.zeros(len(at)), np.ones(len(at))          # bisection: the values of a shape are not true distances
        for _ in range(12):
            mid = (near + far) / 2
            M = P0 + step * mid[:, None]
            same = (shape(M[:, 0], M[:, 1], M[:, 2]) < 0) == a_in
            near, far = np.where(same, mid, near), np.where(same, far, mid)
        P = P0 + step * ((near + far) / 2)[:, None]
        points.append(P)
        normals.append(_unit(_gradient(shape, P, h)))
        ring = []
        for db, dc in ((-1, -1), (0, -1), (0, 0), (-1, 0)):      # counter-clockwise around the axis
            q = at.copy()
            q[:, b] += db
            q[:, c] += dc
            ring.append(np.ravel_multi_index(tuple(q.T), tuple(size)))
        ring = np.stack(ring, 1)
        cells.append(ring)
        quads.append(np.where(a_in[:, None], ring, ring[:, ::-1]))
        base += len(at)
    P, G, cells, quads = (np.concatenate(v) for v in (points, normals, cells, quads))
    used, where = np.unique(quads, return_inverse=True)
    Q = where.reshape(-1, 4)
    own = np.searchsorted(used, cells)                           # (edge, 4): the cells each crossing belongs to
    k = len(used)

    def total(values):                                           # sum per cell over its crossings
        return np.bincount(own.reshape(-1), np.repeat(values, 4), k)
    count = total(np.ones(len(P)))
    mean = np.stack([total(P[:, i]) for i in range(3)], -1) / count[:, None]
    lean = np.stack([total(G[:, i]) for i in range(3)], -1)
    sharp = np.linalg.norm(lean, axis=1) / count < math.cos(math.radians(crease / 2))
    A = np.zeros((k, 3, 3))
    for i in range(3):
        for j in range(3):
            A[:, i, j] = total(G[:, i] * G[:, j])
    plane = (G * P).sum(1)
    rhs = np.stack([total(G[:, i] * plane) for i in range(3)], -1) - np.einsum("kij,kj->ki", A, mean)
    offset = np.linalg.solve(A + np.eye(3) * (0.05 * count)[:, None, None], rhs[..., None])[..., 0]
    middle = origin + (np.stack(np.unravel_index(used, tuple(size)), -1) + 0.5) * cell
    V = np.where(sharp[:, None], np.clip(mean + offset, middle - cell / 2, middle + cell / 2), mean)
    smooth = ~sharp
    for _ in range(3):                                           # the rest settle on the surface itself
        S = V[smooth]
        g = _gradient(shape, S, h)
        f = shape(S[:, 0], S[:, 1], S[:, 2])
        by = -g * (f / np.maximum((g * g).sum(1), 1e-9))[:, None]
        by *= np.minimum(1.0, 0.5 * cell / np.maximum(np.linalg.norm(by, axis=1), 1e-9))[:, None]
        V[smooth] = S + by
    # split each quad along the diagonal that lies closer to the surface (the game splits it from its first corner)
    off = [np.abs(shape(*((V[Q[:, i]] + V[Q[:, i + 2]]) / 2).T)) for i in (0, 1)]
    turn = off[1] < off[0] - 1e-9
    Q[turn] = np.roll(Q[turn], -1, axis=1)
    out = Mesh(V, Q)
    N = corner_normals(out, crease)
    fn = face_normals(V, Q)[0]
    G = _unit(_gradient(shape, V, h))[Q]
    exact = (np.einsum("qcx,qx->qc", G, fn) > math.cos(math.radians(crease))) & ~sharp[Q]
    return Mesh(V, Q, np.where(exact[..., None], G, N))


def _spline(P, steps):
    """Catmull-Rom points through the rows of P, `steps` per span."""
    P = np.asarray(P, float)
    if steps <= 1 or len(P) < 3:
        return P if steps <= 1 else np.concatenate([P[:1] + (P[1:] - P[:1]) * t for t in np.linspace(0, 1, steps + 1)[:, None, None]])
    E = np.concatenate([2 * P[:1] - P[1:2], P, 2 * P[-1:] - P[-2:-1]])
    out = []
    for i in range(1, len(E) - 2):
        a, b, c, d = E[i - 1], E[i], E[i + 1], E[i + 2]
        for t in np.arange(steps) / steps:
            out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(out + [P[-1]])


def _round(m: Mesh, sides: int) -> Mesh:
    """Smooth light around a turned form whatever its number of sides; four or five sides stay flat ones."""
    return replace(m, N=corner_normals(m, max(CREASE, 360 / sides + 5))) if sides > 5 else m


def _rings(rings, start=None, end=None):
    """Quads over rings of equal length (rows of points); start / end: a point that closes that side."""
    k, count = len(rings), len(rings[0])
    V, Q = list(np.concatenate(rings)), []
    j = np.arange(count)
    n = (j + 1) % count
    for i in range(k - 1):
        a, b = i * count, (i + 1) * count
        Q.append(np.stack([a + j, a + n, b + n, b + j], 1))
    if start is not None:
        V.append(np.asarray(start, float))
        Q.append(np.stack([n, j, np.full(count, len(V) - 1), np.full(count, len(V) - 1)], 1))
    if end is not None:
        V.append(np.asarray(end, float))
        a = (k - 1) * count
        Q.append(np.stack([a + j, a + n, np.full(count, len(V) - 1), np.full(count, len(V) - 1)], 1))
    return Mesh(np.array(V), np.concatenate(Q))


def tube(points, radii, sides: int = 8, caps=("round", "round"), steps: int = 1, up=(0, 0, -1), around=None) -> Mesh:
    """A surface swept along a line of points: limbs, tails, horns, hair locks, ropes, claws.

    radii: one number, or one per point; each is r or (r toward `up`, r across it), and 0 at an end makes a tip. With two points
    (3, 1) is one radius per end; a flattened tube is [(3, 1), (3, 1)]. caps: "round",
    "flat" or "open" for the start and the end. steps: points added between two given ones on a smooth curve (radii too).
    up: the direction the first number of a radius pair points in, carried along the line without twist. around(s, angle)
    -> factor on the radius (s 0..1 along the line, angle in radians from `up`, both arrays): muscles, ridges, fluting."""
    P = np.asarray(points, float)
    if len(P) < 2:
        raise ValueError("tube needs at least two points")
    r = [radii] * len(P) if np.isscalar(radii) or (isinstance(radii, tuple) and len(radii) == 2 and len(P) != 2) else list(radii)
    if len(r) != len(P):
        raise ValueError(f"tube: {len(r)} radii for {len(P)} points")
    r = np.array([(v, v) if np.isscalar(v) else tuple(v) for v in r], float)
    P, r = _spline(P, steps), np.maximum(_spline(r, steps), 0.0)
    d = np.diff(P, axis=0)
    if (np.linalg.norm(d, axis=1) < 1e-9).any():
        raise ValueError("tube: two points in one place")
    d = _unit(d)
    T = _unit(np.concatenate([d[:1], d[:-1] + d[1:], d[-1:]]))
    u = np.asarray(up, float)
    if np.linalg.norm(np.cross(u, T[0])) < 1e-3 * max(np.linalg.norm(u), 1e-9):
        u = np.array([0.0, 1.0, 0.0]) if abs(T[0][1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    length = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    angle = 2 * np.pi * np.arange(sides) / sides
    rings, frames = [], []
    for i in range(len(P)):
        u = _unit(u - T[i] * (u @ T[i]))
        frames.append((u, np.cross(T[i], u)))
        f = np.ones(sides) if around is None else np.broadcast_to(np.asarray(around(np.full(sides, length[i] / length[-1]), angle), float), (sides,))
        rings.append(P[i] + (np.cos(angle) * r[i, 0] * f)[:, None] * frames[i][0] + (np.sin(angle) * r[i, 1] * f)[:, None] * frames[i][1])
    tips = [None, None]
    cap = {}
    for side, i, way in ((0, 0, -1), (1, len(P) - 1, 1)):
        if r[i].max() < 1e-6:
            tips[side] = P[i]
            cap[side] = "tip"
        elif caps[side] == "flat":
            tips[side] = P[i]
        elif caps[side] == "round":
            tall = float(r[i].min())
            more = [P[i] + (rings[i] - P[i]) * math.cos(a) + T[i] * way * tall * math.sin(a) for a in (math.radians(30), math.radians(60))]
            tips[side] = P[i] + T[i] * way * tall
            cap[side] = more
        elif caps[side] != "open":
            raise ValueError(f"tube caps are round, flat or open, not {caps[side]!r}")
    if cap.get(0) == "tip":
        rings = rings[1:]
    elif 0 in cap:
        rings = cap[0][::-1] + rings
    if cap.get(1) == "tip":
        rings = rings[:-1]
    elif 1 in cap:
        rings = rings + cap[1]
    if not rings:
        raise ValueError("tube: both ends are tips and nothing is between them")
    return _round(_rings(rings, *tips), sides)


def lathe(profile, sides: int = 12, centre=(0, 0, 0), squash=(1.0, 1.0)) -> Mesh:
    """A profile of (radius, y) pairs turned about the vertical line through centre: bells, bulbs, caps,
    bowls, bodies. A radius of 0 at an end closes it; otherwise that end is open. squash: factors on x and z."""
    a = 2 * np.pi * np.arange(sides) / sides
    ring = np.stack([-np.cos(a - np.pi / 2) * squash[0], np.zeros(sides), np.sin(a - np.pi / 2) * squash[1]], -1)
    rows = [(float(r), float(y)) for r, y in profile]
    if len(rows) < 2:
        raise ValueError("lathe: the profile needs at least two (radius, y) pairs")
    # the volume under the profile, open ends closed by flat discs: its sign says which way the profile was listed
    turn = sum((p * p + p * q + q * q) * (y1 - y0) for (p, y0), (q, y1) in zip(rows, rows[1:])) * squash[0] * squash[1]
    c = np.asarray(centre, float)
    start = c + (0, rows[0][1], 0) if rows[0][0] < 1e-6 else None
    end = c + (0, rows[-1][1], 0) if rows[-1][0] < 1e-6 else None
    rows = rows[start is not None:len(rows) - (end is not None)]
    if not rows:
        raise ValueError("lathe: the profile has no radius above 0")
    out = _rings([c + ring * r + (0, y, 0) for r, y in rows], start, end)
    return _round(out if turn >= 0 else out.flipped(), sides)


def sheet(grid, thick=0.0, closed: bool = False) -> Mesh:
    """A surface through a grid of points, rows running down and columns to the right seen from its front: wings, fins, petals,
    cloth, hair, ears. thick: px through the middle, one number or one per point (0 at the rim makes a sharp edge). At
    0 it is a single layer: visible from both sides under the kit's render type, lit as its front. closed joins the last
    column to the first (a skirt, a sleeve)."""
    G = np.asarray(grid, float)
    if G.ndim != 3 or G.shape[2] != 3 or min(G.shape[:2]) < 2:
        raise ValueError("sheet needs a grid of at least 2 x 2 points: rows of (x, y, z)")
    rows, cols = G.shape[:2]
    index = np.arange(rows * cols).reshape(rows, cols)
    if closed:
        index = np.concatenate([index, index[:, :1]], 1)
    Q = np.stack([index[:-1, :-1], index[1:, :-1], index[1:, 1:], index[:-1, 1:]], -1).reshape(-1, 4)
    thick = np.broadcast_to(np.asarray(thick, float), (rows, cols))
    front = Mesh(G.reshape(-1, 3), Q)
    if closed:                                                   # the outside is the front, whichever way the columns run
        fn, area = face_normals(front.V, Q)
        if ((front.V[Q].mean(1) - front.V.mean(0)) * fn * area[:, None]).sum() < 0:
            thick, front = thick[:, ::-1], Mesh(G[:, ::-1].reshape(-1, 3), Q)
    if not np.any(thick):
        return front
    fn, area = face_normals(front.V, Q)
    N = np.zeros_like(front.V)
    for i in range(4):
        np.add.at(N, Q[:, i], fn * area[:, None])
    half = _unit(N) * (thick.reshape(-1, 1) / 2)
    far = rows * cols
    rims = [index[0], index[-1][::-1]] + ([] if closed else [index[:, 0][::-1], index[:, -1]])
    sides = [np.stack([r[1:], r[:-1], r[:-1] + far, r[1:] + far], -1)[:, ::-1] for r in rims]
    return Mesh(np.concatenate([front.V + half, front.V - half]), np.concatenate([Q, Q[:, ::-1] + far] + sides))


def load_obj(path, scale: float = 1.0, offset=(0, 0, 0), up: str = "y") -> Mesh:
    """The geometry of a Wavefront .obj (Blender, Blockbench): positions, smooth or flat normals, polygons of any size. Its
    UVs and materials are not used: unwrap and mob/paint.py paint it like every part. up="z" turns Blender's axes (z up,
    front -Y) to ours. A relative path starts at the mob's own folder. Name one object or group of the file as "file.obj#Name"."""
    name, _, only = str(path).partition("#")
    file = Path(name)
    if not file.is_absolute():
        from . import paths
        file = paths.MOB_DIR / name
    V, VN, Q, N, current = [], [], [], [], {"o": "", "g": ""}

    def corner(item):
        part = item.split("/")
        v, t = int(part[0]), int(part[2]) if len(part) > 2 and part[2] else 0
        point = v - 1 if v > 0 else len(V) + v
        normal = -1 if not t else t - 1 if t > 0 else len(VN) + t
        if not v or not 0 <= point < len(V) or (t and not 0 <= normal < len(VN)):
            raise ValueError(f"{item} names a point or normal that is not above it in the file")
        return point, normal
    start, held = 1, ""
    for number, line in enumerate(file.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not held:
            start = number
        if line.endswith("\\"):                                  # the line goes on in the next one
            held += line[:-1] + " "
            continue
        line, held = held + line, ""
        word, *rest = line.split("#")[0].split() or [""]
        corners = []
        try:
            if word in ("v", "vn"):
                if len(rest) < 3:
                    raise ValueError(f"{word} needs three numbers")
                (V if word == "v" else VN).append([float(x) for x in rest[:3]])
            elif word in current:
                current[word] = " ".join(rest)
                if word == "o":
                    current["g"] = ""
            elif word == "f" and (not only or only in current.values()):
                corners = [corner(item) for item in rest]
                if len(corners) < 3:
                    raise ValueError("a face needs three corners")
        except ValueError as error:
            raise ValueError(f"{file.name} line {start}: {error}") from None
        if corners:
            for i in range(1, len(corners) - 1, 2):              # a fan of quads
                four = [corners[0], corners[i], corners[i + 1], corners[min(i + 2, len(corners) - 1)]]
                Q.append([c[0] for c in four])
                N.append([c[1] for c in four])
    if not Q:
        raise ValueError(f"{file.name} has no faces" + (f" in an object or group named {only!r}" if only else ""))
    V, Q, N = np.array(V, float), np.array(Q), np.array(N)
    normals = np.array(VN, float)[N] if len(VN) and (N >= 0).all() else None
    if up == "z":
        def turn(a):
            return np.stack([-a[..., 0], a[..., 2], a[..., 1]], -1)
        V, normals = turn(V), None if normals is None else turn(normals)
    elif up != "y":
        raise ValueError("load_obj: up is 'y' or 'z'")
    used, Q = np.unique(Q, return_inverse=True)
    return Mesh(V[used] * scale + np.asarray(offset, float), Q.reshape(-1, 4), normals)


def _catmull_clark(m: Mesh) -> Mesh:
    V, Q, k = m.V, m.Q, len(m.V)
    corners = np.where(Q[:, 2] == Q[:, 3], 3, 4)
    live = np.stack([np.ones(len(Q), bool)] * 3 + [corners == 4], 1)
    centre = (V[Q] * live[..., None]).sum(1) / corners[:, None]
    e, own = _edges(Q)
    pairs, of, count = np.unique(np.sort(e, axis=1), axis=0, return_inverse=True, return_counts=True)
    of = of.reshape(-1)
    ends = V[pairs[:, 0]] + V[pairs[:, 1]]
    both = np.zeros_like(ends)
    np.add.at(both, of, centre[own])
    rim = count != 2
    E = np.where(rim[:, None], ends / 2, (ends + both) / 4)
    faces, spokes = np.zeros((k, 4)), np.zeros((k, 4))           # sums and counts per point
    np.add.at(faces, Q[live], np.c_[np.repeat(centre, corners, axis=0), np.ones(int(live.sum()))])
    for i in (0, 1):
        np.add.at(spokes, pairs[:, i], np.c_[ends / 2, np.ones(len(pairs))])
    n = np.maximum(faces[:, 3:], 1)
    P = (faces[:, :3] / n + 2 * spokes[:, :3] / np.maximum(spokes[:, 3:], 1) + (n - 3) * V) / n
    border, turns = np.zeros((k, 3)), np.zeros(k)
    for i in (0, 1):
        np.add.at(border, pairs[rim][:, i], ends[rim] / 2)
        np.add.at(turns, pairs[rim][:, i], 1)
    edge = turns == 2
    P[edge] = (V[edge] * 2 + border[edge]) / 4
    P[(turns > 0) & ~edge] = V[(turns > 0) & ~edge]              # where more than one open edge meets, keep the point
    P[(faces[:, 3] == 0)] = V[faces[:, 3] == 0]
    out = []
    side = np.full(Q.shape, -1, np.int64)
    side[(Q != np.roll(Q, -1, axis=1))] = of
    for i in range(4):
        use = live[:, i]
        before = np.where((corners == 3) & (i == 0), 2, (i - 1) % 4)
        prev = side[np.arange(len(Q)), before]
        # a triangle stores its closing edge on the repeated corner, so its third edge sits in slot 3
        prev = np.where((corners == 3) & (i == 0), side[:, 3], prev)
        after = np.where((corners == 3) & (i == 2), side[:, 3], side[:, i])
        out.append(np.stack([k + len(E) + np.arange(len(Q)), k + prev, Q[:, i], k + after], 1)[use])
    return Mesh(np.concatenate([P, E, centre]), np.concatenate(out))


# ------------------------------------------------------------------ texels
def _closest(P, A, B, C):
    """Barycentric weights of the point of 2D triangles A B C nearest to P (n, 2), and its distance."""
    ab, ac, ap = B - A, C - A, P - A
    det = ab[..., 0] * ac[..., 1] - ab[..., 1] * ac[..., 0]
    flat = np.abs(det) < 1e-9
    safe = np.where(flat, 1.0, det)
    v = (ap[..., 0] * ac[..., 1] - ap[..., 1] * ac[..., 0]) / safe
    w = (ab[..., 0] * ap[..., 1] - ab[..., 1] * ap[..., 0]) / safe
    bary = np.stack([1 - v - w, v, w], -1)
    within = (bary >= -1e-6).all(-1) & ~flat
    best = np.where(within, 0.0, np.inf)
    for i, (S, T) in enumerate(((A, B), (B, C), (C, A))):
        st = T - S
        t = np.clip(((P - S) * st).sum(-1) / np.maximum((st * st).sum(-1), 1e-12), 0, 1)
        far = np.linalg.norm(P - S - st * t[..., None], axis=-1)
        edge = np.zeros(P.shape[:-1] + (3,))
        edge[..., i], edge[..., (i + 1) % 3] = 1 - t, t
        near = far < best
        best = np.where(near, far, best)
        bary = np.where((near & ~within)[..., None], edge, bary)
    return bary, best


def _samples(uv, reach=0.7072):
    """Every texel a UV triangle (t, 3, 2) touches: (triangle, column, row, weights (n, 3), distance of the texel's centre)."""
    lo = np.floor(uv.min(1) - 0.5 + 1e-9).astype(int)
    size = np.ceil(uv.max(1) + 0.5 - 1e-9).astype(int) - lo
    out = []
    for w, h in np.unique(size, axis=0):
        rows = np.nonzero((size == (w, h)).all(1))[0]
        gx, gy = np.meshgrid(np.arange(w), np.arange(h))
        g = np.stack([gx.ravel(), gy.ravel()], -1)
        for start in range(0, len(rows), max(1, 400_000 // len(g))):
            t = rows[start:start + max(1, 400_000 // len(g))]
            cell = lo[t][:, None] + g[None]
            T = uv[t][:, :, None]
            bary, far = _closest(cell + 0.5, T[:, 0], T[:, 1], T[:, 2])
            keep = far <= reach
            which = np.broadcast_to(t[:, None], keep.shape)[keep]
            out.append((which, cell[keep][:, 0], cell[keep][:, 1], bary[keep], far[keep]))
    return tuple(np.concatenate(v) for v in zip(*out))


def triangles(Q):
    """(t, 3) corner slots 0..3 and (t,) quad numbers, split as the game splits a quad."""
    m = len(Q)
    slots = np.concatenate([np.tile([0, 1, 2], (m, 1)), np.tile([0, 2, 3], (m, 1))])
    quad = np.concatenate([np.arange(m)] * 2)
    P = np.take_along_axis(Q[quad], slots, 1)
    keep = (P[:, 0] != P[:, 1]) & (P[:, 1] != P[:, 2]) & (P[:, 0] != P[:, 2])
    return slots[keep], quad[keep]


def _directions(V, Q):
    """The face name (index into FACES) every quad is painted as: the axis it looks along, with specks joined to a neighbour."""
    fn, area = face_normals(V, Q)
    score = fn @ _AXES.T
    face = score.argmax(1)
    e, own = _edges(Q)
    key = np.sort(e, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    k, o = key[order], own[order]
    twin = (k[1:] == k[:-1]).all(1)
    links = np.stack([o[:-1][twin], o[1:][twin]], 1)
    for _ in range(4):
        group = _components(len(Q), links[face[links[:, 0]] == face[links[:, 1]]])
        size = np.bincount(group, area)
        small = size[group] < max(3.0, 0.004 * area.sum())
        change = False
        for g in np.unique(group[small]):
            mine = group == g
            border = np.concatenate([links[mine[links[:, 0]] & ~mine[links[:, 1]]][:, 1], links[mine[links[:, 1]] & ~mine[links[:, 0]]][:, 0]])
            border = border[size[group[border]] > size[g]]
            for f in np.argsort(-np.bincount(face[border], minlength=6), kind="stable"):
                if (face[border] == f).any() and score[mine, f].min() > 0.35:
                    face[mine] = f
                    change = True
                    break
        if not change:
            break
    return face, links


def _components(n, links):
    root = np.arange(n)
    if len(links):
        while True:
            low = np.minimum(root[links[:, 0]], root[links[:, 1]])
            new = root.copy()
            np.minimum.at(new, links[:, 0], low)
            np.minimum.at(new, links[:, 1], low)
            new = new[new]
            if (new == root).all():
                break
            root = new
    return np.unique(root, return_inverse=True)[1].reshape(-1)


def _untangled(quads, uv, depth, links, gap):
    """Split one chart whose surface folds over itself (a ledge above another) so that no texel serves two layers."""
    slots, quad = triangles(np.arange(len(quads) * 4).reshape(-1, 4))
    tri, x, y, bary, far = _samples(uv[quad[:, None], slots])
    z = (depth[quad[:, None], slots][tri] * bary).sum(-1)
    inside = far == 0
    key = (y.astype(np.int64) << 32) + (x + (1 << 20))
    cells, at = np.unique(key[inside], return_inverse=True)
    at = at.reshape(-1)
    top, low = np.full(len(cells), -np.inf), np.full(len(cells), np.inf)
    np.maximum.at(top, at, z[inside])
    np.minimum.at(low, at, z[inside])
    if not len(cells) or (top - low).max() <= gap:
        return [np.arange(len(quads))]
    per = [[] for _ in quads]
    for q, k, d in zip(quad[tri[inside]], key[inside], z[inside]):
        per[q].append((int(k), float(d)))
    near = [[] for _ in quads]
    for a, b in links:
        near[a].append(int(b))
        near[b].append(int(a))
    left, out = set(range(len(quads))), []
    while left:
        taken, group = {}, []
        queue, seen = [min(left)], {min(left)}
        while queue:
            q = queue.pop(0)
            if any(abs(taken.get(k, d) - d) > gap for k, d in per[q]):
                continue
            taken.update(per[q])
            group.append(q)
            left.discard(q)
            for other in near[q]:
                if other in left and other not in seen:
                    seen.add(other)
                    queue.append(other)
        out.append(np.array(sorted(group)))
    return out


def unwrap(V, Q, tpp: float):
    """Charts of a surface in its part's own frame: [{"face", "size": (w, h), "quads", "uv": (k, 4, 2) texels}]. Every chart is
    the straight view of the quads that look along one axis, on the texel grid cubes of the same tpp use, so patterns run on
    across charts and mirrored parts get mirrored texels."""
    face, links = _directions(V, Q)
    same = links[face[links[:, 0]] == face[links[:, 1]]]
    group = _components(len(Q), same)
    charts = []
    for g in np.unique(group):
        quads = np.nonzero(group == g)[0]
        f = int(face[quads[0]])
        P = V[Q[quads]]
        uv = np.stack([P @ _U[f], P @ _V[f]], -1) * tpp
        spot = np.full(len(Q), -1)
        spot[quads] = np.arange(len(quads))
        own = same[group[same[:, 0]] == g]
        for part in _untangled(quads, uv, P @ _AXES[f], spot[own], 2.5 / tpp):
            t = uv[part]
            low = np.floor(t.reshape(-1, 2).min(0) + 1e-6)
            high = np.maximum(np.ceil(t.reshape(-1, 2).max(0) - 1e-6), low + 1)
            w, h = (int(v) for v in high - low + 2 * PAD)
            charts.append({"face": FACES[f], "size": (w, h), "quads": quads[part], "uv": t - low + PAD})
    return charts


def texels(row: dict) -> list[dict]:
    """Every chart of one build/<geo>_faces.json mesh row, texel by texel: {"face", "uv" (u, v, w, h), "quad", "bary" (h, w, 4: a
    weight per corner), "mask" (texels the game can sample)}. Texels outside the surface repeat their nearest one, so a
    material may look at the whole rectangle."""
    T, Q = np.asarray(row["T"], float), np.asarray(row["Q"], np.int64)
    out = []
    for chart in row["charts"]:
        u, v, w, h = chart["uv"]
        quads = np.asarray(chart["quads"], np.int64)
        slots, quad = triangles(Q[quads])
        uv = T[quads][quad[:, None], slots] - (u, v)
        owner, weight, best = np.zeros((h, w), np.int64), np.zeros((h, w, 4)), np.full((h, w), np.inf)
        if len(uv):
            tri, x, y, bary, far = _samples(uv)
            keep = (x >= 0) & (y >= 0) & (x < w) & (y < h)
            tri, x, y, bary, far = tri[keep], x[keep], y[keep], bary[keep], far[keep]
            order = np.argsort(-far, kind="stable")              # the nearest one is written last
            tri, x, y, bary, far = tri[order], x[order], y[order], bary[order], far[order]
            four = np.zeros((len(tri), 4))
            np.put_along_axis(four, slots[tri], bary, 1)
            owner[y, x], weight[y, x], best[y, x] = quads[quad[tri]], four, far
        known = np.isfinite(best)
        mask = known.copy()
        first = True
        while known.any() and not known.all():
            grown = known.copy()
            for axis, by in ((0, 1), (0, -1), (1, 1), (1, -1)):
                shifted = np.roll(known, by, axis)
                edge = [slice(None)] * 2
                edge[axis] = 0 if by > 0 else -1
                shifted[tuple(edge)] = False
                new = shifted & ~grown
                owner[new] = np.roll(owner, by, axis)[new]
                weight[new] = np.roll(weight, by, axis)[new]
                grown |= new
            known = grown
            if first:
                mask, first = known.copy(), False
        out.append({"face": chart["face"], "uv": (u, v, w, h), "quad": owner, "bary": weight, "mask": mask})
    return out


def blend(values, texel: dict):
    """Corner values (m, 4, ...) at every texel of a chart."""
    v = np.asarray(values)[texel["quad"]]
    w = texel["bary"]
    return (v * (w[..., None] if v.ndim == 4 else w)).sum(2)


# ------------------------------------------------------------------ the space around a mesh
def spots(V, Q, spacing: float = 2.0):
    """Points spread over a surface about `spacing` px apart, with their normals: (n, 3), (n, 3)."""
    fn, _ = face_normals(V, Q)
    P, N = [], []
    slots, quad = triangles(Q)
    A, B, C = (V[Q[quad, slots[:, i]]] for i in range(3))
    long = np.maximum.reduce([np.linalg.norm(B - A, axis=1), np.linalg.norm(C - B, axis=1), np.linalg.norm(A - C, axis=1)])
    parts = np.maximum(1, np.ceil(long / spacing)).astype(int)
    for n in np.unique(parts):
        t = parts == n
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        first = i + j < n
        s, r = (i[first] + 1 / 3) / n, (j[first] + 1 / 3) / n
        P.append((A[t][:, None] + (B - A)[t][:, None] * s[None, :, None] + (C - A)[t][:, None] * r[None, :, None]).reshape(-1, 3))
        N.append(np.repeat(fn[quad[t]], len(s), 0))
    P, N = np.concatenate(P), np.concatenate(N)
    key = np.c_[np.floor(P / (spacing * 0.75)), np.round(N)]     # small quads: one spot per place and side
    _, keep = np.unique(key, axis=0, return_index=True)
    keep.sort()
    return P[keep], N[keep]


class Solid:
    """Signed distance to a mesh in px, negative inside any of its closed pieces; a piece with a hole has no inside. `closed`
    says whether there is a closed one."""

    def __init__(self, V, Q):
        Q, piece = np.asarray(Q, np.int64), pieces(V, Q)
        self.pieces = [_Piece(V, Q[piece == p]) for p in range(piece.max() + 1)]
        self.closed = any(p.closed for p in self.pieces)

    def __call__(self, P):
        P = np.asarray(P, float).reshape(-1, 3)
        return np.minimum.reduce([piece(P) for piece in self.pieces])


class _Piece:
    """The distance to one connected piece, read from a grid around it: close to the surface it is good to about a tenth of the
    grid step, farther than `margin` it only says that nothing is near."""

    def __init__(self, V, Q, margin: float = 3.0, detail: int = 26):
        self.closed = open_edges(Mesh(V, Q)) == 0
        lo, hi = V[np.unique(Q)].min(0), V[np.unique(Q)].max(0)
        self.step = max(0.5, float((hi - lo).max()) / detail)
        self.margin = max(margin, 2 * self.step)
        self.lo = lo - self.margin
        n = np.ceil((hi - lo + 2 * self.margin) / self.step).astype(int) + 1
        nodes = np.stack(np.meshgrid(*[np.arange(k) for k in n], indexing="ij"), -1).reshape(-1, 3) * self.step + self.lo
        self.S, self.M = spots(V, Q, max(0.5, self.step * 0.6))
        self.F = self._exact(nodes).reshape(n)

    def _exact(self, P):
        out = np.empty(len(P))
        S = self.S.astype(np.float32)
        square = (S * S).sum(1)
        for start in range(0, len(P), 1024):
            q = P[start:start + 1024].astype(np.float32)
            near = (square[None] - 2 * q @ S.T).argmin(1)
            d = P[start:start + 1024] - self.S[near]
            along = (d * self.M[near]).sum(1)
            far = np.linalg.norm(d, axis=1)
            aside = np.sqrt(np.maximum(far ** 2 - along ** 2, 0))
            flat = aside < self.step                             # beside the spot, still over its face: the plane's distance
            value = np.where(flat, np.abs(along), far)
            out[start:start + 1024] = np.where(along < 0, -value, value) if self.closed else value
        return out

    def __call__(self, P):
        P = np.asarray(P, float).reshape(-1, 3)
        top = np.array(self.F.shape) - 1
        q = (P - self.lo) / self.step
        held = np.clip(q, 0, top - 1e-9)
        i = held.astype(int)
        f = held - i
        out = np.zeros(len(P))
        for c in range(8):
            o = np.array([c >> 2 & 1, c >> 1 & 1, c & 1])
            out += self.F[tuple((i + o).T)] * np.prod(np.where(o, f, 1 - f), axis=1)
        return out + np.linalg.norm(q - held, axis=1) * self.step


# ------------------------------------------------------------------ files
def poly_mesh(rows: list[dict]) -> dict:
    """One bone's mesh rows as the geometry file's poly_mesh: flat lists (GeckoLib reads no nested ones), x mirrored like
    cube origins, UVs in texels from the top left."""
    P, N, T, polys = {}, {}, {}, []
    flip = np.array([-1.0, 1.0, 1.0])

    def slot(table, value):
        return table.setdefault(value, len(table))
    for row in rows:
        V = np.round(np.asarray(row["V"], float) * flip, 4) + 0.0
        M = np.round(np.asarray(row["N"], float) * flip, 3) + 0.0
        U = np.round(np.asarray(row["T"], float), 3) + 0.0
        for q, (corners, normals, uvs) in enumerate(zip(row["Q"], M, U)):
            polys.append([[slot(P, tuple(V[v])), slot(N, tuple(normals[i])), slot(T, tuple(uvs[i]))] for i, v in enumerate(corners)])

    def flat(table):
        return [float(v) for key in table for v in key]
    return {"normalized_uvs": False, "positions": flat(P), "normals": flat(N), "uvs": flat(T), "polys": polys}


def from_poly(data: dict, width: float, height: float) -> dict:
    """The arrays of a poly_mesh, x mirrored back: {"V" (n, 3), "Q" (m, 4), "N" (m, 4, 3), "T" (m, 4, 2) texels}."""
    flip = np.array([-1.0, 1.0, 1.0])
    V = np.asarray(data["positions"], float).reshape(-1, 3) * flip
    N = np.asarray(data["normals"], float).reshape(-1, 3) * flip
    T = np.asarray(data["uvs"], float).reshape(-1, 2) * ((width, height) if data.get("normalized_uvs") else (1, 1))
    polys = data["polys"]
    if not isinstance(polys, list) or any(len(p) != 4 for p in polys):
        raise ValueError("poly_mesh polys must be a list of quads (a triangle repeats its last corner)")
    I = np.asarray(polys, np.int64).reshape(-1, 4, 3)
    return {"V": V, "Q": I[..., 0], "N": N[I[..., 1]], "T": T[I[..., 2]]}
