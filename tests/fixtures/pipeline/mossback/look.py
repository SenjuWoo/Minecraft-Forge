"""Views and the look checklist of the test fixture mossback (lib/sheets.py renders and gates them)."""

VIEWS = [
    {"name": "front34", "yaw": 35, "pitch": 12, "size": (560, 560)},
    {"name": "side", "yaw": 90, "pitch": 6, "size": (640, 560)},
    {"name": "front", "yaw": 0, "pitch": 6, "size": (560, 560)},
    {"name": "back34", "yaw": 215, "pitch": 16, "size": (560, 560)},
    {"name": "face", "yaw": 28, "pitch": 6, "scale": 15.0, "center": (17, 37), "size": (560, 560)},
]

CHECKLIST = {
    "silhouette": ("a heavy beast: high shoulders, low head, wide branching antlers", ["side", "front34"]),
    "face": ("a cracked bone mask over the muzzle, lit eyes under the brow, two fangs", ["front", "face"]),
    "growth": ("moss hangs in torn sheets from the back, bone spines break through it", ["back34", "side"]),
    "coat": ("a mane and beard in pointed locks, dark lower legs, split hooves", ["front34", "side"]),
}

ASYMMETRIC: set = set()
