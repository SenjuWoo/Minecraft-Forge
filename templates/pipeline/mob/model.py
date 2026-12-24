"""The geometry of this mob. Edit this file; lib/modeltools.py removes buried faces, keeps faces from sharing a plane and
writes the GeckoLib geometry.

Coordinates are Blockbench pixels (y up, front -Z, +X the model's own right side); 16 px is one block at renderer
scale 1. Every part belongs to one bone of mob/rig.py and one material of mob/paint.py.

The design decides the construction. lib/boxes.py (turned boxes, tubes of plates, cut-out planes), lib/sdf.py (implicit shapes
cut into boxes) and lib/mesh.py (surfaces of quads with smooth or hard edges) are an inventory (`build_assets.py helpers`), not a list to choose a body from; a shape they do not make is a function
you write here. If a render shows how the model was put together before it shows the creature, and the brief did not ask for that
look, build that part another way.

- Prove silhouette, orientation and scale with flat colours, in a client once, then refine.
- Start each limb inside the part it hangs on, so a bend opens no gap (`build_assets.py jointcheck` measures it).
- Parts that swap (expressions, props) sit on separate bones at the same place, listed in SWAP_GROUPS of mob/rig.py.
- A bone with a rest rotation needs local=True on its parts.

The two boxes below only make the pipeline run. They are not a start for the design: delete them.
"""
from lib import boxes, mesh, sdf  # noqa: F401
from lib.modeltools import Frame, Part  # noqa: F401

# Bones that must carry geometry (the validator fails when a build loses one).
MUST_HAVE = ["body", "head"]
# Geometry bounds for culling, in blocks: (width, height, y offset of the centre).
VISIBLE_BOUNDS = (2, 2, 0.6)
# A face plate shows its front only.
PLATE_BACK = ("south", "east", "west", "up", "down")


def parts() -> list[Part]:
    """Two stand-in boxes, so the pipeline and the client run end to end. Replace them."""
    return (boxes.box("body", "body", "base", (0, 6.5, 0), (8, 13, 6))
            + boxes.box("head", "head", "base", (0, 16, 0), (7, 7, 7)))
