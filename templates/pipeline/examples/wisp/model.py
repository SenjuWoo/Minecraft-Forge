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
  instance: measure with the client run's perf probe and set BUDGET or CAP below only when the mob needs one.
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
"""
from lib.modeltools import Frame, Part
from lib.sdf import box, capsule, ellipsoid, mirror_x, smooth_union, superellipsoid  # noqa: F401  (box: a blob alternative)

CELL = 1.0
CELL_DETAIL = 0.5
CELL_LIMB = 0.75     # thin limbs: a 1 px grid turns a 3 px capsule into a square post
TPP = 2
TPP_DETAIL = 4

# Optional cube limits of this mob: a note above BUDGET, an error above CAP (None: no limit).
BUDGET, CAP = None, None
# Bones that must carry geometry (the validator fails when a build loses one).
MUST_HAVE = ["hips", "torso", "head", "thigh_l", "thigh_r", "shin_l", "shin_r", "arm_l", "arm_r", "tail_phys", "eyes_open"]
# Geometry bounds for culling, in blocks: (width, height, y offset of the centre).
VISIBLE_BOUNDS = (3, 3, 1.0)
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
    p = [
        Part("pelvis", "hips", "blob", "hide", superellipsoid((0, 10.5, 0), (4.2, 2.6, 2.8), 2.6)),
        Part("torso", "torso", "blob", "hide", smooth_union(0.6, superellipsoid((0, 16, 0), (4.4, 4.4, 2.9), 2.8),
                                                            ellipsoid((0, 19.5, 0), (5.0, 1.8, 2.6)))),
        Part("belly_plate", "torso", "blob", "plate", superellipsoid((0, 15.5, -2.4), (2.8, 3.0, 0.9), 3.0), cell=CELL_DETAIL, tpp=TPP_DETAIL),
        Part("head", "head", "blob", "hide", superellipsoid((0, 25, 0), (4.0, 3.8, 3.8), 3.2)),
        Part("snout", "head", "blob", "plate", superellipsoid((0, 23.1, -4.0), (1.8, 1.15, 1.0), 2.6), cell=CELL_DETAIL, tpp=TPP_DETAIL),
        # pixel-art plates: raw boxes just proud of the voxel surface, at a higher texel density, one per swap variant
        Part("eyes_open", "eyes_open", "box", "eyes_open", lo=(-3.0, 24.4, -4.30), hi=(3.0, 26.4, -4.10), tpp=8, hide=PLATE_BACK),
        Part("eyes_closed", "eyes_closed", "box", "eyes_closed", lo=(-3.0, 24.4, -4.33), hi=(3.0, 26.4, -4.13), tpp=8, hide=PLATE_BACK),
    ]
    # tail: two segments angled down then up, each in its own frame (world-aligned they were stair-steps)
    tail, f_tail = limb((0, 10.5, 2.5), (0, 9.5, 7.0), 1.5, 1.1, axis="+z")
    tip, f_tip = limb((0, 9.5, 7.0), (0, 10.5, 10.5), 1.1, 0.5, axis="+z")
    p += [Part("tail", "tail_phys", "blob", "hide", tail, frame=f_tail),
          Part("tail_tip", "tail_tip_phys", "blob", "plate", tip, cell=CELL_DETAIL, frame=f_tip)]
    # dorsal plates: crisp boxes laid along the spine like shingles, lower edge lifted (a rotation about x only)
    for i, y in enumerate((18.6, 16.0, 13.4)):
        z = 2.45 - 0.05 * i
        p.append(Part(f"dorsal_{i}", "torso", "box", "plate", lo=(-1.3, y, z), hi=(1.3, y + 2.6, z + 0.7), tpp=TPP_DETAIL,
                      frame=Frame((0, y + 2.6, z), (-16.0, 0, 0)), hide=("north",)))
    # legs in a slight crouch: knee forward, shin back, feet turned out a little; pivots at the rig's joints
    thigh, f_thigh = limb((-2.5, 11.2, 0.4), (-2.5, 6.0, -0.5), 1.9, 1.6)
    shin, f_shin = limb((-2.5, 6.2, -0.5), (-2.5, 1.2, 0.2), 1.6, 1.3)
    p += both("thigh", "thigh_L", "hide", thigh, frame=f_thigh)
    p += both("shin", "shin_L", "hide", shin, frame=f_shin, cell=CELL_LIMB)
    p += both("foot", "shin_L", "plate", kind="box", lo=(-3.9, 0.0, -2.6), hi=(-1.1, 1.4, 1.4), frame=Frame((-2.5, 0.7, 0), (0, 8, 0)))
    # arms hang slightly out from the body
    upper, f_upper = limb((-5.6, 19.0, 0), (-6.0, 14.6, 0), 1.5, 1.3)
    fore, f_fore = limb((-6.0, 14.8, 0), (-6.1, 10.8, -0.6), 1.3, 1.5)
    p += both("upper_arm", "arm_L", "hide", upper, frame=f_upper, cell=CELL_LIMB)
    p += both("forearm", "forearm_L", "hide", fore, frame=f_fore, cell=CELL_LIMB)
    ear, f_ear = limb((-3.0, 27.8, 0), (-3.6, 31.5, 0.3), 1.1, 0.5, axis="+y", squash=(1, 1, 0.6))
    p += both("ear", "ear_L_phys", "plate", ear, frame=f_ear, cell=CELL_DETAIL)
    return p
