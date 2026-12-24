"""Texture painter: every texel is shaded from its rest-pose 3D position and the analytic normal of its shape, then
coloured from the palette ramps (palette.json). Vectorised per cube face; a per-texel Python loop is an order of
magnitude slower at about 1,000 cubes.

mob/paint.py supplies one function per material: it receives a Ctx (positions P, normals N, ambient occlusion,
light, the part and face) and returns rgb (h, w, 3 in 0..255) and optionally a glow layer (h, w, 4).

Outputs: textures/entity/<mob>.png, <mob>_glowmask.png (only when a material glows), <mob>_uvtest.png (the
orientation proof for the client: -Dmcforge.uvtest=true), and media/<mob>.bbmodel for inspection in Blockbench.

The look is the mob's own choice. palette.json "strict": true keeps every texel on an exact palette colour in whole ramp
steps (hard-edged pixel art, cel shading); "strict": false blends between the steps (painted, realistic). lib/brushes.py has
ready surfaces; on Ctx are trims and panel lines (bands), plates and scales (cells), emblems and eyes (stamp), creases
(cavity) and worn edges (edge_wear), all decided in 3D so they run on across faces.

Oriented parts: P and N are model-space rest values for every part (rotated with the part's frame), so position
rules, ambient occlusion and the baked light are right on a tilted limb; Ctx.positions("local") gives the part's own
frame (rings around a limb, stripes along it).

contexts(geo) builds every painted face's Ctx once per process (normals and AO are the slow part); paint() and
paint_layer() reuse it. Optional hooks in mob/paint.py: extra_textures(geo, name, base, glow) -> {file stem: RGBA}
writes more textures on the same UVs (overlays, PBR maps, tone variants), validate_extra() -> [error strings].
"""
from __future__ import annotations

import base64
import hashlib
import io
import itertools
import shutil
import json
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from . import mesh, modeltools, palette, paths, sdf
from . import voxel
from .voxel import FACE_AXES, FACES, NORMALS, Cube, face_normal, face_points  # noqa: F401  (Cube kept for mob code)

_OFFSETS27 = np.array(list(itertools.product((-1, 0, 1), repeat=3)), np.int64)
_STAMP_BLANK = ". "


def _hash(q: np.ndarray, seed: int) -> np.ndarray:
    """Deterministic non-negative int64 hash of integer 3D coordinates (..., 3)."""
    h = (q[..., 0] * 73856093) ^ (q[..., 1] * 19349663) ^ (q[..., 2] * 83492791) ^ (seed * 2654435761)
    h = (h ^ (h >> 13)) * 1274126177
    return (h ^ (h >> 16)) & 0x7FFFFFFF


def _unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _direction(d) -> np.ndarray:
    """An axis name ("x", "+y", "-z") or a vector, as a unit vector."""
    if isinstance(d, str):
        name = d.lower()
        sign = -1.0 if name.startswith("-") else 1.0
        axis = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}.get(name.lstrip("+-"))
        if axis is None:
            raise ValueError(f"direction {d!r}: use x, y, z (optionally signed) or a vector")
        return sign * np.asarray(axis, float)
    return _unit(d)

# Key, fill and rim directions the baked shading uses (model space). The game adds its own two entity lights on
# top, so the bake stays gentle: it shapes forms, it does not replace lighting.
LIGHT_KEY = np.array([0.35, 0.80, -0.50])
LIGHT_KEY /= np.linalg.norm(LIGHT_KEY)
LIGHT_FILL = np.array([-0.50, 0.30, -0.80])
LIGHT_FILL /= np.linalg.norm(LIGHT_FILL)
LIGHT_SKY = np.array([0.0, 1.0, 0.0])
UV_HUES = {"north": (230, 70, 60), "south": (60, 200, 90), "east": (70, 110, 240), "west": (240, 200, 60),
           "up": (230, 230, 230), "down": (150, 80, 190)}


