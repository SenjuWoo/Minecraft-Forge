"""Painted surfaces for mob/paint.py: fur, hide, scales, metal, bone, bark, stone, cloth, membrane, and the cut-outs that
give cards their outline.

    from lib import brushes as B

    def pelt(ctx):  return B.fur(ctx, "pelt", along=(0, -1, 0.4), length=5, clump=4)
    def plate(ctx): return B.metal(ctx, "iron", rivets=4, scratches=0.06)
    def mane(ctx):  return B.blades(ctx, B.fur(ctx, "mane", length=8), side="down", depth=0.7)
    def web(ctx):   return B.holes(ctx, B.membrane(ctx, "web", toward=(-20, 30, 4)), amount=0.03)

They are building blocks, not a look, and none is needed: every one is a plain function of lib.painter.Ctx, returns rgb (h, w, 3) or RGBA, and
can be layered, retuned, copied into mob/paint.py and rewritten. A material the design needs and this file lacks is
written the same way, from the fields below.

Fields (all decided in 3D, so patterns run on across faces and come out the same on every rebuild):
    patches(ctx, scale)            0..1, soft blobs `scale` px wide: mottling, dirt, uneven dye
    strands(ctx, along, length)    0..1, streaks running along a direction, `width` texels wide: hair, wood, brushed metal
    rim(ctx, texels)               mask of a box face's outer texels; on a loft or a panel, of its own outline
    shade(ctx, ramp, value, ...)   colour from a palette ramp: baked light plus `value` ramp steps

`smooth` follows palette.json: "strict": true gives whole ramp steps (hard-edged pixel art), "strict": false blends between
them (painted). Pass smooth= to decide per material.
"""
from __future__ import annotations

import numpy as np

from . import palette
from .painter import _direction, _hash
from .voxel import face_normal

_STRICT: list = []


def _smooth(smooth) -> bool:
    if smooth is not None:
        return bool(smooth)
    if not _STRICT:
        _STRICT.append(bool(palette.load().get("strict", True)))
    return not _STRICT[0]


# ---------------------------------------------------------------- fields

def patches(ctx, scale=6.0, seed=0, octaves=2, space="world") -> np.ndarray:
    """Soft value noise in 0..1 with blobs about `scale` px wide; each octave halves the size and the weight."""
    P, total, weight = ctx.positions(space), 0.0, 0.0
    for o in range(octaves):
        Q = P / (scale / 2 ** o)
        base = np.floor(Q).astype(np.int64)
        f = Q - base
        f = f * f * (3 - 2 * f)
        value = 0.0
        for corner in range(8):
            step = np.array([corner & 1, corner >> 1 & 1, corner >> 2 & 1])
            w = np.where(step == 1, f, 1 - f).prod(-1)
            value = value + w * ((_hash(base + step, seed + 31 * o) % 1024) / 1023.0)
        total, weight = total + value * 0.5 ** o, weight + 0.5 ** o
    return np.clip((total / weight - 0.5) * 1.6 + 0.5, 0, 1).astype(np.float32)


def _axes(ctx, along, space):
    """The face's own normal and the direction `along` laid into the face (its v axis where `along` points at the face)."""
    n = np.asarray(face_normal(ctx.cube, ctx.face), float)
    d = _direction(along)
    if space == "local" and ctx.frame is not None:
        d = ctx.frame.vec_to_world(d)
    t = d - n * (d @ n)
    if np.linalg.norm(t) < 0.15:
        side = np.array((0.0, 1.0, 0.0)) if abs(n[1]) < 0.9 else np.array((0.0, 0.0, 1.0))
        t = side - n * (side @ n)
    return n, t / np.linalg.norm(t)


