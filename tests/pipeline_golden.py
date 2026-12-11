"""The asset-pipeline example mob as of toolkit 1.8.0 (mob/model.py, mob/paint.py, mob/rig.py, palette.json) and the
hashes of what it built then. tests/test_pipeline_look.py rebuilds it with the current lib: parts that do not use
the oriented-part or paint-helper API must keep producing the same geometry, face map and texture."""

# sha256 of build outputs for mob "critter" made by the 1.8.0 template (numpy 2.5, Pillow 13): the geo and faces
# JSON bytes, and the decoded RGBA bytes of the textures (PNG bytes depend on the zlib build).
HASHES = {
    "geo": "a6a32c7d1dbad59c6d8542f8ac29964fe05d1284f1db4ed23f03e16c93adcc89",
    "faces": "6a8d1510ab6e935538905d5fed859f60a2e7fc9d7bf6243d7c2f36aba0b27ac2",
    # 1.15.0: AO samples the smooth surface and specular highlights break into chips (geometry and UVs unchanged)
    "texture_rgba": "215242a9b959f2772023735fb8572cbb89826cd7cfe3667a16fb68faf9a37c09",
    "glowmask_rgba": "1a71cf9aaa882b65eab6d2ecf69dad7d66e633ac18e3e170c7a79338a09abe3a",
}

MODEL = r'''"""The geometry of this mob as implicit shapes and hand-placed boxes. Edit this file; lib/modeltools.py voxelises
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
- Budget: about 1,500 cubes renders comfortably with several instances; treat 2,600 as the point to stop adding.
- Overlapping parts on different bones (thigh into hip, arm into shoulder) hide the joint when it bends: let the
  child's shape start inside the parent's.
- Parts that swap (expressions, props) are separate blobs on separate bones at the same place; give each a small
  `stagger` so their coplanar faces differ.
"""
from lib.modeltools import Part
from lib.sdf import box, capsule, ellipsoid, mirror_x, smooth_union, superellipsoid

CELL = 1.0
CELL_DETAIL = 0.5
TPP = 2
TPP_DETAIL = 4

# Cube budget: a warning above BUDGET, an error above CAP.
BUDGET, CAP = 1500, 2600
# Bones that must carry geometry (the validator fails when a build loses one).
MUST_HAVE = ["hips", "torso", "head", "thigh_l", "thigh_r", "shin_l", "shin_r", "arm_l", "arm_r", "tail_phys", "eyes_open"]
# Geometry bounds for culling, in blocks: (width, height, y offset of the centre).
VISIBLE_BOUNDS = (3, 3, 1.0)
# A face plate shows its front only.
PLATE_BACK = ("south", "east", "west", "up", "down")


def both(name, bone, material, shape, **kw):
    """One part per side from a left-side (negative x) shape."""
    return [Part(f"{name}_l", bone.replace("_L", "_l"), "blob", material, shape, **kw),
            Part(f"{name}_r", bone.replace("_L", "_r"), "blob", material, mirror_x(shape), **kw)]


def parts() -> list[Part]:
    p = [
        Part("pelvis", "hips", "blob", "hide", superellipsoid((0, 10.5, 0), (4.2, 2.6, 2.8), 2.6)),
        Part("torso", "torso", "blob", "hide", smooth_union(0.6, superellipsoid((0, 16, 0), (4.4, 4.4, 2.9), 2.8),
                                                            ellipsoid((0, 19.5, 0), (5.0, 1.8, 2.6)))),
        Part("belly_plate", "torso", "blob", "plate", superellipsoid((0, 15.5, -2.4), (2.8, 3.0, 0.9), 3.0), cell=CELL_DETAIL, tpp=TPP_DETAIL),
        Part("head", "head", "blob", "hide", superellipsoid((0, 25, 0), (4.0, 3.8, 3.8), 3.2)),
        Part("snout", "head", "blob", "plate", superellipsoid((0, 23.6, -4.0), (1.8, 1.2, 1.0), 2.6), cell=CELL_DETAIL, tpp=TPP_DETAIL),
        Part("tail", "tail_phys", "blob", "hide", capsule((0, 10.5, 2.5), (0, 9.5, 7.0), 1.5, 1.1)),
        Part("tail_tip", "tail_tip_phys", "blob", "plate", capsule((0, 9.5, 7.0), (0, 10.5, 10.5), 1.1, 0.5), cell=CELL_DETAIL),
        # pixel-art plates: raw boxes just proud of the voxel surface, at a higher texel density, one per swap variant
        Part("eyes_open", "eyes_open", "box", "eyes_open", lo=(-3.0, 24.4, -4.30), hi=(3.0, 26.4, -4.10), tpp=8, hide=PLATE_BACK),
        Part("eyes_closed", "eyes_closed", "box", "eyes_closed", lo=(-3.0, 24.4, -4.33), hi=(3.0, 26.4, -4.13), tpp=8, hide=PLATE_BACK),
    ]
    p += both("thigh", "thigh_L", "hide", capsule((-2.5, 11.2, 0), (-2.5, 6.0, 0), 1.9, 1.6))
    p += both("shin", "shin_L", "hide", capsule((-2.5, 6.2, 0), (-2.5, 1.2, 0), 1.6, 1.3))
    p += both("foot", "shin_L", "plate", box((-3.9, 0.0, -2.6), (-1.1, 1.4, 1.4), 0.3))
    p += both("upper_arm", "arm_L", "hide", capsule((-5.6, 19.0, 0), (-5.6, 14.6, 0), 1.5, 1.3))
    p += both("forearm", "forearm_L", "hide", capsule((-5.6, 14.8, 0), (-5.6, 10.8, 0), 1.3, 1.5))
    p += both("ear", "ear_L_phys", "plate", capsule((-3.0, 27.8, 0), (-3.6, 31.5, 0.3), 1.1, 0.5, squash=(1, 1, 0.6)), cell=CELL_DETAIL)
    return p
'''

