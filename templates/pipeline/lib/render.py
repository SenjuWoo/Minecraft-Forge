"""Offline preview renderer for the GeckoLib model: orthographic numpy rasteriser with the game's entity lighting.

- Geometry in Blockbench space (geo x un-mirrored), bone transforms M = T(pos) T(pivot) Rz Ry Rx S T(-pivot),
  parent first (GeckoLib's order); a rotated cube adds T(cube pivot) Rz Ry Rx T(-cube pivot) inside its bone. Poses are {bone: (rot deg, pos px, scale)} offsets from rest, as the animation
  toolkit produces them; visibility is a set of hidden bones (children follow).
- Per-face UV orientation comes from voxel.FACE_AXES; nearest sampling, alpha cutout at 0.5.
- Lighting: shade = min(1, 0.6 (max(0, n.L0) + max(0, n.L1)) + 0.4), L0 = (0.2, 1, -0.7), L1 = (-0.2, 1, 0.7)
  (com.mojang.blaze3d.platform.Lighting), times a light-level factor; glowmask texels stay unlit. Physically based
  lights make backs black and voxel steps noisy, which misleads tuning; this matches in-game screenshots.
- Meshes (`poly_mesh`) are lit by their corner normals; the back of an open one shows, lit as its front, like the kit's
  render type draws it.
- The model is turned by `yaw` (degrees; 0 = its front faces the camera, 180 = its back) and the camera is tilted
  by `pitch` (positive looks down on it).
"""
from __future__ import annotations

import json
import math

import numpy as np
from PIL import Image, ImageDraw

from . import mesh as meshes_lib
from .voxel import NORMALS, face_corners

L0 = np.array([0.2, 1.0, -0.7])
L0 /= np.linalg.norm(L0)
L1 = np.array([-0.2, 1.0, 0.7])
L1 /= np.linalg.norm(L1)


def T(x, y, z):
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return m


def S(x, y, z):
    return np.diag([x, y, z, 1.0])


