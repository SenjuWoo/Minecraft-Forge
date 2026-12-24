"""A small winged creature made of meshes: the test mob of lib/mesh.py (tests only, never shipped)."""
BONES = [
    ("root", None, (0, 0, 0)),
    ("body", "root", (0, 12, 0)),
    ("neck", "body", (0, 14, -6)),
    ("head_look", "neck", (0, 20, -10)),
    ("head", "head_look", (0, 20, -10)),
    ("jaw", "head", (0, 19, -11)),
    ("tail_1", "body", (0, 12, 7)),
    ("tail_2_phys", "tail_1", (0, 11, 13)),
    ("tail_3_phys", "tail_2_phys", (0, 9.5, 19)),
    ("wing_L", "body", (-3, 15.5, -2), (0, 0, 12)),
    ("wing_tip_L", "wing_L", (-13, 18, -1)),
    ("leg_front_L", "body", (-3, 10, -4)),
    ("shin_front_L", "leg_front_L", (-4, 5.5, -3.5)),
    ("leg_back_L", "body", (-3, 10.5, 4.5)),
    ("shin_back_L", "leg_back_L", (-4, 5.5, 5.5)),
]
LOOK = "head_look"
EXTRA_PROCEDURAL = {"head_look"}
SWAP_GROUPS = {}
LEGS = ["leg_front_l", "leg_front_r", "leg_back_l", "leg_back_r"]
SPRINGS = [
    ("tail_2_phys", 120.0, 9.0, (16, 0.0, 0.0), (0.0, -0.8, 3.0), 2.0),
    ("tail_3_phys", 110.0, 8.0, (18, 0.0, 0.0), (0.0, -0.6, 4.0), 2.0),
]
FOLLOWS = []
# the thighs start inside the trunk, where the neck and the tail start too
POSE_JOINTS = [(f"leg_{end}_{side}", other) for end, other in (("front", "neck"), ("back", "tail_1")) for side in "lr"]
