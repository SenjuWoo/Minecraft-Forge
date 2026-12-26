"""1.22.3: a mob compiles before its audio is made; verify hands over the message of every failed GameTest."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

from mcforge import pipeline, verification
from mcforge.audiocheck import check_audio
from mcforge.failcause import with_cause
from mcforge.scaffold import init_project
from tests.test_v100 import Temp
from tests.test_verification import VerificationTests

EVENTS = """EVENTS = {
    "ding": ("Bell rings", "ding", {}),
    "hiss.long": ("Steam hisses", "hiss_*", {}),
}
PLANNED = {"song": ("Song", "song", {})}
"""


class SoundsBeforeAudio(Temp):
    def setUp(self):
        super().setUp()
        self.project = self.root / "mod"
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        self.pipe = Path(pipeline.add_pipeline(self.project, "imp")["pipeline"])
        self.assets = self.project / "src/main/resources/assets/probe"
        self.java = self.project / "src/main/java/dev/example/probe/gen/ImpSounds.java"

    def sounds(self, *args):
        return subprocess.run([sys.executable, "-B", str(self.pipe / "build_assets.py"), "sounds", *args],
                              capture_output=True, text=True, timeout=300)

    def events(self, text):
        (self.pipe / "mob/sounds.py").write_text(text, encoding="utf-8")

    def build(self):
        done = self.sounds()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout, self.java.read_text(encoding="utf-8")

    def table(self):
        path = self.assets / "sounds.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def test_every_event_is_in_the_class_with_or_without_files(self):
        self.events(EVENTS)
        out, java = self.build()
        for const, name in (("DING", "ding"), ("HISS_LONG", "hiss.long")):
            self.assertIn(f"DeferredHolder<SoundEvent, SoundEvent> {const} = ", java)
            self.assertEqual(java.count(f'"imp.{name}"'), 3, "one constant, one registration (id and event)")
            self.assertIn(f'Map.entry("{name}", 0)', java)
        self.assertNotIn("SONG", java)                       # PLANNED stays out
        self.assertEqual(self.table(), {})                   # the game never points at a file that is not there
        self.assertIn("0 event(s) with files, 2 without (ding, hiss.long: in the Java class, silent", out)
        failed = self.sounds("--validate")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("event ding has no OGG file", failed.stdout)

        # a part of the audio is in: the same constants, only that event in sounds.json
        folder = self.assets / "sounds/imp"
        folder.mkdir(parents=True)
        (folder / "ding.ogg").write_bytes(b"OggS")
        constants = re.findall(r"SoundEvent> (\w+) =", java)
        _, java = self.build()
        self.assertEqual(re.findall(r"SoundEvent> (\w+) =", java), constants)
        self.assertEqual(list(self.table()), ["imp.ding"])

        # the files go away again: the class stays, the entry goes
        (folder / "ding.ogg").unlink()
        _, java = self.build()
        self.assertEqual(re.findall(r"SoundEvent> (\w+) =", java), constants)
        self.assertEqual(self.table(), {})

    def test_a_mob_without_audio_does_not_fail_the_finished_one(self):
        self.events(EVENTS.replace('"hiss_*"', '"ding"'))
        folder = self.assets / "sounds/imp"
        folder.mkdir(parents=True)
        (folder / "ding.ogg").write_bytes(b"OggS")
        self.build()
        before = check_audio(self.project, measure=False)
        pipeline.add_pipeline(self.project, "bat", add=True)
        (self.pipe / "mobs/bat/sounds.py").write_text(EVENTS, encoding="utf-8")
        done = self.sounds("--mob", "bat")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        after = check_audio(self.project, measure=False)
        self.assertEqual(after["problems"], before["problems"])
        self.assertIn("2 event(s) of a mob pipeline have no audio yet and are silent: bat.ding, bat.hiss.long", after["warnings"])
        # an entry taken out of sounds.json by hand is still a problem: its event has a file
        table = self.table()
        del table["imp.ding"]
        (self.assets / "sounds.json").write_text(json.dumps(table), encoding="utf-8")
        self.assertTrue(any("probe:imp.ding is registered" in row for row in check_audio(self.project, measure=False)["problems"]))

    def test_names_that_java_cannot_take(self):
        self.events("EVENTS = {'step-left/2': ('a', 'a', {}), '2nd': ('b', 'b', {})}\n")
        _, java = self.build()
        self.assertEqual(re.findall(r"SoundEvent> (\w+) =", java), ["STEP_LEFT_2", "_2ND"])
        before = java
        for names in (("a.b", "a_b"), ("a", "length.ticks")):
            self.events("EVENTS = {%r: ('a', 'a', {}), %r: ('b', 'b', {})}\n" % names)
            done = self.sounds()
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(f"event {names[1]!r} and ", done.stdout + done.stderr)
            self.assertEqual(self.java.read_text(encoding="utf-8"), before)
        self.events("EVENTS = {'-': ('a', 'a', {})}\n")
        self.assertIn("event '-' has no letter or digit", self.sounds().stderr)

    def test_no_events_no_class(self):
        self.events(EVENTS)
        self.build()
        self.events("EVENTS = {}\n")
        self.assertEqual(self.sounds().returncode, 0)
        self.assertFalse(self.java.exists())


class EveryFailedGameTest(VerificationTests):
    """The fixture project of test_verification with a game-test server that fails `count` tests."""

    def failing(self, count, exit_code):
        cases = "".join(f'<testcase name="t{i}"><failure message="she must do {i}"/></testcase>' for i in range(count))

        def run(project, tasks, java_home, *, log_path, environment=None):
            code = self.runner(project, tasks, java_home, log_path=log_path, environment=environment)
            if "runGameTestServer" not in tasks:
                return code
            self.write("build/reports/gametest/results.xml", f"<testsuite>{cases}</testsuite>")
            names = "".join(f"[x] [Server thread/INFO] [minecraft/GameTestServer]:    - t{i}\n" for i in range(count))
            log_path.write_text(f"[x] [Server thread/INFO] [minecraft/GameTestServer]: {count} required tests failed :(\n{names}", encoding="utf-8")
            return exit_code

        with patch.object(verification, "run_gradle", side_effect=run), self.assertRaises(verification.VerificationFailed) as caught:
            verification.verify_project(self.project)
        return caught.exception.report

    def rows(self, report):
        return [row for row in report["failures"] if row["cause"].startswith("GameTest ")]

    def test_eighteen_failures_give_eighteen_messages(self):
        for exit_code in (18, 0):                            # Gradle fails, or passes with failures in the report
            with self.subTest(exit_code=exit_code):
                report = self.failing(18, exit_code)
                self.assertEqual([row["cause"] for row in self.rows(report)], [f"GameTest t{i}: she must do {i}" for i in range(18)])
                kept = Path(report["receipt"]).parent / "gametest-server.xml"
                self.assertEqual({row["file"] for row in self.rows(report)}, {str(kept)})
                self.assertFalse(any("more failed" in row["cause"] for row in report["failures"]))

    def test_a_row_of_another_log_keeps_its_own_file(self):
        run = self.project / "build/mcforge/verification/r1"
        self.write("build/mcforge/verification/r1/gametest-server.xml", '<testsuite><testcase name="ok"/></testsuite>')
        report = verification.failure_report(self.project, {"run_id": "r1", "stage": "client", "commands": [{"log": str(run / "client.log")}]},
                                             "Client run failed\n  cause: GameTest Reload failed: atlas too big")
        self.assertEqual(report["failures"][0]["file"], str(run / "client.log"))

    def test_a_message_of_several_lines_is_one_row_of_the_report(self):
        path = self.write("build/mcforge/verification/r2/gametest-server.xml",
                          '<testsuite><testcase name="nl"><failure message="line one&#10;  line two"/></testcase></testsuite>')
        log = self.write("build/mcforge/verification/r2/tests-build.log", "nothing")
        report = verification.failure_report(self.project, {"run_id": "r2", "stage": "tests-build", "commands": [{"log": str(log)}]},
                                             with_cause("Gradle failed", log, path))
        self.assertEqual(report["failures"], [{"check": "tests-build", "file": str(path), "cause": "GameTest nl: line one line two"}])

    def test_past_the_limit_the_last_row_names_the_file_with_the_rest(self):
        report = self.failing(45, 45)
        self.assertEqual(len(self.rows(report)), 40)
        last = report["failures"][-1]
        self.assertTrue(last["cause"].startswith("+5 more failed GameTests; every message is in "), last)
        kept = Path(last["cause"].split(" is in ", 1)[1])
        self.assertEqual(last["file"], str(kept))
        self.assertIn("she must do 44", kept.read_text(encoding="utf-8"))
        self.run_verification()                              # the next run leaves the failed run's report alone
        self.assertIn("she must do 44", kept.read_text(encoding="utf-8"))


# The inherited tests run in their own module.
for _name in [name for name in dir(VerificationTests) if name.startswith("test_")]:
    setattr(EveryFailedGameTest, _name, None)
del VerificationTests


if __name__ == "__main__":
    unittest.main()
