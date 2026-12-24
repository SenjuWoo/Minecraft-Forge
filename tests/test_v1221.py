"""1.22.1: clip timing in the kits, run folders in .gitignore, keyed() for numbers and points."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import unittest

from mcforge import devshots, kit, pipeline
from mcforge.scaffold import init_project
from mcforge.workbench import add_load_tests, ignore_run_folder
from tests.test_mesh import library_snippet
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


class Project(Temp):
    def with_tests(self):
        project = self.root / "mod"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1", with_tests=True)
        return project


class RunFolders(Project):
    def lines(self, project):
        return (project / ".gitignore").read_text(encoding="utf-8").splitlines()

    def test_a_new_project_ignores_the_game_directories_of_its_runs(self):
        project = self.with_tests()
        wired = set(re.findall(r"(?m)^\s*gameDirectory = project.file\('([^']+)'\)", (project / "build.gradle").read_text(encoding="utf-8")))
        self.assertEqual(wired, {"run-gametest"})
        for folder in ("run-gametest/", "run-devshots/"):
            self.assertEqual(self.lines(project).count(folder), 1, folder)

    def test_an_older_project_gets_the_line_once(self):
        project = self.with_tests()
        ignore = project / ".gitignore"
        for call in (lambda: add_load_tests(project), lambda: devshots.add_devshots(project), lambda: devshots.add_devshots(project, force=True)):
            ignore.write_bytes(b"run/\r\nmine/\r\n")
            call()
            call_again = ignore.read_bytes()
            self.assertTrue(call_again.startswith(b"run/\r\nmine/\r\n"))
            self.assertNotIn(b"\n", call_again.replace(b"\r\n", b""))
            self.assertEqual(self.lines(project).count("run-gametest/"), 1)
        for there in (b"/run-gametest\n", b"\xef\xbb\xbfrun-gametest/\n", b"!run-gametest/\n", "run/\n".encode("utf-16")):
            ignore.write_bytes(there)
            self.assertFalse(ignore_run_folder(project, "run-gametest", "x"), there)
            self.assertEqual(ignore.read_bytes(), there)
        ignore.write_bytes(b"# caf\xe9 \x85")                 # an 8-bit file stays as it was
        self.assertTrue(ignore_run_folder(project, "run-gametest", "x"))
        self.assertEqual(ignore.read_bytes(), b"# caf\xe9 \x85\n\n# x\nrun-gametest/\n")


class ClipTiming(Project):
    def test_an_untouched_entity_of_1_20_to_1_22_still_becomes_a_boss(self):
        template = (ROOT / "templates/kit/geomob/Entity.java").read_text(encoding="utf-8")
        old = kit.entity_before_1_22_1(template)
        self.assertEqual(hashlib.sha256(old.encode()).hexdigest(), "9957dafb9df97d54b7223f93fc6e180d8ee23725a1b36fe433da58f3e2ee591b")
        project = self.with_tests()
        kit.add_kit(project, "geomob", "imp")
        entity = next((project / "src/main/java").rglob("ImpEntity.java"))
        entity.write_text(kit._fill(old, {"PACKAGE": "dev.example.probe", "NAME": "imp", "PASCAL": "Imp", "MODID": "probe"}),
                          encoding="utf-8", newline="\n")
        kit.add_kit(project, "boss", "imp")
        self.assertIn("BossFight", entity.read_text(encoding="utf-8"))

    def test_the_body_outlasts_the_blend_and_the_clip(self):
        project = self.with_tests()
        kit.add_kit(project, "geomob", "imp")
        kit.add_kit(project, "geomob", "ogre")
        kit.add_kit(project, "boss", "ogre")
        for name in ("Imp", "Ogre"):
            java = next((project / "src/main/java").rglob(f"{name}Entity.java")).read_text(encoding="utf-8")
            self.assertRegex(java, r"BASE_BLEND = [1-9]\d*;")
            self.assertIn('(this, "base", BASE_BLEND, this::baseState)', java)
            self.assertIn(f"++deathTime >= {name}Clips.DEATH_TICKS + BASE_BLEND", java)


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow")
class Keyed(Project):
    def test_numbers_points_and_poses(self):
        pipe = Path(pipeline.add_pipeline(self.with_tests(), "imp")["pipeline"])
        out = library_snippet("""
            from lib import animtools as A
            line = lambda x: x
            weight = [(0.0, 0), (0.5, 1), (1.0, 0.0)]
            point = [(0.0, (0, 2, 0)), (1.0, (4, 0, 0))]
            pose = [(0.0, A.R("arm", 0)), (1.0, A.R("arm", 40))]
            mine = np.zeros(3)
            A.keyed(-1, [(0.0, mine), (1.0, mine)])[0] = 5
            print(json.dumps({"own": not mine.any(), "weight": [A.keyed(t, weight, line) for t in (-1, 0, 0.25, 0.5, 0.75, 9)],
                              "eased": A.keyed(0.1, weight), "ease": A.ease_in_out(0.2),
                              "point": [(A.keyed(t, point, line) + 0.0).tolist() for t in (-1, 0.5, 9)],
                              "pose": float(A.keyed(0.5, pose, line)["arm"][0][0])}))
        """, pipe)
        self.assertTrue(out["own"], "a held end point is the caller's own array")
        self.assertEqual(out["weight"], [0, 0, 0.5, 1, 0.5, 0])
        self.assertAlmostEqual(out["eased"], out["ease"])
        self.assertEqual(out["point"], [[0, 2, 0], [2, 1, 0], [4, 0, 0]])
        self.assertEqual(out["pose"], 20)


if __name__ == "__main__":
    unittest.main()