PAINT = r'''"""The materials of this mob. Each function paints one cube face: it gets a lib.painter.Ctx (rest positions P,
smooth normals N, ambient occlusion, baked light, the part, the face) and returns rgb (h, w, 3), or
(rgb, glow) where glow is (h, w, 4): its alpha marks emissive texels for the glowmask.

Work in 3D, not in UV space: a stripe is `P[..., 1] > 14`, a spot is a distance to a point, a marking on the
left side is `P[..., 0] < 0`. Features then land in the right place on every face of every cube, whatever the
voxel layout does. Colours come from palette.json ramps through ctx.ramp() so shading stays in hard bands.
"""
import numpy as np


def hide(ctx):
    """Body: banded shading, a darker belly-to-back gradient by height, sparse speckles."""
    rgb = ctx.ramp("hide", thresholds=(0.34, 0.52, 0.70))
    speck = (ctx.noise(1.0, seed=3) > 0.975) & (ctx.light > 0.45)
    rgb[speck] = ctx.ramps["hide"][1]
    return rgb


def plate(ctx):
    """Harder, lighter material (snout, belly plate, ears, feet) with a one-texel specular chip."""
    rgb = ctx.ramp("plate", thresholds=(0.38, 0.62))
    rgb[ctx.specular(1.2)] = ctx.ramps["plate"][-1]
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
'''

RIG = r'''"""The rig of this mob: bone tree, procedural bones, swap groups and springs. Edit this file; lib/rigtools.py
turns it into the skeleton, the manifest the validators read and gen/<Mob>Rig.java.

Conventions (Blockbench pixels, y up): front is -Z, +X is the model's own right side. `_l` bones sit at negative
x, `_r` at positive x. Entries whose name contains `_L` are written once for the left side and mirrored.

Rules that save iterations:
- Procedural bones (look, springs, blink, anything code writes every frame) end in `_phys` or are listed in
  EXTRA_PROCEDURAL. No clip may key them, and nothing else may write a keyed bone: one of the two silently wins.
- A sprung part hangs from its own `_phys` bone, a child of the keyed bone, with its pivot at the hinge.
- Bone scale is inherited by child bones. A part that must not squash with its parent hangs beside it, not under it.
  Chains driven by a solver (hoses, ropes) are sibling segment bones under one identity bone.
- Expressions, hands, props: one bone per variant under a common parent, listed in SWAP_GROUPS; code shows one.
"""

# (name, parent, pivot[, rest rotation (rx, ry, rz) in Blockbench degrees])
# A rest rotation turns the bone's cubes about its pivot, so parts authored axis-aligned in that bone come out tilted
# but crisp (a ring facing 45 degrees down, an angled plate). Mark those parts `local=True` in mob/model.py: they are
# authored in the bone's unrotated frame, so they stay out of ambient occlusion and the body union.
BONES = [
    ("root", None, (0, 0, 0)),
    ("hips", "root", (0, 11, 0)),
    ("thigh_L", "hips", (-2.5, 11, 0)),
    ("shin_L", "thigh_L", (-2.5, 6, 0)),
    ("tail", "hips", (0, 11, 3)),
    ("tail_phys", "tail", (0, 11, 3)),
    ("tail_tip_phys", "tail_phys", (0, 9.5, 7)),
    ("torso", "root", (0, 12, 0)),
    ("arm_L", "torso", (-5.5, 19, 0)),
    ("forearm_L", "arm_L", (-5.5, 14.5, 0)),
    ("head_look", "torso", (0, 21, 0)),
    ("head", "head_look", (0, 21, 0)),
    ("ear_L_phys", "head", (-3, 28, 0)),
    ("eyes_open", "head", (0, 25, -4)),
    ("eyes_closed", "head", (0, 25, -4)),
]

# The bone the head look is added to (pitch and yaw from the entity), never keyed.
LOOK = "head_look"
EXTRA_PROCEDURAL = {"head_look"}
SWAP_GROUPS = {"eyes": ["eyes_open", "eyes_closed"]}
# Leg bones (their children count too): grounded clips put the lowest point of these at y = 0.
LEGS = ["thigh_l", "thigh_r"]

# bone: stiffness k, damping c, clamps (rotation deg, position px, scale fraction), mass offset r from the hinge
# (left-side value, mirrored for _r), default gain. Paired parts get slightly different k so they never move in
# lockstep. Tune gains from the client trace (build_assets.py springs), not here: spring_gains.json overrides.
SPRINGS = [
    ("ear_l_phys", 190.0, 12.0, (16, 0.0, 0.0), (0.0, 3.0, 0.0), 3.0),
    ("ear_r_phys", 180.0, 12.0, (16, 0.0, 0.0), (0.0, 3.0, 0.0), 3.0),
    ("tail_phys", 110.0, 8.0, (22, 0.0, 0.06), (0.0, -1.0, 3.5), 3.0),
    ("tail_tip_phys", 90.0, 6.5, (26, 0.0, 0.0), (0.0, -0.5, 3.0), 3.0),
]
'''

PALETTE = r'''{
 "strict": true,
 "ramps": {
  "hide": ["#3B4A3A", "#566B4C", "#7C9562", "#A9BE7E"],
  "plate": ["#8A7A52", "#C2AE74", "#EADFA6"],
  "eye": ["#1B1420", "#F2F0E6", "#FFD35A"]
 }
}
'''