def strands(ctx, along=(0, -1, 0), length=5.0, width=1.0, seed=0, space="world") -> np.ndarray:
    """Streaks in 0..1 running along a direction, each `width` texels wide and about `length` px long, brightest at the
    root and darkest at the tip, so rows of hair overlap. The direction is laid into every face."""
    n, t = _axes(ctx, along, space)
    across = np.cross(n, t)
    pitch = width / float(ctx.part.tpp)
    lane = np.floor(ctx.P @ across / pitch + 1e-3).astype(np.int64)
    key = np.stack([lane, np.full_like(lane, int(round(float(n @ (13, 57, 91)) * 8))), np.zeros_like(lane)], -1)
    start = (_hash(key, seed + 5) % 1024) / 1023.0
    s = ctx.P @ t / length + start * 7.0
    cell = np.floor(s).astype(np.int64)
    key[..., 2] = cell
    tone = (_hash(key, seed) % 1024) / 1023.0
    return np.clip(0.65 * tone + 0.35 * (1.0 - (s - cell)), 0, 1).astype(np.float32)


def rim(ctx, texels=1.0) -> np.ndarray:
    """Mask of the outer `texels` of a box face; on a panel of its real outline. None on a loft or horn plate."""
    if ctx.part.trim and ctx.part.round:        # one facet of a smooth surface has no edge of its own
        return np.zeros(ctx.P.shape[:2], bool)
    trim = getattr(ctx.part, "trim", ())
    if trim and ctx.face in ("north", "south"):
        outline, near = np.asarray(trim[0], float), np.full(ctx.P.shape[:-1], np.inf)
        Q = ctx.positions("local")[..., :2]
        for a, b in zip(outline, np.roll(outline, -1, axis=0)):
            d = b - a
            if d.any():
                s = np.clip(((Q - a) @ d) / float(d @ d), 0, 1)[..., None]
                near = np.minimum(near, np.linalg.norm(Q - (a + d * s), axis=-1))
        return near < texels / float(ctx.part.tpp)
    h, w = ctx.P.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    return np.minimum(np.minimum(x, w - 1 - x), np.minimum(y, h - 1 - y)) < texels


def shade(ctx, ramp, value=0.0, contrast=1.0, smooth=None) -> np.ndarray:
    """A palette ramp lit by the baked light, moved by `value` ramp steps per texel (fractions round under a strict palette).
    contrast spreads the light around the middle (0 flat colour, 1 as baked)."""
    light = np.clip(0.5 + (ctx.light - 0.5) * contrast, 0, 1)
    value = np.broadcast_to(np.asarray(value, float), light.shape)
    if _smooth(smooth):
        return ctx.ramp(ramp, light, shift=value, smooth=True)
    return ctx.ramp(ramp, light, shift=np.round(value).astype(np.int64))


def mix(rgb, other, mask) -> np.ndarray:
    """`other` over `rgb` where mask is 1 (a bool mask, or 0..1 for a blend)."""
    m = np.asarray(mask, np.float32)[..., None]
    return rgb[..., :3] * (1 - m) + np.asarray(other, np.float32)[..., :3] * m


# ---------------------------------------------------------------- surfaces

def fur(ctx, ramp, along=(0, -1, 0.35), length=4.0, clump=5.0, depth=1.2, seed=0, smooth=None):
    """Hair lying along a direction, broken into clumps: streaks plus soft light and dark patches."""
    v = (strands(ctx, along, length, seed=seed) - 0.5) * 2 * depth + (patches(ctx, clump, seed + 1) - 0.5) * depth
    return shade(ctx, ramp, v, smooth=smooth)


def hide(ctx, ramp, scale=5.0, wrinkles=0.0, along="x", depth=1.0, seed=0, smooth=None):
    """Bare skin or leather: mottled, with optional creases (`wrinkles` px apart) across `along`."""
    v = (patches(ctx, scale, seed, octaves=3) - 0.5) * 2 * depth
    if wrinkles:
        n, t = _axes(ctx, along, "world")
        wave = ctx.P @ t / wrinkles + patches(ctx, scale * 1.5, seed + 3) * 1.2
        v = v - (np.mod(wave, 1.0) < 0.22) * 1.0
    return shade(ctx, ramp, v, smooth=smooth)


def scales(ctx, ramp, size=2.0, depth=1.0, seed=0, space="world", smooth=None):
    """Scales or pebbled skin: every cell its own tone, a dark groove between cells."""
    cell, border = ctx.cells(size, seed, space=space)
    groove = border < 0.55 / float(ctx.part.tpp)
    v = ((cell % 5) / 4.0 - 0.5) * depth + (patches(ctx, size * 4, seed + 1) - 0.5) * depth
    return shade(ctx, ramp, np.where(groove, -1.0 - 0.5 * depth, v), smooth=smooth)


