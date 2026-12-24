"""1.20.0: models that are not stacks of voxels by default - lofts, horns, cards and paint brushes in the pipeline,
starter mobs with turned parts, guides that open by section. 1.21.0: no text that ties a form to a construction."""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock
import zipfile
from contextlib import redirect_stderr, redirect_stdout

from mcforge import __main__ as cli, kit, modelcheck, pipeline, shapes, sources
from mcforge.product import product_files
from mcforge.pixelart import blank, png_bytes, put, read_png
from mcforge.scaffold import init_project
from tests import pipeline_fixture
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class Guides(unittest.TestCase):
    def test_a_long_guide_opens_as_an_outline_and_prints_by_section(self):
        code, text, _ = run("guide", "testing")
        self.assertEqual(code, 0)
        self.assertLess(len(text.encode("utf-8")), 8_000)
        self.assertIn("guide testing --full", text)
        whole = (ROOT / "docs/TESTING.md").read_text(encoding="utf-8")
        self.assertEqual(run("guide", "testing", "--full")[1].strip(), whole.strip())
        names = cli.guide_view("testing")["sections"]
        word = max(re.findall(r"[a-z]{5,}", names[1].lower()), key=len)
        section = cli.guide_view("testing", [word])["text"]
        self.assertIn(f"## {names[1]}", section)
        self.assertLess(len(section), len(whole))

    def test_every_outline_is_short_and_loses_nothing(self):
        for topic in cli.GUIDES:
            view, text = cli.guide_view(topic), cli.guide_text(topic)
            if view["complete"]:
                self.assertEqual(view["text"], text)
                continue
            self.assertLess(len(view["text"].encode("utf-8")), 8_000, topic)
            intro, blocks = cli.guide_sections(text)
            joined = "\n".join([intro, *(block for _, block in blocks)])
            self.assertEqual(re.sub(r"\s+", " ", joined).strip(), re.sub(r"\s+", " ", text).strip(), topic)

    def test_find_an_unknown_section_and_json(self):
        code, out, _ = run("guide", "find", "loft", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["sections"][0]["guide"], "modelling")
        code, out, _ = run("guide", "modelling", "zebra-crossing", "--json")
        self.assertEqual(code, 2)
        self.assertIn("Helpers", json.loads(out)["error"])
        self.assertEqual(run("guide", "find", "--json")[0], 2)
        view = json.loads(run("guide", "testing", "--json")[1])
        self.assertEqual((view["topic"], view["complete"]), ("testing", False))

    def test_the_sections_a_guide_names_exist(self):
        text = cli.guide_text("modelling")
        named = re.search(r"`guide modelling SECTION`: (.+)\.", text)[1]
        for word in re.findall(r"`(\w+)`", named):
            self.assertTrue(cli.guide_view("modelling", [word])["text"].startswith("## "), word)
            self.assertIn(word, " ".join(cli.guide_view("modelling")["sections"]).casefold())

    def test_no_text_names_a_level_to_reach_or_a_single_style(self):
        banned = re.compile(r"bar to meet|budget to aim|measure the bar|the quality asked for|reads as clean|0\.5 px looks noisy|"
                            r"attacks to match|mods to match|keep .{0,30}under [\d,]+ cubes|~?2,000 cubes", re.I)
        files = [ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "skills").rglob("*.md"),
                 *(ROOT / "templates").rglob("*.py"), *(ROOT / "templates").rglob("*.md"), *(ROOT / "mcforge").glob("*.py")]
        self.assertGreater(len(files), 60)
        for path in files:
            self.assertIsNone(banned.search(path.read_text(encoding="utf-8")), path)

    def test_no_text_ties_a_body_part_to_a_construction_or_points_at_a_finished_creature(self):
        """1.20.0 cured one default (voxel steps) by naming another (lofts for torsos and limbs), and every mob came out slabby."""
        part = r"(?:torso|bell(?:y|ies)|skull|muscle|limb|neck|trunk|thigh|haunch|antler|claw|body|bodies)s?"
        how = r"(?:`?loft`?s?|`?horn\(|voxel sculpt|`blob`|superellipsoids?|`?sdf`?|trimmed plates)"
        steer = re.compile(rf"(?:build|make|model|sculpt)\w* (?:the |a |every )?{part}\b[^.\n]{{0,40}}\b(?:with|from|as|of) {how}|"
                           rf"\b{part}\b[^.|\n]{{0,40}}(?:\||:) *{how}|{how}[^.|\n]{{0,60}}: [^.\n]{{0,40}}\b{part}\b|"
                           r"(?:pick|choose) the (?:modelling )?method|method per (?:kind of )?part|--example|mossback|geometry has cubes only|"
                           r"geometry is cubes|meshes cannot|organic (?:parts|voxel)|enough for smooth", re.I)
        files = [ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "skills").rglob("*.md"),
                 *(ROOT / "templates/pipeline").rglob("*.py"), *(ROOT / "templates/pipeline").rglob("*.md"), *(ROOT / "mcforge").glob("*.py")]
        for path in files:
            found = steer.search(path.read_text(encoding="utf-8"))
            self.assertIsNone(found, f"{path}: {found and found[0]}")
        for old in ("Pick the modelling method per part", "build the body with `loft`", "torso, belly, muscle, skull | `loft(points)`",
                    "a smooth surface of trimmed plates around a line of rings: torso, limb", "Meshes are refused (GeckoLib geometry is cubes)"):
            self.assertIsNotNone(steer.search(old), old)
        # the kit's entity is a stand-in: the clip names it needs are the ones mob/clips.py lists as free to change
        entity = (ROOT / "templates/kit/geomob/Entity.java").read_text(encoding="utf-8")
        clips = (ROOT / "templates/pipeline/mob/clips.py").read_text(encoding="utf-8")
        played = {name.lower() for name in re.findall(r"Clips\.([A-Z]+)\b", entity)}
        listed = re.search(r"the kit's entity plays: ([^.]+)\.", clips)[1]
        self.assertEqual(played, set(re.findall(r"\w+", re.sub(r"\([^)]*\)", "", listed))))
        # the stand-in uses plain boxes, nothing with a look of its own
        skeleton = (ROOT / "templates/pipeline/mob/model.py").read_text(encoding="utf-8").split("def parts()")[1]
        self.assertEqual(set(re.findall(r"boxes\.(\w+)|sdf\.(\w+)", skeleton)), {("box", "")})


