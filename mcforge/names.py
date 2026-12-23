"""Choice lists the command parser needs, as plain literals.

The parser used to import the content, asset and palette modules just to read these three lists: about 40 ms of
every start, `--help` and `capabilities` included. The modules own the real values; `tests/test_contract.py` fails
when a list here drifts from its owner.
"""

STYLES = ("auto", "stone", "wood", "gem", "metal", "organic", "arcane")
CONTENT_KINDS = ("block", "item", "food", "sword", "pickaxe", "axe", "shovel", "hoe", "toolset", "armor", "mob", "furniture")
PALETTES = ("stone", "wood", "gem", "metal", "organic", "arcane", "ruby", "gold", "bone", "flesh", "leather")

# Worked creatures `pipeline --example NAME` writes (templates/pipeline/examples/NAME).
EXAMPLES = ("mossback", "wisp")
DEFAULT_EXAMPLE = "mossback"