@dataclass
class Ctx:
    part: modeltools.Part
    cube: Cube
    face: str
    P: np.ndarray        # (h, w, 3) rest-pose positions of the texel centres (model space, also on oriented parts)
    N: np.ndarray        # (h, w, 3) unit normals of the smooth surface (model space)
    ao: np.ndarray       # (h, w) 0.25..1 ambient occlusion from the neighbouring body
    light: np.ndarray    # (h, w) 0..1 baked light (key + fill + sky) times ao
    ramps: dict          # palette ramps as float arrays (steps, 3)
    bend: np.ndarray | None = None   # mesh parts: (h, w) mean curvature of the surface, 1/px
    mask: np.ndarray | None = None   # mesh parts: (h, w) texels the surface shows; the rest of the rectangle is unused

    def ramp(self, name, light=None, thresholds=None, shift=None, smooth=False):
        """Quantise light to the steps of a ramp (hard bands). thresholds: ascending cut points in 0..1.
        shift: whole ramp steps added per texel (an int array or a bool mask, e.g. `edge_wear() * 1 - cavity() * 1`),
        clipped to the ramp: relief and wear stay on the palette and keep the hard bands.
        smooth=True blends between the steps instead (a painted, high-resolution or realistic look; shift may be
        fractional): the colours in between are not in palette.json, so set "strict": false there."""
        ramp = self.ramps[name]
        light = self.light if light is None else light
        steps = len(ramp)
        cuts = np.asarray(thresholds if thresholds is not None else [(i + 1) / steps for i in range(steps - 1)])
        if smooth and steps > 1:
            edges = np.concatenate([[0.0], cuts, [1.0]])
            at = np.interp(light, (edges[:-1] + edges[1:]) / 2, np.arange(steps)) + (0 if shift is None else np.asarray(shift, float))
            at = np.clip(at, 0, steps - 1)
            low = np.minimum(np.floor(at).astype(np.int64), steps - 2)
            part = (at - low)[..., None]
            return (ramp[low] * (1 - part) + ramp[low + 1] * part).astype(np.float32)
        index = np.searchsorted(cuts, light)
        if shift is not None:
            index = np.clip(index + np.asarray(shift).astype(np.int64), 0, steps - 1)
        return ramp[index]

    @property
    def frame(self):
        return getattr(self.part, "frame", None)

    def positions(self, space="world"):
        """Texel positions in model space ("world") or in the part's own frame ("local"): use local for patterns that
        must follow an oriented part (rings around a tilted limb would stair-step in world space). Without a frame
        both are the same."""
        if space == "local" and self.frame is not None:
            return self.frame.to_local(self.P)
        if space not in ("world", "local"):
            raise ValueError("space is 'world' or 'local'")
        return self.P

    def normals(self, space="world"):
        """N in model space or in the part's own frame (see positions)."""
        if space == "local" and self.frame is not None:
            return self.frame.vec_to_local(self.N)
        return self.N

    def curvature(self, h=0.35):
        """Mean curvature per texel (1/px; positive on convex edges and bumps, negative in creases) from the
        Laplacian of the part's smooth shape at the texel's surface point, evaluated in the part's own frame. 3D, not
        per face: cube faces are only a few texels wide, so in-face differences would just trace the voxel steps.
        A mesh without a shape has the curvature of its own faces.
        Box parts are flat (zeros); edge_wear handles their edges."""
        shp = (self.part.normal_shape or self.part.shape) if getattr(self.part, "kind", "box") in ("blob", "mesh") else None
        if shp is None:
            return np.zeros(self.P.shape[:-1], np.float32) if self.bend is None else self.bend
        Q = self.positions("local")
        NL = self.normals("local")
        Q = Q - NL * shp(Q[..., 0], Q[..., 1], Q[..., 2])[..., None]
        f0 = shp(Q[..., 0], Q[..., 1], Q[..., 2])
        lap = -6.0 * f0
        for ax in range(3):
            d = np.zeros(3)
            d[ax] = h
            A, B = Q + d, Q - d
            lap = lap + shp(A[..., 0], A[..., 1], A[..., 2]) + shp(B[..., 0], B[..., 1], B[..., 2])
        return (lap / (2.0 * h * h)).astype(np.float32)

    def cavity(self, strength=1.0):
        """Mask of creases and occluded pockets (where two forms meet, under a jaw, between plates): the deepest ambient
        occlusion (below 0.25 + 0.1 * strength; the baked light already darkens milder occlusion, and voxel faces
        sit inside their own smooth shape, so a higher cut floods whole parts) or curvature below -0.25 * strength.
        Use it to push those texels one ramp step darker (`shift=ctx.cavity() * -1`: the mask is boolean, so unary minus raises), the painted crease that replaces a
        modelled one."""
        return (self.ao < 0.25 + 0.1 * strength) | (self.curvature() < -0.25 * strength)

    def edge_wear(self, radius=1.6, amount=1.0, seed=0):
        """Mask of exposed convex edges (rims, ridges, plate corners) to lighten by one ramp step, the worn look of
        handled surfaces. Blobs and meshes: curvature above 1 / radius (tighter edges than radius px); box parts: the outer texel
        row of every edge shared with another visible face of the cube. amount < 1 keeps that fraction, broken up by
        stable noise, so the wear reads as chips rather than an outline."""
        if getattr(self.part, "kind", "box") in ("blob", "mesh"):
            mask = self.curvature() > 1.0 / radius
        else:
            h, w = self.P.shape[:2]
            mask = np.zeros((h, w), bool)
            u, v = (np.asarray(d, float) for d in FACE_AXES[self.face])
            have = set(self.cube.uv or self.cube.faces)
            for vec, sl in ((u, (slice(None), slice(w - 1, w))), (-u, (slice(None), slice(0, 1))),
                            (v, (slice(h - 1, h), slice(None))), (-v, (slice(0, 1), slice(None)))):
                if next(f for f, n in NORMALS.items() if tuple(n) == tuple(int(c) for c in vec)) in have:
                    mask[sl] = True
        if amount < 1.0:
            mask &= self.noise(1.0, seed=seed) < amount
        return mask

    def bands(self, direction, period=None, width=1.0, offset=0.0, space="world"):
        """Mask of stripes across `direction` ("x", "y", "z" or a vector): texels whose distance along it, minus
        offset, falls in [0, width) modulo period (a single band when period is None). Trims, belts, panel lines,
        rings around a limb (space="local" with the limb's axis). Hard-edged: decided at texel centres."""
        s = self.positions(space) @ _direction(direction) - offset
        if period:
            return np.mod(s, period) < width
        return (s >= 0) & (s < width)

    def cells(self, scale=2.0, seed=0, jitter=0.85, space="world"):
        """Cellular (Voronoi) pattern in 3D: (cell id int64 (h, w), distance to the nearest cell border in px
        float32 (h, w)). Scales, plates, cobbles, cracked hide: colour by `id % k`, darken `border < 0.5` for the
        grooves. scale is the cell size in px; the same position always gets the same cell, across cubes and rebuilds."""
        Q = self.positions(space) / float(scale)
        base = np.floor(Q).astype(np.int64)
        C = base[..., None, :] + _OFFSETS27                       # (h, w, 27, 3)
        H = _hash(C, seed)
        J = np.stack([(H >> s) & 1023 for s in (0, 10, 20)], -1) / 1023.0
        F = C + 0.5 + (J - 0.5) * jitter
        D2 = ((F - Q[..., None, :]) ** 2).sum(-1)
        order = np.argsort(D2, axis=-1, kind="stable")[..., :2]
        i1, i2 = order[..., 0:1], order[..., 1:2]
        d1 = np.take_along_axis(D2, i1, -1)[..., 0]
        d2 = np.take_along_axis(D2, i2, -1)[..., 0]
        F1 = np.take_along_axis(F, i1[..., None], -2)[..., 0, :]
        F2 = np.take_along_axis(F, i2[..., None], -2)[..., 0, :]
        border = (d2 - d1) / (2.0 * np.maximum(np.linalg.norm(F2 - F1, axis=-1), 1e-9)) * scale
        return np.take_along_axis(H, i1, -1)[..., 0], border.astype(np.float32)

    def stamp(self, rows, center, normal, size=0.5, up=(0, 1, 0), depth=1.5, space="world"):
        """Project a small pixel-art bitmap onto the surface around a 3D point: emblems, runes, buttons, eyes, teeth,
        scars. rows are strings of equal meaning per character ("." and " " are empty), e.g. ["..XX..", ".X..X."];
        returns {char: bool mask (h, w)} so a material colours or glows each symbol (rgb[m["X"]] = ramp[0]).
        The bitmap lies in the plane through center facing `normal` (a vector or an axis such as "-z"), rows run
        down along -up, and seen from the
        normal side its first column is on the viewer's left (a stamp facing the model's front, normal (0, 0, -1),
        starts at +X). size is px per bitmap pixel: one texel (1 / tpp) maps 1:1 on a face that is flat and aligned,
        two texels survive curved voxel surfaces. Only texels within `depth` px of the plane whose normal faces the
        stamp side are hit, so nothing prints through to the back."""
        grid = [str(r) for r in rows]
        nr, nc = len(grid), max(len(r) for r in grid)
        n = _direction(normal)
        upv = np.asarray(up, float) - n * float(np.asarray(up, float) @ n)
        if np.linalg.norm(upv) < 1e-6:
            raise ValueError("stamp: up must not be parallel to normal")
        upv = upv / np.linalg.norm(upv)
        right = np.cross(upv, n)
        q = self.positions(space) - np.asarray(center, float)
        col = np.floor(q @ right / size + nc / 2.0).astype(np.int64)
        row = np.floor(-(q @ upv) / size + nr / 2.0).astype(np.int64)
        inside = (col >= 0) & (col < nc) & (row >= 0) & (row < nr) & (np.abs(q @ n) <= depth) & (self.normals(space) @ n > 0.2)
        chars = np.array([list(r.ljust(nc, ".")) for r in grid])[np.clip(row, 0, nr - 1), np.clip(col, 0, nc - 1)]
        out = {}
        for ch in dict.fromkeys("".join(grid)):
            if ch not in _STAMP_BLANK:
                out[ch] = inside & (chars == ch)
        return out

    def flat(self, name, step=-1):
        return np.broadcast_to(self.ramps[name][step], self.P.shape).copy()

    def noise(self, scale=1.0, seed=0):
        """Stable per-texel value noise in 0..1 from the 3D position (the same on every rebuild)."""
        q = np.floor(self.P * scale + 1e-3).astype(np.int64)
        h = (q[..., 0] * 73856093) ^ (q[..., 1] * 19349663) ^ (q[..., 2] * 83492791) ^ (seed * 2654435761)
        return ((h % 1024) / 1023.0).astype(np.float32)

    def specular(self, gloss=1.0, chips=0.45, seed=0, scatter=0.02):
        """Mask of the hard highlight (key light reflected toward the viewer side), broken into one-texel chips: a
        stable noise keeps `chips` of the contiguous highlight and sprinkles `scatter` of the other lit texels, so a
        smooth, densely textured part shows wet glints instead of flat white blocks. chips=None gives the whole
        contiguous highlight (hard plates, metal edges)."""
        facing = self.N @ LIGHT_KEY
        hot = facing >= 0.985 - 0.03 * gloss
        if chips is None:
            return hot
        return (hot & (self.noise(2.0, seed=seed + 1) < chips)) | ((facing > 0.8) & (self.noise(2.0, seed=seed) < scatter))


