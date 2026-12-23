"""Look-dev sheets and the look gate: mob/look.py lists the views to render and a checklist that maps every
feature the brief asks for to the view that shows it. `sheets` renders them under game lighting to
media/look/; `sheets --validate` fails when a checklist row names a view that is missing or older than the
model, so "it is built" always comes with a current picture someone can look at.

Look at the sheets yourself before the client run: most proportion, colour and placement problems show here in
seconds. The client run stays the proof.
"""
from __future__ import annotations

import json

from . import animtools, modeltools, paths
from .render import Model, frame, render, sheet

OUT = paths.MEDIA / "look"


def references() -> list:
    """Reference crops to compare against: mob/look.py REFERENCES, else pipeline.json "references". Each entry is
    {"view": NAME, "ref": PATH, "box": [x0, y0, x1, y1]} (box optional); PATH is relative to the pipeline folder or the
    folder above it."""
    from mob import look as L
    return list(getattr(L, "REFERENCES", None) or paths.CONFIG.get("references", []))


def _ref_path(ref: str):
    for base in (paths.PIPE, paths.PIPE.parent):
        if (base / ref).is_file():
            return base / ref
    return None


def compare(view: str, render_img, ref: dict):
    """Reference crop left, render right, same height: media/look/compare_<view>.png."""
    from PIL import Image
    src = _ref_path(ref["ref"])
    image = Image.open(src).convert("RGB")
    if ref.get("box"):
        image = image.crop(tuple(int(v) for v in ref["box"]))
    rendered = Image.fromarray(render_img).convert("RGB")
    h = rendered.height
    image = image.resize((max(1, round(image.width * h / image.height)), h), Image.LANCZOS)
    out = Image.new("RGB", (image.width + 8 + rendered.width, h), (24, 24, 28))
    out.paste(image, (0, 0))
    out.paste(rendered, (image.width + 8, 0))
    out.save(OUT / f"compare_{view}.png")


def run(args) -> int:
    from mob import look as L
    OUT.mkdir(parents=True, exist_ok=True)
    glow = paths.TEX / f"{paths.MOB}_glowmask.png"
    m = Model(paths.GEO / f"{paths.MOB}.geo.json", paths.TEX / f"{paths.MOB}.png", glow if glow.exists() else None)
    base_hidden = animtools.default_hidden()
    images, labels = [], []
    for v in L.VIEWS:
        hidden = (base_hidden | set(v.get("hide", ()))) - set(v.get("show", ()))
        size = v.get("size", (400, 440))
        scale, center = v.get("scale"), v.get("center")
        if scale is None:                                    # no scale: the whole model fills the view, whatever its size
            scale, fitted = frame(m, v.get("yaw", 0), v.get("pitch", 8), size, hidden=hidden, margin=0.06)
            center = center or fitted
        img = render(m, v.get("yaw", 0), v.get("pitch", 8), scale, size=size,
                     hidden=hidden, light=v.get("light", 1.0), center=center)
        from PIL import Image
        Image.fromarray(img).save(OUT / f"{v['name']}.png")
        images.append(img)
        labels.append(v["name"])
    sheet(images, labels, cols=min(4, len(images))).save(OUT / "sheet.png")
    known = paths.BUILD / "look_views.json"                  # pictures of views that no longer exist would pass for current ones
    for name in json.loads(known.read_text(encoding="utf-8")) if known.is_file() else []:
        if name not in labels:
            (OUT / f"{name}.png").unlink(missing_ok=True)
    paths.write_json(known, labels)
    if any((paths.MEDIA / "anim").glob("*_contact.png")):    # clip sheets, once made, stay as current as the look sheet
        animtools.contact_sheets()
    by_view = dict(zip(labels, images))
    compared = 0
    for ref in references():
        if ref.get("view") in by_view and _ref_path(ref.get("ref", "")):
            compare(ref["view"], by_view[ref["view"]], ref)
            compared += 1
        else:
            print(f"sheets: reference {ref.get('ref')!r} for view {ref.get('view')!r} skipped (no such view or file)")
    if compared:
        print(f"sheets: {compared} reference compare sheet(s) (compare_<view>.png): review those, not renders alone")
    rows = ["# Look checklist", "", "| Id | What to look for | Views |", "|---|---|---|"]
    rows += [f"| [{key}] | {what} | {', '.join(views)} |" for key, (what, views) in L.CHECKLIST.items()]
    paths.write_text(OUT / "CHECKLIST.md", "\n".join(rows) + "\n")
    print(f"sheets: {len(images)} views in {OUT}, checklist of {len(L.CHECKLIST)} rows")
    return 0


def validate(args) -> int:
    from mob import look as L
    errs = []
    built = (paths.GEO / f"{modeltools.geo_name()}.geo.json").stat().st_mtime
    names = {v["name"] for v in L.VIEWS}
    for key, (what, views) in L.CHECKLIST.items():
        if not views:
            errs.append(f"[{key}] names no view")
        for view in views:
            file = OUT / f"{view}.png"
            if view not in names:
                errs.append(f"[{key}] view {view} is not in VIEWS")
            elif not file.exists():
                errs.append(f"[{key}] view {view}.png does not exist")
            elif file.stat().st_mtime < built - 1:
                errs.append(f"[{key}] view {view}.png is older than the model")
    for ref in references():
        view, file = ref.get("view"), OUT / f"compare_{ref.get('view')}.png"
        if view not in names:
            errs.append(f"reference {ref.get('ref')!r}: view {view!r} is not in VIEWS")
        elif not _ref_path(ref.get("ref", "")):
            errs.append(f"reference {ref.get('ref')!r} does not exist (relative to the pipeline folder or its parent)")
        elif not file.exists() or file.stat().st_mtime < built - 1:
            errs.append(f"compare_{view}.png is missing or older than the model (rerun sheets)")
    for e in errs:
        print("LOOK ERROR:", e)
    print(f"look validate: {len(errs)} error(s)")
    return 1 if errs else 0
