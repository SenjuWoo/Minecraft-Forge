from pathlib import Path
import tempfile
import unittest

from mcforge.failcause import failure_cause, gametest_failures, log_cause, with_cause

JAVAC_LOG = """> Task :compileJava FAILED
/work/mod/src/main/java/dev/owner/mod/KingEntity.java:590: error: tickEffects() in KingEntity cannot override tickEffects() in LivingEntity
    public void tickEffects() {
                ^
  attempting to assign weaker access privileges; was protected
/work/mod/src/main/java/dev/owner/mod/KingModel.java:12: error: cannot find symbol
Note: Some input files use or override a deprecated API.
2 errors

FAILURE: Build failed with an exception.

* What went wrong:
Execution failed for task ':compileJava'.
> Compilation failed; see the compiler error output for details.

* Try:
> Run with --stacktrace option to get the stack trace.

BUILD FAILED in 4s
"""

GAMETEST_LOG = """[12:07:23] [Server thread/INFO] [minecraft/GameTestServer]: Started game test server
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]: ========= 29 GAME TESTS COMPLETE IN 1.347 s ======================
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]: 3 required tests failed :(
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]:    - phasetwofiresonce
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]:    - barfollowshealth
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]:    - slamhitsoncontact
[12:07:25] [Server thread/INFO] [minecraft/GameTestServer]: ====================================================
[12:07:25] [Server thread/INFO] [minecraft/MinecraftServer]: Stopping server

* What went wrong:
Execution failed for task ':runGameTestServer'.
> Process 'command 'java.exe'' finished with non-zero exit value 3
"""

CRASH_LOG = """[15:12:24] [main/FATAL] [mixin/]: Mixin apply for mod sky failed sky.mixins.json:PoseStackMixin from mod sky -> com.mojang.blaze3d.vertex.PoseStack: org.spongepowered.asm.mixin.gen.throwables.InvalidAccessorException No candidates were found matching field_20898
java.lang.RuntimeException: Wrapper
\tat a.b.C.run(C.java:1)
Caused by: org.spongepowered.asm.mixin.throwables.MixinApplyError: Mixin [sky.mixins.json:PoseStackMixin] FAILED during APPLY
\tat a.b.D.run(D.java:2)
Caused by: org.spongepowered.asm.mixin.gen.throwables.InvalidAccessorException: No candidates were found matching field_20898:Ljava/util/Deque;
\tat a.b.E.run(E.java:3)
---- Minecraft Crash Report ----
Description: Bootstrap
"""

REPORT = """<?xml version="1.0" encoding="UTF-8"?><testsuite><testsuite time="2.9">
<testcase classname="mod:arena" name="barfollowshealth" time="0.04"/>
<testcase classname="mod:arena" name="phasetwofiresonce" time="0.5"><failure message="Expected phase 2 but was 1"/></testcase>
<testcase classname="mod:arena" name="slamhitsoncontact" time="0.5"><error>java.lang.IllegalStateException: no contact
\tat x</error></testcase>
</testsuite></testsuite>"""


class FailureCauseTest(unittest.TestCase):
    def test_compiler_errors_come_first_with_file_and_line(self):
        cause = failure_cause(JAVAC_LOG)
        self.assertEqual(cause[0], "KingEntity.java:590: tickEffects() in KingEntity cannot override tickEffects() in LivingEntity")
        self.assertEqual(cause[1], "KingModel.java:12: cannot find symbol")
        self.assertIn("Execution failed for task ':compileJava'.", cause)
        self.assertFalse(any(line.startswith("Note:") for line in cause))

    def test_failed_game_tests_are_named(self):
        cause = failure_cause(GAMETEST_LOG)
        self.assertEqual(cause[0], "3 required GameTests failed: phasetwofiresonce, barfollowshealth, slamhitsoncontact")

    def test_a_fresh_game_directory_is_no_cause(self):
        cause = failure_cause("java.nio.file.NoSuchFileException: server.properties\n" + GAMETEST_LOG)
        self.assertFalse(any("server.properties" in line for line in cause), cause)
        self.assertIn("java.nio.file.NoSuchFileException: other.json", failure_cause("java.nio.file.NoSuchFileException: other.json\n"))

    def test_mixin_failure_and_innermost_exception(self):
        cause = failure_cause(CRASH_LOG)
        self.assertTrue(cause[0].startswith("Mixin apply for mod sky failed sky.mixins.json:PoseStackMixin"))
        self.assertIn("Description: Bootstrap", cause)
        self.assertTrue(any("InvalidAccessorException: No candidates" in line for line in cause))
        self.assertFalse(any("Wrapper" in line for line in cause))

    def test_a_failed_optional_test_is_listed(self):
        report = Path(self.enterContext(tempfile.TemporaryDirectory())) / "results.xml"
        report.write_text('<testsuite><testcase name="a"><skipped message="boom"/></testcase><testcase name="b"/></testsuite>', encoding="utf-8")
        self.assertEqual(gametest_failures(report), ["GameTest a (not required): boom"])

    def test_report_messages_and_missing_files(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        report = folder / "results.xml"
        report.write_text(REPORT, encoding="utf-8")
        self.assertEqual(gametest_failures(report), ["GameTest phasetwofiresonce: Expected phase 2 but was 1",
                                                      "GameTest slamhitsoncontact: java.lang.IllegalStateException: no contact"])
        log = folder / "tests-build.log"
        log.write_text(GAMETEST_LOG, encoding="utf-8")
        message = with_cause("Gradle build exited 1; see x", log, report)
        self.assertIn("\n  cause: 3 required GameTests failed", message)
        self.assertIn("\n  cause: GameTest phasetwofiresonce: Expected phase 2 but was 1", message)
        self.assertEqual(log_cause(folder / "absent.log"), [])
        self.assertEqual(gametest_failures(folder / "absent.xml"), [])
        self.assertEqual(with_cause("plain", folder / "absent.log"), "plain")

    def test_a_clean_log_has_no_cause(self):
        self.assertEqual(failure_cause("> Task :build\nBUILD SUCCESSFUL in 3s\n"), [])


if __name__ == "__main__":
    unittest.main()