class Painter:
    def __init__(self, geo=""):
        self.parts = {p.name: p for p in modeltools.load_parts() if p.geo == geo}
        # local parts live in another frame; oriented parts join the union in model space (sdf.transformed)
        blobs = [p.shape if getattr(p, "frame", None) is None else sdf.transformed(p.shape, p.frame)
                 for p in self.parts.values() if p.kind in ("blob", "mesh") and p.shape is not None and not p.local]
        self.body = sdf.union(*blobs) if blobs else None
        # contact shadows of box parts with round > 0: every solid part of the model, boxes included (cards cast none)
        solids = [sdf.box(p.lo, p.hi) if p.frame is None else sdf.transformed(sdf.box(p.lo, p.hi), p.frame)
                  for p in self.parts.values() if p.kind == "box" and not p.local and min(h - l for l, h in zip(p.lo, p.hi)) >= 0.5]
        solids += list({id(p.normal_shape): p.normal_shape for p in self.parts.values() if p.kind == "box" and p.normal_shape}.values())
        self.solid = sdf.union(*(blobs + solids)) if blobs or solids else None
        pal = palette.load()
        self.ramps = {k: np.array([palette.rgb(h) for h in v], np.float32) for k, v in pal["ramps"].items()}

    def normals(self, part, face, P, cube=None):
        """Model-space shading normals for the texels P (model space) of one face. An oriented part's shape is
        evaluated in its own frame and the result turned back; `cube` supplies the face's own rotation."""
        frame = getattr(part, "frame", None)
        turned = cube is not None and cube.frame is not None
        if part.kind == "box":
            n = face_normal(cube, face) if turned else NORMALS[face]
            flat = np.broadcast_to(np.array(n, np.float32), P.shape).copy()
            if part.normal_shape is not None:
                N = sdf.gradient(part.normal_shape, P[..., 0], P[..., 1], P[..., 2])
                N = N + flat * np.maximum(0.15 - (N * flat).sum(-1, keepdims=True), 0)     # stay on the visible side
                return (N / np.linalg.norm(N, axis=-1, keepdims=True)).astype(np.float32)
            if not part.round:
                return flat
            # one big box reads as a rounded mass when its faces are shaded toward the corners
            c = (np.asarray(part.lo, float) + np.asarray(part.hi, float)) / 2
            h = np.maximum((np.asarray(part.hi, float) - np.asarray(part.lo, float)) / 2, 0.5)
            out = ((P if frame is None else frame.to_local(P)) - c) / h
            out = out if frame is None else frame.vec_to_world(out)
            N = flat + part.round * (out - flat * (out * flat).sum(-1, keepdims=True))
            return (N / np.linalg.norm(N, axis=-1, keepdims=True)).astype(np.float32)
        shp = part.normal_shape or part.shape
        if frame is not None:
            fn_world = face_normal(cube, face) if cube is not None else np.asarray(NORMALS[face], float)
            PL = frame.to_local(P)
            N = sdf.gradient(shp, PL[..., 0], PL[..., 1], PL[..., 2])
            Q = PL - N * shp(PL[..., 0], PL[..., 1], PL[..., 2])[..., None]
            N = sdf.gradient(shp, Q[..., 0], Q[..., 1], Q[..., 2])
            fn = frame.vec_to_local(fn_world)
            bad = (N @ fn) < -0.2
            N[bad] = N[bad] * 0.3 + fn * 0.7
            N = N / np.linalg.norm(N, axis=-1, keepdims=True)
            return frame.vec_to_world(N).astype(np.float32)
        N = sdf.gradient(shp, P[..., 0], P[..., 1], P[..., 2])
        # one projection step onto the smooth surface: stepped voxel faces then read as one curved form
        Q = P - N * shp(P[..., 0], P[..., 1], P[..., 2])[..., None]
        N = sdf.gradient(shp, Q[..., 0], Q[..., 1], Q[..., 2])
        fn = np.array(NORMALS[face], np.float32)
        bad = (N @ fn) < -0.2    # keep the painted normal on the visible side of the face
        N[bad] = N[bad] * 0.3 + fn * 0.7
        return N / np.linalg.norm(N, axis=-1, keepdims=True)

    def ao(self, P, N):
        if self.body is None:
            return np.ones(P.shape[:-1], np.float32)
        # sample from the smooth surface, not the stepped voxel face: a terrace a step inside the surface read as
        # occluded and striped large forms after ramp quantisation (the step is at most about one cell)
        d = self.body(P[..., 0], P[..., 1], P[..., 2])
        P = P - N * np.clip(d, -1.5, 1.5)[..., None]
        acc = np.zeros(P.shape[:-1], np.float32)
        for k, dk in enumerate((0.8, 1.8, 3.2)):
            Q = P + N * dk
            dist = self.body(Q[..., 0], Q[..., 1], Q[..., 2])
            acc += np.clip((dk - np.maximum(dist, 0)) / dk, 0, 1) * (0.5 ** k)
        return np.clip(1.0 - acc * 0.42, 0.25, 1.0)

    def contact(self, P, N):
        """Occlusion of a box face by the other parts: soft darkening where a limb meets a body or a plate its host."""
        if self.solid is None:
            return np.ones(P.shape[:-1], np.float32)
        acc = np.zeros(P.shape[:-1], np.float32)
        for k, dk in enumerate((0.8, 2.0, 4.0)):
            Q = P + N * dk
            acc += np.clip((dk - np.maximum(self.solid(Q[..., 0], Q[..., 1], Q[..., 2]), 0)) / dk, 0, 1) * (0.6 ** k)
        return np.clip(1.0 - acc * 0.30, 0.45, 1.0)

    def light(self, N, ao):
        # mostly sky (top lighter than sides, undersides darkest), a key from the front and a little fill: backs stay readable
        lam = 0.40 * np.clip(N @ LIGHT_KEY, 0, 1) + 0.15 * (0.5 + 0.5 * (N @ LIGHT_FILL)) + 0.45 * (0.5 + 0.5 * (N @ LIGHT_SKY))
        return np.clip((0.2 + 0.8 * lam) * ao, 0, 1)