class Cards(Temp):
    def test_double_sided_planes_are_counted_and_one_face_shows_from_behind(self):
        def geo(faces):
            path = self.root / "card.geo.json"
            uv = {face: {"uv": [0, 0], "uv_size": [8, 8]} for face in faces}
            path.write_text(json.dumps({"format_version": "1.12.0", "minecraft:geometry": [{
                "description": {"identifier": "geometry.card", "texture_width": 8, "texture_height": 8},
                "bones": [{"name": "body", "pivot": [0, 0, 0], "cubes": [{"origin": [-4, 0, 0], "size": [8, 8, 0], "uv": uv}]}]}]}), encoding="utf-8")
            return path
        found = modelcheck.check_model(geo(["north", "south"]))
        self.assertEqual((found["status"], found["double_sided_planes"]), ("clean", 1))
        path = geo(["north"])
        self.assertNotIn("double_sided_planes", modelcheck.check_model(path))
        texture = self.root / "card.png"
        image = blank(8, 8)
        for y in range(8):
            for x in range(8):
                put(image, x, y, (200, 60, 40))
        texture.write_bytes(png_bytes(image))
        for view in ("front", "back"):
            code, out, err = run("preview", self.root, path, "--texture", texture, "--view", view, "--output", self.root / f"{view}.png", "--json")
            self.assertEqual(code, 0, out + err)
            self.assertGreater(json.loads(out)["measure"]["front_fill"], 0.9, view)
            rows = read_png((self.root / f"{view}.png").read_bytes())
            middle = rows[len(rows) // 2]
            self.assertGreater(middle[len(middle) // 8 * 4], 100, view)


class LibrarySearch(Temp):
    def test_a_name_only_a_library_holds_is_found_in_its_jar(self):
        jar = self.root / "home/caches/modules-2/files-2.1/maven.modrinth/geckolib/abc123/0f/geckolib-abc123.jar"
        jar.parent.mkdir(parents=True)
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("lib/Controller.class", b"\xca\xfe setAnimationSpeedHandler")
            archive.writestr("lib/Other.class", b"\xca\xfe")
            for i in range(30):
                archive.writestr(f"lib/A{i}.class", b"\xca\xfe lib/cache/GeoBone")
            archive.writestr("lib/cache/GeoBone.class", b"\xca\xfe lib/cache/GeoBone")
        (self.root / "build.gradle").write_text('implementation "maven.modrinth:geckolib:abc123"\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"GRADLE_USER_HOME": str(self.root / "home")}):
            found = sources.library_classes(self.root, "setAnimationSpeedHandler")
            self.assertEqual([row["class"] for row in found["library_classes"]], ["lib.Controller"])
            self.assertTrue(found["next"].startswith("javap -p -cp ") and found["next"].endswith("lib.Controller"))
            self.assertEqual(sources.library_classes(self.root, "nothingLikeIt")["library_classes"], [])
            for query in ("GeoBone", "lib.cache.GeoBone"):     # the class itself, not the first class that uses it
                self.assertTrue(sources.library_classes(self.root, query)["next"].endswith(" lib.cache.GeoBone"), query)
        with mock.patch.dict(os.environ, {"GRADLE_USER_HOME": str(self.root / "empty")}):
            self.assertIn("build once", sources.library_classes(self.root, "x")["note"])
        with mock.patch.dict(os.environ, {"MCFORGE_GRADLE_HOME": str(self.root / "home"), "GRADLE_USER_HOME": str(self.root / "empty")}):
            self.assertEqual(len(sources.library_classes(self.root, "setAnimationSpeedHandler")["library_classes"]), 1)
        (self.root / "build.gradle").write_text("", encoding="utf-8")
        self.assertIn("names no Modrinth library", sources.library_classes(self.root, "x")["note"])


class OlderKits(Temp):
    """An entity and a Rig written by 1.16.4 to 1.19.0, then this version's kits."""

    def setUp(self):
        super().setUp()
        self.project = self.root / "mod"
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        kit.add_kit(self.project, "geomob", mob="stalker")
        self.java = self.project / "src/main/java/dev/example/probe"
        self.entity, self.rig = self.java / "stalker/StalkerEntity.java", self.java / "gen/StalkerRig.java"
        template = (ROOT / "templates/kit/geomob/Entity.java").read_text(encoding="utf-8")
        old = kit.entity_before_1_20(template)
        self.assertEqual(hashlib.sha256(old.encode()).hexdigest(), "c190424c7879960dcae917019484b73be6baff869de8ffc8224eed502ef1ae21")
        values = {"PACKAGE": "dev.example.probe", "NAME": "stalker", "PASCAL": "Stalker", "MODID": "probe"}
        self.entity.write_text(kit._fill(old, values), encoding="utf-8", newline="\n")
        text = self.rig.read_text(encoding="utf-8")
        self.rig.write_text(text[:text.index("    /** The model's reach at rest")] + "}\n", encoding="utf-8", newline="\n")

    def test_boss_replaces_an_untouched_older_entity_and_its_placeholder_rig(self):
        result = kit.add_kit(self.project, "boss", mob="stalker")
        self.assertIn("REACH_RADIUS", self.rig.read_text(encoding="utf-8"))
        self.assertIn("BossFight", self.entity.read_text(encoding="utf-8"))
        self.assertNotIn("was changed since", json.dumps(result))

    def test_a_project_without_follow_gets_the_constants_only(self):
        springs = self.java / "kit/SpringBones.java"           # as before 1.18.0
        springs.write_text(springs.read_text(encoding="utf-8").replace("record Follow(", "record Gone("), encoding="utf-8")
        text = self.rig.read_text(encoding="utf-8")
        older = text[:text.index("    /** Bones that carry a share")] + "}\n"
        self.rig.write_text(older, encoding="utf-8")
        result = kit.add_kit(self.project, "boss", mob="stalker")
        now = self.rig.read_text(encoding="utf-8")
        self.assertIn("REACH_RADIUS", now)
        self.assertNotIn("SpringBones.Follow", now)
        self.assertEqual(now.count("{"), now.count("}"))
        self.assertNotIn("springs --force", json.dumps(result))
        self.rig.write_text("// Generated by the pipeline\n" + older.split("\n", 1)[1], encoding="utf-8")
        self.assertIn("springs --force", json.dumps(kit.add_kit(self.project, "boss", mob="stalker", force=True)))

    def test_pipeline_output_that_is_too_old_is_named(self):
        self.rig.write_text("// Generated by the pipeline\n" + self.rig.read_text(encoding="utf-8").split("\n", 1)[1], encoding="utf-8")
        result = kit.add_kit(self.project, "boss", mob="stalker", force=True)
        self.assertIn("predates REACH_RADIUS", json.dumps(result))


class StarterMobs(unittest.TestCase):
    def test_turned_parts_survive_blockbench_and_animated_parts_have_no_rest_turn(self):
        for name in shapes.RIGS:
            rig = shapes.mob_rig(name)
            parts = list(shapes.walk_parts(rig["parts"]))
            self.assertTrue(any(any(p["rotation"]) for p in parts), f"{name}: only upright boxes")
            for part in parts:          # the generated animation writes these bones' angles absolutely
                if part["role"]:
                    self.assertFalse(any(part["rotation"]), (name, part["name"]))
            project = shapes.read_bbmodel(shapes.rig_bbmodel(name, rig, png_bytes(blank(*rig["texture"]))))
            back = list(shapes.walk_parts(shapes.bbmodel_to_rig(project, java=True)["parts"]))
            self.assertEqual([p["name"] for p in back], [p["name"] for p in parts])
            for a, b in zip(parts, back):
                for key in ("pivot", "rotation"):
                    for x, y in zip(a[key], b[key]):
                        self.assertAlmostEqual(x, y, 4, (name, a["name"], key))
                for c, d in zip(a["cubes"], b["cubes"]):
                    self.assertEqual((tuple(c["uv"]), tuple(c["size"])), (tuple(d["uv"]), tuple(d["size"])))
                    for x, y in zip(c["origin"], d["origin"]):
                        self.assertAlmostEqual(x, y, 4, (name, a["name"]))

    def test_no_starter_has_faces_in_one_plane(self):
        with tempfile.TemporaryDirectory() as folder:
            for kind in shapes.RIGS:
                file = Path(folder) / f"{kind}.bbmodel"
                rig = shapes.mob_rig(kind)
                file.write_text(json.dumps(shapes.rig_bbmodel(kind, rig, png_bytes(blank(64, 64)))), encoding="utf-8")
                self.assertEqual(modelcheck.check_model(file)["status"], "clean", kind)
                self.assertEqual(self.shared_planes(shapes.mob_rig(kind)), [], kind)
        rig = shapes.mob_rig("quadruped")                      # the check itself: a neck as wide as the head shares its sides
        neck = next(part for part in rig["parts"] if part["name"] == "body")["children"][0]
        neck["cubes"][0].update(origin=(-3, -3, -4), size=(6, 7, 6))
        self.assertEqual(self.shared_planes(rig), [("head", "neck")])

    @staticmethod
    def shared_planes(rig):
        """Faces of different parts that lie in one plane, look the same way and overlap, whatever the parts' turn
        (model-check compares parts of one turn only). Overlap: a grid of points of one face inside the other."""
        def turn(rx, ry, rz):
            cx, cy, cz, sx, sy, sz = (f(v) for f in (math.cos, math.sin) for v in (rx, ry, rz))
            return [[cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz], [cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz],
                    [-sy, sx * cy, cx * cy]]

        def apply(m, v):
            return [sum(m[i][k] * v[k] for k in range(3)) for i in range(3)]
        faces = []

        def walk(part, base, at):
            m = turn(*part["rotation"])
            here = [[sum(base[i][k] * m[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
            spot = [a + b for a, b in zip(at, apply(base, part["pivot"]))]
            for cube in part["cubes"]:
                lo, hi = cube["origin"], [a + b for a, b in zip(cube["origin"], cube["size"])]
                for axis in range(3):
                    for side, value in ((-1, lo[axis]), (1, hi[axis])):
                        u, v = [k for k in range(3) if k != axis]
                        grid = []
                        for a in range(1, 12):
                            for b in range(1, 12):
                                q = [0.0] * 3
                                q[axis], q[u], q[v] = value, lo[u] + (hi[u] - lo[u]) * a / 12, lo[v] + (hi[v] - lo[v]) * b / 12
                                grid.append([s + t for s, t in zip(spot, apply(here, q))])
                        faces.append((part["name"], [here[i][axis] * side for i in range(3)], grid, here, spot, lo, hi, axis, value))
            for child in part.get("children", ()):
                walk(child, here, spot)
        for part in rig["parts"]:
            walk(part, [[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0, 0, 0])
        found = set()
        for one in faces:
            for two in faces:
                if one[0] == two[0] or sum(a * b for a, b in zip(one[1], two[1])) < 0.9999:
                    continue
                _, _, _, m, spot, lo, hi, axis, value = two
                for point in one[2]:
                    d = [a - b for a, b in zip(point, spot)]
                    local = [sum(m[i][k] * d[i] for i in range(3)) for k in range(3)]
                    if abs(local[axis] - value) < 0.01 and all(lo[k] < local[k] < hi[k] for k in range(3) if k != axis):
                        found.add(tuple(sorted((one[0], two[0]))))
        return sorted(found)

    def test_no_two_boxes_share_texture_space(self):
        for name in shapes.RIGS:
            rig, used = shapes.mob_rig(name), set()
            for part in shapes.walk_parts(rig["parts"]):
                for cube in part["cubes"]:
                    w, h, d = cube["size"]
                    u, v = cube["uv"]
                    self.assertTrue(u + 2 * (w + d) <= rig["texture"][0] and v + d + h <= rig["texture"][1], (name, part["name"]))
                    cells = {(x, y) for x in range(u, u + 2 * (w + d)) for y in range(v, v + d + h)}
                    self.assertFalse(cells & used, (name, part["name"]))
                    used |= cells


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class Pipeline(Temp):
    def setUp(self):
        super().setUp()
        (self.root / "mod").mkdir()
        self.project = self.root / "mod" / "source"
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        self.env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT),
                        MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))

    def build(self, pipe, *args, code=0):
        done = subprocess.run([sys.executable, str(pipe / "build_assets.py"), *args], capture_output=True, text=True,
                              env=self.env, timeout=900)
        self.assertEqual(done.returncode, code, done.stdout[-3000:] + done.stderr[-3000:])
        return done.stdout

    def test_mossback_builds_clean_and_is_not_made_of_upright_cubes(self):
        result = pipeline_fixture.add_pipeline(self.project, "moss_beast", example="mossback")
        out = self.build(Path(result["pipeline"]), "all", "--validate")
        self.assertIn("z_fighting=0", out)
        cubes, turned = re.search(r"model validate moss_beast: (\d+) cubes, (\d+) rotated", out).groups()
        self.assertGreater(int(turned) / int(cubes), 0.9)
        # a card has one face (two in one place flicker in game), and the generated class carries the model's reach
        geo = next(self.project.rglob("moss_beast.geo.json"))
        flat = [c for b in json.loads(geo.read_text(encoding="utf-8"))["minecraft:geometry"][0]["bones"] for c in b.get("cubes", [])
                if min(c["size"]) == 0]
        self.assertGreater(len(flat), 100)
        self.assertEqual({len(c["uv"]) for c in flat}, {1})
        self.assertNotIn("double_sided_planes", modelcheck.check_model(geo))
        rig = next(self.project.rglob("MossBeastRig.java")).read_text(encoding="utf-8")
        radius, top, reach = (float(re.search(name + r" = ([\d.]+)f", rig)[1]) for name in ("MODEL_RADIUS", "MODEL_TOP", "REACH_RADIUS"))
        self.assertTrue(1.5 < radius < 4 and 2 < top < 5, (radius, top))
        # a view without a scale fits the whole model: nothing but background on the picture's edge
        for view in ("front34", "side", "front", "back34"):
            px = read_png(next(self.project.parent.rglob(f"media/look/{view}.png")).read_bytes())
            rows = [[tuple(row[i:i + 4]) for i in range(0, len(row), 4)] for row in px]
            edge = {*rows[0], *rows[-1], *(row[0] for row in rows), *(row[-1] for row in rows)}
            self.assertEqual(len(edge), 1, view)

        # the kit's culling box covers the clips too; no clip of the example drops a part through the floor
        clip = json.loads(next(self.project.parent.rglob("build/**/clip_bounds.json")).read_text(encoding="utf-8"))
        self.assertEqual(reach, clip["radius"])
        self.assertGreater(reach, radius)                      # it dies on its side
        self.assertNotIn("below the floor", out)

    def test_floor_note_event_frames_and_removed_views(self):
        pipe = Path(pipeline.add_pipeline(self.project, "probe_mob")["pipeline"])
        clips = pipe / "mob/clips.py"
        clips.write_text(clips.read_text(encoding="utf-8") + textwrap.dedent("""

            from lib.animtools import T as _T

            @clip("sink", 1.0, loop=False, ground=None, events={"contact": [0.35]}, group="probe")
            def _sink(t):
                return _T("root", 0, -8 * t, -40 * t)
            """), encoding="utf-8")
        self.build(pipe, "all")
        out = self.build(pipe, "anim", "--validate", "sheet", "probe")
        self.assertRegex(out, r"anim note: sink: \w+ is \d+\.\d px below the floor at 1\.0 s")
        rest, clip = (json.loads(next(pipe.rglob(f"build/**/{n}_bounds.json")).read_text(encoding="utf-8")) for n in ("model", "clip"))
        self.assertGreater(clip["radius"], rest["radius"])
        rig = next(self.project.rglob("ProbeMobRig.java")).read_text(encoding="utf-8")
        self.assertIn(f"REACH_RADIUS = {clip['radius']}f", rig)
        # a view taken out of look.py takes its picture with it, and an existing clip sheet is refreshed
        look = pipe / "mob/look.py"
        back = next(self.project.parent.rglob("media/look/back.png"))
        look.write_text("\n".join(x for x in look.read_text(encoding="utf-8").splitlines() if '"back"' not in x), encoding="utf-8")
        sheet = next(self.project.parent.rglob("media/anim/probe_contact.png"))
        before = sheet.stat().st_mtime_ns
        self.build(pipe, "sheets")
        self.assertFalse(back.exists())
        self.assertGreater(sheet.stat().st_mtime_ns, before)
        listed = self.build(pipe, "helpers", "ribbon")
        self.assertIn("boxes.blade(name, bone, mat, points, width", listed)
        self.assertNotIn("sdf.torus", listed)
        for word, line in (("surface_plates", "modeltools.surface_plates(name, bone"), ("stamp", "painter.Ctx.stamp(rows, center"),
                           ("along", "voxel.Frame.along(a, b"), ("ramp_from_image", "palette.ramp_from_image(image_path")):
            self.assertIn(line, self.build(pipe, "helpers", word))

    def test_no_finished_creature_ships(self):
        """One in an agent's reach becomes the body plan and construction of its next mob."""
        shipped = [path.relative_to(ROOT).as_posix() for path in product_files(ROOT)]
        self.assertEqual([name for name in shipped if "fixtures" in name or "example" in name], ["templates/voxel/example.json"])
        spec = json.loads((ROOT / "templates/voxel/example.json").read_text(encoding="utf-8"))
        self.assertEqual([blob["name"] for blob in spec["blobs"]], ["a", "b"])
        self.assertNotIn("example", vars(cli.parser().parse_args(["pipeline", "P", "--mob", "x"])))

    def test_lofts_cards_brushes_and_frame_separation(self):
        pipe = Path(pipeline.add_pipeline(self.project, "a_mob")["pipeline"])
        self.build(pipe, "rig")
        script = self.root / "snippet.py"
        script.write_text(f"import sys\nsys.path.insert(0, {str(pipe)!r})\n" + textwrap.dedent('''
            import numpy as np
            from types import SimpleNamespace as NS
            from lib import boxes as X, brushes as B
            from lib.modeltools import Frame
            from lib.voxel import FACES, Cube, separate_frames

            # a cylinder of 12 sides: every plate's outline lies on the radius, faces outward and is trimmed to its quad
            body = X.loft("tube", "body", "m", [(0, 0, 0), (0, 10, 0)], [(8, 8), (8, 8)], sides=12, caps=(False, False))
            assert len(body) == 12
            for p in body:
                f = p.frame or Frame((0, 0, 0), (0, 0, 0))
                corners = np.array([f.to_world(np.array((x, y, p.lo[2]))) for x, y in p.trim[0]])
                assert np.allclose(np.hypot(corners[:, 0], corners[:, 2]), 4, atol=0.2), corners
                n = np.asarray(f.vec_to_world(np.array((0.0, 0.0, -1.0))))
                assert n @ (corners.mean(0) * (1, 0, 1)) > 3.5, n
            hair = X.tufts("hair", "m", body, 3, where=lambda c, n: c[0] > 0)
            assert 0 < len(hair) < 12 and all(abs(p.hi[2] - p.lo[2]) < 1e-9 for p in hair)
            horn = X.horn("horn_l", "head", "m", [(-2, 0, 0), (-6, 4, 0), (-6, 9, 0)], 2, 0.4)
            both = X.mirror(horn)
            assert len(both) == len(horn) and {p.name[-2:] for p in both} == {"_r"}, [p.name for p in both]

            # a line that runs along x and then z, or folds in every direction, keeps finite rings of the asked width
            for line in ([(0, 10, 0), (10, 10, 0), (10, 10, 10)], [(0, 10, 0), (10, 10, 0), (10, 10, -10)],
                         [(0, 0, 0), (9, 0, 0), (9, 9, 0), (9, 9, 9), (0, 9, 9)]):
                P, T, S, O = X._section("t", line)
                assert np.isfinite(S).all() and np.allclose((S * T).sum(1), 0, atol=1e-6) and np.allclose(np.linalg.norm(O, axis=1), 1), S
                assert all(np.isfinite(p.frame.rotation).all() for p in X.loft("tail", "body", "m", line, 4) if p.frame)
            assert len(X.blade("kelp", "body", "m", X.curve([(3, 20, 0), (4, 12, 0), (3, 2, 1)], 4), 2, tip=0.5)) == 4
            coat = X.shell(body, "coat", "m", grow=1.0)
            for p, q in zip(body, coat):
                assert q.hide == p.hide and q.trim[1] == p.trim[1]
                assert abs(q.lo[2] - p.lo[2] + 1) < 1e-6 and abs((q.hi[2] - q.lo[2]) - (p.hi[2] - p.lo[2])) < 1e-6
            # a coat closes at every corner: neighbours still share their corner points, further out by what the angle asks
            def reach(parts):
                spots = [(p.frame or Frame((0, 0, 0), (0, 0, 0))).to_world(np.array([(x, y, p.lo[2]) for x, y in p.trim[0]])) for p in parts]
                return np.hypot(*np.concatenate(spots)[:, [0, 2]].T)
            for sides in (3, 4, 12):
                tube = X.loft("t", "b", "m", [(0, 0, 0), (0, 10, 0)], 8, sides=sides)
                assert np.allclose(reach(tube), 4, atol=0.05), (sides, reach(tube))
                far = 4 + 1 / np.cos(np.pi / sides)
                assert np.allclose(reach(X.shell(tube, "c", "m", grow=1.0)), far, atol=0.05), (sides, far, reach(X.shell(tube, "c", "m", grow=1.0)))
            # a zigzag whose segment lies in its rings' plane builds without the plate that has no area
            assert all(np.isfinite(p.lo).all() for p in X.loft("z", "b", "m", [(3, 10, 2), (-5, 18, 2), (3, 18, 2), (-5, 26, 2)], 4))
            for wrong, says in ((lambda: X.loft("t", "b", "m", [(0, 0, 0), (0, 0, 0), (0, 5, 0)], 4), "same place"),
                                (lambda: X.loft("t", "b", "m", [(0, 0, 0), (0, 10, 0), (0, 2, 0)], 4), "folds straight back"),
                                (lambda: X.loft("t", "b", "m", [(0, 0, 0), (0, 5, 0), (0, 0, 0)], 4), "folds straight back"),
                                (lambda: X.loft("t", "b", "m", [(0, 0, 0), (0, 5, 0)], 0), "ring sizes"),
                                (lambda: X.fringe("t", "b", "m", (1, 1, 1), (1, 1, 1), 3, out=(0, 0, 1)), "two different ends"),
                                (lambda: X.blade("t", "b", "m", [(1, 0, 0), (1, 0, 0)], 1), "same place"),
                                (lambda: X.panel("t", "b", "m", [(0, 0, 0), (4, 4, 0), (4, 0, 0), (0, 4, 0)]), "crosses itself"),
                                (lambda: X.shell(X.card("c", "b", "m", (0, 0, 0), (4, 4, 0)), "t", "m"), "flat card")):
                try:
                    wrong()
                    raise SystemExit(f"accepted: {says}")
                except ValueError as error:
                    assert says in str(error) and " t" in str(error), error

            # a clip sheet shows the ends and every event, however close, and fills the widest gaps
            from lib.animtools import Clip, sheet_frames
            times = [i / 20 for i in range(21)]
            near = Clip("a", 1.0, None, False, None, {"contact": [0.30, 0.35]}, "x", 20, None, None, ())
            shown = sheet_frames(near, times, 6)
            assert len(shown) == 6 and {0, 6, 7, 20} <= set(shown), shown

            # holes() cuts the share it is asked for
            y, x = np.mgrid[0:40, 0:40]
            P = np.stack([x * 0.5, y * 0.5, 0 * x], -1).astype(float)
            card = NS(P=P, face="north", part=NS(trim=(), round=0.0, tpp=2), positions=lambda space="world": P)
            for amount in (0.0, 0.1, 0.4):
                a = B.holes(card, np.full((40, 40, 3), 90.0), amount)[..., 3]
                assert abs((a == 0).mean() - amount) < 0.02, (amount, (a == 0).mean())

            # a box turned about x whose east face lies in the plane of an upright box's east face
            def cube(name, lo, hi, frame=None):
                return Cube(name, name, "body", lo, hi, list(FACES), 2, "m", {}, frame)
            pair = [cube("big", (5.0, 0.0, 6.0), (7.0, 2.0, 8.0)), cube("fin", (6.0, 0.5, 6.5), (7.0, 1.5, 7.5), Frame((6.5, 1.0, 7.0), (30.0, 0.0, 0.0)))]
            grown, left = separate_frames(pair)
            assert (grown, left) == (1, {}) and pair[1].inflate > 0 == pair[0].inflate, (grown, left)
            print("ok")
        '''), encoding="utf-8")
        done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=self.env, timeout=600, cwd=pipe)
        self.assertEqual((done.returncode, done.stdout.strip()[-2:]), (0, "ok"), done.stdout[-2000:] + done.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
