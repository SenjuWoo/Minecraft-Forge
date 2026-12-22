"""The geometry of this mob as implicit shapes and hand-placed boxes. Edit this file; lib/modeltools.py voxelises
it, removes buried faces, keeps blobs from z-fighting and writes the GeckoLib geometry.

Coordinates are Blockbench pixels (y up, front -Z, +X the model's own right side); 16 px is one block at
renderer scale 1. Every part belongs to one bone of mob/rig.py and one material of mob/paint.py.

What worked across finished mobs:
- Block out the whole silhouette first (large cells, flat colours), prove orientation and scale in a client, then
  refine. A wrong proportion found after painting costs the painting.
- Cell size: 0.8-1.0 px on large forms reads as clean Minecraft steps; 0.5 px only where the detail lives (face,
  hands, small features). Finer than 0.5 looks noisy under vanilla face lighting and doubles the cube count.
- Texel density (tpp): 2 per pixel sits beside vanilla and 32x packs; 4 on the face and other detail areas; raw
  boxes for pixel-art plates (eyes, mouths) so they stay crisp.
- Cube count has no engine limit; frame time decides. Finished mobs of up to about 2,000 cubes held about 1 ms of CPU per
  instance. A one-off boss can carry more, a mob that spawns in herds wants less: measure with the client run's perf
  probe (`s.perf("eight", 8, 60)`) and set BUDGET or CAP below only when the mob needs one.
- Overlapping parts on different bones (thigh into hip, arm into shoulder) hide the joint when it bends: let the
  child's shape start inside the parent's.
- Parts that swap (expressions, props) are separate blobs on separate bones at the same place; give each a small
  `stagger` so their coplanar faces differ.

Oriented parts (frame=):
- Anything that sits at an angle to the world axes (a limb, horn, tail, ear, blade, wing, a tilted plate) gets a
  frame: `f = Frame.along(a, b, axis)` and author the shape straight along that local axis from a to f.local(b).
  It is voxelised in its own frame and GeckoLib turns its cubes, so the steps follow the limb: a tilted capsule
  costs what an upright one costs (often a third of the world-aligned cubes) and loses its stair-steps. Pick the
  axis nearest the direction ("-y" for legs and arms, "+y" for ears and horns, "+z" for tails).
- Frame coordinates are model coordinates turned about the pivot (f.local(pivot) == pivot), not offsets from it:
  author every framed shape, box and lo/hi where the part sits, near the pivot, converting model points with
  f.local(p); a shape centred on the origin lands far from its bone.
- Leave the body masses (torso, head, pelvis) unframed: they are upright, and the body union, AO and position rules
  in mob/paint.py are simplest in model space. Material rules still see model-space P and N on framed parts.
- A frame is static rest geometry inside its bone; animation turns the bone on top of it. Pivot frames at the joint
  the bone turns about. A bone with a rest rotation needs local=True on its framed parts.
- both() mirrors the frame with the shape. Two parts of different frames that touch flat-on fail `model --validate`
  (model-check cannot see that pair): move one by a fraction of a pixel or let one sink into the other.
- Detail that is two texels wide is paint, not cubes: trims, plates, scales and markings live in mob/paint.py.

This is a blockout skeleton, not a design: build the mob from the brief and the owner's references. A complete worked
example (a small biped) is written by `pipeline PROJECT --mob NAME --example`; read it for API usage, not for looks.
"""
from lib.modeltools import Frame, Part, surface_plates  # noqa: F401  (surface_plates: cloth or armour over a form)
from lib.sdf import box, capsule, ellipsoid, mirror_x, smooth_union, superellipsoid  # noqa: F401

CELL = 1.0
CELL_DETAIL = 0.5
CELL_LIMB = 0.75     # thin limbs: a 1 px grid turns a 3 px capsule into a square post
TPP = 2
TPP_DETAIL = 4

# Optional cube limits of this mob: a note above BUDGET, an error above CAP (None: no limit).
BUDGET, CAP = None, None
# Bones that must carry geometry (the validator fails when a build loses one).
MUST_HAVE = ["body", "head"]
# Geometry bounds for culling, in blocks: (width, height, y offset of the centre).
VISIBLE_BOUNDS = (2, 2, 0.6)
# A face plate shows its front only.
PLATE_BACK = ("south", "east", "west", "up", "down")


def both(name, bone, material, shape=None, frame=None, kind="blob", lo=(), hi=(), **kw):
    """One part per side from a left-side (negative x) shape or box; an oriented part's frame is mirrored with it."""
    other = frame.mirror() if frame is not None else None
    if kind == "box":
        return [Part(f"{name}_l", bone.replace("_L", "_l"), "box", material, lo=lo, hi=hi, frame=frame, **kw),
                Part(f"{name}_r", bone.replace("_L", "_r"), "box", material, lo=(-hi[0], lo[1], lo[2]), hi=(-lo[0], hi[1], hi[2]),
                     frame=other, **kw)]
    return [Part(f"{name}_l", bone.replace("_L", "_l"), "blob", material, shape, frame=frame, **kw),
            Part(f"{name}_r", bone.replace("_L", "_r"), "blob", material, mirror_x(shape), frame=other, **kw)]


def limb(a, b, ra, rb, axis="-y", **squash):
    """A tapered capsule from joint a to joint b, authored straight in its own frame: (shape, frame)."""
    f = Frame.along(a, b, axis)
    return capsule(a, f.local(b), ra, rb, **squash), f


def parts() -> list[Part]:
    """Blockout placeholders sized like a one-block mob, so the pipeline and the client run end to end. Replace them
    with the design's silhouette."""
    return [
        Part("body", "body", "blob", "base", superellipsoid((0, 6, 0), (4.0, 6.0, 3.0), 3.0)),
        Part("head", "head", "blob", "base", superellipsoid((0, 16, 0), (3.5, 3.5, 3.5), 3.0)),
    ]
