"""The geometry of this mob. Edit this file; lib/modeltools.py removes buried faces, keeps faces from sharing a plane and
writes the GeckoLib geometry.

Coordinates are Blockbench pixels (y up, front -Z, +X the model's own right side); 16 px is one block at renderer
scale 1. Every part belongs to one bone of mob/rig.py and one material of mob/paint.py.

Choose the method per part, from the part and the brief (the table at the top of lib/boxes.py, `guide modelling`):
smooth surfaces with loft and horn, hard-edged forms with box, limb and shell, fur, cloth and membranes with card, fringe,
tufts and panel, a deliberately voxel-sculpted look with lib/sdf.py shapes in Part(kind="blob"). There is no house style
and no target count: whatever serves the design is right, and a helper that is missing is a function you add here.

- Block out the whole silhouette first with flat colours and prove orientation and scale in a client, then refine: a wrong
  proportion found after painting costs the painting.
- Start each limb inside the part it hangs on, so a bend opens no gap (`build_assets.py jointcheck` measures it).
- Parts that swap (expressions, props) sit on separate bones at the same place, listed in SWAP_GROUPS of mob/rig.py.
- A bone with a rest rotation needs local=True on its parts.

This is a blockout skeleton, not a design: build the mob from the brief and the owner's references. Worked creatures to read
for API usage: `pipeline PROJECT --mob NAME --example mossback` (lofts, horns, cards) or `--example wisp` (voxel sculpt).
"""
from lib.boxes import blade, box, card, chain, curve, fringe, horn, limb, loft, mirror, panel, shell, tufts  # noqa: F401
from lib.modeltools import Frame, Part, surface_plates  # noqa: F401

# Bones that must carry geometry (the validator fails when a build loses one).
MUST_HAVE = ["body", "head"]
# Geometry bounds for culling, in blocks: (width, height, y offset of the centre).
VISIBLE_BOUNDS = (2, 2, 0.6)
# A face plate shows its front only.
PLATE_BACK = ("south", "east", "west", "up", "down")


def parts() -> list[Part]:
    """Blockout placeholders sized like a one-block mob, so the pipeline and the client run end to end. Replace them
    with the design's silhouette."""
    return (loft("body", "body", "base", [(0, 0, 0), (0, 5, 0), (0, 10, 0), (0, 13, 0)], [(5, 4), (8, 6), (7, 6), (4, 4)])
            + box("head", "head", "base", (0, 16, 0), (7, 7, 7)))
