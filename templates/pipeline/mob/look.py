"""Views and the look checklist of this mob (lib/sheets.py renders and gates them).

Write the checklist from the brief before modelling: one row per feature the owner asked for, in the owner's
words, each mapped to the view that shows it. A feature without a row gets forgotten; a row without a current
view is a claim nobody can check. Add close-ups (large scale, a centre point) for small features.

yaw 0 shows the front, 180 the back, 90 the model's left side; pitch tilts the camera down; scale is screen
pixels per model pixel; center is (x, y) in model pixels on screen; hide/show name bones (swap variants).
"""

VIEWS = [
    {"name": "front", "yaw": 0, "pitch": 6, "scale": 12.0, "center": (0, 10)},
    {"name": "front34", "yaw": 35, "pitch": 10, "scale": 12.0, "center": (0, 10)},
    {"name": "side", "yaw": 90, "pitch": 6, "scale": 12.0, "center": (0, 10)},
    {"name": "back", "yaw": 180, "pitch": 6, "scale": 12.0, "center": (0, 10)},
    {"name": "night", "yaw": 35, "pitch": 10, "scale": 12.0, "center": (0, 10), "light": 0.25},
]

# id: (what to look for, in the owner's words, [views that show it]). One row per feature of the brief.
CHECKLIST = {
    "silhouette": ("reads as the brief's creature at a glance from the side and three-quarter views", ["side", "front34"]),
}
