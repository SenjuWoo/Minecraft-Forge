"""The materials of this mob. Each function paints one cube face: it gets a lib.painter.Ctx (rest positions P, smooth
normals N, ambient occlusion, baked light, the part, the face) and returns rgb (h, w, 3), RGBA (h, w, 4) for a cut-out, or
(rgb, glow) where glow is (h, w, 4): its alpha marks emissive texels for the glowmask.

Work in 3D, not in UV space: a stripe is `P[..., 1] > 14`, a spot is a distance to a point, a marking on the left side is
`P[..., 0] < 0`. Features then land in the right place on every face of every cube, whatever the layout does. On a tilted
part ctx.positions("local") is the part's own frame, for rings and stripes that follow the limb.

lib/brushes.py has ready surfaces to layer and retune (fur, hide, scales, metal, bone, bark, stone, cloth, membrane), cut-outs
for cards (ragged, blades, holes) and the fields they are built from. Ctx adds bands, cells, stamp, cavity, edge_wear and
specular. What the design needs and neither has is a function you write here.

Colours come from palette.json ramps (dark to light, any number of steps). "strict": false blends between the steps, a painted
look; "strict": true keeps every texel on an exact palette colour, for hard-edged pixel art. The brief and the references
decide which.

Order inside a material: base, grain and variation, highlights, then line features (straps, seams, trims) LAST: a highlight
painted after a strap hides it on the lit side only.
"""
from lib import brushes as B


def base(ctx):
    """Placeholder material: the baked light with a little variation, nothing else."""
    return B.shade(ctx, "base", B.patches(ctx, 6) - 0.5)


MATERIALS = {"base": base}
