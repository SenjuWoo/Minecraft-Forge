import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from mcforge import modget, packcheck

TOML = 'modLoader = "javafml"\nloaderVersion = "[1,)"\nlicense = "MIT"\n[[mods]]\nmodId = "{0}"\nversion = "{1}"\n'


def jar_bytes(mod_id, version="1.0"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("META-INF/neoforge.mods.toml", TOML.format(mod_id, version))
    return buffer.getvalue()


class FakeModrinth:
    """urlopen stand-in: project, version list and file download from in-memory records."""

    def __init__(self, payload, versions, deps=()):
        self.payload, self.versions, self.deps, self.urls = payload, versions, dict(deps), []

    def __call__(self, request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        self.urls.append(url)
        if url.startswith("https://cdn.example/"):
            return io.BytesIO(self.payload)
        if "/version?" in url:
            return io.BytesIO(json.dumps(self.versions).encode())
        slug = url.rsplit("/", 1)[-1]
        if slug in self.deps:
            return io.BytesIO(json.dumps({"slug": self.deps[slug], "title": self.deps[slug]}).encode())
        return io.BytesIO(json.dumps({"slug": slug, "title": "Edit Tool", "license": {"id": "GPL-3.0-only"},
                                      "source_url": "https://github.com/example/edit"}).encode())


def version(number, payload, kind="release", date="2026-01-01", deps=()):
    return {"id": number, "version_number": number, "version_type": kind, "date_published": date,
            "dependencies": [{"dependency_type": "required", "project_id": d} for d in deps],
            "files": [{"filename": f"edit-{number}.jar", "primary": True, "size": len(payload),
                       "url": f"https://cdn.example/edit-{number}.jar", "hashes": {"sha512": hashlib.sha512(payload).hexdigest()}}]}


class ModAddTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.mods = Path(self.temp.name) / "game" / "mods"
        self.mods.mkdir(parents=True)
        self.payload = jar_bytes("edit", "2.0")

    def run_add(self, versions, apply=False, deps=(), **options):
        fake = FakeModrinth(self.payload, versions, deps)
        with patch("mcforge.modget.urllib.request.urlopen", fake):
            return modget.mod_add("edit", mods_dir=self.mods, minecraft="1.21.1", loader="neoforge", apply=apply, **options), fake

    def test_plan_picks_newest_release_and_writes_nothing(self):
        result, fake = self.run_add([version("2.0", self.payload, date="2026-02-01"),
                                     version("2.1-beta", self.payload, kind="beta", date="2026-03-01"),
                                     version("1.0", self.payload, date="2025-01-01")])
        self.assertEqual((result["version"], result["applied"], result["mod_ids"]), ("2.0", False, ["edit"]))
        self.assertEqual(list(self.mods.iterdir()), [])
        query = next(url for url in fake.urls if "/version?" in url)
        self.assertIn("neoforge", query)
        self.assertIn("1.21.1", query)

    def test_apply_backs_up_the_replaced_jar_and_is_idempotent(self):
        (self.mods / "edit-old.jar").write_bytes(jar_bytes("edit", "1.0"))
        result, _ = self.run_add([version("2.0", self.payload)], apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(sorted(p.name for p in self.mods.iterdir()), ["edit-2.0.jar"])
        backup = Path(result["backup"])
        self.assertTrue((backup / "edit-old.jar").is_file())
        again, _ = self.run_add([version("2.0", self.payload)], apply=True)
        self.assertTrue(again["already_installed"])

    def test_digest_mismatch_writes_nothing(self):
        bad = version("2.0", self.payload)
        bad["files"][0]["hashes"]["sha512"] = "0" * 128
        with self.assertRaisesRegex(ValueError, "sha512"):
            self.run_add([bad], apply=True)
        self.assertEqual(list(self.mods.iterdir()), [])

    def test_missing_required_dependency_blocks_apply_unless_allowed(self):
        versions = [version("2.0", self.payload, deps=("P1",))]
        plan, _ = self.run_add(versions, deps={"P1": "core-lib"})
        self.assertEqual(plan["dependencies"], [{"slug": "core-lib", "title": "core-lib", "status": "missing"}])
        with self.assertRaisesRegex(ValueError, "core-lib"):
            self.run_add(versions, apply=True, deps={"P1": "core-lib"})
        done, _ = self.run_add(versions, apply=True, deps={"P1": "core-lib"}, allow_mismatch=True)
        self.assertTrue(done["applied"])

    def test_no_release_for_target_is_named(self):
        with self.assertRaisesRegex(ValueError, "no release for neoforge 1.21.1"):
            self.run_add([version("2.1-beta", self.payload, kind="beta")])
        result, _ = self.run_add([version("2.1-beta", self.payload, kind="beta")], allow_prerelease=True)
        self.assertEqual(result["version_type"], "beta")

    def test_file_names_that_leave_the_mods_folder_are_refused(self):
        for name in ("../escaped.jar", "..\\escaped.jar", "sub/x.jar", "C:x.jar", "x.zip", "..jar"):
            with self.subTest(name=name):
                bad = version("2.0", self.payload)
                bad["files"][0]["filename"] = name
                with self.assertRaisesRegex(ValueError, "file name|no JAR file"):
                    self.run_add([bad], apply=True)
        self.assertEqual(list(self.mods.parent.iterdir()), [self.mods])
        self.assertEqual(list(self.mods.iterdir()), [])

    def test_dependency_installed_under_another_mod_id_is_found_by_hash(self):
        lib = jar_bytes("arch", "1.0")  # mod id differs from the Modrinth slug
        (self.mods / "arch.jar").write_bytes(lib)
        fake = FakeModrinth(self.payload, [version("2.0", self.payload, deps=("P1",))], {"P1": "arch-api"})
        lookups = []

        def answer(request, timeout=None):
            if getattr(request, "full_url", "").endswith("/version_files"):
                lookups.append(json.loads(request.data))
                return io.BytesIO(json.dumps({hashlib.sha512(lib).hexdigest(): {"project_id": "P1"}}).encode())
            return fake(request, timeout)
        with patch("mcforge.modget.urllib.request.urlopen", answer):
            result = modget.mod_add("edit", mods_dir=self.mods, minecraft="1.21.1", loader="neoforge")
        self.assertEqual(result["dependencies"][0]["status"], "present")
        self.assertEqual(lookups[0]["algorithm"], "sha512")

    def test_exactly_one_target(self):
        with self.assertRaisesRegex(ValueError, "exactly one target"):
            modget.mod_add("edit")


class PackcheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_mod_project_roots_version_and_own_namespace(self):
        project = self.root / "mod"
        (project / "src/main/resources/data").mkdir(parents=True)
        (project / "mcforge-project.json").write_text(json.dumps({"mod_id": "demo", "minecraft": "1.21.1"}), encoding="utf-8")
        resources = str(project / "src/main/resources")
        rows = [{"root": resources, "file": "data/demo/recipe/a.json", "line": 1, "column": 2, "severity": "warning",
                 "message": "Cannot find item “demo:ruby” (rule: undeclaredSymbol)"},
                {"root": resources, "file": "data/demo/recipe/a.json", "line": 1, "column": 9, "severity": "warning",
                 "message": "Cannot find item “othermod:gear” (rule: undeclaredSymbol)"},
                {"root": resources, "file": "data/demo/function/x.mcfunction", "line": 1, "column": 9, "severity": "error",
                 "message": "Expected a float"}]
        with patch("mcforge.packcheck.run_spyglass", return_value={"files": 2, "diagnostics": rows}) as run:
            result = packcheck.packcheck(project)
        self.assertEqual(run.call_args.args, ([project.resolve() / "src/main/resources"], "1.21.1"))
        self.assertEqual((len(result["problems"]), len(result["warnings"]), len(result["own_namespace_refs"])), (1, 1, 1))
        self.assertEqual(result["status"], "problems")
        self.assertEqual(result["problems"][0]["root"].replace("\\", "/"), "src/main/resources")

    def test_unknown_version_is_an_error_not_a_fallback(self):
        done = type("Done", (), {"returncode": 0, "stderr": "",
                                 "stdout": json.dumps({"ok": False, "unknown_version": "9.9", "known_releases": ["1.21.1"]})})()
        with patch("mcforge.packcheck.script_path", return_value=self.root / "s.mjs"), \
                patch("mcforge.packcheck.shutil.which", return_value="node"), \
                patch("mcforge.packcheck.subprocess.run", return_value=done), \
                self.assertRaisesRegex(ValueError, "does not know Minecraft 9.9"):
            packcheck.run_spyglass([self.root], "9.9")

    def test_rejects_a_folder_that_is_neither(self):
        with self.assertRaisesRegex(ValueError, "neither a mod project"):
            packcheck.packcheck(self.root)

    def test_missing_install_names_the_install_command(self):
        with patch("mcforge.packcheck.ai_tools_root", return_value=self.root), \
                self.assertRaisesRegex(ValueError, "ai-tools spyglass --install"):
            packcheck.script_path()


class WorldPainterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "h.png"
        self.image.write_bytes(b"\x89PNG")

    def test_platform_follows_the_game_version(self):
        from mcforge.worldpainter import platform_for
        self.assertEqual([platform_for(v) for v in ("1.21.1", "1.20.5", "1.20.4", "1.21.11", "26.1", "1.16.5", "1.12.2")],
                         ["JAVA_ANVIL_1_20_5", "JAVA_ANVIL_1_20_5", "JAVA_ANVIL_1_19", "JAVA_ANVIL_1_21_11", "JAVA_ANVIL_26_1",
                          "JAVA_ANVIL_1_15", "JAVA_ANVIL"])

    def test_refusals_before_any_run(self):
        from mcforge.worldpainter import export_world
        with self.assertRaisesRegex(ValueError, "exactly one destination"):
            export_world(self.image, minecraft="1.21.1")
        with self.assertRaisesRegex(ValueError, "--minecraft is required"):
            export_world(self.image, out=self.root)
        with self.assertRaisesRegex(ValueError, "--name"):
            export_world(self.image, out=self.root, minecraft="1.21.1", name="../x")
        (self.root / "taken").mkdir()
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            export_world(self.image, out=self.root, minecraft="1.21.1", name="taken")
        with patch("mcforge.__main__._worldpainter", return_value={"worldpainter": None, "wpscript": None}), \
                self.assertRaisesRegex(ValueError, "MCFORGE_WORLDPAINTER_HOME"):
            export_world(self.image, out=self.root, minecraft="1.21.1", name="fresh")

    def test_data_version_is_read_from_level_dat(self):
        import gzip
        import struct
        from mcforge.worldpainter import data_version
        level = self.root / "level.dat"
        level.write_bytes(gzip.compress(b"\x0a\x00\x00\x0a\x00\x04Data" + b"\x03\x00\x0bDataVersion" + struct.pack(">i", 3955) + b"\x00\x00"))
        self.assertEqual(data_version(level), 3955)


class PlanRoutes(unittest.TestCase):
    def routes(self, text):
        from mcforge.plan import plan
        result = plan(text)
        return result, [step.get("route") for step in result["steps"]]

    def test_adding_a_published_mod_needs_no_project(self):
        result, routes = self.routes("add worldedit to my atlauncher instance")
        self.assertIn("add a published mod to a pack", routes)
        self.assertFalse(result["mod_needed"])

    def test_building_a_mod_is_not_a_mod_add(self):
        _, routes = self.routes("make a new mod with a ruby sword and put it into my modpack")
        self.assertNotIn("add a published mod to a pack", routes)

    def test_deploying_the_projects_own_jar_stays_deploy(self):
        for text in ("deploy my mod to my instance", "deploy the mod into my instance", "install my mod into my instance"):
            with self.subTest(text=text):
                _, routes = self.routes(text)
                self.assertIn("deploy to an instance", routes)

    def test_crash_and_build_rules_are_unchanged(self):
        _, routes = self.routes("make a mod with a boss mob, my game crashes when it spawns")
        self.assertIn("character mob (GeckoLib)", routes)
        _, routes = self.routes("add worldedit to my instance, it crashes when a boss spawns")
        self.assertNotIn("character mob (GeckoLib)", routes)

    def test_heightmap_and_pack_validation_routes(self):
        result, routes = self.routes("turn this heightmap into a custom map with worldpainter")
        self.assertIn("custom map from a heightmap", routes)
        self.assertFalse(result["mod_needed"])
        result, _ = self.routes("validate my datapack recipes with spyglass")
        self.assertTrue(any("packcheck PATH" in command for step in result["steps"] for command in step.get("commands", [])))


if __name__ == "__main__":
    unittest.main()