REACH = 10.0         # px within which one surface shades another
TILE = 2.5           # px: cube faces count as tiles of this size


def _surroundings(fj):
    """What can shade a mesh: tiles of every cube face and mesh quad. Returns centres, normals, areas, part numbers, bone names
    and whether each is seen (a buried cube face only tells inside from outside)."""
    hidden = {m for group in modeltools.rigtools.manifest().get("swap_groups", {}).values() for m in group[1:]}
    P, N, A, part, bone, seen, names = [], [], [], [], [], [], {}
    for c in fj["cubes"]:
        if c["bone"] in hidden:
            continue
        cube = modeltools.cube_from_json(c)
        size = cube.size()
        for face in FACES:
            fw, fh = voxel.face_dims(face, size)
            if fw * fh < 1e-6:
                continue
            w, h = max(1, round(fw / TILE)), max(1, round(fh / TILE))
            Q = face_points(cube, face, w, h).reshape(-1, 3)
            P.append(Q)
            N.append(np.broadcast_to(face_normal(cube, face), Q.shape))
            A.append(np.full(len(Q), fw * fh / len(Q)))
            part += [names.setdefault(c["blob"], len(names))] * len(Q)
            bone += [c["bone"]] * len(Q)
            seen += [face in c["uv"]] * len(Q)
    for row in fj.get("meshes", []):
        if row["bone"] in hidden:
            continue
        V, Q = np.asarray(row["V"], float), np.asarray(row["Q"])
        n, area = mesh.face_normals(V, Q)
        P.append(V[Q].mean(1))
        N.append(n)
        A.append(area)
        part += [names.setdefault(row["blob"], len(names))] * len(Q)
        bone += [row["bone"]] * len(Q)
        seen += [True] * len(Q)
    return (np.concatenate(P).astype(np.float32), np.concatenate(N).astype(np.float32), np.concatenate(A).astype(np.float32),
            np.array(part), np.array(bone, dtype=object), np.array(seen), names)


def surface_ao(fj, parts) -> dict:
    """{mesh part: ambient occlusion per point (n,)}: the share of the open sky each point loses to the surfaces around it, its
    own folds included. Points inside another part are dark, so a joint darkens toward the seam. Parts authored in a turned
    bone's own frame are shaded by their bone alone."""
    out = {}
    if not fj.get("meshes"):
        return out
    P, N, A, part, bone, seen, names = _surroundings(fj)
    turned = {names[p.name] for p in parts.values() if p.local and p.name in names}
    for row in fj["meshes"]:
        V, Q = np.asarray(row["V"], np.float32), np.asarray(row["Q"])
        normal = np.zeros_like(V)
        for i in range(4):
            np.add.at(normal, Q[:, i], np.asarray(row["N"], np.float32)[:, i])
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
        own = names.get(row["blob"], -1)
        use = bone == row["bone"] if parts[row["blob"]].local else ~np.isin(part, list(turned))
        lo, hi = V.min(0) - REACH, V.max(0) + REACH
        use &= ((P > lo) & (P < hi)).all(1) | (part != own)
        E, M, S, other, shown = P[use], N[use], A[use], part[use] != own, seen[use]
        ao = np.empty(len(V), np.float32)
        for start in range(0, len(V), 256):
            v, n = V[start:start + 256], normal[start:start + 256]
            d = E[None] - v[:, None]
            r2 = np.maximum((d * d).sum(-1), 1e-4)
            r = np.sqrt(r2)
            facing = (d * M[None]).sum(-1) / r                    # below 0: its front looks at the point
            within = (S * facing / (4 * np.pi * r2 + S) * other).sum(1) > 0.5
            over = np.clip((d * n[:, None]).sum(-1) / r, 0, 1)
            near = np.clip(1 - r / REACH, 0, 1)
            loss = (S * over * np.clip(-facing, 0, 1) / (np.pi * r2 + S) * near * shown).sum(1)
            ao[start:start + 256] = np.where(within, 0.25, np.clip(1 - 1.1 * loss, 0.25, 1))
        out[row["name"]] = ao
    return out


def mesh_faces(pt, fj) -> list:
    """The Ctx of every chart of every mesh part, as contexts() lists cube faces."""
    out, shade = [], surface_ao(fj, pt.parts)
    for row in fj.get("meshes", []):
        part = pt.parts[row["blob"]]
        frame = part.frame
        V, Q, N = np.asarray(row["V"], float), np.asarray(row["Q"]), np.asarray(row["N"], float)
        bend = mesh.curvature(V, Q, N)
        lo, hi = tuple(row["lo"]), tuple(row["hi"])
        for texel in mesh.texels(row):
            P = mesh.blend(V[Q], texel)
            n = mesh.blend(N, texel)
            if part.normal_shape is not None:                     # shade a light mesh as the finer shape it stands for
                L = P if frame is None else frame.to_local(P)
                fine = sdf.gradient(part.normal_shape, L[..., 0], L[..., 1], L[..., 2])
                fine = fine if frame is None else frame.vec_to_world(fine)
                n = np.where(((fine * n).sum(-1) > 0)[..., None], fine, n)
            n = (n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)).astype(np.float32)
            ao = np.clip(mesh.blend(shade[row["name"]][Q], texel), 0.25, 1).astype(np.float32)
            face, uv = texel["face"], texel["uv"]
            cube = Cube(row["name"], row["blob"], row["bone"], lo, hi, [face], row["tpp"], row["mat"], {face: uv}, frame)
            out.append((row, Ctx(part, cube, face, P, n, ao, pt.light(n, ao), pt.ramps, mesh.blend(bend, texel).astype(np.float32),
                                 texel["mask"]), uv))
    return out


