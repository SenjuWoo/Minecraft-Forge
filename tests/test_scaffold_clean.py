"""--no-examples scaffolds: main class named after the mod, no template example code, Git repository, safer extraction."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

# Hundreds of scaffolds run in the suite: Git is opted in only by the tests that check it.
os.environ.setdefault("MCFORGE_GIT", "0")

from mcforge import scaffold, workbench  # noqa: E402
from mcforge.scaffold import init_project  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALL_TARGETS = ("neoforge-1.21.1", "neoforge-26.3", "fabric-1.20.1", "fabric-1.21.1", "fabric-26.3", "forge-1.20.1", "forge-26.3")
LEFTOVERS = ("ExampleMod", "example_block", "HELLO", "MINECRAFT NAME", "ExampleMixin", "ExampleClientMixin", "Hello Fabric world")
BINARY = {".jar", ".png", ".nbt"}
# sha256 of every Java file a with-examples scaffold (mod-id probe, package dev.probe.mod, name Probe) wrote before the
# --no-examples cleanup existed: with examples the template stays as upstream ships it. Refresh only with a template update.
FABRIC_CLIENT = {"src/client/java/dev/probe/mod/client/ExampleModClient.java": "d690f24be0d426e134d6c3fa1a4b425a551d859edf3a79b45e4c33b38385a6b6",
                 "src/client/java/dev/probe/mod/client/mixin/ExampleClientMixin.java": "a20122ea89d9b7d4dc3195933e0fde7527cfcef5d8c97a6cd915b30df147671b",
                 "src/main/java/dev/probe/mod/mixin/ExampleMixin.java": "bea3b4ad670b0ef6a1fadafbd0928b1e4809c82fe1bfee26c6c573d970b96d2a"}
FABRIC_SMOKE = "src/gametest/java/dev/probe/mod/testing/LoadSmokeTest.java"
NEO_CLIENT = {"src/main/java/dev/probe/mod/ExampleModClient.java": "4e8d1894009cfae469c2140d5f8ff46c61f563fe5e641ec6c0809627b3553dad"}
MAIN = "src/main/java/dev/probe/mod/ExampleMod.java"
CONFIG = "src/main/java/dev/probe/mod/Config.java"
GOLDEN = {
    "fabric-1.20.1": {**FABRIC_CLIENT, FABRIC_SMOKE: "f3a90a9e63e444a83af7622b6984754bc8c15c5ef82736020a92b9bcb0206921",
                      MAIN: "fcb3e0dc4e1f87cfaa4e6a13bf5244f39f6c8135a044447c81e7628e5fe54881"},
    "fabric-1.21.1": {**FABRIC_CLIENT, FABRIC_SMOKE: "f3a90a9e63e444a83af7622b6984754bc8c15c5ef82736020a92b9bcb0206921",
                      MAIN: "fbd6de6f28b8950e30d24a7eaf1aea128a19def211e50a9c224766671a32dcb4"},
    "fabric-26.3": {**FABRIC_CLIENT, FABRIC_SMOKE: "bceb239c480ff3c3d47d34eb46c7139c679477226d1709bb18f0e7c02c33f235",
                    MAIN: "cf935f2b0a5e0a19e397fcaad99736dfa092b95b0edcb246c361ab5451733090"},
    "forge-1.20.1": {CONFIG: "b8bcaede75aaa14b08db0ac97eabaa9b601c8b7ab7f041c1825859f3ddd4fd3f",
                     MAIN: "3a00723dfc4fc7f1b909a08237211fb67ffafdc86e2996422196c71f50a31d73"},
    "forge-26.3": {CONFIG: "3e108a71c7ccf9b5f60d3e455404ee64b78e8c0d495a403fda7463713f074dab",
                   MAIN: "ca47872fb446e1f9030505fb33c21ad71cb781c19cdc6818fb1c95b2200a2176"},
    "neoforge-1.21.1": {**NEO_CLIENT, CONFIG: "4a8bf2ee2313bb639b3cafbdd33b5b52ba03c6cdcd7d3ff0af61763b1f3a9424",
                        MAIN: "cf5ddef4dddf3d42bf83340e1a895815fa5a20d64b4f8163c4e478a0416211d5"},
    "neoforge-26.3": {**NEO_CLIENT, CONFIG: "7063263df97af5216a61ac51febcdcf1071dcb7a95789688cce60cadd8fdbfd1",
                      MAIN: "a8f54a93bc4b1956b88016e39b6c02b1137b14e3481466ea36ca5599e092a35c"},
}


def project_files(project: Path):
    return [path for path in project.rglob("*") if path.is_file() and ".git" not in path.relative_to(project).parts]


class Temp(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)


class CleanScaffoldTests(Temp):
    def test_every_target_without_examples_has_no_example_leftovers(self):
        for target in ALL_TARGETS:
            with self.subTest(target=target):
                project = self.root / target
                result = init_project(project, "probe", "dev.probe.mod", "Probe", target_id=target, examples=False)
                self.assertNotIn("warnings", result)
                self.assertEqual(result["lock"]["main_class"], "dev.probe.mod.Probe")
                main = project / "src/main/java/dev/probe/mod/Probe.java"
                self.assertTrue(main.is_file())
                self.assertIn("public final class Probe" if target == "forge-26.3" else "public class Probe", main.read_text(encoding="utf-8"))
                self.assertFalse((project / CONFIG).exists())
                for path in project_files(project):
                    self.assertNotIn("Example", path.name, path)
                    if path.suffix in BINARY:
                        continue
                    text = path.read_text(encoding="utf-8")
                    for needle in LEFTOVERS:
                        self.assertNotIn(needle, text, f"{needle} in {path.relative_to(project)}")
                    if path.suffix == ".java":
                        self.assertEqual(text.count("{"), text.count("}"), path)
                        self.assertNotRegex(text, r"\bConfig\b|getUser\(\)")
                    if path.suffix == ".json":
                        json.loads(text)
                lang = project / "src/main/resources/assets/probe/lang/en_us.json"
                if lang.is_file():
                    self.assertFalse([key for key in json.loads(lang.read_text(encoding="utf-8")) if ".configuration." in key])
                agents = (project / "AGENTS.md").read_text(encoding="utf-8")
                self.assertNotIn(str(ROOT), agents)
                self.assertNotRegex(agents, r"[A-Za-z]:[\\/]|/home/|/Users/")
                self.assertIn("minecraft-forge doctor", agents)
                if target.startswith("fabric"):
                    metadata = json.loads((project / "src/main/resources/fabric.mod.json").read_text(encoding="utf-8"))
                    self.assertEqual(metadata["entrypoints"], {"main": ["dev.probe.mod.Probe"], "client": ["dev.probe.mod.client.ProbeClient"]})
                    self.assertTrue((project / "src/client/java/dev/probe/mod/client/ProbeClient.java").is_file())
                    self.assertEqual(json.loads((project / "src/main/resources/probe.mixins.json").read_text(encoding="utf-8"))["mixins"], [])
                if target.startswith("neoforge"):
                    client = (project / "src/main/java/dev/probe/mod/ProbeClient.java").read_text(encoding="utf-8")
                    self.assertIn("@Mod(value = Probe.MODID, dist = Dist.CLIENT)", client)
                    self.assertNotIn("EventBusSubscriber", client)

    def test_with_examples_the_template_java_is_byte_unchanged(self):
        for target in ALL_TARGETS:
            with self.subTest(target=target):
                project = self.root / target
                result = init_project(project, "probe", "dev.probe.mod", "Probe", target_id=target)
                self.assertEqual(result["lock"]["main_class"], "dev.probe.mod.ExampleMod")
                actual = {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in project.rglob("*.java")}
                self.assertEqual(actual, GOLDEN[target])

    def test_with_tests_and_quickstart_without_examples(self):
        result = init_project(self.root / "t", "horse", "dev.example.horse", "Horse Mod", with_tests=True, examples=False)
        self.assertEqual(result["lock"]["main_class"], "dev.example.horse.HorseMod")
        self.assertNotIn("warnings", result)
        quick = workbench.quickstart_project(self.root / "q", "qmob", "dev.example.qmob", "Q", examples=False)
        self.assertEqual(quick["lock"]["main_class"], "dev.example.qmob.Q")

    def test_main_class_name_falls_back_to_the_mod_id(self):
        self.assertEqual(scaffold.pascal_case("cave boars-2 mod"), "CaveBoars2Mod")
        cases = {"Cave Boars": "CaveBoars", "Mod": "BoarsMod", "Logger": "BoarsMod", "String": "BoarsMod", "3D Boars": "BoarsMod",
                 "Config": "BoarsMod", "Dist": "BoarsMod"}
        for name, expected in cases.items():
            with self.subTest(name=name):
                result = init_project(self.root / re.sub(r"\W", "_", name), "boars", "dev.example.boars", name, examples=False)
                self.assertEqual(result["lock"]["main_class"], f"dev.example.boars.{expected}")
                self.assertNotIn("warnings", result)

    def test_unexpected_template_code_is_kept_with_a_warning(self):
        with self.assertRaisesRegex(ValueError, "still referenced"):
            scaffold.clean_template_java('class A { void f() { LOGGER.info("HELLO there"); } }', "main")
        with self.assertRaisesRegex(ValueError, "comment or string"):
            scaffold.clean_template_java("class A {\n    // EVENT_BUS.register(this);\n}\n", "main")
        project = self.root / "odd"
        with patch.object(scaffold, "clean_template_java", side_effect=ValueError("odd template")):
            result = init_project(project, "probe", "dev.probe.mod", "Probe", target_id="neoforge-1.21.1", examples=False)
        self.assertIn("Kept the template's example config and setup code: odd template", result["warnings"])
        self.assertTrue((project / "src/main/java/dev/probe/mod/Config.java").is_file())
        self.assertEqual(result["lock"]["main_class"], "dev.probe.mod.Probe")

    def test_errors_name_the_value_and_a_valid_example(self):
        existing = self.root / "existing"
        existing.mkdir()
        with self.assertRaisesRegex(ValueError, "never overwritten") as caught:
            init_project(existing, "probe", "dev.probe.mod", "Probe")
        self.assertIn(str(existing), str(caught.exception))
        with self.assertRaisesRegex(ValueError, "parent must already exist") as caught:
            init_project(self.root / "missing" / "p", "probe", "dev.probe.mod", "Probe")
        self.assertIn(str(self.root / "missing"), str(caught.exception))
        for arguments, needle in ((("Cave-Boars", "dev.probe.mod", "Probe"), "'Cave-Boars'.*e\\.g\\. cave_boars"),
                                  (("probe", "Dev.Probe", "Probe"), "'Dev.Probe'.*e\\.g\\. dev\\.example\\.probe"),
                                  (("probe", "dev.probe.mod", "Probe!\n"), "'Probe!\\\\n'.*e\\.g\\. 'Probe'")):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, needle):
                init_project(self.root / "bad", *arguments)

    def test_zip_entry_with_a_drive_part_is_rejected(self):
        vendor = self.root / "vendor"
        vendor.mkdir()
        manifest = dict(workbench.verify_vendor())
        archive_path = vendor / manifest["archive"]
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("template/C:escaped.txt", "must never be extracted")
        manifest["sha256"] = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        (vendor / "manifest.json").write_text(json.dumps(manifest))
        with patch.object(workbench, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "Unsafe template archive path: 'template/C:escaped.txt'"):
                init_project(self.root / "project", "garden", "dev.woo.garden", "Garden")
        self.assertEqual([path.name for path in self.root.iterdir()], ["vendor"])


@unittest.skipUnless(shutil.which("git"), "git is not on PATH")
class GitTests(unittest.TestCase):
    def setUp(self):
        # Outside this repository: a project inside an existing work tree is never made a nested repository.
        self.temp = tempfile.TemporaryDirectory(prefix="mcforge-git-", ignore_cleanup_errors=True)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        if scaffold._git_in_work_tree(self.root):
            self.skipTest("the system temp directory is inside a Git work tree")

    def git(self, project, *arguments):
        return subprocess.run(["git", *arguments], cwd=project, capture_output=True, text=True, check=True).stdout

    def test_new_project_is_one_clean_commit_on_main(self):
        project = self.root / "repo"
        with patch.dict(os.environ, {"MCFORGE_GIT": "1"}):
            result = init_project(project, "probe", "dev.probe.mod", "Probe", examples=False)
        self.assertNotIn("warnings", result)
        self.assertTrue(result["git"]["initialized"], result["git"])
        self.assertRegex(result["git"]["commit"], r"^[0-9a-f]{40}$")
        self.assertIsNone(result["git"]["reason"])
        self.assertEqual(self.git(project, "status", "--porcelain"), "")
        self.assertEqual(self.git(project, "rev-list", "--count", "HEAD").strip(), "1")
        self.assertEqual(self.git(project, "rev-parse", "--abbrev-ref", "HEAD").strip(), "main")
        self.assertEqual(self.git(project, "log", "-1", "--format=%B").strip(), "Initial scaffold")
        self.assertIn("100755", self.git(project, "ls-files", "-s", "gradlew"))

    def test_without_an_identity_the_commit_uses_the_neutral_one(self):
        empty = self.root / "empty.gitconfig"
        empty.write_text("")
        environment = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_", "EMAIL"))}
        environment.update(MCFORGE_GIT="1", GIT_CONFIG_GLOBAL=str(empty), GIT_CONFIG_NOSYSTEM="1")
        project = self.root / "anonymous"
        with patch.dict(os.environ, environment, clear=True):
            result = init_project(project, "probe", "dev.probe.mod", "Probe", examples=False)
            self.assertRegex(result["git"]["commit"] or "", r"^[0-9a-f]{40}$", result["git"])
            self.assertEqual(self.git(project, "log", "-1", "--format=%an <%ae>|%cn <%ce>").strip(),
                             "mcforge <mcforge@localhost>|mcforge <mcforge@localhost>")

    def test_skips(self):
        with patch.dict(os.environ, {"MCFORGE_GIT": "0"}):
            result = init_project(self.root / "off", "probe", "dev.probe.mod", "Probe")
        self.assertEqual(result["git"], {"initialized": False, "commit": None, "reason": "MCFORGE_GIT=0"})
        self.assertFalse((self.root / "off/.git").exists())
        with patch.dict(os.environ, {"MCFORGE_GIT": "1"}):
            result = init_project(self.root / "kwarg", "probe", "dev.probe.mod", "Probe", git=False)
            self.assertFalse((self.root / "kwarg/.git").exists())
            self.assertEqual(result["git"]["reason"], "not requested")
            # A project inside an existing work tree is skipped. The fixture is its own work tree:
            # depending on this suite's own checkout having one fails wherever the suite runs from a
            # packaged install (no .git) or any other .git-less tree.
            work_tree = self.root / "wt"
            work_tree.mkdir()
            self.git(work_tree, "init", "-q")
            result = init_project(work_tree / "p", "probe", "dev.probe.mod", "Probe")
            self.assertEqual(result["git"]["reason"], "inside an existing Git work tree")
            self.assertFalse((work_tree / "p/.git").exists())
            later = self.root / "later"
            init_project(later, "probe", "dev.probe.mod", "Probe", git=False)
            (later / "extra.txt").write_text("written after init")
            committed = scaffold.commit_scaffold(later, "Initial scaffold")
        self.assertTrue(committed["initialized"] and committed["commit"], committed)
        self.assertEqual(self.git(later, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
