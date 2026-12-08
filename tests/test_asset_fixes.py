"""Asset and generator fixes: per-face Blockbench UV and import guards, manifest and language merges, Java model
generation, devlog rules, pipeline and devshots guards, sound checks, PNG decoding and the glow-mask check."""
import base64
import json
import math
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
import zlib

from mcforge import assets, audiocheck, content, devlog, devshots, javagen, kit, pipeline, pixelart, preview, shapes, texturecheck
from mcforge.scaffold import init_project
from tests.test_v100 import Temp
from tests.test_v130 import ogg
from tests.test_v140 import LOG, RULES

# One distinct colour per Blockbench face, each painted in its own 4x4 block of a 16x16 texture.
FACE_BLOCKS = {"north": ((0, 0), (255, 0, 0)), "south": ((4, 0), (0, 255, 0)), "east": ((8, 0), (0, 0, 255)),
               "west": ((12, 0), (255, 255, 0)), "up": ((0, 4), (255, 0, 255)), "down": ((4, 4), (0, 255, 255))}
CAMERA = {"direction": (0.55, 0.5, 0.67), "up": (0, -1, 0)}       # preview_rig's view: front, above, one side


def face_texture():
    image = pixelart.blank(16, 16)
    for y in range(16):
        for x in range(16):
            pixelart.put(image, x, y, (128, 128, 128))
    for (u, v), colour in FACE_BLOCKS.values():
        for y in range(v, v + 4):
            for x in range(u, u + 4):
                pixelart.put(image, x, y, colour)
    return image


def data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def bb_project(fmt="modded_entity", box_uv=False, loose=False, textures=None, face_texture_index=0):
    faces = {name: {"uv": [u, v, u + 4, v + 4], "texture": face_texture_index} for name, ((u, v), _) in FACE_BLOCKS.items()}
    cube = {"name": "body", "type": "cube", "uuid": "c1", "from": [-4, 0, -4], "to": [4, 8, 4], "origin": [0, 0, 0],
            "rotation": [0, 0, 0], "box_uv": box_uv, "uv_offset": [0, 0], "faces": faces}
    outliner = ["c1"] if loose else [{"name": "body", "uuid": "g1", "origin": [0, 0, 0], "rotation": [0, 0, 0], "children": ["c1"]}]
    pngs = textures or [pixelart.png_bytes(face_texture())]
    return {"meta": {"format_version": "4.10", "model_format": fmt, "box_uv": box_uv}, "name": "thing",
            "resolution": {"width": 16, "height": 16}, "elements": [cube], "outliner": outliner,
            "textures": [{"name": f"t{index}.png", "id": str(index), "source": data_uri(png)} for index, png in enumerate(pngs)]}


def seen_faces(image, size):
    """Which face colours the render shows: shading scales a channel, so compare which channels are lit."""
    patterns = {tuple(channel > 0 for channel in colour): name for name, (_, colour) in FACE_BLOCKS.items()}
    found = set()
    for row in image:
        for x in range(size):
            lit = tuple(channel > 60 for channel in row[x * 4:x * 4 + 3])
            if lit in patterns:
                found.add(patterns[lit])
    return found