def load_faces(geo=""):
    return json.loads((paths.BUILD / f"{modeltools.geo_name(geo)}_faces.json").read_text(encoding="utf-8"))


_CTX_CACHE: dict = {}


def contexts(geo=""):
    """Every painted cube face and mesh chart once: (faces json, [(cube dict, Ctx, (u, v, w, h)), ...]). Normals and AO are the slow
    part, so the main texture, overlays, PBR maps and tone variants share one pass (cached per geometry for the life
    of the process; a new model build needs a new process, which build_assets.py gives every command). Oriented parts
    arrive with model-space P and N like every other part. Materials must not write into ctx arrays in place."""
    if geo in _CTX_CACHE:
        return _CTX_CACHE[geo]
    fj = load_faces(geo)
    pt = Painter(geo)
    faces = []
    for c in fj["cubes"]:
        cube = modeltools.cube_from_json(c)
        part = pt.parts[cube.blob]
        for face, (u, v, w, h) in c["uv"].items():
            P = face_points(cube, face, w, h)
            faces.append((c, cube, part, face, P, pt.normals(part, face, P, cube), (u, v, w, h)))
    # AO samples the body SDF three times per texel: one call over every blob face's texels at once instead of
    # one per face (the SDF is elementwise, so each texel's value is the same as face by face).
    shaded = [index for index, item in enumerate(faces) if item[2].kind == "blob" and not item[2].local]
    aos = {}
    if shaded:
        P_all = np.concatenate([faces[index][4].reshape(-1, 3) for index in shaded])
        N_all = np.concatenate([faces[index][5].reshape(-1, 3) for index in shaded])
        flat = pt.ao(P_all, N_all)
        start = 0
        for index in shaded:
            shape = faces[index][4].shape[:-1]
            count = int(np.prod(shape))
            aos[index] = flat[start:start + count].reshape(shape).copy()
            start += count
    solid = [index for index, item in enumerate(faces) if item[2].kind == "box" and item[2].round and not item[2].local]
    if solid:
        flat = [np.broadcast_to(face_normal(faces[i][1], faces[i][3]), faces[i][4].shape).reshape(-1, 3) for i in solid]
        points, start = [], 0
        for i, n in zip(solid, flat):
            Q, shape = faces[i][4].reshape(-1, 3), faces[i][2].normal_shape
            if shape is not None:               # a plate cuts its smooth body's corners: sample from the smooth surface
                Q = Q - n * np.clip(shape(Q[:, 0], Q[:, 1], Q[:, 2]), -1.5, 1.5)[:, None]
            points.append(Q)
        values = pt.contact(np.concatenate(points), np.concatenate(flat))
        for index in solid:
            shape = faces[index][4].shape[:-1]
            count = int(np.prod(shape))
            aos[index] = values[start:start + count].reshape(shape).copy()
            start += count
    out = []
    for index, (c, cube, part, face, P, N, (u, v, w, h)) in enumerate(faces):
        ao = aos[index] if index in aos else np.ones((h, w), np.float32)
        out.append((c, Ctx(part, cube, face, P, N, ao, pt.light(N, ao), pt.ramps), (u, v, w, h)))
    out += mesh_faces(pt, fj)
    _CTX_CACHE[geo] = (fj, out)
    return fj, out


def trimmed(ctx):
    """Mask of the texels a plate keeps (Part.trim): inside its outline or within the margin of it; the texels a mesh chart
    shows; None for all."""
    if ctx.mask is not None:
        return ctx.mask
    trim = getattr(ctx.part, "trim", ())
    if not trim or ctx.face not in ("north", "south"):
        return None
    outline, margin = np.asarray(trim[0], float), float(trim[1])
    Q = ctx.positions("local")[..., :2]
    inside, near = np.zeros(Q.shape[:-1], bool), np.full(Q.shape[:-1], np.inf)
    for a, b in zip(outline, np.roll(outline, -1, axis=0)):
        d = b - a
        if not d.any():
            continue
        t = np.clip(((Q - a) @ d) / float(d @ d), 0, 1)[..., None]
        near = np.minimum(near, np.linalg.norm(Q - (a + d * t), axis=-1))
        if a[1] != b[1]:
            inside ^= ((a[1] > Q[..., 1]) != (b[1] > Q[..., 1])) & (Q[..., 0] < d[0] * (Q[..., 1] - a[1]) / d[1] + a[0])
    return inside | (near <= margin)


