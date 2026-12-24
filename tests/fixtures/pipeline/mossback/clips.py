"""The clips of the test fixture mossback: a grazing idle, a four-beat walk, an antler toss, a flinch and a collapse.

Signs on this rig: leg or neck forward and up is +rotX, a lower leg folds back with -rotX, turn to the model's left is
+rotY. The ears, beard and tail are springs: no clip keys them.
"""
import math

from lib.animtools import R, T, add, back_out, clip, ease_in, ease_in_out, ease_out, osc, smooth_pulse

REACH = {"attack": [("contact", "head", (0, 6, -8), "chest")]}
JOINT_RANGES = {}


def head(x=0.0, y=0.0, z=0.0, jaw=0.0):
    """The whole neck and head: the neck carries most of a move, the head finishes it."""
    return add(R("neck", x * 0.6, y * 0.5, z * 0.4), R("head", x * 0.4, y * 0.5, z * 0.6), R("jaw", -jaw))


@clip("idle", 6.0)
def _idle(t):
    breath, graze = osc(t, 3.0), smooth_pulse(t, 1.2, 4.6, 0.3)
    chew = graze * max(0.0, math.sin(2 * math.pi * t * 2.0))
    return add(R("body", 0.4 * breath), R("chest", -0.8 * breath), head(1.5 * breath - 24 * graze, 9 * osc(t, 6.0, 0.1), 0, 9 * chew),
               R("arm_l", 2), R("thigh_r", -2))


WALK = 1.4
# lateral sequence: left hind, left fore, right hind, right fore, a quarter cycle apart
PHASE = {"thigh_l": 0.0, "arm_l": 0.25, "thigh_r": 0.5, "arm_r": 0.75}


@clip("walk", WALK, events={"step_l": [WALK * 0.25], "step_r": [WALK * 0.75]})
def _walk(t):
    p = []
    for bone, phase in PHASE.items():
        q = (t / WALK + phase) % 1.0
        # 65 % of the cycle on the ground sliding back at an even speed, 35 % swinging forward
        swing = 1 - 2 * q / 0.65 if q < 0.65 else -1 + 2 * ease_in_out((q - 0.65) / 0.35)
        lift = math.sin(math.pi * (q - 0.65) / 0.35) if q > 0.65 else 0.0
        side = bone[-1]
        if bone.startswith("arm"):
            p += [R(bone, 17 * swing + 10 * lift), R(f"forearm_{side}", -44 * lift), R(f"hoof_{side}", -14 * lift - 17 * swing * (lift == 0) * 0.4)]
        else:
            p += [R(bone, 17 * swing + 12 * lift), R(f"shin_{side}", -34 * lift), R(f"foot_{side}", 26 * lift)]
    a = t / WALK
    p += [R("body", 1.2 * osc(a, 0.5, 0.1), 2.5 * osc(a, 1.0), 2.0 * osc(a, 1.0, 0.25)), R("chest", 0, -4 * osc(a, 1.0), -2.4 * osc(a, 1.0, 0.25)),
          head(-4 + 4 * osc(a, 0.5, 0.35), 3 * osc(a, 1.0, 0.1))]
    return add(*p)


@clip("attack", 1.1, loop=False, events={"contact": [0.55]}, group="action")
def _attack(t):
    """Drops the antlers, then tosses them up through the target; contact at 0.55 s."""
    wind = ease_out(t / 0.4) if t < 0.4 else 1 - ease_in((t - 0.4) / 0.1)
    toss = back_out((t - 0.42) / 0.16) if t > 0.42 else 0.0
    toss *= 1 - ease_in_out((t - 0.72) / 0.38) if t > 0.72 else 1.0
    return add(head(-46 * wind + 38 * toss, 0, 10 * toss, 14 * toss), R("chest", -9 * wind + 11 * toss), R("body", -3 * wind + 3 * toss),
               T("body", 0, -1.5 * wind, 3.0 * wind - 6.0 * toss))


@clip("hurt", 0.45, loop=False, ground=None, group="action")
def _hurt(t):
    k = smooth_pulse(t, 0.0, 0.45, 0.25)
    return add(head(16 * k, 12 * k, -8 * k, 16 * k), R("chest", 4 * k, 5 * k, 3 * k), T("body", 0, -0.8 * k, 1.5 * k))


@clip("death", 2.0, loop="hold_on_last_frame", ground="all", group="base")
def _death(t):
    """The front legs buckle, then the body rolls onto its side."""
    k = ease_in_out(t / 0.7)
    roll = ease_in((t - 0.6) / 0.8) if t > 0.6 else 0.0
    settle = smooth_pulse(t, 1.4, 1.9, 0.3)
    p = [R("root", 0, 0, 84 * min(1.0, roll) - 3 * settle), R("body", -12 * k * (1 - min(1.0, roll))), head(-16 * k, 0, 14 * roll, 14 * roll)]
    for side in "lr":
        p += [R(f"arm_{side}", -30 * k + 20 * roll), R(f"forearm_{side}", -70 * k + 45 * roll),
              R(f"thigh_{side}", 14 * k), R(f"shin_{side}", -26 * k)]
    return add(*p)
