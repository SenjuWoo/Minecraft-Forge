"""The 2026-12-04/05 lesson inbox, folded in: one test class per finding.

Covers verify's git-ignore awareness, the pipeline rig/manifest fixes, model-check
folders, bare instance names, the devshots template fixes, the geo dezfight pass,
the player-skin preview rig, and the guide text the mock-player lessons landed in.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mcforge import launchers, modelcheck, pipeline, preview  # noqa: E402
from mcforge.pixelart import blank, put, read_png  # noqa: E402
from mcforge.verification import _inputs  # noqa: E402
from tests.test_pipeline_look import load_template  # noqa: E402


class Temp(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)


def _git(project: Path, *args):
    return subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, check=True)


@unittest.skipUnless(shutil.which("git"), "git is not on PATH")
class VerifyIgnoredFolders(Temp):
    """verify must not hash git-ignored working folders, nor refuse a junction that sits inside one."""

    def project(self):
        project = self.root / "proj"
        project.mkdir()
        (project / "build.gradle").write_text("// probe\n")
        (project / ".gitignore").write_text("refs/\nlinked/\n")
        _git(project, "init", "-q")
        return project

    def test_ignored_folder_is_not_an_input(self):
        project = self.project()
        refs = project / "refs"
        refs.mkdir()
        (refs / "r0.txt").write_text("x")
        (project / "src.txt").write_text("y")
        inputs = _inputs(project)
        self.assertNotIn("refs/r0.txt", inputs)
        self.assertIn("src.txt", inputs)
        self.assertIn(".gitignore", inputs)

    def test_one_listing_keeps_force_added_files_and_nested_patterns(self):
        project = self.project()
        (project / "refs").mkdir()
        (project / "refs" / "kept.txt").write_text("tracked")
        (project / "refs" / "loose.txt").write_text("ignored")
        _git(project, "add", "-f", "refs/kept.txt")
        (project / "src" / "deep").mkdir(parents=True)
        (project / "src" / ".gitignore").write_text("*.log\n!keep.log\n")
        for name in ("a.java", "b.log", "keep.log", "deep/c.log", "deep/d.java"):
            (project / "src" / name).write_text(name)
        inputs = set(_inputs(project))
        self.assertTrue({"refs/kept.txt", "src/a.java", "src/keep.log", "src/deep/d.java"} <= inputs, inputs)
        self.assertFalse({"refs/loose.txt", "src/b.log", "src/deep/c.log"} & inputs, inputs)

    def test_junction_inside_ignored_folder_does_not_refuse(self):
        project = self.project()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "o.txt").write_text("z")
        if os.name == "nt":
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "linked"), str(outside)],
                                  capture_output=True, text=True)
            if done.returncode != 0:
                self.skipTest("cannot create a junction here")
        else:
            os.symlink(outside, project / "linked")
        try:
            inputs = _inputs(project)   # must not raise
        except ValueError as error:
            # Keep the evidence in the failure: what git lists as ignored, on this platform.
            from mcforge.verification import _git_ignored, _own_repo_git
            git_exe = _own_repo_git(project)
            raise AssertionError(f"{error}\nown_git={git_exe!r} ignored={sorted(_git_ignored(project, git_exe))}") from error
        self.assertFalse(any(key.startswith("linked/") for key in inputs))

    def test_unignored_junction_still_refuses(self):
        project = self.project()
        outside = self.root / "outside2"
        outside.mkdir()
        if os.name == "nt":
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(project / "openlink"), str(outside)],
                                  capture_output=True, text=True)
            if done.returncode != 0:
                self.skipTest("cannot create a junction here")
        else:
            os.symlink(outside, project / "openlink")
        with self.assertRaisesRegex(ValueError, "does not follow links"):
            _inputs(project)


class LinkDirPatterns(Temp):
    """The pattern matcher for link folders (git check-ignore cannot match some of them on Linux)."""

    def match(self, files, rel):
        from mcforge.verification import _link_dir_ignored
        project = self.root / "proj"
        shutil.rmtree(project, ignore_errors=True)
        (project / ".git").mkdir(parents=True, exist_ok=True)
        for relative, text in files.items():
            path = project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return _link_dir_ignored(project, rel)

    def test_dir_only_basename_and_anchored(self):
        self.assertTrue(self.match({".gitignore": "linked/\n"}, "linked"))
        self.assertTrue(self.match({".gitignore": "linked\n"}, "a/linked"))
        self.assertTrue(self.match({".gitignore": "/linked\n"}, "linked"))
        self.assertFalse(self.match({".gitignore": "/linked\n"}, "a/linked"))
        self.assertFalse(self.match({".gitignore": "refs/\n"}, "linked"))

    def test_contents_only_pattern_and_negation(self):
        self.assertFalse(self.match({".gitignore": "linked/*\n"}, "linked"))
        self.assertFalse(self.match({".gitignore": "linked/\n!linked\n"}, "linked"))
        self.assertTrue(self.match({".gitignore": "linked/\n!linked\nlinked\n"}, "linked"))

    def test_nested_gitignore_overrides_root(self):
        files = {".gitignore": "a/linked/\n", "a/.gitignore": "!linked\n"}
        self.assertFalse(self.match(files, "a/linked"))
        self.assertTrue(self.match({".gitignore": "a/linked/\n"}, "a/linked"))

    def test_globs(self):
        self.assertTrue(self.match({".gitignore": "link*/\n"}, "linked"))
        self.assertTrue(self.match({".gitignore": "*/linked\n"}, "a/linked"))
        self.assertFalse(self.match({".gitignore": "*/linked\n"}, "linked"))


class RigLook(Temp):
    """rigtools.java(): a bone named 'look' must not duplicate the LOOK field; LOOK=None must generate."""

    def load(self):
        stub = types.ModuleType("probe_paths_stub")
        stub.PASCAL, stub.PACKAGE, stub.MOB = "Probe", "dev.probe", "probe"
        stub.PIPE = stub.MOB_DIR = ROOT
        stub.PRIMARY = "probe"
        stub.FLAT_PRIMARY = True
        sys.modules["probe_paths_stub"] = stub
        self.addCleanup(sys.modules.pop, "probe_paths_stub", None)
        src = (ROOT / "templates/pipeline/lib/rigtools.py").read_text(encoding="utf-8")
        src = src.replace("from . import paths", "paths = sys.modules['probe_paths_stub']")
        module = types.ModuleType("rigtools_probe")
        module.__dict__["sys"] = sys
        exec(compile(src, "rigtools.py", "exec"), module.__dict__)
        return module

    def manifest(self, look):
        return {"bones": [{"name": "body", "parent": None}, {"name": "look", "parent": "body"}],
                "look": look, "swap_groups": {}, "procedural": ["look_phys"], "springs": []}

    def test_bone_named_look_emits_one_field(self):
        out = self.load().java(self.manifest("look"))
        self.assertEqual(out.count("String LOOK ="), 1)
        self.assertIn('public static final String LOOK = "look";', out)

    def test_no_look_bone_emits_null(self):
        out = self.load().java(self.manifest(None))
        self.assertIn("public static final String LOOK = null;", out)

    def test_named_look_bone_references_its_constant(self):
        out = self.load().java({**self.manifest("head_look"),
                                "bones": [{"name": "head_look", "parent": None}]})
        self.assertIn("public static final String LOOK = HEAD_LOOK;", out)


class PipelineManifest(Temp):
    """Scaffolding leaves mcforge-project.json alone, mobs are discovered from folders, cross-drive paths work."""

    def fake_project(self):
        project = self.root / "source"
        project.mkdir(parents=True)
        lock = {"mod_id": "probe", "package": "dev.probe", "family": "neoforge-mdg", "minecraft": "1.21.1"}
        (project / "mcforge-project.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        return project

    def test_scaffold_does_not_edit_project_manifest(self):
        project = self.fake_project()
        before = (project / "mcforge-project.json").read_bytes()
        result = pipeline.add_pipeline(project, "cave_stalker")
        self.assertEqual((project / "mcforge-project.json").read_bytes(), before)
        target = Path(result["pipeline"])
        config = json.loads((target / "pipeline.json").read_text(encoding="utf-8"))
        self.assertNotIn("mobs", config)
        again = pipeline.add_pipeline(project, "mire_hound", add=True)
        self.assertIn("mobs/mire_hound/rig.py", again["created"])
        self.assertEqual((project / "mcforge-project.json").read_bytes(), before)

    @unittest.skipUnless(os.name == "nt", "cross-drive relpath only fails on Windows")
    def test_cross_drive_paths_are_absolute_not_refused(self):
        self.assertEqual(pipeline._rel_or_abs(Path("C:/scratch/pipe"), Path("Z:/proj")), "C:/scratch/pipe")
        self.assertEqual(pipeline._rel_or_abs(Path("Z:/proj/pipe"), Path("Z:/proj")), "pipe")

    def test_paths_discovers_mobs_from_folders(self):
        pipe = self.root / "pipe"
        (pipe / "lib").mkdir(parents=True)
        shutil.copy(ROOT / "templates/pipeline/lib/paths.py", pipe / "lib/paths.py")
        (pipe / "mobs" / "mire_hound").mkdir(parents=True)
        (pipe / "mobs" / "mire_hound" / "rig.py").write_text("# rig\n", encoding="utf-8")
        (pipe / "pipeline.json").write_text(json.dumps(
            {"mod_id": "probe", "mob": "cave_stalker", "package": "dev.probe", "project": "../source",
             "mobs": ["legacy_mob"]}), encoding="utf-8")
        import importlib.util
        spec = importlib.util.spec_from_file_location("probe_paths", pipe / "lib/paths.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.MOBS, ["cave_stalker", "mire_hound", "legacy_mob"])


class ModelCheckFolder(Temp):
    """model-check walks a folder and skips elementless models instead of failing on them."""

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def geo(self, clash):
        cubes = [{"origin": [-4, 0, -4], "size": [8, 8, 8]}]
        cubes.append({"origin": [0, 0, 0], "size": [4, 8, 4] if clash else [4, 8, 4]})
        if not clash:
            cubes[1]["origin"] = [8, 0, 0]   # clear of the first cube
        return json.dumps({"minecraft:geometry": [{"description": {"identifier": "probe:x"},
                                                  "bones": [{"name": "body", "pivot": [0, 0, 0], "cubes": cubes}]}]})

    def test_folder_walk_reports_skipped_and_findings(self):
        self.write("assets/probe/geo/entity/clean.geo.json", self.geo(False))
        self.write("assets/probe/geo/entity/clash.geo.json", self.geo(True))
        self.write("assets/probe/models/item/thing.json", '{"parent": "minecraft:item/generated"}')
        result = modelcheck.check_path(self.root / "assets")
        self.assertEqual(result["models"], 2)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertIn("without elements", result["skipped"][0]["reason"])
        self.assertEqual(result["status"], "z_fighting")
        self.assertGreaterEqual(result["z_fighting"], 1)

    def test_elementless_single_file_is_skipped_not_failed(self):
        path = self.write("models/block/only.json", '{"parent": "minecraft:block/cube_all"}')
        result = modelcheck.check_path(path)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["z_fighting"], [])

    def test_folder_without_models_is_an_error(self):
        (self.root / "empty").mkdir()
        with self.assertRaisesRegex(ValueError, "No model files"):
            modelcheck.check_path(self.root / "empty")


class InstanceNames(Temp):
    """--instance accepts the bare name from plans, resolved against the launcher roots."""

    def launcher_root(self, name):
        instance = self.root / name / "instances" / "WooVoid"
        (instance / "mods").mkdir(parents=True)
        (instance / "instance.json").write_text(json.dumps(
            {"launcher": {"name": "WooVoid", "version": "1.21.1",
                          "loaderVersion": {"type": "neoforge", "version": "21.1.265"}}}), encoding="utf-8")
        return self.root / name, instance

    def test_bare_name_resolves(self):
        root, instance = self.launcher_root("atl")
        self.assertEqual(launchers.resolve_instance(Path("WooVoid"), roots=[root]), instance)
        self.assertEqual(launchers.resolve_instance(Path("woovoid"), roots=[root]), instance)

    def test_path_and_existing_folder_stay_untouched(self):
        root, instance = self.launcher_root("atl")
        self.assertEqual(launchers.resolve_instance(instance, roots=[root]), instance)
        missing = self.root / "elsewhere" / "WooVoid"
        self.assertEqual(launchers.resolve_instance(missing, roots=[root]), missing)

    def test_unknown_name_names_the_cure(self):
        root, _ = self.launcher_root("atl")
        with self.assertRaisesRegex(ValueError, "No launcher instance named 'Nope'.*instances"):
            launchers.resolve_instance(Path("Nope"), roots=[root])

    def test_ambiguous_name_refuses(self):
        one, _ = self.launcher_root("one")
        two, _ = self.launcher_root("two")
        with self.assertRaisesRegex(ValueError, "several instances"):
            launchers.resolve_instance(Path("WooVoid"), roots=[one, two])


class DevshotsTemplate(unittest.TestCase):
    """The scaffolded driver: audio by mod id, locate above the surface, player camera stand, HUD overflow."""

    @classmethod
    def setUpClass(cls):
        cls.engine = (ROOT / "templates/devshots/DevShots.java").read_text(encoding="utf-8")
        cls.scenes = (ROOT / "templates/devshots/DevScenes.java").read_text(encoding="utf-8")

    def test_audio_namespace_is_the_mod_id_not_the_subject(self):
        self.assertIn("String namespace = DevShots.MOD_ID;", self.scenes)
        self.assertNotIn("ResourceLocation.parse(DevShots.SUBJECT)", self.scenes)
        self.assertIn("mcforge.devshots.modid", self.engine)
        from mcforge.devshots import gradle_block
        self.assertIn("mcforge.devshots.modid', 'probe'", gradle_block("probe"))

    def test_locate_flies_above_the_surface_not_below_it(self):
        self.assertIn("level.getHeight(Heightmap.Types.WORLD_SURFACE", self.engine)

    def test_player_camera_stand(self):
        self.assertIn("EntityType.ARMOR_STAND.create(mc.level)", self.engine)
        self.assertIn("mc.setCameraEntity(stand)", self.engine)
        self.assertIn("mc.setCameraEntity(mc.player)", self.engine)
        self.assertIn("Script shotPlayer(", self.engine)
        self.assertIn("Script restoreCamera(", self.engine)

    def test_hud_shot_and_overflow_trace(self):
        self.assertIn("static void hudRow(", self.engine)
        self.assertIn("overflow=", self.engine)
        self.assertIn("Script shotHud(", self.engine)
        self.assertIn("shotHud", self.scenes)


def _have_numpy():
    import importlib.util
    return importlib.util.find_spec("numpy") is not None and importlib.util.find_spec("PIL") is not None


@unittest.skipUnless(_have_numpy(), "numpy and Pillow are needed for the pipeline templates")
class Dezfight(unittest.TestCase):
    """Generated geo: coplanar same-frame faces are separated by inflating the smaller cube."""

    @classmethod
    def setUpClass(cls):
        cls.V = load_template("voxel")

    def cube(self, name, lo, hi):
        return self.V.Cube(name, name, "body", tuple(lo), tuple(hi),
                           ["north", "south", "east", "west", "up", "down"], 2)

    def test_coplanar_pair_inflates_the_smaller_cube(self):
        big = self.cube("big", (-4, 0, -4), (4, 8, 4))
        small = self.cube("small", (-2, 0, -2), (2, 8, 2))
        self.assertEqual(self.V.dezfight([big, small]), 1)
        self.assertEqual(big.inflate, 0.0)
        self.assertEqual(small.inflate, 0.03)
        # the shared top plane is now 0.03 apart, outside model-check's 0.01 window
        self.assertGreater((small.hi[1] + small.inflate) - (big.hi[1] + big.inflate), 0.01)

    def test_clean_cubes_are_untouched(self):
        a = self.cube("a", (-4, 0, -4), (0, 8, 4))
        b = self.cube("b", (0.05, 0, -4), (4, 8, 4))
        self.assertEqual(self.V.dezfight([a, b]), 0)
        self.assertEqual((a.inflate, b.inflate), (0.0, 0.0))


class SkinRig(Temp):
    """preview.player_skin_rig renders a 64x64 skin (and its second layers) without the game."""

    def test_skin_renders_face_and_torso_colours(self):
        skin = blank(64, 64)

        def fill(x0, y0, w, h, colour):
            for y in range(y0, y0 + h):
                for x in range(x0, x0 + w):
                    put(skin, x, y, colour)

        fill(8, 8, 8, 8, (210, 40, 40, 255))     # head front
        fill(20, 20, 8, 12, (40, 200, 60, 255))  # torso front
        out = self.root / "skin.png"
        preview.preview_rig(preview.player_skin_rig(), skin, out, size=128)
        pic = read_png(out.read_bytes())
        width, height = len(pic[0]) // 4, len(pic)

        def texel(x, y):
            return pic[y][x * 4:x * 4 + 4]

        def dominant(band):
            for y in range(*band):
                for x in range(width // 4, 3 * width // 4):
                    r, g, b, a = texel(x, y)
                    if a and r > 1.6 * max(g, b) + 20:
                        return True
            return False

        def greenish(band):
            for y in range(*band):
                for x in range(width // 4, 3 * width // 4):
                    r, g, b, a = texel(x, y)
                    if a and g > 1.6 * max(r, b) + 20:
                        return True
            return False

        self.assertTrue(dominant((height // 8, height // 3)), "no red face pixels in the upper band")
        self.assertTrue(greenish((height // 3, 2 * height // 3)), "no green torso pixels in the middle band")

    def test_slim_arms_are_narrower(self):
        classic = preview.player_skin_rig()["parts"][2]["cubes"][0]
        slim = preview.player_skin_rig(slim=True)["parts"][2]["cubes"][0]
        self.assertEqual(classic["size"], (4, 12, 4))
        self.assertEqual(slim["size"], (3, 12, 4))

    def test_offsets_and_pivots_are_player_models(self):
        parts = {part["name"]: part for part in preview.player_skin_rig()["parts"]}
        self.assertEqual([cube["uv"] for cube in parts["leg_right"]["cubes"]], [(0, 16), (0, 32)])
        self.assertEqual([cube["uv"] for cube in parts["leg_left"]["cubes"]], [(16, 48), (0, 48)])
        self.assertEqual((parts["leg_right"]["pivot"], parts["leg_left"]["pivot"]), ((-1.9, 12, 0), (1.9, 12, 0)))
        self.assertFalse(any(cube["mirror"] for part in parts.values() for cube in part["cubes"]))
        self.assertEqual(preview.player_skin_rig(slim=True)["parts"][3]["pivot"], (5, 2.5, 0))


class GuideText(unittest.TestCase):
    """The mock-player and preview lessons landed in the guides, where the next session reads them."""

    def test_testing_guide_carries_the_survival_mock_recipe(self):
        text = (ROOT / "docs/TESTING.md").read_text(encoding="utf-8")
        self.assertIn("sync_attachments", text)
        self.assertIn("CommonListenerCookie.createInitial", text)
        self.assertIn("GameType.SURVIVAL", text)
        self.assertIn("sibling folder", text)   # parallel worktrees

    def test_entities_guide_carries_skin_previews(self):
        text = (ROOT / "docs/ENTITIES.md").read_text(encoding="utf-8")
        self.assertIn("player_skin_rig", text)


if __name__ == "__main__":
    unittest.main()
