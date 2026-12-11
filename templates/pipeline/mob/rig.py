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

This is a blockout skeleton, not a design: build the mob from the brief and the owner's references. A complete worked
example (a small biped) is written by `pipeline PROJECT --mob NAME --example`; read it for API usage, not for looks.
"""

# (name, parent, pivot[, rest rotation (rx, ry, rz) in Blockbench degrees])
# A rest rotation turns the bone's cubes about its pivot, so parts authored axis-aligned in that bone come out tilted
# but crisp. Mark those parts `local=True` in mob/model.py.
# Blockout: a body and a head. Replace with the bone tree the design needs (limbs, tail, ears, props, swap variants).
BONES = [
    ("root", None, (0, 0, 0)),
    ("body", "root", (0, 6, 0)),
    ("head_look", "body", (0, 12, 0)),
    ("head", "head_look", (0, 12, 0)),
]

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
#   ("ear_l_phys", 190.0, 12.0, (16, 0.0, 0.0), (0.0, 3.0, 0.0), 3.0),
SPRINGS = []