def metal(ctx, ramp, edge=1.0, rivets=0.0, scratches=0.05, wear=0.5, seed=0, smooth=None):
    """A worked plate: bright worn rim with a dark line inside it, soft tarnish, scratches, optional rivets every
    `rivets` px along the rim."""
    outer, inner = rim(ctx, edge), rim(ctx, edge + 1) & ~rim(ctx, edge)
    v = (patches(ctx, 6.0, seed, octaves=3) - 0.5) * 1.6
    v = np.where(strands(ctx, (0.6, -1, 0.3), 3.0, seed=seed + 2) > 1 - scratches, v + 1.2, v)
    v = np.where(inner, v - 1.0, v)
    v = np.where(outer, np.where(ctx.noise(1.0, seed + 4) < wear, 1.2, 0.4), v)
    if rivets and min(ctx.P.shape[:2]) >= 6:
        h, w = ctx.P.shape[:2]
        step, at = max(3, int(round(rivets * float(ctx.part.tpp)))), int(edge) + 1
        y, x = np.mgrid[0:h, 0:w]
        row = ((y == at) | (y == h - 1 - at)) & (np.minimum(x, w - 1 - x) % step == at)
        col = ((x == at) | (x == w - 1 - at)) & (np.minimum(y, h - 1 - y) % step == at)
        v = np.where(row | col, 1.8, v)
    return shade(ctx, ramp, v, smooth=smooth)


def bone(ctx, ramp, along="y", length=6.0, cracks=0.05, tip=None, reach=12.0, seed=0, space="local", smooth=None):
    """Horn, antler, bone, claw: fine grain, a few cracks. `tip` = a model-space point it lightens toward within `reach` px."""
    grain = strands(ctx, along, length, seed=seed, space=space)
    v = (grain - 0.5) * 1.1 + (patches(ctx, 4.0, seed + 1) - 0.5)
    v = np.where(grain < cracks + 0.12, v - 1.0, v)
    if tip is not None:
        v = v + 1.5 * np.clip(1 - np.linalg.norm(ctx.P - np.asarray(tip, float), axis=-1) / reach, 0, 1)
    return shade(ctx, ramp, v, smooth=smooth)


def bark(ctx, ramp, along="y", length=7.0, width=2.0, seed=0, space="local", smooth=None):
    """Bark or raw wood: wide ridges with dark furrows and fine grain on the ridges."""
    ridge = strands(ctx, along, length, width, seed, space)
    v = (strands(ctx, along, length / 2, 1.0, seed + 1, space) - 0.5) * 1.0 + (ridge - 0.45) * 2.0
    return shade(ctx, ramp, np.where(ridge < 0.28, -1.6, v), smooth=smooth)


def stone(ctx, ramp, size=5.0, cracks=0.35, seed=0, smooth=None):
    """Rock: faceted tones, speckle, thin cracks between some of the facets."""
    cell, border = ctx.cells(size, seed)
    v = ((cell % 7) / 6.0 - 0.5) * 1.2 + (patches(ctx, size, seed + 1, octaves=3) - 0.5) * 1.2
    v = np.where(ctx.noise(2.0, seed + 2) < 0.05, v - 0.8, v)
    split = (border < 0.5 / float(ctx.part.tpp)) & (patches(ctx, size * 2, seed + 3) < cracks + 0.15)
    return shade(ctx, ramp, np.where(split, -1.8, v), smooth=smooth)


def cloth(ctx, ramp, along=(0, -1, 0), folds=3.0, weave=0.25, depth=1.0, seed=0, smooth=None):
    """Hanging fabric: soft vertical folds about `folds` px apart and a faint weave."""
    n, t = _axes(ctx, along, "world")
    across = np.cross(n, t)
    wave = np.sin((ctx.P @ across / folds + patches(ctx, folds * 3, seed) * 1.4) * 2 * np.pi)
    v = wave * 0.8 * depth + (ctx.noise(float(ctx.part.tpp), seed + 1) - 0.5) * 2 * weave
    return shade(ctx, ramp, v, smooth=smooth)


