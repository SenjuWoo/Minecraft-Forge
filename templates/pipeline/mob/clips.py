"""The animation clips of this mob. Each @clip function returns a pose for time t: offsets (degrees, pixels,
scale) that GeckoLib adds to the rest pose. lib/animtools.py samples, grounds, reduces and exports them.

Sign conventions of a biped rig built the usual way (check them once with `build_assets.py anim sheet` when you change the rig):
  thigh forward +rotX, knee bend (shin back) -rotX, torso bend forward -rotX, head up +rotX,
  turn to the model's left +rotY, arm_r outward +rotZ, arm_l outward -rotZ,
  arm forward/up +rotX, elbow flex (forearm toward the front) +rotX; a negative forearm rotX bends the elbow backward.
  Measured with lib.render Model.bone_matrix on this rig; a sign error on arms is the most common clip mistake, so
  probe the hand position once (or look at `anim sheet`) before writing many clips.

How the creature moves is part of its design. Two facts of the machinery: the contact frame is a tick the server knows (events), the
rest of the timing is free; bones on springs (mob/rig.py SPRINGS) are not keyed here.
"""
from lib.animtools import R, S, T, add, back_out, clip, ease_in, ease_out, keyed, osc, sides, smooth_pulse  # noqa: F401

# Pose rules `anim --validate` checks on the posed rig (lib/animtools.py semantic_problems), for example
#   REACH = {"attack": [("contact", "forearm_r", (0, -7, 0), "torso")]}   the striking hand is in front at contact
#   JOINT_RANGES = {"forearm_l": (0, 150), "forearm_r": (0, 150)}         elbows only bend forward
REACH = {}
JOINT_RANGES = {}

# Stand-ins with the five names the kit's entity plays: idle, walk, attack (with a contact event), hurt, death. Neither the
# set nor the melee swing is part of your design: rename, drop or add clips and change <Mob>Entity.java with them. It reads
# gen/<Mob>Clips.java, so a clip that is gone stops the build with `cannot find symbol`.


@clip("idle", 4.0, ground="all")
def _idle(t):
    return R("body", 1.5 * osc(t, 4.0))


@clip("walk", 1.0, ground="all", events={"step_l": [0.25], "step_r": [0.75]})
def _walk(t):
    return add(R("body", 4, 0, 4 * osc(t, 1.0)), R("head", -3))


@clip("attack", 0.7, loop=False, ground=None, events={"contact": [0.3]}, group="action")
def _attack(t):
    k = (back_out((t - 0.15) / 0.15) if t > 0.15 else 0.0) * (1 - ease_out((t - 0.4) / 0.3) if t > 0.4 else 1.0)
    return R("body", -14 * k)


@clip("hurt", 0.4, loop=False, ground=None, group="action")
def _hurt(t):
    return R("body", 10 * smooth_pulse(t, 0.0, 0.4, 0.3))


@clip("death", 1.5, loop="hold_on_last_frame", ground="all", group="base")
def _death(t):
    return R("root", 0, 0, 88 * ease_in(min(1.0, t / 0.9)))