def paint(geo="", bones=None, ramps=None):
    """Paint one geometry. Returns (base RGBA, glow RGBA, faces json). bones: paint only cubes on these bones (every
    other texel stays transparent); ramps: palette ramps replaced by name ({name: (steps, 3) array}), for tone
    variants of the same part or prop."""
    from mob import paint as MP
    fj, ctxs = contexts(geo)
    W, H = fj["texture"]
    base = np.zeros((H, W, 4), np.uint8)
    glow = np.zeros((H, W, 4), np.uint8)
    for c, ctx, (u, v, w, h) in ctxs:
        if bones is not None and c["bone"] not in bones:
            continue
        if ramps:
            ctx = replace(ctx, ramps={**ctx.ramps, **{k: np.asarray(r, np.float32) for k, r in ramps.items()}})
        fn = MP.MATERIALS.get(ctx.cube.material)
        if fn is None:
            raise ValueError(f"part {ctx.part.name}: no material {ctx.cube.material!r} in mob/paint.py MATERIALS")
        out = fn(ctx)
        rgb, gl = out if isinstance(out, tuple) else (out, None)
        if rgb.shape[-1] == 4:
            base[v:v + h, u:u + w] = np.clip(rgb, 0, 255).astype(np.uint8)
        else:
            base[v:v + h, u:u + w, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
            base[v:v + h, u:u + w, 3] = 255
        if gl is not None:
            glow[v:v + h, u:u + w] = np.clip(gl, 0, 255).astype(np.uint8)
        keep = trimmed(ctx)
        if keep is not None:
            base[v:v + h, u:u + w][~keep] = 0
            glow[v:v + h, u:u + w][~keep] = 0
    # GeckoLib 4.9.3 (GeoGlowingTextureMeta.createImageMask) takes a glowing texel's colour from the BASE texture and
    # only its alpha from the glowmask: a glow colour that lives only in the mask renders as the dark base texel.
    lit = glow[..., 3] > 0
    base[lit, :3] = glow[lit, :3]
    base[lit, 3] = 255
    return base, glow, fj


def paint_layer(geo, fn) -> np.ndarray:
    """An extra RGBA layer on the same UVs as the base texture (overlays such as wet or dirt, labPBR _n/_s maps):
    fn(cube dict, Ctx) -> (h, w, 4) array or None (that face stays transparent)."""
    fj, ctxs = contexts(geo)
    W, H = fj["texture"]
    out = np.zeros((H, W, 4), np.uint8)
    for c, ctx, (u, v, w, h) in ctxs:
        r = fn(c, ctx)
        if r is not None:
            out[v:v + h, u:u + w] = np.clip(r, 0, 255).astype(np.uint8)
    return out


def paint_uvtest(fj):
    """Orientation proof: a hue per face direction, dark to bright along u, a white band on the first rows of v.
    In a client screenshot every side face must read dark-left to bright-right with the band on top; the top face
    brightens toward the model's left (-X) with the band at its back edge (+Z), the bottom face brightens toward
    -X with the band at its front edge (-Z)."""
    W, H = fj["texture"]
    img = np.zeros((H, W, 4), np.uint8)
    rects = [item for c in fj["cubes"] for item in c["uv"].items()]
    rects += [(chart["face"], chart["uv"]) for row in fj.get("meshes", []) for chart in row["charts"]]
    for face, (u, v, w, h) in rects:
        ramp = 0.25 + 0.75 * (np.arange(w) + 0.5) / w
        col = (np.array(UV_HUES[face], np.float32)[None, None, :] * ramp[None, :, None]).repeat(h, 0)
        if h > 1:
            col[:max(1, int(round(h * 0.18)))] = 255
        img[v:v + h, u:u + w, :3] = col.astype(np.uint8)
        img[v:v + h, u:u + w, 3] = 255
    return img


def bbmodel(name, fj, png: bytes, glow_png: bytes | None = None) -> dict:
    """A Blockbench project (generic model, per-face UV) to look at, paint or edit; `bbimport` makes an edited copy the
    source. The glow mask rides along as a second texture (no face uses it) so it survives the round trip."""
    m = json.loads((paths.BUILD / "rig_manifest.json").read_text(encoding="utf-8"))
    W, H = fj["texture"]
    pivots = {b["name"]: b["pivot"] for b in m["bones"]}

    def uid(*parts):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join((name,) + parts)))
    elements, groups = [], {}
    for c in fj["cubes"]:
        faces = {}
        for f in FACES:
            if f in c["uv"]:
                u, v, w, h = c["uv"][f]
                faces[f] = {"uv": [u, v, u + w, v + h], "texture": 0}
            else:
                faces[f] = {"uv": [0, 0, 0, 0], "texture": None}
        # an oriented cube turns about its own pivot (Blockbench element origin, rotation in Blockbench degrees)
        e = {"name": c["name"], "type": "cube", "uuid": uid(c["name"]), "box_uv": False, "from": list(c["lo"]), "to": list(c["hi"]),
             "origin": list(c["pivot"]) if "rotation" in c else list(pivots[c["bone"]]),
             "rotation": list(c["rotation"]) if "rotation" in c else [0, 0, 0], "autouv": 0, "color": 0, "faces": faces}
        if c.get("inflate"):
            e["inflate"] = c["inflate"]
        elements.append(e)
        groups.setdefault(c["bone"], []).append(e["uuid"])

    for row in fj.get("meshes", []):
        V, origin = np.asarray(row["V"], float), np.asarray(pivots[row["bone"]], float)
        used = sorted({v for q in row["Q"] for v in q})
        faces = {}
        for i, (q, uv) in enumerate(zip(row["Q"], row["T"])):
            keys = {f"v{v}": [round(x, 4) for x in t] for v, t in zip(q, uv)}
            faces[f"f{i}"] = {"uv": keys, "vertices": list(keys), "texture": 0}
        e = {"name": row["name"], "type": "mesh", "uuid": uid(row["name"], "mesh"), "origin": origin.tolist(), "rotation": [0, 0, 0],
             "color": 0, "visibility": True, "locked": False,
             "vertices": {f"v{v}": (V[v] - origin).round(5).tolist() for v in used}, "faces": faces}
        elements.append(e)
        groups.setdefault(row["bone"], []).append(e["uuid"])

    def outline(parent):
        return [{"name": b["name"], "uuid": uid(b["name"], "group"), "origin": list(b["pivot"]), "rotation": list(b.get("rotation", [0, 0, 0])), "isOpen": False,
                 "children": groups.get(b["name"], []) + outline(b["name"])} for b in m["bones"] if b["parent"] == parent]
    def texture(file, index, data):
        return {"name": file, "id": str(index), "uuid": uid("texture" if index == 0 else file), "mode": "bitmap", "saved": False,
                "particle": False, "visible": True, "width": W, "height": H, "uv_width": W, "uv_height": H,
                "source": "data:image/png;base64," + base64.b64encode(data).decode("ascii")}
    textures = [texture(f"{name}.png", 0, png)] + ([texture(f"{name}_glowmask.png", 1, glow_png)] if glow_png else [])
    return {"meta": {"format_version": "4.10", "model_format": "free", "box_uv": False}, "name": name,
            "resolution": {"width": W, "height": H}, "elements": elements, "outliner": outline(None), "textures": textures}


def _png(arr) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr, "RGBA").save(buf, "PNG")
    return buf.getvalue()


def geometry_signature(project: dict) -> tuple[int, str]:
    """(element count, digest of every cube's from/to/origin/rotation and every mesh's points) of a Blockbench project. Names, groups, paint and
    float spelling (1 vs 1.0) do not count: two projects with the same signature hold the same geometry."""
    rows = []
    for e in project.get("elements", []):
        if e.get("type") == "mesh":
            o = e.get("origin") or (0, 0, 0)
            rows.append(tuple(sorted(tuple(round(float(p[i]) + float(o[i]), 3) + 0.0 for i in range(3))
                                     for p in e.get("vertices", {}).values())))
            continue
        if e.get("type", "cube") != "cube":
            continue
        rows.append(tuple(tuple(round(float(x), 3) + 0.0 for x in e.get(key) or (0, 0, 0))
                          for key in ("from", "to", "origin", "rotation")))
    return len(rows), hashlib.sha256(repr(sorted(rows)).encode()).hexdigest()


