"""The materials of this mob. Each function paints one cube face: it gets a lib.painter.Ctx (rest positions P,
smooth normals N, ambient occlusion, baked light, the part, the face) and returns rgb (h, w, 3), or
(rgb, glow) where glow is (h, w, 4): its alpha marks emissive texels for the glowmask.

Work in 3D, not in UV space: a stripe is `P[..., 1] > 14`, a spot is a distance to a point, a marking on the
left side is `P[..., 0] < 0`. Features then land in the right place on every face of every cube, whatever the
voxel layout does. Colours come from palette.json ramps through ctx.ramp(): hard bands by default (the pixel-art and
cel look), ctx.ramp(name, smooth=True) with "strict": false in palette.json for a painted or realistic one. The brief
and the references decide the style; the notes below that say bands or ramp steps are for the banded look.

Detail is paint, not cubes (a two-texel feature as geometry costs cubes and still reads worse):
- Relief and wear are whole ramp steps: `ctx.ramp(name, shift=...)` with -1 on `ctx.cavity()` (creases, pockets)
  and +1 on `ctx.edge_wear()` (exposed edges). With "strict": true every colour must stay on the palette.
- Trims and panel lines: `ctx.bands(axis, period, width, offset)`; on an oriented part use space="local" so a
  ring follows the limb instead of stair-stepping across it.
- Scales, plates, cobbles, cracks: `ctx.cells(scale)` -> (cell id, distance to the border); groove where the border
  distance is under half a texel or so, vary the tone per id sparingly.
- Emblems, runes, buttons, eyes, teeth: `ctx.stamp(rows, center, normal, size)` -> one mask per character. Stamp a
  feature when it must read as a crisp shape at any distance; at size = one texel (1 / tpp) it maps 1:1 on a flat
  aligned face, two texels survive curved voxel surfaces. A stamp costs no cubes; a raw `box` plate (the eyes) is
  only worth a cube when the feature swaps (expressions) or needs its own texel density.
- P and N are model space on every part, oriented ones included; ctx.positions("local") is the part's own frame.

Order inside a material: base ramp -> cavity / hatching -> sheen and specular chips -> line decals (straps, seams,
trims, web lines) LAST. A highlight painted after a strap hides it on the lit side only; `texture --validate`
compares mirrored parts (NAME_l / NAME_r) and fails one-sided paint like that (deliberate asymmetry: mob/look.py
ASYMMETRIC).
"""


def base(ctx):
    """Placeholder material: banded shading from the baked light and cavities, nothing else."""
    return ctx.ramp("base", thresholds=(0.34, 0.52, 0.70), shift=ctx.cavity() * -1)


MATERIALS = {"base": base}
