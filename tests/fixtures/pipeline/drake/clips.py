"""The five clips the kit's entity plays, on the mesh test mob's rig."""
from lib.animtools import R, add, clip, ease_in, osc, smooth_pulse

REACH = {}
JOINT_RANGES = {}


def wings(up, tip=0.0):
    return add(R("wing_l", 0, 0, -up), R("wing_r", 0, 0, up), R("wing_tip_l", 0, 0, -tip), R("wing_tip_r", 0, 0, tip))


@clip("idle", 4.0, ground="legs")
def _idle(t):
    return add(R("neck", 2 * osc(t, 4.0)), R("tail_1", 0, 5 * osc(t, 4.0)), wings(4 * osc(t, 4.0), 5 * osc(t, 4.0)))


@clip("walk", 1.0, ground="legs", events={"step_l": [0.25], "step_r": [0.75]})
def _walk(t):
    s = osc(t, 1.0)
    return add(R("leg_front_l", 18 * s), R("leg_back_r", 18 * s), R("leg_front_r", -18 * s), R("leg_back_l", -18 * s),
               R("shin_front_l", -10 + 8 * s), R("shin_front_r", -10 - 8 * s), R("tail_1", 0, 8 * s), wings(3 * s))


@clip("attack", 0.7, loop=False, ground=None, events={"contact": [0.3]}, group="action")
def _attack(t):
    k = smooth_pulse(t, 0.05, 0.6, 0.2)
    return add(R("neck", -22 * k), R("head", 14 * k), R("jaw", -24 * k), wings(28 * k, 10 * k))


@clip("hurt", 0.4, loop=False, ground=None, group="action")
def _hurt(t):
    return R("body", 7 * smooth_pulse(t, 0.0, 0.4, 0.3))


@clip("death", 1.5, loop="hold_on_last_frame", ground="all", group="base")
def _death(t):
    return R("root", 0, 0, 80 * ease_in(min(1.0, t / 0.9)))
