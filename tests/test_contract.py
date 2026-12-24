"""The CLI contract an agent relies on: JSON in, JSON out, stable exit codes, errors that show the right call."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcforge import __main__ as cli
from mcforge import __version__, install, verification, workbench

ROOT = Path(__file__).resolve().parents[1]


def run(arguments):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(arguments)
    return code, out.getvalue(), err.getvalue()


class Temp(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "local/test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)


class UsageErrors(unittest.TestCase):
    def test_unknown_command_is_json_with_an_example(self):
        code, out, err = run(["frobnicate"])
        self.assertEqual((code, out), (2, ""))
        error = json.loads(err)
        self.assertIn("frobnicate", error["error"])
        self.assertTrue(error["usage"].startswith("minecraft-forge"))
        self.assertIn("minecraft-forge", error["example"])

    def test_near_miss_names_the_command(self):
        error = json.loads(run(["preflite", "--instance", "x"])[2])
        self.assertEqual(error["did_you_mean"][0], "preflight")

    def test_bad_choice_lists_choices_and_the_commands_example(self):
        code, _, err = run(["add", "proj", "widget", "thing"])
        error = json.loads(err)
        self.assertEqual(code, 2)
        self.assertIn("mob", error["choices"])
        self.assertEqual(error["example"], cli.EXAMPLES["add"])
        self.assertEqual(error["help"], "minecraft-forge add --help")

    def test_unknown_option_gets_its_commands_example(self):
        error = json.loads(run(["verify", ".", "--bogus"])[2])
        self.assertEqual(error["example"], cli.EXAMPLES["verify"])
        self.assertTrue(error["usage"].startswith("minecraft-forge verify"))
        self.assertEqual(json.loads(run(["--bogus"])[2])["example"], cli.EXAMPLES["plan"])

    def test_texture_check_refuses_a_folder_that_is_not_a_project(self):
        code, out, err = run(["texture-check", str(ROOT / "local" / "no-such-project")])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no-such-project", json.loads(err)["error"])

    def test_missing_required_option_is_json(self):
        code, _, err = run(["init", "somewhere"])
        self.assertEqual(code, 2)
        self.assertIn("--mod-id", json.loads(err)["error"])

    def test_every_command_has_an_example_that_parses(self):
        parser = cli.parser()
        commands = set(json.loads(run(["capabilities"])[1])["commands"])
        self.assertEqual(commands, set(cli.EXAMPLES))
        for name, example in cli.EXAMPLES.items():
            with self.subTest(command=name):
                words = shlex.split(example)
                self.assertEqual(words[:2], ["minecraft-forge", name])
                self.assertEqual(parser.parse_args(words[1:]).command, name)

    def test_every_command_accepts_json(self):
        capabilities = json.loads(run(["capabilities", "--full", "--json"])[1])
        for name, command in capabilities["commands"].items():
            flags = {argument["name"] for argument in command["arguments"]}
            self.assertIn("--json", flags, name)

    def test_capabilities_brief_one_command_and_full(self):
        brief = json.loads(run(["capabilities"])[1])
        self.assertTrue(all(isinstance(text, str) for text in brief["commands"].values()))
        self.assertIn("capabilities COMMAND", brief["next"])
        one = json.loads(run(["capabilities", "verify"])[1])
        self.assertEqual(one["command"], "verify")
        self.assertIn("--load", {argument["name"] for argument in one["arguments"]})
        full = json.loads(run(["capabilities", "--full"])[1])
        self.assertEqual(set(full["commands"]), set(brief["commands"]))
        self.assertNotIn("next", full)


class Truthful(unittest.TestCase):
    def test_changelog_leads_with_the_version(self):
        heading = re.search(r"(?m)^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertEqual(heading[1], __version__)

    def test_documented_options_exist(self):
        commands = json.loads(run(["capabilities", "--full"])[1])["commands"]
        files = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "skills/minecraft-forge/SKILL.md", *sorted((ROOT / "docs").glob("*.md"))]
        wrong = []
        for path in files:
            for span in re.findall(r"`([^`\n]+)`", path.read_text(encoding="utf-8")):
                for prefix in ("python -m mcforge ", "Minecraft-Forge.ps1 ", "minecraft-forge "):
                    span = span.removeprefix(prefix)
                words = span.split()
                if not words or words[0] not in commands:
                    continue
                known = {argument["name"] for argument in commands[words[0]]["arguments"]} | {"--help", "--debug"}
                wrong += [f"{path.name}: {words[0]} {flag}" for flag in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)", span)
                          if flag not in known]
        self.assertEqual(wrong, [])

    def test_parser_choice_lists_match_their_owners(self):
        from mcforge import assets, content, names, pixelart
        self.assertEqual(names.STYLES, tuple(assets.STYLES))
        self.assertEqual(names.CONTENT_KINDS, tuple(content.KINDS))
        self.assertEqual(names.PALETTES, tuple(pixelart.PALETTES))

    def test_help_does_not_load_the_generators(self):
        code = ("import sys; from mcforge import __main__ as cli; cli.parser(); "
                "print(sorted(name for name in sys.modules if name.startswith('mcforge.')))")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "['mcforge.__main__', 'mcforge.names', 'mcforge.workbench']", done.stderr)

    def test_every_kit_can_be_asked_for(self):
        from mcforge.kit import KITS
        actions = next(a for a in cli.parser()._actions if getattr(a, "choices", None)).choices["kit"]._actions
        self.assertEqual(set(next(a for a in actions if a.dest == "kit").choices), set(KITS))

    def test_documented_guides_exist(self):
        for name, file in cli.GUIDES.items():
            self.assertTrue((ROOT / "docs" / file).is_file(), name)


class QuietOnSuccess(unittest.TestCase):
    def test_progress_lines_stay_off_a_captured_stderr(self):
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream), patch.dict(os.environ, {"MCFORGE_INFO": ""}):
            workbench.progress("Gradle log: x")
        self.assertEqual(stream.getvalue(), "")
        with contextlib.redirect_stderr(stream), patch.dict(os.environ, {"MCFORGE_INFO": "on"}):
            workbench.progress("Gradle log: x")
        self.assertEqual(stream.getvalue(), "Gradle log: x\n")

    def test_metadata_commands_leave_stderr_empty(self):
        for arguments in (["doctor"], ["targets"], ["capabilities"], ["plan", "a ruby block"], ["guide", "list"]):
            done = subprocess.run([sys.executable, "-m", "mcforge", *arguments], cwd=ROOT, capture_output=True, text=True,
                                  encoding="utf-8")
            with self.subTest(command=arguments[0]):
                self.assertEqual(done.stderr, "")
                json.loads(done.stdout)


class Doctor(unittest.TestCase):
    def test_checks_are_split_by_cause_and_failures_carry_a_fix(self):
        with patch.object(cli, "java_candidates", return_value=[]):
            result = cli.doctor()
        self.assertEqual(set(result["checks"]), {"toolchain", "payload", "discovery"})
        self.assertFalse(result["ready"])
        failed = {row["check"]: row for row in result["failures"]}
        self.assertIn("setup-java --major 21", failed["toolchain.jdk"]["fix"])
        self.assertTrue(all(row["ok"] for row in result["checks"]["payload"]))

    def test_a_probe_that_timed_out_beside_others_is_asked_again_alone(self):
        calls = []

        def probe(home):
            calls.append(home)
            return {"home": home, "error": "Command 'java -version' timed out after 15 seconds"} if calls.count(home) == 1 else {"home": home}
        self.assertEqual(workbench.check_javas(["a", "b"], probe), [{"home": "a"}, {"home": "b"}])

    def test_skill_copies_compare_by_content_and_never_make_it_unready(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "local") as folder:
            same, other = Path(folder) / "same", Path(folder) / "other"
            for home in (same, other):
                (home / "minecraft-forge").mkdir(parents=True)
                (home / "minecraft-forge" / "SKILL.md").write_bytes((ROOT / "skills/minecraft-forge/SKILL.md").read_bytes())
            # Same version text, one changed byte: drift is found by content, not by a version stamp.
            (other / "minecraft-forge" / "SKILL.md").write_bytes((ROOT / "skills/minecraft-forge/SKILL.md").read_bytes() + b" ")
            with patch.dict(os.environ, {"MCFORGE_SKILL_DIRS": os.pathsep.join([str(same), str(other)])}), \
                    patch.object(cli, "SKILL_HOMES", ()), patch("mcforge.install.default_root", return_value=ROOT):
                row = cli.skill_copies_row(lambda name, ok, detail, fix=None: {"id": name, "ok": ok, "detail": detail, "fix": fix})
            self.assertFalse(row["ok"])
            self.assertIn(str(other / "minecraft-forge"), row["detail"])
            self.assertNotIn(str(same / "minecraft-forge"), row["detail"])
            self.assertIn("install --force", row["fix"])

    def test_configured_paths_that_are_gone_are_named(self):
        with patch.dict(os.environ, {"MCFORGE_WORLDPAINTER_HOME": str(ROOT / "local" / "no-such-folder"), "MCFORGE_GUIDES": ""}):
            row = cli.configured_paths_row(lambda name, ok, detail, fix=None: {"id": name, "ok": ok, "detail": detail, "fix": fix})
            self.assertFalse(row["ok"])
            self.assertIn("MCFORGE_WORLDPAINTER_HOME", row["detail"])
            with patch.object(cli, "java_candidates", return_value=[]), patch("mcforge.__main__.verify_vendor") as vendor:
                vendor.return_value = {"neo_version": "x", "commit": "c", "sha256": "s"}
                result = cli.doctor()
            self.assertIn("discovery.configured_paths", {row["check"] for row in result["failures"]})
            self.assertTrue(all(row["ok"] for row in result["checks"]["payload"]))

    def test_a_damaged_template_is_a_payload_failure(self):
        with patch("mcforge.targets.verify_all_templates", side_effect=ValueError("Template hash mismatch: x.zip")):
            result = cli.doctor()
        self.assertFalse(result["ready"])
        self.assertEqual(result["failures"][0]["check"], "payload.templates")
        self.assertIn("install --force", result["failures"][0]["fix"])


class Guards(Temp):
    def test_relative_output_inside_an_instance_is_refused(self):
        instance = self.root / "instance"
        (instance / "mods").mkdir(parents=True)
        (instance / "instance.json").write_text("{}", encoding="utf-8")
        previous = os.getcwd()
        os.chdir(instance / "mods")
        try:
            with self.assertRaisesRegex(ValueError, "launcher instance"):
                workbench.guard_output(Path("report.json"))
        finally:
            os.chdir(previous)

    def test_verify_names_the_missing_folder_and_writes_nothing_into_a_non_project(self):
        code, _, err = run(["verify", str(self.root / "absent")])
        self.assertEqual(code, 2)
        self.assertIn(str(self.root / "absent"), json.loads(err)["error"])
        (self.root / "notes.txt").write_text("x", encoding="utf-8")
        code, _, err = run(["verify", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("mcforge-project.json", json.loads(err)["error"])
        self.assertFalse((self.root / "build").exists())

    def test_target_that_contradicts_the_loader_is_refused(self):
        from mcforge.targets import select_target
        with self.assertRaisesRegex(ValueError, "contradicts"):
            select_target("fabric", None, "neoforge-1.21.1")
        self.assertEqual(select_target("neoforge", "1.21.1", "neoforge-1.21.1")["id"], "neoforge-1.21.1")

    def test_install_root_above_the_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside the source tree"):
            install.install_toolkit(ROOT.parent, force=True)

    def test_install_does_not_replace_a_folder_that_is_not_an_install(self):
        target = self.root / "documents"
        target.mkdir()
        (target / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not a Minecraft Forge install"):
            install.install_toolkit(target, force=True)
        self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "mine")


class VerifyFailure(unittest.TestCase):
    def test_report_lists_each_cause_with_its_check_and_file(self):
        receipt = {"status": "failed", "run_id": "abc", "stage": "tests-build", "tiers": {"compile": "pending"},
                   "commands": [{"log": "P/build/mcforge/verification/abc/tests-build.log"}]}
        message = ("Gradle runGameTestServer build exited 1; see x.log\n  cause: RubyBlock.java:12: cannot find symbol\n"
                   "  cause: probe.arenatests.stands failed! Expected Smooth Stone")
        report = verification.failure_report(Path("P"), receipt, message)
        self.assertEqual(report["failed_check"], "tests-build")
        self.assertEqual(report["failures"][0], {"check": "tests-build", "file": "RubyBlock.java:12", "cause": "cannot find symbol"})
        self.assertEqual(report["failures"][1]["file"], receipt["commands"][0]["log"])
        self.assertTrue(report["receipt"].endswith("receipt.json"))

    def test_cli_prints_the_report_on_stdout_and_one_error_line_on_stderr(self):
        report = {"status": "failed", "error": "Gradle build exited 1", "failures": [{"check": "build", "file": "a.log", "cause": "x"}]}
        with patch("mcforge.verification.verify_project", side_effect=verification.VerificationFailed("Gradle build exited 1", report)):
            code, out, err = run(["verify", "proj"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["failures"][0]["cause"], "x")
        self.assertEqual(json.loads(err), {"error": "Gradle build exited 1"})


class MachineLock(Temp):
    def lock_script(self, code):
        script = self.root / "lock.py"
        script.write_text("import sys\nopen(sys.argv[0] + '.calls', 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                          f"print('busy: screen is held by other-run')\nsys.exit({code} if sys.argv[1] == 'acquire' else 0)\n",
                          encoding="utf-8")
        return script

    def client_run(self, script):
        project = self.root / "mod"
        project.mkdir(exist_ok=True)
        receipt = {"commands": [], "warnings": [], "tiers": {}}
        environment = {"MCFORGE_MACHINE_LOCK": str(script), "MCFORGE_MACHINE_LOCK_WAIT": "0"}
        with patch.dict(os.environ, environment), patch("mcforge.devshots.set_early_window"), \
                patch("mcforge.devshots.set_scenes", return_value=None), patch("mcforge.devshots.set_world", return_value=None), \
                patch.object(verification, "_save"), patch.object(verification, "run_gradle", side_effect=RuntimeError("ran")) as gradle:
            try:
                verification._client_run(project, self.root, receipt, self.root, {})
            except (RuntimeError, ValueError) as error:
                return error, gradle.called, receipt
        self.fail("the client run returned")

    def empty_script_run(self, world, scenes, steps):
        project = self.root / "mod"
        project.mkdir(exist_ok=True)
        receipt = {"commands": [], "warnings": [], "tiers": {}}

        def gradle(_project, _tasks, _home, log_path=None, timeout=None):
            Path(log_path).write_text(f"[DevShots/]: MCFORGE-DEVSHOTS script steps={steps}\n"
                                      f"[DevShots/]: MCFORGE-DEVSHOTS done 0 subject=minecraft:pig scenes={scenes or 'all'}\n",
                                      encoding="utf-8")
            return 0

        with patch.dict(os.environ, {"MCFORGE_MACHINE_LOCK": "off"}), patch("mcforge.devshots.set_early_window"), \
                patch("mcforge.devshots.set_scenes", return_value=scenes), patch("mcforge.devshots.set_world", return_value=world), \
                patch.object(verification, "_save"), patch.object(verification, "_inputs", return_value={}), \
                patch.object(verification, "run_gradle", side_effect=gradle):
            with self.assertRaises(ValueError) as caught:
                verification._client_run(project, self.root, receipt, self.root, {})
        return str(caught.exception)

    def test_a_normal_world_without_scenes_names_the_empty_script(self):
        message = self.empty_script_run("normal", None, 0)
        self.assertIn("script steps=0", message)
        self.assertIn("NORMAL_WORLD", message)
        self.assertNotIn("but 0 were found", message)

    def test_a_scene_filter_that_matches_nothing_names_the_filter(self):
        message = self.empty_script_run("flat", "nosuchscene", 14)
        self.assertIn("took no screenshots", message)
        self.assertIn("--scenes nosuchscene", message)

    def test_a_held_screen_stops_the_client_before_it_starts(self):
        error, started, _ = self.client_run(self.lock_script(3))
        self.assertIsInstance(error, ValueError)
        self.assertIn("other-run", str(error))
        self.assertIn("MCFORGE_MACHINE_LOCK=off", str(error))
        self.assertFalse(started)

    def test_the_lock_is_taken_for_the_run_and_released_when_it_fails(self):
        script = self.lock_script(0)
        error, started, receipt = self.client_run(script)
        self.assertEqual((str(error), started, receipt["machine_lock"]), ("ran", True, "held"))
        calls = Path(str(script) + ".calls").read_text(encoding="utf-8").splitlines()
        self.assertEqual([call.split()[:2] for call in calls], [["acquire", "screen"], ["release", "screen"]])
        self.assertIn(f"--pid {os.getpid()}", calls[0])

    def test_no_lock_tool_is_not_an_error(self):
        with patch.dict(os.environ, {"MCFORGE_MACHINE_LOCK": "off"}):
            self.assertIsNone(verification.machine_lock_tool())
        with patch.dict(os.environ, {"MCFORGE_MACHINE_LOCK": "", "LOCALAPPDATA": str(self.root)}):
            self.assertIsNone(verification.machine_lock_tool())


class Packaging(Temp):
    def test_untracked_product_file_stops_the_package_and_old_archives_are_pruned(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import package
        with patch.object(package, "git_lines", return_value=["mcforge/a.py"]):
            with self.assertRaisesRegex(ValueError, "docs/private.md"):
                package.source_state(self.root, ["mcforge/a.py", "docs/private.md"])
        self.assertEqual(package.build_archive({"a": b"1", "b": b"2"}), package.build_archive({"b": b"2", "a": b"1"}))
        for name in ("Minecraft-Forge-1.0.0.zip", "Minecraft-Forge-1.0.0.zip.sha256", "Minecraft-Forge-1.1.0.zip",
                     "Minecraft-Forge-1.2.0.zip", "Minecraft-Forge-1.2.0.zip.receipt.json", "Minecraft-Forge-0.9.0.zip.sha256",
                     "notes.txt"):
            (self.root / name).write_text("x", encoding="utf-8")
        removed = package.prune(self.root)
        self.assertEqual(removed, ["Minecraft-Forge-0.9.0.zip.sha256", "Minecraft-Forge-1.0.0.zip", "Minecraft-Forge-1.0.0.zip.sha256"])
        self.assertEqual(sorted(path.name for path in self.root.iterdir()),
                         ["Minecraft-Forge-1.1.0.zip", "Minecraft-Forge-1.2.0.zip", "Minecraft-Forge-1.2.0.zip.receipt.json", "notes.txt"])


if __name__ == "__main__":
    unittest.main()
