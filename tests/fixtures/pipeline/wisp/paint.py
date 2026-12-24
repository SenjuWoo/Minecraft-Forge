"""The materials of this mob. Each function paints one cube face: it gets a lib.painter.Ctx (rest positions P,
smooth normals N, ambient occlusion, baked light, the part, the face) and returns rgb (h, w, 3), or
(rgb, glow) where glow is (h, w, 4): its alpha marks emissive texels for the glowmask.

Work in 3D, not in UV space: a stripe is `P[..., 1] > 14`, a spot is a distance to a point, a marking on the
left side is `P[..., 0] < 0`. Features then land in the right place on every face of every cube, whatever the
voxel layout does. Colours come from palette.json ramps through ctx.ramp(); this creature's palette is strict, so its
shading stays in hard bands (a choice, not a rule).

Detail is paint, not cubes (a two-texel feature as geometry costs cubes and still reads worse):
- Relief and wear are whole ramp steps: `ctx.ramp(name, shift=...)` with -1 on `ctx.cavity()` (creases, pockets)
  and +1 on `ctx.edge_wear()` (exposed edges). With "strict": true every colour must stay on the palette;
  `ctx.ramp(name, smooth=True)` with "strict": false is the painted or realistic look.
- Trims and panel lines: `ctx.bands(axis, period, width, offset)`; on an oriented part use space="local" so a
  ring follows the limb instead of stair-stepping across it.
- Scales, plates, cobbles, cracks: `ctx.cells(scale)` -> (cell id, distance to the border); groove where the border
  distance is under half a texel or so, vary the tone per id sparingly.
- Emblems, runes, buttons, eyes, teeth: `ctx.stamp(rows, center, normal, size)` -> one mask per character. Stamp a
  feature when it must read as a crisp shape at any distance; at size = one texel (1 / tpp) it maps 1:1 on a flat
  aligned face, two texels survive curved voxel surfaces. A stamp costs no cubes; a raw `box` plate (the eyes) is
  only worth a cube when the feature swaps (expressions) or needs its own texel density.
- P and N are model space on every part, oriented ones included; ctx.positions("local") is the part's own frame.
"""
import numpy as np

# Forehead marking: a small chevron with a dark outline (".": empty). The first column lands on the model's +X side.
CREST = [
    "...OO...",
    "..OXXO..",
    ".OXOOXO.",
    "OXO..OXO",
    "XO....OX",
]


def hide(ctx):
    """Body: banded shading, cell scales on the back and crown, painted creases, a stamped crest on the forehead."""
    P, N = ctx.P, ctx.N
    ids, border = ctx.cells(2.4, seed=7)
    back = (N[..., 2] > 0.2) | ((N[..., 1] > 0.6) & (P[..., 1] > 27.5))   # dorsal side and the top of the crown
    groove = back & (border < 0.3)
    tone = back & (ids % 7 == 0)                                  # an occasional darker scale
    shift = groove * -1 + tone * -1 + ctx.cavity() * -1
    rgb = ctx.ramp("hide", thresholds=(0.34, 0.52, 0.70), shift=shift)
    marks = ctx.stamp(CREST, center=(0.0, 27.4, -3.5), normal=(0, 0.25, -1), size=0.5)
    rgb[marks["O"]] = ctx.ramps["hide"][0]
    rgb[marks["X"]] = ctx.ramps["plate"][1]
    return rgb


def plate(ctx):
    """Harder, lighter material (snout, belly plate, ears, feet, tail tip, dorsal plates): panel lines on the belly,
    a light trim along the dorsal plates' lifted edge, rings on the tail tip, worn edges one step lighter, a
    one-texel specular chip."""
    shift = ctx.edge_wear(radius=1.4, amount=0.7, seed=2) * 1 - ctx.cavity(1.2) * 1
    name = ctx.part.name
    if name == "belly_plate":
        shift = shift - ctx.bands("y", period=1.5, width=0.25, offset=14.1) * 1      # horizontal panel lines
    if name.startswith("dorsal"):
        lower = ctx.part.lo[1]                     # part lo/hi are local to its frame
        shift = shift + ctx.bands("y", width=0.5, offset=lower, space="local") * 1      # trim along the lifted edge
    if name == "tail_tip":
        shift = shift - ctx.bands("z", period=1.6, width=0.5, offset=7.6, space="local") * 1   # rings around the tip
    rgb = ctx.ramp("plate", thresholds=(0.38, 0.62), shift=shift)
    rgb[ctx.specular(1.2, chips=None)] = ctx.ramps["plate"][-1]   # hard plate edge; skin and wet parts keep the default chips
    return rgb


def eyes_open(ctx):
    """Pixel-art plate painted by position: two eyes with a glowing pupil; the rest of the plate is transparent."""
    x, y = ctx.P[..., 0], ctx.P[..., 1]
    rgba = np.zeros(ctx.P.shape[:2] + (4,), np.float32)
    glow = np.zeros_like(rgba)
    for cx in (-1.75, 1.75):
        white = (np.abs(x - cx) < 0.95) & (np.abs(y - 25.4) < 0.75)
        pupil = (np.abs(x - cx) < 0.4) & (np.abs(y - 25.4) < 0.55)
        rgba[white] = (*ctx.ramps["eye"][1], 255)
        rgba[pupil] = (*ctx.ramps["eye"][0], 255)
        glow[pupil] = (*ctx.ramps["eye"][2], 255)
    return rgba, glow


def eyes_closed(ctx):
    x, y = ctx.P[..., 0], ctx.P[..., 1]
    rgba = np.zeros(ctx.P.shape[:2] + (4,), np.float32)
    for cx in (-1.75, 1.75):
        lid = (np.abs(x - cx) < 0.95) & (np.abs(y - 25.2) < 0.2)
        rgba[lid] = (*ctx.ramps["hide"][0], 255)
    return rgba


MATERIALS = {"hide": hide, "plate": plate, "eyes_open": eyes_open, "eyes_closed": eyes_closed}