def png_raw(width, height, colour_type, rows, extra=b"", filter_type=0, plte=None, depth=8):
    """A PNG with the given colour type and raw (unfiltered) rows, optional tRNS/PLTE chunks."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    body = b"".join(bytes((filter_type,)) + row for row in rows)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour_type, 0, 0, 0))
    if plte is not None:
        out += chunk(b"PLTE", plte)
    if extra:
        out += chunk(b"tRNS", extra)
    return out + chunk(b"IDAT", zlib.compress(body)) + chunk(b"IEND", b"")


class BlockbenchRigs(unittest.TestCase):
    def test_a_rotated_cube_previews_as_a_child_bone_and_java_refuses_it(self):
        flat, turned = bb_project(), bb_project()
        turned["elements"][0]["rotation"] = [0, 0, 45]
        turned["elements"][0]["origin"] = [0, 4, 0]
        with self.assertRaisesRegex(ValueError, "is rotated"):
            shapes.bbmodel_to_rig(shapes.read_bbmodel(turned), java=True)
        rig = shapes.bbmodel_to_rig(shapes.read_bbmodel(turned))
        body = rig["parts"][0]
        self.assertEqual((body["cubes"], len(body["children"])), ([], 1))
        child = body["children"][0]
        self.assertAlmostEqual(child["rotation"][2], math.radians(45))
        self.assertEqual(child["pivot"], (0, -4, 0))  # 4 px above the bone origin; model Y points down
        texture = pixelart.read_png(pixelart.png_bytes(face_texture()))
        images = [preview.render(preview.rig_boxes(shapes.bbmodel_to_rig(shapes.read_bbmodel(p)), texture), size=64)
                  for p in (flat, turned)]
        self.assertNotEqual(images[0], images[1])

    def test_bone_names_are_unique_as_written_and_as_java_variables(self):
        project = bb_project()
        group = project["outliner"][0]
        project["outliner"] = [dict(group, name=name, uuid=f"g{index}", children=[]) for index, name in
                               enumerate(("leg", "leg", "leg_2", "leg2"))] + [group]
        rig = shapes.bbmodel_to_rig(shapes.read_bbmodel(project))
        names = [part["name"] for part in rig["parts"]]
        from mcforge.javagen import _camel
        self.assertEqual(len(set(names)), len(names), names)
        self.assertEqual(len({_camel(name) for name in names}), len(names), names)

    def test_per_face_uv_is_kept_and_sampled_per_face(self):
        rig = shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project()))
        cube = rig["parts"][0]["cubes"][0]
        self.assertEqual(cube["faces"]["north"], [0, 0, 4, 4])
        image = preview.render(preview.rig_boxes(rig, face_texture()), size=48, **CAMERA)
        # Model space negates Blockbench X and Y: the camera sees Blockbench's north, up and east faces.
        self.assertEqual(seen_faces(image, 48), {"north", "up", "east"})

    def test_texture_resolution_inflate_and_mirror(self):
        rig = shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project()))
        doubled = pixelart.scale(face_texture(), 2)                          # a 32x32 PNG for a 16x16 project
        image = preview.render(preview.rig_boxes(rig, doubled), size=48, **CAMERA)
        self.assertEqual(seen_faces(image, 48), {"north", "up", "east"})
        # box UV: north face of a 4x4x4 cube at uv (0,0) covers u 4..8; left half red, right half blue
        texture = pixelart.blank(16, 8)
        for y in range(8):
            for x in range(16):
                pixelart.put(texture, x, y, (255, 0, 0) if x < 6 else (0, 0, 255))

        def box(**extra):
            part = {"name": "b", "pivot": (0, 0, 0), "rotation": (0, 0, 0), "children": [],
                    "cubes": [{"origin": (0, 0, 0), "size": (4, 4, 4), "uv": (0, 0)} | extra]}
            return preview.rig_boxes({"parts": [part], "texture": (16, 8)}, texture)[0]
        self.assertEqual(box()["sample"]("north", (0.5, 2, 0))[:3], (255, 0, 0))
        self.assertEqual(box(mirror=True)["sample"]("north", (0.5, 2, 0))[:3], (0, 0, 255))
        grown = box(inflate=2)
        self.assertEqual((grown["min"], grown["max"]), ((-2, -2, -2), (6, 6, 6)))
        self.assertEqual(grown["sample"]("north", (-2 + 0.01, 0, -2)), box()["sample"]("north", (0.005, 2, 0)))

    def test_formats_loose_cubes_and_the_java_entity_limits(self):
        loose = shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project(loose=True)))
        self.assertEqual([part["name"] for part in loose["parts"]], ["root"])
        self.assertEqual(len(loose["parts"][0]["cubes"]), 1)
        for fmt in ("free", "bedrock"):
            rig = shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project(fmt=fmt)))
            image = preview.render(preview.rig_boxes(rig, face_texture()), size=32, **CAMERA)
            self.assertEqual(seen_faces(image, 32), {"north", "up", "east"}, fmt)
        with self.assertRaisesRegex(ValueError, "per-face UV.*GeckoLib"):
            shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project()), java=True)
        with self.assertRaisesRegex(ValueError, "'body' is outside every group"):
            shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project(box_uv=True, loose=True)), java=True)
        with self.assertRaisesRegex(ValueError, "modded_entity"):
            shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project(fmt="free", box_uv=True)), java=True)
        self.assertNotIn("faces", shapes.bbmodel_to_rig(shapes.read_bbmodel(bb_project(box_uv=True)), java=True)["parts"][0]["cubes"][0])

    def test_block_model_limits_and_single_texture(self):
        png = pixelart.png_bytes(pixelart.block_texture(1, "wood", 16))
        parsed = shapes.read_bbmodel(shapes.furniture_bbmodel("chair", "chair", png, 16))
        parsed["cubes"][0]["rotation"] = [0, 22.5, 0]
        shapes.bbmodel_to_block_model(parsed, "probe:block/chair")
        parsed["cubes"][0]["rotation"] = [0, 30, 0]
        with self.assertRaisesRegex(ValueError, "'seat' is rotated 30"):
            shapes.bbmodel_to_block_model(parsed, "probe:block/chair")
        parsed["cubes"][0]["rotation"] = [0, 0, 0]
        parsed["cubes"][0]["to"] = [33, 8, 14]
        with self.assertRaisesRegex(ValueError, "'seat' reaches.*-16..32"):
            shapes.bbmodel_to_block_model(parsed, "probe:block/chair")
        parsed["cubes"][0]["to"] = [14, 8, 14]
        parsed["cubes"][1]["faces"]["up"]["texture"] = 1
        with self.assertRaisesRegex(ValueError, "use 2 textures"):
            shapes.bbmodel_to_block_model(parsed, "probe:block/chair")
        with self.assertRaisesRegex(ValueError, "java_block"):
            shapes.bbmodel_to_block_model(shapes.read_bbmodel(bb_project()), "probe:block/thing")
        # the one texture the faces name is the one imported, not simply the first embedded
        other = pixelart.png_bytes(pixelart.blank(16, 16))
        named = shapes.read_bbmodel(bb_project(fmt="java_block", textures=[other, pixelart.png_bytes(face_texture())], face_texture_index=1))
        self.assertEqual(shapes.block_texture(named), pixelart.png_bytes(face_texture()))


class Imports(Temp):
    def setUp(self):
        super().setUp()
        self.project = self.make("neoforge-1.21.1")

    def source(self, project_dict, name="model.bbmodel"):
        path = self.root / name
        path.write_text(json.dumps(project_dict), encoding="utf-8")
        return path

    def test_import_checks_the_project_format(self):
        with self.assertRaisesRegex(ValueError, "java_block"):
            content.import_bbmodel(self.project, self.source(bb_project()), block="thing")
        self.assertFalse((self.project / "src/main/resources/assets/probe/models/block/thing.json").exists())
        with self.assertRaisesRegex(ValueError, "modded_entity"):
            content.import_bbmodel(self.project, self.source(bb_project(fmt="java_block")), entity="thing")
        with self.assertRaisesRegex(ValueError, "GeckoLib"):
            content.import_bbmodel(self.project, self.source(bb_project()), entity="thing")

    def test_reimport_keeps_hand_edited_block_files_unless_forced(self):
        png = pixelart.png_bytes(pixelart.block_texture(1, "wood", 16))
        source = self.source(shapes.furniture_bbmodel("chair", "chair", png, 16))
        first = content.import_bbmodel(self.project, source, block="chair")
        model = self.project / "src/main/resources/assets/probe/models/block/chair.json"
        self.assertIn(model.relative_to(self.project).as_posix(), first["created"])
        again = content.import_bbmodel(self.project, source, block="chair")          # unedited: replaced quietly
        self.assertEqual(again["skipped"], [])
        edited = '{"parent": "minecraft:block/cube_all", "textures": {"all": "probe:block/chair"}}'
        model.write_text(edited, encoding="utf-8")
        kept = content.import_bbmodel(self.project, source, block="chair")
        self.assertEqual(kept["skipped"], [model.relative_to(self.project).as_posix()])
        self.assertIn("--force", kept["warning"])
        self.assertEqual(model.read_text(encoding="utf-8"), edited)
        content.import_bbmodel(self.project, source, block="chair", force=True)
        self.assertIn("elements", json.loads(model.read_text(encoding="utf-8")))

    def test_furniture_blockbench_project_reimports_over_its_untouched_files(self):
        content.add_content(self.project, "furniture", "oak_chair")
        result = content.import_bbmodel(self.project, self.project / "blockbench/oak_chair.bbmodel", block="oak_chair")
        self.assertEqual(result["skipped"], [])
        self.assertIn("src/main/resources/assets/probe/models/block/oak_chair.json", result["created"])

    def test_cli_preview_renders_per_face_and_loose_cube_projects(self):
        for name, project_dict in (("faces.bbmodel", bb_project()), ("loose.bbmodel", bb_project(loose=True, fmt="free"))):
            output = self.root / (name + ".png")
            code, out, error = self.invoke(["preview", str(self.project), str(self.source(project_dict, name)), "--output", str(output),
                                            "--size", "128"])
            self.assertEqual(code, 0, error)
            self.assertEqual(seen_faces(pixelart.read_png(output.read_bytes()), 128), {"north", "up", "east"}, name)

    def test_rerun_of_add_keeps_earlier_file_hashes(self):
        content.add_content(self.project, "block", "slate_brick")
        relative = "src/main/resources/assets/probe/models/block/slate_brick.json"
        before = json.loads((self.project / "mcforge-content.json").read_text(encoding="utf-8"))["content"]["block:slate_brick"]["files"]
        content.add_content(self.project, "block", "slate_brick")
        after = json.loads((self.project / "mcforge-content.json").read_text(encoding="utf-8"))["content"]["block:slate_brick"]
        self.assertIn(relative, after["skipped"])
        self.assertEqual(after["files"][relative], before[relative])

    def test_add_refuses_a_java_class_another_entry_wrote(self):
        content.add_content(self.project, "toolset", "ruby")
        tier = next(self.project.rglob("RubyTier.java"))
        before = tier.read_bytes()
        with self.assertRaisesRegex(ValueError, r"RubyTier\.java \(written by toolset:ruby\)"):
            content.add_content(self.project, "sword", "ruby", tier="diamond")
        self.assertEqual(tier.read_bytes(), before)
        self.assertFalse((self.project / "src/main/resources/assets/probe/models/item/ruby.json").exists())  # nothing written
        same = content.add_content(self.project, "sword", "ruby")  # the same tier: the class is identical, so it is shared
        self.assertEqual(same["java"]["status"], "generated")
        content.add_content(self.project, "sword", "ruby", tier="diamond", force=True)
        self.assertNotEqual(tier.read_bytes(), before)


class AssetsAndJava(Temp):
    def test_language_values_survive_a_rerun_and_specs_are_checked_first(self):
        project = self.make("neoforge-1.21.1", "garden")
        assets.generate_assets(project, specs=[("moss_block", "block")])
        lang_path = project / "src/main/resources/assets/garden/lang/en_us.json"
        lang = json.loads(lang_path.read_text(encoding="utf-8"))
        lang["block.garden.moss_block"] = "Velvet Moss"
        lang_path.write_text(json.dumps(lang), encoding="utf-8")
        assets.generate_assets(project, specs=[("moss_block", "block")])
        self.assertEqual(json.loads(lang_path.read_text(encoding="utf-8"))["block.garden.moss_block"], "Velvet Moss")
        assets.generate_assets(project, specs=[("moss_block", "block")], force=True)
        self.assertEqual(json.loads(lang_path.read_text(encoding="utf-8"))["block.garden.moss_block"], "Moss Block")
        with self.assertRaisesRegex(ValueError, "Invalid asset kind"):
            assets.generate_assets(project, specs=[("fern_block", "block"), ("fern_item", "tool")])
        self.assertFalse((project / "src/main/resources/assets/garden/blockstates/fern_block.json").exists())

    def test_model_class_mirror_reset_integer_texoffs_and_reserved_names(self):
        rig = {"texture": (64, 32), "parts": [
            {"name": "mesh", "pivot": (0, 0, 0), "rotation": (0, 0, 0), "role": "head", "children": [
                {"name": "head_pitch", "pivot": (0, 1, 0), "rotation": (0, 0, 0), "role": "leg_a", "children": [], "cubes": [
                    {"origin": (0, 0, 0), "size": (1, 1, 1), "uv": (0, 0)}]}],
             "cubes": [{"origin": (0, 0, 0), "size": (2, 2, 2), "uv": (1.0, 2.6), "mirror": True},
                       {"origin": (0, 0, 0), "size": (2, 2, 2), "uv": (8, 0)},
                       {"origin": (0, 0, 0), "size": (2, 2, 2), "uv": (16, 0)}]}]}
        source = javagen.model_class("1.21", "dev.example.probe.client", "M", "E", "probe", "thing", rig, {})
        self.assertIn(".texOffs(1, 3).mirror().addBox", source)
        self.assertIn(".texOffs(8, 0).mirror(false).addBox", source)
        self.assertIn(".texOffs(16, 0).addBox", source)                  # already reset: no second mirror(false)
        self.assertNotIn("PartDefinition mesh =", source)
        self.assertIn("PartDefinition meshPart =", source)
        self.assertIn("private final ModelPart headPitchPart;", source)
        for reserved in ("mesh", "limb_swing", "net_head_yaw", "int", "record"):
            self.assertTrue(javagen._camel(reserved).endswith("Part"), reserved)

    def test_fabric_entrypoints_keep_non_ascii_text(self):
        folder = self.root / "fab" / "src/main/resources"
        folder.mkdir(parents=True)
        (folder / "fabric.mod.json").write_text(json.dumps({"description": "Café"}, ensure_ascii=False), encoding="utf-8")
        content._fabric_entrypoints(self.root / "fab", {"main": ["a.B"]})
        text = (folder / "fabric.mod.json").read_text(encoding="utf-8")
        self.assertIn("Café", text)
        self.assertNotIn("\\u00e9", text)


class DevLogRules(Temp):
    def setUp(self):
        super().setUp()
        self.project = self.make("neoforge-1.21.1")
        self.log = self.root / "latest.log"
        self.rules = self.root / "rules.json"

    def run_gate(self, text, rules=None):
        self.log.write_text(text, encoding="utf-8")
        if rules is not None:
            self.rules.write_text(json.dumps(rules), encoding="utf-8")
        return devlog.check_devlog(self.project, self.log, self.rules if rules is not None else None)

    def test_own_logger_errors_and_glow_failures_count(self):
        extra = ("[12:00:12] [Render thread/ERROR] [probe/]: Spring table has no row for tail\n"
                 "java.lang.IllegalStateException: no row\n\tat dev.example.probe.kit.SpringBones.row(SpringBones.java:9)\n"
                 "[12:00:12] [Server thread/FATAL] [dev.example.probe.content.Thing/]: State lost\n"
                 "[12:00:12] [Render thread/ERROR] [de.ex.pr.cl.ThingRenderer/]: Layer missing\n"         # console form (%c{2.})
                 "[12:00:13] [Render thread/ERROR] [minecraft/Other]: Exception in some other mod\n\tat com.other.Thing.run(Thing.java:1)\n"
                 "[12:00:13] [Render thread/ERROR] [minecraft/TextureManager]: Unreadable thing\n"
                 "java.lang.IllegalStateException: Invalid glow layer texture provided, must have at least one pixel!\n")
        result = self.run_gate(LOG + extra)
        # the exception printed under the first error is part of it, not a second error
        self.assertEqual([error["text"].rsplit(": ", 1)[1] for error in result["errors"]],
                         ["Spring table has no row for tail", "State lost", "Layer missing"])
        self.assertEqual(len(result["missing_assets"]), 1)
        self.assertIn("Invalid glow layer texture", result["missing_assets"][0])
        self.assertEqual(result["status"], "failed")

    def test_rules_that_test_nothing_and_empty_runs_fail(self):
        self.assertEqual(len(self.run_gate(LOG, RULES)["problems"]), 3)           # the known-good rules stay as they were
        bad = {"prefix": ["X"], "gates": {"final": [{"kind": "spring", "field": "peak", "maxx": 0.8},
                                                   {"kind": "chain"},
                                                   {"kind": "fps", "compare": {"field": "fps", "a": {}, "b": {}}}]}}
        problems = "\n".join(self.run_gate(LOG, bad)["problems"])
        self.assertIn("unknown key 'prefix'", problems)
        self.assertIn("check 1 (spring): unknown key 'maxx'", problems)
        self.assertIn("check 2 (chain): tests nothing", problems)
        self.assertIn("check 3 (fps): compare has neither min_ratio nor max_ratio", problems)
        self.assertIn("no gates defined", "\n".join(self.run_gate(LOG, {"gates": {}})["problems"]))
        empty = self.run_gate(LOG.replace("MCFORGE-DEVSHOTS done 12", "MCFORGE-DEVSHOTS done 0"))
        self.assertEqual(empty["status"], "failed")
        self.assertIn("0 screenshots", empty["problems"][0])


class Guards(Temp):
    def test_pipeline_force_and_add_never_take_over_another_mob(self):
        (self.root / "mod").mkdir()
        project = self.root / "mod" / "source"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        target = Path(pipeline.add_pipeline(project, "cave_stalker")["pipeline"])
        with self.assertRaisesRegex(ValueError, "--add"):
            pipeline.add_pipeline(project, "other_mob", force=True)
        # Scaffolding never edits the project manifest (parallel builders would conflict on it).
        self.assertNotIn("pipelines", json.loads((project / "mcforge-project.json").read_text()))
        (target / "mobs/mire_hound").mkdir(parents=True)
        (target / "mobs/mire_hound/rig.py").write_text("# mine\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "mobs/mire_hound already exists"):
            pipeline.add_pipeline(project, "mire_hound", add=True)
        self.assertEqual((target / "mobs/mire_hound/rig.py").read_text(encoding="utf-8"), "# mine\n")
        self.assertFalse((target / "mobs/__init__.py").exists())

    def test_devshots_subject_prefers_the_recorded_one(self):
        project = self.make("neoforge-1.21.1")
        (project / "mcforge-content.json").write_text(json.dumps({"content": {"mob:aardvark": {}}}), encoding="utf-8")
        self.assertEqual(devshots.default_subject(project, "probe"), "probe:aardvark")
        lock = json.loads((project / "mcforge-project.json").read_text(encoding="utf-8"))
        lock["devshots"] = {"subject": "probe:warden_boss"}
        (project / "mcforge-project.json").write_text(json.dumps(lock), encoding="utf-8")
        self.assertEqual(devshots.default_subject(project, "probe"), "probe:warden_boss")

    def test_kit_hitbox_must_be_positive_and_finite_and_the_lock_is_replaced_atomically(self):
        project = self.make("neoforge-1.21.1")
        for hitbox in ((0, 1.9), (0.7, -1), (math.nan, 1.9), (0.7, math.inf)):
            with self.assertRaisesRegex(ValueError, "0.7x1.9"):
                kit.add_kit(project, "geomob", "stalker", hitbox=hitbox)
        self.assertFalse((project / "src/main/java/dev/example/probe/stalker").exists())
        with patch("mcforge.kit.os.replace", wraps=os.replace) as replace:
            kit.add_kit(project, "springs")
        self.assertEqual(Path(replace.call_args.args[1]).name, "mcforge-project.json")
        self.assertFalse((project / "mcforge-project.json.tmp").exists())
        self.assertIn("springs", json.loads((project / "mcforge-project.json").read_text(encoding="utf-8"))["kits"])


class Sounds(Temp):
    def test_kit_boss_registration_is_found_and_the_kit_ships_no_glow_layer_without_a_mask(self):
        project = self.make("neoforge-1.21.1")
        kit.add_kit(project, "geomob", "warden")
        self.assertEqual(texturecheck.check_textures(project)["problems"], [])
        kit.add_kit(project, "boss", "warden")
        result = audiocheck.check_audio(project, measure=False)
        self.assertIn("music.warden", result["registered_ids"])
        self.assertFalse([w for w in result["warnings"] if "no SoundEvent registration" in w], result["warnings"])

    def test_boss_registration_form_and_empty_oggs(self):
        project = self.make("neoforge-1.21.1")
        java = project / "src/main/java/dev/example/probe/BossContent.java"
        java.write_text('MUSIC = DeferredHolder.create(Registries.SOUND_EVENT, id("music.warden"));\n'
                        'event.register(Registries.SOUND_EVENT, id("music.warden"), () -> SoundEvent.createVariableRangeEvent(id("music.warden")));\n'
                        'X = SoundEvent.createVariableRangeEvent(id("mob.howl"));\n', encoding="utf-8")
        sounds = project / "src/main/resources/assets/probe/sounds"
        sounds.mkdir(parents=True)
        (sounds / "silent.ogg").write_bytes(ogg(samples=0))
        (sounds / "norate.ogg").write_bytes(ogg(rate=0))
        (sounds.parent / "sounds.json").write_text(json.dumps({
            "music.warden": {"sounds": [{"name": "probe:silent", "stream": True}]}, "mob.howl": {"sounds": ["probe:norate"]}}), encoding="utf-8")
        result = audiocheck.check_audio(project, measure=False)
        self.assertEqual(result["registered_ids"], ["mob.howl", "music.warden"])
        self.assertFalse([w for w in result["warnings"] if "no SoundEvent registration" in w])
        problems = " | ".join(result["problems"])
        self.assertIn("silent.ogg: sample rate 44100 Hz, duration 0.0 s", problems)
        self.assertIn("norate.ogg: sample rate 0 Hz", problems)


class Previews(Temp):
    def test_column_and_bottom_top_parents_map_each_face(self):
        project = self.make("neoforge-1.21.1")
        textures = project / "src/main/resources/assets/probe/textures/block"
        textures.mkdir(parents=True, exist_ok=True)
        for name, colour in (("end", (255, 0, 0)), ("side", (0, 255, 0)), ("top", (0, 0, 255)), ("bottom", (255, 255, 0))):
            image = pixelart.blank(16, 16)
            for y in range(16):
                for x in range(16):
                    pixelart.put(image, x, y, colour)
            (textures / f"{name}.png").write_bytes(pixelart.png_bytes(image))
        models = project / "src/main/resources/assets/probe/models/block"
        models.mkdir(parents=True, exist_ok=True)
        cases = {"log": ({"parent": "minecraft:block/cube_column", "textures": {"end": "probe:block/end", "side": "probe:block/side"}},
                         {(True, False, False), (False, True, False)}),
                 "crate": ({"parent": "minecraft:block/cube_bottom_top",
                            "textures": {"top": "probe:block/top", "bottom": "probe:block/bottom", "side": "probe:block/side"}},
                           {(False, False, True), (False, True, False)})}
        for name, (model, wanted) in cases.items():
            (models / f"{name}.json").write_text(json.dumps(model), encoding="utf-8")
            output = self.root / f"{name}.png"
            result = preview.preview_block_model(project, "probe", models / f"{name}.json", output, size=48)
            self.assertEqual(result["missing_textures"], [])
            image = pixelart.read_png(output.read_bytes())
            lit = {tuple(channel > 60 for channel in row[x * 4:x * 4 + 3]) for row in image for x in range(48)}
            self.assertTrue(wanted <= lit, (name, lit))


class Png(unittest.TestCase):
    def test_trns_for_grey_and_rgb(self):
        rgb = pixelart.read_png(png_raw(2, 1, 2, [bytes((10, 20, 30, 1, 2, 3))], extra=bytes((0, 10, 0, 20, 0, 30))))
        self.assertEqual(list(rgb[0]), [10, 20, 30, 0, 1, 2, 3, 255])
        grey = pixelart.read_png(png_raw(2, 1, 0, [bytes((7, 8))], extra=bytes((0, 7))))
        self.assertEqual(list(grey[0]), [7, 7, 7, 0, 8, 8, 8, 255])

    def test_low_and_high_bit_depths(self):
        # 1-bit grey mask (an optimised glow mask): 1 0 1 -> white black white
        mask = pixelart.read_png(png_raw(3, 1, 0, [bytes((0b10100000,))], depth=1))
        self.assertEqual(list(mask[0]), [255, 255, 255, 255, 0, 0, 0, 255, 255, 255, 255, 255])
        # 2-bit palette with tRNS: indices 3 1 -> blue (half transparent), green
        palette = bytes((255, 0, 0, 0, 255, 0, 0, 0, 0, 0, 0, 255))
        pal = pixelart.read_png(png_raw(2, 1, 3, [bytes((0b11010000,))], plte=palette, extra=bytes((255, 255, 255, 128)), depth=2))
        self.assertEqual(list(pal[0]), [0, 0, 255, 128, 0, 255, 0, 255])
        # 16-bit RGBA keeps each sample's high byte; filter 1 (Sub) works on whole 8-byte pixels
        first, second = bytes((1, 9, 2, 9, 3, 9, 255, 9)), bytes((1, 0, 1, 0, 1, 0, 0, 0))
        wide = pixelart.read_png(png_raw(2, 1, 6, [first + second], filter_type=1, depth=16))
        self.assertEqual(list(wide[0]), [1, 2, 3, 255, 2, 3, 4, 255])
        with self.assertRaisesRegex(ValueError, "colour type 2, 4-bit"):
            pixelart.read_png(png_raw(1, 1, 2, [bytes(2)], depth=4))

    def test_bad_palette_index_filter_type_and_oversized_data_raise(self):
        with self.assertRaisesRegex(ValueError, "palette index 2"):
            pixelart.read_png(png_raw(1, 1, 3, [bytes((2,))], plte=bytes(6)))
        with self.assertRaisesRegex(ValueError, "filter type 5"):
            pixelart.read_png(png_raw(1, 1, 6, [bytes(4)], filter_type=5))
        # 4x4 RGBA needs 68 bytes; this IDAT inflates to 8 MiB of zeros
        bomb = png_raw(4, 4, 6, [bytes(16)] * 4)
        start = bomb.index(b"IDAT") - 4
        data = zlib.compress(bytes(8 * 1024 * 1024))
        idat = struct.pack(">I", len(data)) + b"IDAT" + data + struct.pack(">I", zlib.crc32(b"IDAT" + data) & 0xFFFFFFFF)
        end = bomb.index(b"IEND") - 4
        with self.assertRaisesRegex(ValueError, "larger than its 4x4 header"):
            pixelart.read_png(bomb[:start] + idat + bomb[end:])


class GlowMasks(Temp):
    def solid(self, width, height, colour, alpha=255, texels=None):
        image = pixelart.blank(width, height)
        for y in range(height):
            for x in range(width):
                if texels is None or (x, y) in texels:
                    pixelart.put(image, x, y, colour, alpha)
        return pixelart.png_bytes(image)

    def setUp(self):
        super().setUp()
        self.project = self.root / "mod"
        self.entity = self.project / "src/main/resources/assets/probe/textures/entity"
        (self.entity / "boss").mkdir(parents=True)

    def test_a_valid_mask_and_a_dim_base_warning(self):
        (self.entity / "boss/warden.png").write_bytes(self.solid(4, 4, (40, 40, 40)))
        (self.entity / "boss/warden_glowmask.png").write_bytes(self.solid(4, 4, (0, 255, 255), texels={(1, 2), (3, 3)}))
        (self.entity / "plain.png").write_bytes(self.solid(4, 4, (200, 200, 200)))
        result = texturecheck.check_textures(self.project)
        self.assertEqual(result["textures"], 2)
        self.assertEqual(result["glowmasks"], [{"base": "src/main/resources/assets/probe/textures/entity/boss/warden.png",
                                                "mask": "src/main/resources/assets/probe/textures/entity/boss/warden_glowmask.png",
                                                "size": [4, 4], "glow_texels": 2}])
        self.assertEqual(result["problems"], [])
        self.assertEqual([(w["check"], w["texels"], w["first"]) for w in result["warnings"]], [("glow-dimmer-than-mask", 2, [1, 2])])
        (self.entity / "boss/warden.png").write_bytes(self.solid(4, 4, (255, 255, 255)))
        self.assertEqual(texturecheck.check_textures(self.project)["warnings"], [])

    def test_mask_problems(self):
        (self.entity / "orphan_glowmask.png").write_bytes(self.solid(4, 4, (255, 0, 0)))
        (self.entity / "big.png").write_bytes(self.solid(8, 8, (9, 9, 9)))
        (self.entity / "big_glowmask.png").write_bytes(self.solid(4, 4, (255, 0, 0)))
        (self.entity / "dark.png").write_bytes(self.solid(4, 4, (9, 9, 9)))
        (self.entity / "dark_glowmask.png").write_bytes(self.solid(4, 4, (0, 0, 0), alpha=0))
        (self.entity / "junk.png").write_bytes(self.solid(4, 4, (9, 9, 9)))
        (self.entity / "junk_glowmask.png").write_bytes(b"not a png")
        found = {(p["check"], Path(p["file"]).name) for p in texturecheck.check_textures(self.project)["problems"]}
        self.assertEqual(found, {("mask-without-base", "orphan_glowmask.png"), ("mask-size", "big_glowmask.png"),
                                 ("mask-empty", "dark_glowmask.png"), ("mask-unreadable", "junk_glowmask.png")})

    def test_glow_layer_in_java_needs_a_mask(self):
        (self.entity / "warden.png").write_bytes(self.solid(4, 4, (9, 9, 9)))
        java = self.project / "src/main/java/dev/example/probe/client/WardenRenderer.java"
        java.parent.mkdir(parents=True)
        java.write_text("// addRenderLayer(new AutoGlowingGeoLayer<>(this));\nclass X extends AutoGlowingGeoLayer<T> {}\n", encoding="utf-8")
        self.assertEqual(texturecheck.check_textures(self.project)["problems"], [])
        java.write_text("addRenderLayer(new AutoGlowingGeoLayer<>(this));\n", encoding="utf-8")
        problems = texturecheck.check_textures(self.project)["problems"]
        self.assertEqual([(p["check"], p["file"]) for p in problems],
                         [("glow-layer-without-mask", "src/main/java/dev/example/probe/client/WardenRenderer.java")])

    def test_every_source_set_is_read(self):
        # Fabric's split environment: the renderer lives in src/client/java, client textures may sit in src/client/resources.
        java = self.project / "src/client/java/dev/example/probe/client/WardenRenderer.java"
        java.parent.mkdir(parents=True)
        java.write_text("addRenderLayer(new AutoGlowingGeoLayer<>(this));\n", encoding="utf-8")
        check = lambda: {(p["check"], Path(p["file"]).name) for p in texturecheck.check_textures(self.project)["problems"]}
        self.assertEqual(check(), {("glow-layer-without-mask", "WardenRenderer.java")})
        client = self.project / "src/client/resources/assets/probe/textures/entity"
        client.mkdir(parents=True)
        (client / "orphan_glowmask.png").write_bytes(self.solid(4, 4, (255, 0, 0)))
        self.assertEqual(check(), {("mask-without-base", "orphan_glowmask.png")})  # a mask exists now: the layer has one


if __name__ == "__main__":
    unittest.main()