def R(rx, ry, rz):
    a, b, c = (math.radians(v) for v in (rx, ry, rz))
    X = np.array([[1, 0, 0, 0], [0, math.cos(a), -math.sin(a), 0], [0, math.sin(a), math.cos(a), 0], [0, 0, 0, 1]])
    Y = np.array([[math.cos(b), 0, math.sin(b), 0], [0, 1, 0, 0], [-math.sin(b), 0, math.cos(b), 0], [0, 0, 0, 1]])
    Z = np.array([[math.cos(c), -math.sin(c), 0, 0], [math.sin(c), math.cos(c), 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    return Z @ Y @ X


class Model:
    def __init__(self, geo_path, texture_path=None, glow_path=None):
        geo = json.loads(open(geo_path, encoding="utf-8").read())["minecraft:geometry"][0]
        self.W = geo["description"]["texture_width"]
        self.H = geo["description"]["texture_height"]
        self.bones = {}
        self.order = []
        for b in geo["bones"]:
            piv = (-b["pivot"][0], b["pivot"][1], b["pivot"][2])
            rot = b.get("rotation", [0, 0, 0])
            cubes, mats = [], []
            for c in b.get("cubes", []):
                o, s = c["origin"], c["size"]
                lo = (-o[0] - s[0], o[1], o[2])
                hi = (-o[0], o[1] + s[1], o[2] + s[2])
                cubes.append((lo, hi, {f: (uv["uv"][0], uv["uv"][1], uv["uv_size"][0], uv["uv_size"][1]) for f, uv in c["uv"].items()}))
                turn = c.get("rotation")
                if turn and any(turn):
                    # cube rotation: T(pivot) Rz Ry Rx T(-pivot) inside the bone, Bedrock layout undone (voxel.Frame)
                    cp = c.get("pivot", [0, 0, 0])
                    cp = (-cp[0], cp[1], cp[2])
                    mats.append(T(*cp) @ R(-turn[0], -turn[1], turn[2]) @ T(-cp[0], -cp[1], -cp[2]))
                else:
                    mats.append(None)
            # "cubes" keeps its (lo, hi, uvs) rows; "cube_mats" is parallel to it (None = not rotated)
            self.bones[b["name"]] = {"parent": b.get("parent"), "pivot": piv, "rest": (-rot[0], -rot[1], rot[2]), "cubes": cubes,
                                     "cube_mats": mats, "mesh": None}
            if b.get("poly_mesh"):
                m = meshes_lib.from_poly(b["poly_mesh"], self.W, self.H)
                m["open"] = meshes_lib.open_quads(m["V"], m["Q"])
                self.bones[b["name"]]["mesh"] = m
            self.order.append(b["name"])
        self._corners, self._solids = {}, {}
        self.tex = self.glow = None
        if texture_path:
            self.tex = np.asarray(Image.open(texture_path).convert("RGBA")).astype(np.float32) / 255.0
        if glow_path:
            self.glow = np.asarray(Image.open(glow_path).convert("RGBA")).astype(np.float32) / 255.0

    def shaped(self, bone) -> bool:
        """Whether the bone carries any geometry of its own."""
        return bool(self.bones[bone]["cubes"]) or self.bones[bone]["mesh"] is not None

    def corners(self, bone):
        """(n, 4) cube corners and mesh points of one bone in its rest frame, w = 1; empty without geometry."""
        if bone not in self._corners:
            b, rows = self.bones[bone], [np.zeros((0, 4))]
            for (lo, hi, _), C in zip(b["cubes"], b["cube_mats"]):
                box = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
                rows.append(box if C is None else box @ C.T)
            if b["mesh"] is not None:
                rows.append(np.c_[b["mesh"]["V"], np.ones(len(b["mesh"]["V"]))])
            self._corners[bone] = np.concatenate(rows)
        return self._corners[bone]

    def solid(self, bone):
        """The bone's geometry as something to measure against (Solid), in its rest frame."""
        if bone not in self._solids:
            self._solids[bone] = Solid(self.bones[bone])
        return self._solids[bone]

    def matrices(self, pose=None):
        pose = pose or {}
        mats = {}
        for name in self.order:
            b = self.bones[name]
            rot, pos, scl = pose.get(name, ((0, 0, 0), (0, 0, 0), (1, 1, 1)))
            r = tuple(b["rest"][i] + rot[i] for i in range(3))
            piv = b["pivot"]
            m = T(*pos) @ T(*piv) @ R(*r) @ S(*scl) @ T(-piv[0], -piv[1], -piv[2])
            mats[name] = (mats[b["parent"]] @ m) if b["parent"] else m
        return mats

    def chain(self, bone):
        out = []
        while bone:
            out.append(bone)
            bone = self.bones[bone]["parent"]
        return out[::-1]

    def bone_matrix(self, pose, bone):
        """Model-space matrix of one bone under a pose (only its parent chain is evaluated)."""
        M = np.eye(4)
        for name in self.chain(bone):
            b = self.bones[name]
            rot, pos, scl = (pose or {}).get(name, ((0, 0, 0), (0, 0, 0), (1, 1, 1)))
            r = tuple(b["rest"][i] + rot[i] for i in range(3))
            piv = b["pivot"]
            M = M @ (T(*pos) @ T(*piv) @ R(*r) @ S(*scl) @ T(-piv[0], -piv[1], -piv[2]))
        return M

    def hidden_closure(self, hidden):
        out = set(hidden)
        for name in self.order:
            if self.bones[name]["parent"] in out:
                out.add(name)
        return out

    def descendants(self, roots):
        """The named bones and every bone below them."""
        out = set(roots)
        for name in self.order:
            if self.bones[name]["parent"] in out:
                out.add(name)
        return out

    def lowest_point(self, pose, bones=None, hidden=()):
        """Lowest y (px) of the posed cube corners of `bones` and their children (all bones when None)."""
        mats = self.matrices(pose)
        hid = self.hidden_closure(hidden)
        keep = self.descendants(bones) if bones else set(self.order)
        low = 1e9
        for name in self.order:
            if name in hid or name not in keep:
                continue
            corners = self.corners(name)
            if len(corners):
                low = min(low, float((corners @ mats[name][1]).min()))
        return low


class Solid:
    """One bone's cubes and mesh: distances to them (negative inside) and spots on their surface, all in the bone's rest frame."""

    def __init__(self, bone: dict):
        self.boxes = [(np.asarray(lo, float), np.asarray(hi, float), None if C is None else np.linalg.inv(C))
                      for (lo, hi, _), C in zip(bone["cubes"], bone["cube_mats"])]
        self.mesh = None if bone["mesh"] is None else meshes_lib.Solid(bone["mesh"]["V"], bone["mesh"]["Q"])
        grid = np.stack(np.meshgrid(*[(0.0, 0.5, 1.0)] * 3, indexing="ij"), -1).reshape(-1, 3)
        grid = grid[(grid != 0.5).any(1)]
        spots = [np.zeros((0, 3))]
        for (lo, hi, _), C in zip(bone["cubes"], bone["cube_mats"]):
            q = np.asarray(lo, float) + grid * (np.asarray(hi, float) - lo)
            spots.append(q if C is None else (np.c_[q, np.ones(len(q))] @ C.T)[:, :3])
        if bone["mesh"] is not None:
            spots.append(meshes_lib.spots(bone["mesh"]["V"], bone["mesh"]["Q"])[0])
            spots.append(bone["mesh"]["V"][np.unique(bone["mesh"]["Q"])])
        self.spots = np.concatenate(spots)

    def distance(self, P) -> np.ndarray:
        """Signed distance of points (n, 3) to the nearest part of the bone, in px."""
        P = np.asarray(P, float).reshape(-1, 3)
        best = np.full(len(P), np.inf) if self.mesh is None else self.mesh(P)
        for lo, hi, inverse in self.boxes:
            q = P if inverse is None else (np.c_[P, np.ones(len(P))] @ inverse.T)[:, :3]
            out = np.maximum(lo - q, q - hi)
            best = np.minimum(best, np.linalg.norm(np.maximum(out, 0), axis=1) + np.minimum(out.max(1), 0))
        return best


def reach(model: Model, poses, hidden=()):
    """Per pose: (radius around the vertical axis, lowest y, bone of the lowest point, highest y), in px, from the posed cube corners."""
    hid = model.hidden_closure(hidden)
    corners = {name: model.corners(name) for name in model.order if name not in hid and model.shaped(name)}
    out = []
    for pose in poses:
        mats, radius, low, who, high = model.matrices(pose), 0.0, 1e9, "", -1e9
        for name, box in corners.items():
            P = (box @ mats[name].T)[:, :3]
            radius, high = max(radius, float(np.hypot(P[:, 0], P[:, 2]).max())), max(high, float(P[:, 1].max()))
            if P[:, 1].min() < low:
                low, who = float(P[:, 1].min()), name
        out.append((radius, low, who, high))
    return out


def render(model: Model, yaw=0.0, pitch=10.0, scale=8.0, size=None, pose=None, hidden=(), light=1.0,
           bg=(40, 36, 58), glow=True, center=None, tex=None):
    """Return an RGB uint8 image. scale = screen px per model px."""
    mats = model.matrices(pose)
    hid = model.hidden_closure(hidden)
    tex = model.tex if tex is None else tex
    ya, pa = math.radians(yaw), math.radians(pitch)
    Rw = np.array([[math.cos(ya), 0, math.sin(ya)], [0, 1, 0], [-math.sin(ya), 0, math.cos(ya)]])
    # camera at -Z looking +Z, tilted down by pitch: screen right = -X, screen up = +Y
    cp, sp = math.cos(pa), math.sin(pa)
    right = np.array([-1.0, 0.0, 0.0])
    up = np.array([0.0, cp, sp])
    fwd = np.array([0.0, -sp, cp])
    quads = []
    for name in model.order:
        if name in hid:
            continue
        for (lo, hi, uvs), C in zip(model.bones[name]["cubes"], model.bones[name]["cube_mats"]):
            M = mats[name] if C is None else mats[name] @ C
            for f, (u, v, w, h) in uvs.items():
                corners = face_corners(lo, hi, f)
                P = np.array([M @ np.array([*c, 1.0]) for c, _ in corners])[:, :3] @ Rw.T
                n = M[:3, :3] @ np.array(NORMALS[f], float)
                n = Rw @ (n / (np.linalg.norm(n) or 1))
                dims = [b - a for a, b in zip(lo, hi)]
                flat = min(dims) < 1e-6
                if n @ fwd > 1e-6 and not flat:   # back face; a zero-thickness card shows its one face from both sides
                    continue
                if min(dims[0], dims[2]) < 1e-6 and n[1] < 0:    # GeckoLib (fixInvertedFlatCube) lights upright cards from above
                    n = n * (1, -1, 1)
                st = np.array([s for _, s in corners], float)
                UV = np.stack([u + st[:, 0] * w, v + st[:, 1] * h], -1)
                shade = min(1.0, 0.6 * (max(0, n @ L0) + max(0, n @ L1)) + 0.4)
                quads.append((P, UV, np.full(4, shade)))
        m = model.bones[name]["mesh"]
        if m is not None:
            A = Rw @ mats[name][:3, :3]
            V = m["V"] @ A.T + Rw @ mats[name][:3, 3]
            N = m["N"] @ (Rw @ np.linalg.inv(mats[name][:3, :3] + np.eye(3) * 1e-9).T).T
            N = N / np.maximum(np.linalg.norm(N, axis=-1, keepdims=True), 1e-9)
            lit = np.minimum(1.0, 0.6 * (np.maximum(0, N @ L0) + np.maximum(0, N @ L1)) + 0.4)
            P = V[m["Q"]]
            away = np.cross(P[:, 2] - P[:, 0], P[:, 3] - P[:, 1]) @ fwd > 1e-9
            for k in np.nonzero(m["open"] | ~away)[0]:
                quads.append((P[k], m["T"][k], lit[k]))
    if not quads:
        return np.zeros((8, 8, 3), np.uint8)
    allP = np.concatenate([q[0] for q in quads])
    sx, sy = allP @ right, allP @ up
    if center is None:
        center = ((sx.min() + sx.max()) / 2, (sy.min() + sy.max()) / 2)
    if size is None:
        size = (int((sx.max() - sx.min()) * scale) + 24, int((sy.max() - sy.min()) * scale) + 24)
    Wi, Hi = size
    img = np.empty((Hi, Wi, 3), np.float32)
    img[:] = np.array(bg, np.float32) / 255
    zb = np.full((Hi, Wi), np.inf, np.float32)
    TH, TW = tex.shape[:2]
    for P, UV, shade in quads:
        X = (P @ right - center[0]) * scale + Wi / 2
        Y = Hi / 2 - (P @ up - center[1]) * scale
        D = P @ fwd
        for tri in ((0, 1, 2), (0, 2, 3)):
            x, y, d, uv = X[list(tri)], Y[list(tri)], D[list(tri)], UV[list(tri)]
            x0, x1 = int(max(0, math.floor(x.min()))), int(min(Wi - 1, math.ceil(x.max())))
            y0, y1 = int(max(0, math.floor(y.min()))), int(min(Hi - 1, math.ceil(y.max())))
            if x1 < x0 or y1 < y0:
                continue
            den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            a = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
            b = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
            c = 1 - a - b
            m = (a >= -1e-4) & (b >= -1e-4) & (c >= -1e-4)
            if not m.any():
                continue
            dd = a * d[0] + b * d[1] + c * d[2]
            sub = zb[y0:y1 + 1, x0:x1 + 1]
            m &= dd < sub
            if not m.any():
                continue
            tone = shade[list(tri)]
            tone = (a * tone[0] + b * tone[1] + c * tone[2])[..., None] if tone.max() - tone.min() > 1e-6 else tone[0]
            U = a * uv[0, 0] + b * uv[1, 0] + c * uv[2, 0]
            V = a * uv[0, 1] + b * uv[1, 1] + c * uv[2, 1]
            ui = np.clip(np.floor(U).astype(int), 0, TW - 1)
            vi = np.clip(np.floor(V).astype(int), 0, TH - 1)
            texel = tex[vi, ui]
            m &= texel[..., 3] >= 0.5
            if not m.any():
                continue
            col = texel[..., :3] * (tone * light)
            if glow and model.glow is not None:
                g = model.glow[vi, ui]
                gm = g[..., 3:4]
                col = col * (1 - gm) + np.maximum(col, g[..., :3]) * gm
            reg = img[y0:y1 + 1, x0:x1 + 1]
            reg[m] = col[m]
            sub[m] = dd[m]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def frame(model: Model, yaw=0.0, pitch=10.0, size=(220, 260), pose=None, hidden=(), margin=0.18):
    """(scale, center) that fit the model's bounds (cube corners in `pose`, rest by default) into a `size` image at
    this view, with `margin` of the image left free around it for motion. A one-block critter and a three-block
    giant both fill the frame; a fixed scale and centre showed a tall mob from the hips down."""
    mats = model.matrices(pose)
    hid = model.hidden_closure(hidden)
    ya, pa = math.radians(yaw), math.radians(pitch)
    Rw = np.array([[math.cos(ya), 0, math.sin(ya)], [0, 1, 0], [-math.sin(ya), 0, math.cos(ya)]])
    right, up = np.array([-1.0, 0.0, 0.0]), np.array([0.0, math.cos(pa), math.sin(pa)])
    pts = []
    for name in model.order:
        if name in hid:
            continue
        if model.shaped(name):
            pts.append((model.corners(name) @ mats[name].T)[:, :3] @ Rw.T)
    if not pts:
        return 8.0, (0.0, 0.0)
    P = np.concatenate(pts)
    sx, sy = P @ right, P @ up
    w, h = max(sx.max() - sx.min(), 1e-6), max(sy.max() - sy.min(), 1e-6)
    scale = min(size[0] * (1 - 2 * margin) / w, size[1] * (1 - 2 * margin) / h)
    return float(scale), (float((sx.max() + sx.min()) / 2), float((sy.max() + sy.min()) / 2))


def sheet(images, labels=None, cols=4, pad=6, bg=(24, 22, 36)):
    """Tile images into a contact sheet with optional labels."""
    ims = [Image.fromarray(i) if isinstance(i, np.ndarray) else i for i in images]
    cw = max(i.width for i in ims)
    ch = max(i.height for i in ims) + 16
    rows = math.ceil(len(ims) / cols)
    out = Image.new("RGB", (cols * (cw + pad) + pad, rows * (ch + pad) + pad), bg)
    d = ImageDraw.Draw(out)
    for k, im in enumerate(ims):
        r, c = divmod(k, cols)
        x, y = pad + c * (cw + pad), pad + r * (ch + pad)
        out.paste(im, (x + (cw - im.width) // 2, y + 16))
        if labels:
            d.text((x + 2, y + 2), labels[k], fill=(230, 230, 240))
    return out
