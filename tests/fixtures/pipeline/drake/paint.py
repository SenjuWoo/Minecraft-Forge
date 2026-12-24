"""Materials for the mesh test mob."""
import numpy as np

from lib import brushes as B


def hide(ctx):
    cell, border = ctx.cells(1.5, seed=3)
    rgb = B.shade(ctx, "hide", 0.5 * (B.patches(ctx, 5) - 0.5) + 0.06 * ((cell % 5) - 2) - 0.35 * (border < 0.16))
    belly = (np.clip(-ctx.N[..., 1] * 1.6 - 0.25, 0, 1) * (ctx.P[..., 1] > 3))[..., None]
    return rgb * (1 - belly) + ctx.ramp("belly", smooth=True) * belly


def skin(ctx):
    return B.shade(ctx, "skin", 0.6 * (B.patches(ctx, 4) - 0.5))


def horn(ctx):
    return ctx.ramp("horn", smooth=True, shift=ctx.edge_wear(radius=0.6) * 0.6)


def eye(ctx):
    rgb = ctx.flat("eye")
    glow = np.zeros(rgb.shape[:2] + (4,), np.float32)
    glow[..., :3], glow[..., 3] = rgb, 255
    return rgb, glow


def cloth(ctx):
    return B.shade(ctx, "cloth", 0.3 * (B.patches(ctx, 3) - 0.5))


MATERIALS = {"hide": hide, "skin": skin, "horn": horn, "eye": eye, "cloth": cloth}