def membrane(ctx, ramp, toward=(0, 0, 0), veins=7, seed=0, smooth=None):
    """Wing or fin skin: veins fanning out from the model-space point `toward`, thin and lighter between them."""
    n, t = _axes(ctx, (0, 1, 0), "world")
    q = ctx.P - np.asarray(toward, float)
    angle = np.arctan2(q @ np.cross(n, t), q @ t)
    lane = angle * veins / np.pi + (patches(ctx, 8.0, seed) - 0.5) * 0.35
    dist = np.abs(lane - np.round(lane)) * np.pi / veins * np.linalg.norm(q, axis=-1)
    v = (patches(ctx, 5.0, seed + 1) - 0.4) * 1.4 + np.clip(dist / 6.0, 0, 0.8)
    return shade(ctx, ramp, np.where(dist < 0.6 / float(ctx.part.tpp), -1.4, v), smooth=smooth)


# ---------------------------------------------------------------- cut-outs (RGBA)

def _rgba(rgb) -> np.ndarray:
    if rgb.shape[-1] == 4:
        return rgb.copy()
    return np.concatenate([rgb, np.full(rgb.shape[:-1] + (1,), 255.0, np.float32)], -1)


def _edge(ctx, side):
    """(distance 0..1 from the edge `side` toward the opposite one, lane index, lanes, length in texels) of a face, in the
    part's own frame: "up" "down" along local y, "left" "right" along the face's width."""
    h, w = ctx.P.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    if side in ("up", "down"):
        return ((y if side == "up" else h - 1 - y) + 0.5) / h, x if ctx.face != "south" else w - 1 - x, w, h
    if side in ("left", "right"):
        flip = (side == "right") != (ctx.face == "south")       # the back face is mirrored: cut the same edge
        return ((w - 1 - x if flip else x) + 0.5) / w, y, h, w
    raise ValueError(f"side {side!r}: up, down, left or right")


def ragged(ctx, rgb, side="down", depth=0.35, step=2, seed=0) -> np.ndarray:
    """Tear one edge of a card: torn cloth, moss, dead leaves. `depth` is the deepest cut as a share of the card, `step`
    the width of a tatter in texels. Both sides of the card get the same outline."""
    out, (at, lane, lanes, length) = _rgba(rgb), _edge(ctx, side)
    rng = np.random.default_rng([seed, sum(map(ord, ctx.part.name))])
    tatter = np.repeat(rng.random(lanes // step + 2), step)[:lanes] * 0.75 + rng.random(lanes) * 0.25
    out[at < tatter[lane] * depth] = 0
    return out


def blades(ctx, rgb, side="down", depth=0.7, width=4, lean=0.0, seed=0) -> np.ndarray:
    """Cut an edge into pointed locks: fur, mane, grass, feathers. `width` is a lock in texels, `depth` how far the gaps
    reach up the card, `lean` texels the tips drift sideways."""
    out, (at, lane, lanes, length) = _rgba(rgb), _edge(ctx, side)
    rng = np.random.default_rng([seed, sum(map(ord, ctx.part.name))])
    x = lane + lean * (1 - at) + rng.random() * width
    k = np.floor(x / width).astype(np.int64)
    k = np.clip(k - k.min(), 0, 4095)
    reach, middle = rng.random(4096)[k] * 0.45, 0.3 + 0.4 * rng.random(4096)[k]
    f = x / width - np.floor(x / width)
    off = np.where(f < middle, (middle - f) / middle, (f - middle) / (1 - middle))      # 0 on the lock's spine, 1 between locks
    out[at < depth * (reach + (1 - reach) * off ** 1.3)] = 0
    return out


def holes(ctx, rgb, amount=0.05, scale=3.0, seed=0) -> np.ndarray:
    """Worn-through spots: `amount` (0..1) of the face, `scale` px wide."""
    out, field = _rgba(rgb), patches(ctx, scale, seed + 17)
    # both sides of a card hold the same points, so they open in the same place
    if amount > 0:
        out[field <= np.quantile(field, min(amount, 1.0))] = 0
    return out


def cut(rgb, mask) -> np.ndarray:
    """Make the texels under `mask` transparent."""
    out = _rgba(rgb)
    out[np.asarray(mask, bool)] = 0
    return out
