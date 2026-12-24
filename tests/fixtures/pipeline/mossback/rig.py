"""The rig of the test fixture mossback: a heavy quadruped with a jaw, ears, a beard and a four-segment tail on springs."""

BONES = [
    ("root", None, (0, 0, 0)),
    ("body", "root", (0, 30, 8)),
    ("chest", "body", (0, 32, -2)),
    ("neck", "chest", (0, 36, -15)),
    ("head_look", "neck", (0, 36, -26)),
    ("head", "head_look", (0, 36, -26)),
    ("jaw", "head", (0, 29, -31)),
    ("ear_L_phys", "head", (-5, 38, -28)),
    ("beard_phys", "jaw", (0, 25, -36)),
    ("arm_L", "chest", (-8, 32, -11)),
    ("forearm_L", "arm_L", (-9.5, 19, -8)),
    ("hoof_L", "forearm_L", (-9.5, 5, -10)),
    ("thigh_L", "body", (-7, 31, 14)),
    ("shin_L", "thigh_L", (-9, 19, 10)),
    ("foot_L", "shin_L", (-9, 10, 18)),
    ("tail_1_phys", "body", (0, 33, 22)),
    ("tail_2_phys", "tail_1_phys", (0, 30.5, 27)),
    ("tail_3_phys", "tail_2_phys", (0, 25.5, 30)),
    ("tail_4_phys", "tail_3_phys", (0, 20, 31)),
]

LOOK = "head_look"
EXTRA_PROCEDURAL = {"head_look"}
SWAP_GROUPS = {}
LEGS = ["arm_l", "arm_r", "thigh_l", "thigh_r"]

SPRINGS = [
    ("ear_l_phys", 190.0, 12.0, (16, 0.0, 0.0), (-5.0, 0.0, 1.0), 3.0),
    ("ear_r_phys", 205.0, 12.5, (16, 0.0, 0.0), (5.0, 0.0, 1.0), 3.0),
    ("beard_phys", 110.0, 8.0, (18, 0.0, 0.0), (0.0, -4.0, 0.0), 2.5),
    ("tail_1_phys", 130.0, 12.0, (9, 0.0, 0.0), (0.0, -1.5, 3.0), 2.0),
    ("tail_2_phys", 115.0, 10.0, (12, 0.0, 0.0), (0.0, -2.5, 1.5), 2.2),
    ("tail_3_phys", 100.0, 9.0, (14, 0.0, 0.0), (0.0, -3.0, 0.5), 2.4),
    ("tail_4_phys", 90.0, 8.0, (16, 0.0, 0.0), (0.0, -7.0, 0.0), 2.6),
]
FOLLOWS = []

# The haunches lie against the ribs and slide over them when the back bends.
POSE_JOINTS = [("thigh_l", "chest"), ("thigh_r", "chest")]
