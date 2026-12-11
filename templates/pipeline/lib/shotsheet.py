"""Contact sheets of the last client run: `build_assets.py shots [RECEIPT]`.

Reads the newest client receipt (build/mcforge/verification-client.json, else verification.json) and writes, next
to its screenshots, sheets/<scene>.png per scene prefix (the first word of devshots_<scene>_<what>.png): a labelled
grid of the full frames, plus sheets/<scene>_crop.png with the middle of each frame at 2x, where the subject is
framed, so poses and paint can be judged at a glance. Reading one sheet per scene replaces opening dozens of single
screenshots.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import paths

CELL = 320


def _receipt(args) -> tuple[Path, dict]:
    rest = getattr(args, "rest", []) or []
    candidates = [Path(rest[0])] if rest else [paths.PROJECT / "build/mcforge/verification-client.json",
                                               paths.PROJECT / "build/mcforge/verification.json"]
    for path in candidates:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if (data.get("client") or {}).get("screenshots"):
                return path, data
    return None, None


def _grid(images, labels, crop: bool):
    from PIL import Image, ImageDraw
    cols = min(4, len(images))
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGB", (cols * CELL, rows * (CELL * 9 // 16 + 16)), (24, 24, 32))
    draw = ImageDraw.Draw(sheet)
    h = CELL * 9 // 16
    for i, (im, label) in enumerate(zip(images, labels)):
        if crop:
            w0, h0 = im.size
            im = im.crop((w0 // 4, h0 // 4, w0 * 3 // 4, h0 * 3 // 4))
        im = im.convert("RGB")
        im.thumbnail((CELL, h))
        x, y = (i % cols) * CELL, (i // cols) * (h + 16)
        sheet.paste(im, (x + (CELL - im.width) // 2, y + 16))
        draw.text((x + 4, y + 2), label, fill=(220, 220, 220))
    return sheet


def run(args) -> int:
    from PIL import Image
    path, data = _receipt(args)
    if data is None:
        print("shots: no client receipt with screenshots (run minecraft-forge verify PROJECT --client first)")
        return 1
    shots = [paths.PROJECT / s for s in data["client"]["screenshots"]]
    groups: dict = {}
    for shot in shots:
        stem = shot.stem.removeprefix("devshots_")
        groups.setdefault(stem.split("_", 1)[0], []).append(shot)
    out = shots[0].parent.parent / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    for scene, files in groups.items():
        images = [Image.open(f) for f in files]
        labels = [f.stem.removeprefix("devshots_") for f in files]
        _grid(images, labels, False).save(out / f"{scene}.png")
        _grid(images, labels, True).save(out / f"{scene}_crop.png")
        print(f"  {scene}: {len(files)} shot(s)")
    print(f"shots: {len(groups)} scene sheet(s) in {out}")
    return 0
