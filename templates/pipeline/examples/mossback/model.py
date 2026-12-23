"""The geometry of the worked beast, one method per part: lofts for the trunk and muscles, boxes for hooves and the bone
mask, horns for the antlers and spines, a chain for the tail, cards for mane and moss, panels for the ears.

Read it for how the methods combine, not for a look to repeat: the next design picks its own mix (lib/boxes.py).
"""
from lib.boxes import box, card, chain, curve, fringe, horn, limb, loft, mirror, panel, tufts
from lib.modeltools import Part

BUDGET, CAP = None, None
MUST_HAVE = ["body", "chest", "neck", "head", "jaw", "arm_l", "arm_r", "thigh_l", "thigh_r"]
VISIBLE_BOUNDS = (5, 5, 2)
PLATE_BACK = ("south", "east", "west", "up", "down")


def trunk():
    p = loft("belly", "body", "pelt", [(0, 31, 24), (0, 32, 21), (0, 32, 14), (0, 31, 6), (0, 32, -2)],
             [(6, 7), (13, 14), (17, 18), (17, 19), (19, 22)], sides=12, caps=(True, False))
    p += loft("ribs", "chest", "pelt", [(0, 31.5, 0), (0, 33.5, -6), (0, 34, -13), (0, 33, -18), (0, 32, -21)],
              [(18, 21), (22, 27), (21, 26), (15, 19), (8, 11)], sides=12, caps=(False, True))
    p += loft("throat", "neck", "pelt", [(0, 36, -14), (0, 36.5, -20), (0, 35.5, -27)], [(15, 20), (12.5, 16), (9.5, 11)], sides=10)
    body = list(p)
    # moss hangs from the upper back, a mane from the neck, a shaggy coat from the lower flanks
    p += tufts("moss", "moss", body, lambda at: 7 if at[1] > 40 else 5, (0, -1, 0.25), lift=12,
               where=lambda at, n: n[1] > 0.45 and at[2] > -15)
    p += tufts("mane", "mane", [q for q in body if q.name.startswith("throat")], 11, (0, -1, 0.3), lift=17,
               where=lambda at, n: n[1] > -0.8)
    p += tufts("shag", "shag", [q for q in body if q.name.startswith(("belly", "ribs"))], 5, (0, -1, 0.5), lift=14,
               where=lambda at, n: n[1] < 0)
    return p


def skull():
    p = loft("cranium", "head", "pelt", [(0, 36, -24.5), (0, 35.5, -28), (0, 33.5, -33), (0, 31, -37)],
             [(8, 9), (11, 11), (9.5, 9), (6, 6)], sides=8, square=3)
    # the mask: one long plate down the nose, cheek plates turned against it, a brow over each eye
    p += limb("nose", "head", "mask", (0, 37.5, -31), (0, 28.5, -43.5), 5.6, 4.2, end=(4.6, 3.6))
    p += box("forehead", "head", "mask", (0, 39.6, -29.2), (7.6, 2.6, 6.0), (-24, 0, 0))
    left = box("cheek_l", "head", "mask", (-3.7, 31.3, -36.0), (1.6, 4.4, 7.6), (-36, -11, 4))
    left += box("brow_l", "head", "mask", (-4.5, 37.6, -32.0), (3.2, 1.5, 5.6), (-24, -18, 16))
    left += box("eye_l", "head", "eye", (-5.1, 35.5, -31.6), (1.2, 1.9, 2.5), (-24, -14, 0), round=0)
    left += box("nostril_l", "head", "dark", (-1.6, 29.6, -43.9), (1.1, 1.6, 0.8), (-36, 0, 0), round=0)
    left += horn("fang_l", "head", "bone", [(-2.1, 27.6, -41.6), (-2.6, 25.0, -42.2), (-2.4, 22.8, -41.4)], 1.5, 0.6, segments=3)
    left += panel("ear_l", "ear_l_phys", "ear",
                  [(-5, 38, -28), (-9, 40.4, -27), (-14.5, 38.6, -25), (-10, 35.8, -26.4), (-5.4, 35.6, -27.6)])
    p += limb("jaw", "jaw", "jaw", (0, 29.2, -31), (0, 25.6, -41), 5.0, 2.6, end=(3.8, 2.0))
    left += horn("tooth_l", "jaw", "bone", [(-1.9, 26.2, -40.0), (-2.4, 28.4, -41.0)], 1.0, 0.5, segments=1)
    p += card("beard", "beard_phys", "mane", (0, 22.8, -36.2), (5, 9, 0), (14, 0, 0), pivot=(0, 27.3, -36.2))
    p += card("beard_side", "beard_phys", "mane", (0, 23.3, -35.4), (0, 8, 6), (10, 0, 0), pivot=(0, 27.3, -36.2))
    return p + left + mirror(left)


