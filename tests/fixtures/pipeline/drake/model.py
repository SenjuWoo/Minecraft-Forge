"""Every maker of lib/mesh.py on one creature, beside two boxes and one voxel blob."""
import math

from lib import boxes, mesh, sdf
from lib.modeltools import Frame, Part

MUST_HAVE = ["body", "neck", "head", "jaw", "tail_1", "tail_2_phys", "tail_3_phys", "wing_l", "wing_r", "shin_back_l"]
VISIBLE_BOUNDS = (4, 3, 1)


def both(part):
    """A left part and its mirror."""
    bone = part.bone[:-2] + "_r" if part.bone.endswith("_l") else part.bone
    right = {**vars(part), "name": part.name[:-2] + "_r", "bone": bone, "shape": part.shape and sdf.mirror_x(part.shape),
             "mesh": part.mesh and part.mesh.mirror_x(), "frame": part.frame and part.frame.mirror()}
    return [part, Part(**right)]


def parts():
    out = []
    # one skin over chest, belly and hips
    trunk = sdf.smooth_union(2.5, sdf.ellipsoid((0, 12.5, -3.5), (4.6, 4.8, 5.0)), sdf.ellipsoid((0, 11.5, 1.5), (4.0, 3.9, 5.0)),
                             sdf.ellipsoid((0, 12, 5), (4.0, 4.0, 4.2)))
    out.append(Part("trunk", "body", "mesh", "hide", shape=trunk, cell=1.1, tpp=3))
    out.append(Part("neck", "neck", "mesh", "hide", tpp=3,
                    mesh=mesh.tube([(0, 13, -5), (0, 16, -8.5), (0, 20, -10.5)], [3.4, 2.6, 2.3], 12, steps=3)))
    skull = sdf.smooth_union(1.4, sdf.ellipsoid((0, 21, -11.5), (2.9, 2.7, 3.1)), sdf.capsule((0, 20.3, -13), (0, 19.9, -17), 1.9, 1.25),
                             *(sdf.ellipsoid((s * 1.7, 22.4, -12.6), (0.9, 0.7, 1.5)) for s in (-1, 1)))
    skull = sdf.subtract(skull, sdf.box((-4, 16, -20), (4, 19.2, -12)))              # a cut edge: the mouth line
    out.append(Part("skull", "head", "mesh", "hide", shape=skull, cell=0.7, tpp=4))
    lower = sdf.intersect(sdf.capsule((0, 19.4, -11.5), (0, 19.2, -16.6), 1.7, 1.0), sdf.box((-4, 15, -20), (4, 19.05, -9)))
    out.append(Part("jaw", "jaw", "mesh", "hide", shape=lower, cell=0.7, tpp=4))
    horn = mesh.tube([(-1.6, 23, -10), (-2.6, 25, -8.5), (-3.4, 26, -5.5), (-3.2, 28, -3.5)], [1.0, 0.85, 0.5, 0], 8, steps=3,
                     around=lambda s, a: 1 + 0.12 * (((s * 9) % 1) < 0.5))
    out += both(Part("horn_l", "head", "mesh", "horn", mesh=horn, tpp=4))
    for side, x in (("l", -2.2), ("r", 2.2)):
        out += boxes.box(f"eye_{side}", "head", "eye", (x, 21.6, -13.6), (0.9, 0.9, 1.2), tpp=4)
    # the tail: three rounded segments, each starting inside the one before
    out.append(Part("tail_1", "tail_1", "mesh", "hide", tpp=3,
                    mesh=mesh.tube([(0, 12, 6), (0, 11.6, 10), (0, 11, 13)], [2.9, 2.2, 1.8], 10, steps=2)))
    out.append(Part("tail_2", "tail_2_phys", "mesh", "hide", tpp=3,
                    mesh=mesh.tube([(0, 11, 13), (0, 10.2, 16), (0, 9.5, 19)], [1.75, 1.45, 1.15], 10, steps=2)))
    out.append(Part("tail_3", "tail_3_phys", "mesh", "hide", tpp=3,
                    mesh=mesh.tube([(0, 9.5, 19), (0, 9, 23), (0, 9.6, 27)], [1.1, 0.7, 0], 10, steps=2)))
    out.append(Part("fin", "tail_3_phys", "mesh", "skin", tpp=3, mesh=mesh.sheet(
        [[(0, 9 + 4 * (1 - abs(c - 2) / 3), 23 + c) for c in range(5)], [(0, 9, 23 + c) for c in range(5)]], thick=0.3)))
    # crest: turned profiles
    for i, (y, z) in enumerate(((17.0, -3), (16.0, 0.5), (15.6, 4))):
        out.append(Part(f"crest_{i}", "body", "mesh", "horn", tpp=4,
                        mesh=mesh.lathe([(1.0, -1.2), (0.9, 0), (0.45, 1.2), (0, 2.4)], 8, (0, y, z), squash=(0.5, 1.0))))
    # wings: a membrane one layer thick between tapering fingers, on a bone with a rest rotation. Its front (the side whose
    # light both sides show) looks up: this grid would face down, so it is flipped
    arm = mesh.tube([(-2.5, 15.5, -2), (-8, 18.6, -2.2), (-13, 18, -1)], [1.1, 0.75, 0.6], 8, steps=3)
    out += both(Part("wing_arm_l", "wing_l", "mesh", "hide", mesh=arm, tpp=3, local=True))
    inner = [[(-3 - 10 * c / 6, 15.5 + 2.5 * c / 6 + 1.6 * math.sin(math.pi * c / 6) - 0.9 * math.sin(math.pi * r / 4), -1.8 + r * 2.4)
              for c in range(7)] for r in range(5)]
    out += both(Part("wing_skin_l", "wing_l", "mesh", "skin", mesh=mesh.sheet(inner).flipped(), tpp=3, local=True))
    outer = [[(-13 - 11 * c / 5, 18 - 3.2 * (c / 5) ** 2 - 0.7 * math.sin(math.pi * r / 4), -1.1 + r * 2.35 * (1 - c / 6.5) + c * 0.7)
              for c in range(6)] for r in range(5)]
    out += both(Part("wing_tip_skin_l", "wing_tip_l", "mesh", "skin", mesh=mesh.sheet(outer).flipped(), tpp=3, local=True))
    out += both(Part("wing_finger_l", "wing_tip_l", "mesh", "hide", tpp=3, local=True,
                     mesh=mesh.tube([(-13, 18, -1), (-19, 17, 0.6), (-24.5, 14.6, 2.6)], [0.65, 0.4, 0], 6, steps=2)))
    # legs: implicit thighs, a part in its own frame, a smoothed cage for the paws
    for end, z, knee in (("front", -4, -3.5), ("back", 4.5, 5.5)):
        thigh = sdf.capsule((-3.2, 10, z), (-4, 5.6, knee), 2.3, 1.35)
        out += both(Part(f"thigh_{end}_l", f"leg_{end}_l", "mesh", "hide", shape=thigh, cell=0.9, tpp=3))
        f = Frame.along((-4, 5.6, knee), (-4.1, 1, z - 0.4), "-y")
        shin = sdf.capsule((-4, 5.6, knee), f.local((-4.1, 1, z - 0.4)), 1.35, 0.9)
        out += both(Part(f"shin_{end}_l", f"shin_{end}_l", "mesh", "hide", shape=shin, cell=0.8, tpp=3, frame=f))
        cage = mesh.Mesh([(x, y, w) for x in (-5.9, -2.3) for y in (0, 2.4) for w in (z - 3.2, z + 1.2)],
                         [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        out += both(Part(f"paw_{end}_l", f"shin_{end}_l", "mesh", "hide", mesh=cage.subdivided(2), tpp=3))
    out.append(Part("pack", "body", "blob", "cloth", shape=sdf.box((-2.5, 15.5, 0.5), (2.5, 18.5, 3.0)), cell=1.0, tpp=2))
    return out
