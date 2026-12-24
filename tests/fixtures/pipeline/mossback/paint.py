"""The materials of the test fixture mossback, layered from lib/brushes.py."""
import numpy as np

from lib import brushes as B


def pelt(ctx):
    y = ctx.P[..., 1]
    trunk = ctx.part.name.startswith(("belly", "ribs", "throat", "cranium"))
    along = (0, -1, 0.6) if trunk else (0, -1, 0.1)
    rgb = B.fur(ctx, "pelt", along, length=5, clump=6, depth=1.1)
    back = np.clip((y - 40) / 5, 0, 1) * (ctx.N[..., 1] > 0.2)                       # moss creeps down from the spine
    rgb = B.mix(rgb, B.hide(ctx, "moss", scale=3), B.patches(ctx, 4, 7) < back * 0.75)
    return B.mix(rgb, B.fur(ctx, "mane", along, 4), np.clip((12 - y) / 6, 0, 0.85))   # dark stockings


def mask(ctx):
    crack = (ctx.cells(5, 3)[1] < 0.25) & (B.patches(ctx, 7, 5) < 0.42)
    rgb = B.shade(ctx, "bone", (B.patches(ctx, 4, 2, 3) - 0.75) * 2.4 + B.rim(ctx) * 0.8)
    return B.mix(rgb, ctx.flat("bone", 0), crack)


def antler(ctx):
    return B.bone(ctx, "horn", length=5)


def bone(ctx):
    return B.bone(ctx, "bone", length=4)


def mane(ctx):
    return B.blades(ctx, B.fur(ctx, "mane", (0, -1, 0), 7, depth=1.5), "down", 0.6, width=4)


def moss(ctx):
    return B.holes(ctx, B.ragged(ctx, B.fur(ctx, "moss", (0, -1, 0), 3, clump=3, depth=1.6), "down", 0.75), 0.04, 2.5)


def shag(ctx):
    return B.blades(ctx, B.fur(ctx, "pelt", (0, -1, 0.5), 5, depth=1.3), "down", 0.8, width=3)


def ear(ctx):
    return B.mix(B.fur(ctx, "pelt", "x", 4), B.hide(ctx, "flesh"), (ctx.face == "north") & ~B.rim(ctx, 2.5))


def jaw(ctx):
    return B.hide(ctx, "flesh") if ctx.face == "up" else B.fur(ctx, "mane", "z", 4)


def leg(ctx):
    return B.fur(ctx, "mane", (0, -1, 0), 4)


def hoof(ctx):
    return B.shade(ctx, "hoof", B.strands(ctx, (0, -1, 0), 4) - 0.5 + (ctx.P[..., 1] < 1.0) * 0.8)


def dark(ctx):
    return ctx.flat("hoof", 0)


def eye(ctx):
    rgb = ctx.ramp("glow", np.where(B.rim(ctx), 0.4, 0.9))
    return rgb, np.concatenate([rgb, np.full(rgb.shape[:-1] + (1,), 255.0)], -1)


MATERIALS = {f.__name__: f for f in (pelt, mask, antler, bone, mane, moss, shag, ear, jaw, leg, hoof, dark, eye)}