def moved_on_note(name, kept: Path, project: dict) -> str:
    """'' when the kept Blockbench save holds the generated cubes; else the clause that says the model moved on."""
    try:
        old = geometry_signature(json.loads(kept.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, AttributeError):
        return ""
    new = geometry_signature(project)
    if old == new:
        return ""
    return (f"; but the model has moved on since ({new[0]} cubes now, {old[0]} in the kept file): verify against a fresh "
            f"export (delete media/{name}.bbmodel and build/{name}_bbmodel.sha256), not the kept one")


def _write_media(name, project: dict) -> None:
    """media/<name>.bbmodel for Blockbench, unless someone saved changes into it since the last write: those are
    kept (bbimport makes them the source) instead of being overwritten by the generators. When the generators changed
    the cubes after that save, the message says so: the kept file is then not the current model."""
    from . import bbedit
    media = bbedit.media_path(name)
    if bbedit.media_was_edited(name):
        print(f"texture {name}: {media.name} was changed in Blockbench and is kept; run bbimport to make it the source, "
              f"or delete it to get the generated one back{moved_on_note(name, media, project)}")
        return
    paths.write_json(media, project)
    paths.write_text(bbedit.stamp_path(name), bbedit.digest(media.read_bytes()) + "\n")


def _run_edited(geo, name, edit) -> None:
    """Texture from a Blockbench edit: its painted image (and a *glow* texture as the mask), not mob/paint.py."""
    from . import bbedit
    base = edit["base"]
    base.save(paths.TEX / f"{name}.png", "PNG")
    mask = paths.TEX / f"{name}_glowmask.png"
    if edit["glow"] is not None and np.asarray(edit["glow"])[..., 3].any():
        edit["glow"].save(mask, "PNG")
    elif mask.exists():
        mask.unlink()
    fj = load_faces(geo)
    (paths.TEX / f"{name}_uvtest.png").write_bytes(_png(paint_uvtest(fj)))
    media = bbedit.media_path(name)
    unknown = media.is_file() and not bbedit.stamp_path(name).is_file()     # no record of who wrote it (fresh clone, build/ gone)
    if (bbedit.media_was_edited(name) or unknown) and media.read_bytes() != edit["path"].read_bytes():
        # saved again in Blockbench after the import: keep it for the next bbimport, never overwrite it
        print(f"texture {name}: {media.name} was changed in Blockbench since the import and is kept; run bbimport to make it the source")
    elif edit["path"].read_bytes() != (media.read_bytes() if media.is_file() else b"") or not bbedit.stamp_path(name).is_file():
        shutil.copyfile(edit["path"], media)
        paths.write_text(bbedit.stamp_path(name), bbedit.digest(media.read_bytes()) + "\n")
    stale = [p.name for p in paths.TEX.glob(f"{name}_*.png") if p.name not in (f"{name}_glowmask.png", f"{name}_uvtest.png")]
    if stale:
        print(f"texture {name}: extra textures are not regenerated from an edit; check they still fit: {', '.join(sorted(stale))}")
    print(f"texture {name}: {base.width}x{base.height} from the Blockbench edit (mob/paint.py not used), "
          f"glow {'yes' if mask.exists() else 'no'}")


def run(args) -> int:
    from . import bbedit
    paths.ensure(paths.TEX, paths.MEDIA)
    for geo in modeltools.geos():
        name = modeltools.geo_name(geo)
        edit = bbedit.source(name)
        if edit is not None:
            _run_edited(geo, name, edit)
            continue
        base, glow, fj = paint(geo)
        png = _png(base)
        (paths.TEX / f"{name}.png").write_bytes(png)
        mask = paths.TEX / f"{name}_glowmask.png"
        if glow[..., 3].any():
            mask.write_bytes(_png(glow))
        elif mask.exists():
            mask.unlink()
        (paths.TEX / f"{name}_uvtest.png").write_bytes(_png(paint_uvtest(fj)))
        from mob import paint as MP
        if hasattr(MP, "extra_textures"):          # overlays, PBR maps, tone variants: the mob's own paint module
            for fname, arr in MP.extra_textures(geo, name, base, glow).items():
                (paths.TEX / f"{fname}.png").write_bytes(_png(arr))
                print(f"texture {fname}: {int((arr[..., 3] > 0).sum())} texels")
        _write_media(name, bbmodel(name, fj, png, _png(glow) if glow[..., 3].any() else None))
        cols = len(np.unique(base[base[..., 3] > 0][:, :3].reshape(-1, 3), axis=0))
        print(f"texture {name}: {base.shape[1]}x{base.shape[0]}, {cols} colours, glow {'yes' if glow[..., 3].any() else 'no'}")
    return 0


SYMMETRY_TOLERANCE = 0.03      # share of a left part's texels whose mirror partner may be another ramp family
OFF_RAMP = 24.0            # RGB distance a blended colour may lie off its ramp ("strict": false)


def ramp_names(pal):
    """colour -> the ramps it can belong to. Under "strict" that is an exact palette colour's ramp; without it a colour
    blended or graded between the steps counts to every ramp it lies on (within OFF_RAMP): dark ramps run close together,
    and paint is only one-sided where no ramp fits both sides."""
    exact = {palette.rgb(h): (name,) for name, ramp in pal["ramps"].items() for h in ramp}
    if pal.get("strict", True):
        return lambda colour: exact.get(colour, ("#%02x%02x%02x" % colour,))
    lines = [(name, np.array(palette.rgb(a), float), np.array(palette.rgb(b), float))
             for name, ramp in pal["ramps"].items() for a, b in zip(ramp, ramp[1:] or ramp)]
    known: dict = {}

    def names_of(colour) -> tuple:
        if colour not in known:
            c, best = np.array(colour, float), {}
            for name, a, b in lines:
                along = b - a
                t = np.clip((c - a) @ along / max(along @ along, 1e-9), 0, 1)
                best[name] = min(best.get(name, np.inf), float(np.linalg.norm(c - a - t * along)))
            order = sorted(best, key=best.get)
            known[colour] = tuple(n for n in order if best[n] <= OFF_RAMP) or (f"off {order[0]}",)
        return known[colour]
    return names_of


def symmetry_problems(fj, img, pal, asymmetric=()) -> list[str]:
    """Mirrored parts (NAME_l / NAME_r) must carry the same paint: for every texel of the left part, the nearest texel
    of the right part at the mirrored rest position (-x, y, z) must be in the same palette ramp. One-sided paint bugs
    (a highlight painted over a strap on one side only, because the light comes from one side) fail here instead of
    in the owner's review. Parts named in mob/look.py ASYMMETRIC (scars, eye plates) are skipped."""
    family = ramp_names(pal)
    texels: dict = {}
    for c in fj["cubes"]:
        cube = modeltools.cube_from_json(c)
        for face, (u, v, w, h) in c["uv"].items():
            patch = img[v:v + h, u:u + w]
            if patch.shape[:2] != (h, w):
                continue
            P = face_points(cube, face, w, h).reshape(-1, 3)
            rgba = patch.reshape(-1, 4)
            keep = rgba[:, 3] > 0
            fam = [family(tuple(int(x) for x in px[:3])) for px in rgba[keep]]
            entry = texels.setdefault(c["blob"], ([], []))
            entry[0].append(P[keep])
            entry[1].extend(fam)
    for row in fj.get("meshes", []):
        corners = np.asarray(row["V"], float)[np.asarray(row["Q"])]
        for texel in mesh.texels(row):
            u, v, w, h = texel["uv"]
            patch = img[v:v + h, u:u + w]
            if patch.shape[:2] != (h, w):
                continue
            keep = texel["mask"] & (patch[..., 3] > 0)
            entry = texels.setdefault(row["blob"], ([], []))
            entry[0].append(mesh.blend(corners, texel)[keep])
            entry[1].extend(family(tuple(int(x) for x in px[:3])) for px in patch[keep])
    problems = []
    for left in sorted(n for n in texels if n.endswith("_l")):
        right = left[:-2] + "_r"
        if right not in texels or left[:-2] in asymmetric or left in asymmetric:
            continue
        PL, PR = np.concatenate(texels[left][0]), np.concatenate(texels[right][0])
        FL, FR = texels[left][1], texels[right][1]
        if not len(PL) or not len(PR):
            continue
        mirrored = PL * np.array([-1.0, 1.0, 1.0])
        nearest = np.empty(len(PL), np.int64)
        dist = np.empty(len(PL))
        for start in range(0, len(PL), 1024):             # blocks on both sides keep memory bounded on large parts
            block = mirrored[start:start + 1024]
            best = np.full(len(block), np.inf)
            arg = np.zeros(len(block), np.int64)
            for r0 in range(0, len(PR), 4096):
                d = ((block[:, None, :] - PR[None, r0:r0 + 4096, :]) ** 2).sum(-1)
                i = d.argmin(1)
                v = d[np.arange(len(block)), i]
                better = v < best
                best[better], arg[better] = v[better], i[better] + r0
            nearest[start:start + 1024] = arg
            dist[start:start + 1024] = np.sqrt(best)
        close = dist <= 1.0                       # different geometry is the model check's business, not paint
        differs = close & np.array([not set(a) & set(FR[i]) for a, i in zip(FL, nearest)], bool)
        if close.sum() and differs.sum() > SYMMETRY_TOLERANCE * close.sum():
            box = PL[differs]
            lo, hi = box.min(0).round(1).tolist(), box.max(0).round(1).tolist()
            pairs = sorted({f"{FL[i][0]} vs {FR[nearest[i]][0]}" for i in np.nonzero(differs)[0]})[:3]
            problems.append(f"{left}/{right}: {int(differs.sum())} of {int(close.sum())} mirrored texels differ in ramp "
                            f"({', '.join(pairs)}) in {lo}..{hi} (paint line decals last; list a deliberate asymmetry "
                            "in mob/look.py ASYMMETRIC)")
    return problems


def validate(args) -> int:
    errs = []
    pal = palette.load()
    allowed = {palette.rgb(h) for ramp in pal["ramps"].values() for h in ramp}
    for geo in modeltools.geos():
        name = modeltools.geo_name(geo)
        fj = load_faces(geo)
        W, H = fj["texture"]
        edited = fj.get("edited", False)    # a Blockbench edit: hand paint, mirrored/shared UVs and whole-multiple textures are allowed
        occ = np.zeros((H, W), np.int32)
        charts = [{"name": row["name"], "uv": {f"{c['face']} chart {i}": c["uv"] for i, c in enumerate(row["charts"])}}
                  for row in fj.get("meshes", [])]
        for c in fj["cubes"] + charts:
            for f, (u, v, w, h) in c["uv"].items():
                if u < 0 or v < 0 or u + w > W or v + h > H:
                    errs.append(f"{c['name']} {f}: UV outside {W}x{H}")
                else:
                    occ[v:v + h, u:u + w] += 1
        if (occ > 1).any() and not edited:
            errs.append(f"{name}: {int((occ > 1).sum())} texels claimed by more than one face")
        img = np.asarray(Image.open(paths.TEX / f"{name}.png").convert("RGBA"))
        if edited and img.shape[0] % H == 0 and img.shape[1] % W == 0 and img.shape[0] // H == img.shape[1] // W:
            k = img.shape[0] // H
            img = img[::k, ::k]             # palette check on one texel per UV unit
        if img.shape[:2] != (H, W):
            errs.append(f"{name}.png is {img.shape[1]}x{img.shape[0]}, the model expects {W}x{H} (rerun texture after model)")
            continue
        used = {tuple(int(v) for v in c) for c in np.unique(img[(occ > 0) & (img[..., 3] > 0)][:, :3].reshape(-1, 3), axis=0)}
        stray = sorted(used - allowed)
        print(f"{name}: {len(used)} colours, {len(stray)} outside the palette")
        if stray and edited:
            print(f"{name}: hand-painted colours outside palette.json are allowed for a Blockbench edit")
        elif stray and pal.get("strict", True):
            errs.append(f"{name}: {len(stray)} colours outside palette.json, e.g. {stray[:4]} (add a ramp or set \"strict\": false)")
        if not edited:
            try:
                from mob import look as ML
                asymmetric = set(getattr(ML, "ASYMMETRIC", ()))
            except ImportError:
                asymmetric = set()
            uneven = [f"{name}: {e}" for e in symmetry_problems(fj, img, pal, asymmetric)]
            if pal.get("strict", True):
                errs += uneven
            elif uneven:            # painted looks carry uneven dirt, moss and mottling on purpose: a note to look at, no failure
                print(f"texture note: {len(uneven)} mirrored part(s) painted from different ramps; fine for natural variation, a bug "
                      "when a strap, seam or marking is missing on one side:")
                for e in uneven[:4]:
                    print("  " + e.split(" (paint line decals")[0])
        mask = paths.TEX / f"{name}_glowmask.png"
        if mask.exists():
            g = np.asarray(Image.open(mask).convert("RGBA"))
            base_size = np.asarray(Image.open(paths.TEX / f"{name}.png")).shape[:2]
            if g.shape[:2] != base_size:
                errs.append(f"{name}_glowmask.png size differs from the base texture (GeckoLib rejects it)")
            if not g[..., 3].any():
                errs.append(f"{name}_glowmask.png has no opaque texel (GeckoLib rejects it)")
    from mob import paint as MP
    if hasattr(MP, "validate_extra"):              # mob-specific texture checks
        errs += MP.validate_extra()
    for e in errs:
        print("TEXTURE ERROR:", e)
    print(f"texture validate: {len(errs)} error(s)")
    return 1 if errs else 0


__all__ = ["Ctx", "Painter", "contexts", "paint", "paint_layer", "paint_uvtest", "FACE_AXES"]
