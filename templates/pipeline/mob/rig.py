"""The rig of this mob: bone tree, procedural bones, swap groups and springs. Edit this file; lib/rigtools.py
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

This is a blockout skeleton, not a design: build the mob from the brief and the owner's references.
"""

# (name, parent, pivot[, rest rotation (rx, ry, rz) in Blockbench degrees])
# A rest rotation turns the bone's cubes about its pivot, so parts authored axis-aligned in that bone come out tilted
# as one piece. Mark those parts `local=True` in mob/model.py.
# Blockout: a body and a head. Replace with the bone tree the design needs (limbs, tail, ears, props, swap variants).
BONES = [
    ("root", None, (0, 0, 0)),
    ("body", "root", (0, 6, 0)),
    ("head_look", "body", (0, 12, 0)),
    ("head", "head_look", (0, 12, 0)),
]

# Model pixels in one block, when the model is not drawn at 16. gen/<Mob>Rig.java then gives MODEL_* and REACH_* in real
# blocks; SCALE in <Mob>Renderer.java is 16 / this, and modelBox in the entity stays as the kit wrote it. Rerun `all` after a change.
#   PX_PER_BLOCK = 24

# The bone the head look is added to (pitch and yaw from the entity), never keyed.
LOOK = "head_look"
EXTRA_PROCEDURAL = {"head_look"}
# Expressions, props: {"eyes": ["eyes_open", "eyes_closed"]}; code shows one member at a time.
SWAP_GROUPS = {}
# Leg bones (their children count too): grounded clips put the lowest point of these at y = 0. Empty: clips ground
# on the whole model (ground="all").
LEGS = []

# bone: stiffness k, damping c, clamps (rotation deg, position px, scale fraction), mass offset r from the hinge
# (left-side value, mirrored for _r), default gain. Paired parts get slightly different k so they never move in
# lockstep. Tune gains from the client trace (build_assets.py springs), not here: spring_gains.json overrides.
# The position clamp moves the part at its hinge, so it opens the joint by up to that many px: 0 for anything hinged
# (tail, ear, hair, strap), above 0 only for soft parts sunk in their host. The scale clamp is a fraction of r's length,
# not px (0.1-0.2 reads as squash; 12 would let the part grow thirteen times its length). r points from the hinge to the
# centre of the part's cubes. `build_assets.py jointcheck` (run by `all`) measures all three.
#   ("ear_l_phys", 190.0, 12.0, (16, 0.0, 0.0), (0.0, 3.0, 0.0), 3.0),
# An optional 7th element makes the part hang under gravity whatever its parent does (a chain on a lowered head, a
# pendant while the body rolls): (weight about x, weight about z, min deg, max deg); the spring swings on top. A chain
# strung between two points takes x only, with its pivot on the line through both ends.
#   ("charm_phys", 160.0, 10.0, (20, 0.0, 0.0), (0.0, -2.0, 0.0), 2.0, (1.0, 1.0, -60.0, 60.0)),
SPRINGS = []

# Cloth lying on a sprung part (a strap over a swinging pouch): (bone, source a, source b, weight). The bone copies
# weight x the mean of both sources' motion (name the same source twice for one); it is procedural, and with one
# source shares that source's parent and pivot. Weight 1 rides along exactly, 0 stays at rest.
#   ("strap_l_phys", "pouch_l_phys", "pouch_l_phys", 0.75),
FOLLOWS = []

# `build_assets.py posecheck` (run by `all`): cubes of one body group buried in another group on sampled clip frames.
# Groups are the subtrees under POSE_TRUNK (default: the root bones and their children); trunk-to-limb contacts are
# joints. Add pairs that touch by design here, and contacts a clip means with the most buried cubes it may reach.
#   POSE_TRUNK = {"root", "body", "chest"}
#   POSE_JOINTS = [("leg_l", "leg_r")]
#   POSE_CONTACTS = {("sit", "arm_l", "leg_l"): (4, "the hand rests on the knee")}

# `build_assets.py jointcheck` (run by `all`): a part that touches the part it hangs on at rest and leaves it in a clip or
# at a spring's clamp. Name what may leave its host (a floating crown, a head that comes off in one clip):
#   JOINT_FREE = {"crown", ("death", "head")}
#   JOINT_GAP = 0.5                                         # px a joint may open

# `build_assets.py covercheck` (run by `all`): parts that must stay under the cloth over them, at rest and with the
# springs above them at their clamp extremes (followers written as SpringBones.follow writes them). Each row names the
# covered cubes and the covering cubes by regex on their part (blob) or material name.
#   COVERS = [{"under": r"^belly_mark", "over": r"^(apron|sash)"}]