def antlers():
    beam = [(-3.6, 40, -28), (-9, 44, -26), (-16, 47, -26), (-21, 53, -29), (-22, 61, -33)]
    tines = [((-9, 44, -26), (-10, 49, -34), 2.0), ((-15.5, 47, -26), (-16, 56, -23), 2.2),
             ((-20, 51.5, -28), (-27, 57, -26), 1.8), ((-21.6, 55.5, -30.4), (-18, 61, -37), 1.6)]
    p = horn("beam_l", "head", "antler", beam, 3.6, 1.0, segments=9, sides=6)
    for i, (at, tip, thick) in enumerate(tines):
        middle = ((at[0] + tip[0]) / 2, (at[1] + tip[1]) / 2 - 1.2, (at[2] + tip[2]) / 2)
        p += horn(f"tine{i}_l", "head", "antler", [at, middle, tip], thick, 0.6, segments=4)
    p += fringe("lichen_l", "head", "moss", (-10, 44.0, -26), (-19, 49.5, -27.4), 5, lean=4, out=(0, 0, 1))
    return p + mirror(p)


def legs():
    p = loft("shoulder_l", "arm_l", "pelt", [(-5.5, 41, -9), (-7.6, 37, -10.5), (-9, 31.5, -11.5), (-9.8, 25, -10), (-9.6, 19.5, -8)],
             [(3, 5), (7, 11), (9.5, 14), (8, 11), (6, 7)], sides=10)
    p += loft("forearm_l", "forearm_l", "pelt", [(-9.6, 21, -8), (-9.6, 17, -8.4), (-9.5, 11, -9.6), (-9.5, 8, -10)],
              [(6, 7), (6.6, 7.4), (4.6, 5), (4.4, 4.6)], sides=8)
    p += box("knee_l", "forearm_l", "mask", (-9.6, 17.8, -11.6), (4.6, 5.6, 1.6), (8, 0, 0))
    p += limb("cannon_l", "forearm_l", "leg", (-9.5, 10, -9.8), (-9.5, 4.6, -10), 4.0, 4.2)
    p += fringe("feather_l", "forearm_l", "mane", (-11.8, 9, -7.7), (-7.2, 9, -7.7), 6, lean=14, out=(0, 0, 1))
    for tag, x, yaw in (("a", -10.9, 8), ("b", -8.1, -8)):
        p += box(f"hoof_{tag}_l", "hoof_l", "hoof", (x, 2.3, -11), (2.7, 4.6, 5.6), (0, yaw, 0))
    p += loft("haunch_l", "thigh_l", "pelt", [(-4, 40, 16), (-5.8, 36.5, 15.5), (-7.6, 31, 14.5), (-8.8, 24.5, 12.5), (-9, 18.6, 10.4)],
              [(3, 6), (7, 12), (9.5, 16), (8.6, 13), (6, 8)], sides=10)
    p += loft("shin_l", "shin_l", "pelt", [(-9, 20.6, 9.6), (-9, 16.6, 12.4), (-9, 11, 17.4)], [(6, 7), (6, 7), (4, 4.4)], sides=8)
    p += limb("hock_l", "foot_l", "leg", (-9, 11, 17.6), (-9, 4.4, 15), 3.9, 4.4)
    p += fringe("spur_l", "foot_l", "mane", (-11.2, 10, 19.6), (-6.8, 10, 19.6), 6, lean=10, out=(0, 0, 1))
    for tag, x, yaw in (("a", -10.4, 8), ("b", -7.6, -8)):
        p += box(f"toe_{tag}_l", "foot_l", "hoof", (x, 2.2, 13.6), (2.7, 4.4, 5.4), (0, yaw, 0))
    return p + mirror(p)


def coat():
    p = []
    p += fringe("ruff", "chest", "mane", (-5, 26, -19.5), (5, 26, -19.5), 8, lean=8, rows=2, out=(0, 0, -1))
    spines = ((-13, 47, 7, -4), (-7, 47.5, 10, 1), (-1, 46, 9, 4), (5, 41, 7.5, 5), (11, 41, 6, 6), (17, 39, 4.5, 6))
    for i, (z, y, size, lean) in enumerate(spines):
        p += horn(f"spine{i}", "chest" if z < 0 else "body", "bone",
                  [(0, y - 2, z), (0, y + size * 0.55, z + lean * 0.3), (0, y + size, z + lean)], 2.8 - 0.2 * i, 0.8, segments=3)
    line = curve([(0, 33, 22), (0, 30.5, 27), (0, 25.5, 30), (0, 20, 31), (0, 14.5, 31.5)], 4)
    p += chain("tail", ["tail_1_phys", "tail_2_phys", "tail_3_phys", "tail_4_phys"], "pelt", line, (4.4, 2.0))
    p += card("tuft", "tail_4_phys", "mane", (0, 11.5, 31.2), (6, 12, 0), (4, 0, 0))
    p += card("tuft_side", "tail_4_phys", "mane", (0, 11.5, 31.2), (0, 12, 6), (4, 0, 0))
    return p


def parts() -> list[Part]:
    return trunk() + skull() + antlers() + legs() + coat()
