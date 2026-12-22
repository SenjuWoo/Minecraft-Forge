"""The calls a fresh agent makes first, exactly as the guides write them, and the numbers it can trust without eyes.

A project in a folder that does not exist yet, one mob, its preview by the project-relative path; then the asset
pipeline with a part that comes apart (spring clamps read as pixels, a clip that pulls a limb off).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

from mcforge import pipeline
from mcforge.pixelart import read_png
from mcforge.scaffold import init_project
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


class FirstHour(Temp):
    def cli(self, *args, code=0):
        done = subprocess.run([sys.executable, "-m", "mcforge", *map(str, args), "--json"], cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", env=dict(os.environ, MCFORGE_GIT="0"))
        self.assertEqual((done.returncode, done.stderr), (code, ""), done.stdout[-2000:])
        return json.loads(done.stdout)

    def test_documented_calls_from_nothing_to_a_measured_mob(self):
        project = self.root / "Bog Mobs" / "source"          # the guides' <Mod>/source: neither folder exists yet
        refused = self.cli("quickstart", project, "--mod-id", "Bad Id", "--package", "dev.example.bog", "--name", "Bog", code=2)
        self.assertIn("mod-id", refused["error"])
        self.assertFalse(project.parent.exists(), "a refused call left a folder behind")
        self.cli("quickstart", project, "--mod-id", "bog", "--package", "dev.example.bog", "--name", "Bog", "--no-git", "--no-examples")
        self.cli("add", project, "mob", "bog_toad", "--shape", "quadruped")

        shown = self.cli("preview", project, "blockbench/bog_toad.bbmodel", "--view", "sheet", "--size", "128")
        image = read_png(Path(shown["preview"]).read_bytes())
        self.assertEqual((len(image[0]) // 4, len(image)), (3 * 128 + 12, 2 * 128 + 6))
        facts = shown["measure"]
        self.assertEqual((facts["size_px"], facts["lowest_above_ground_px"], facts["front_asymmetry"]), ([10.0, 18.0, 25.0], 0.0, 0.0))

        # a missing leg and a floating body are numbers, not impressions
        source = project / "blockbench/bog_toad.bbmodel"
        model = json.loads(source.read_text(encoding="utf-8"))
        legs = [e for e in model["elements"] if e["from"][1] == 0]
        self.assertEqual(len(legs), 4)
        kept = [e for e in legs if e["from"][0] < 0]
        gone = {e["uuid"] for e in legs if e not in kept}
        model["elements"] = [e for e in model["elements"] if e["uuid"] not in gone]

        def prune(nodes):
            return [n | {"children": prune(n["children"])} if isinstance(n, dict) else n for n in nodes
                    if isinstance(n, dict) or n not in gone]
        model["outliner"] = prune(model["outliner"])
        broken = project / "blockbench/broken.bbmodel"
        broken.write_text(json.dumps(model), encoding="utf-8")
        self.assertGreater(self.cli("preview", project, "blockbench/broken.bbmodel")["measure"]["front_asymmetry"], 0.05)
        for element in model["elements"]:
            element["from"][1] += 3
            element["to"][1] += 3
        broken.write_text(json.dumps(model), encoding="utf-8")
        self.assertEqual(self.cli("preview", project, "blockbench/broken.bbmodel")["measure"]["lowest_above_ground_px"], 3.0)

    def test_a_folder_that_is_no_project_is_named_as_such(self):
        for command in (("pipeline", self.root, "--mob", "imp"), ("kit", self.root, "springs"), ("audio-check", self.root)):
            with self.subTest(command=command[0]):
                error = self.cli(*command, code=2)
                self.assertIn("is not a toolkit project (no mcforge-project.json)", error["error"])
                self.assertEqual(error["next"], "minecraft-forge capabilities quickstart")


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class ComesApart(Temp):
    def build(self, *args, code=0):
        done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), *args], capture_output=True, text=True, timeout=900,
                              env=dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT)))
        self.assertEqual(done.returncode, code, done.stdout[-3000:] + done.stderr[-3000:])
        return done.stdout

    def setUp(self):
        super().setUp()
        (self.root / "mod").mkdir()
        project = self.root / "mod/source"
        init_project(project, "probe", "dev.example.probe", "Probe", target_id="neoforge-1.21.1")
        self.pipe = Path(pipeline.add_pipeline(project, "critter", example=True)["pipeline"])
        self.build("rig")
        self.build("model")

    def test_jointcheck_measures_spring_clamps_and_clips_that_detach_a_part(self):
        self.assertIn(" 0 open by more than 0.5 px", self.build("jointcheck", "--validate"))

        rig, clips = self.pipe / "mob/rig.py", self.pipe / "mob/clips.py"
        good, own = rig.read_text(encoding="utf-8"), clips.read_text(encoding="utf-8")
        # clamps written as if all three were degrees or pixels: the tail leaves the hips when its spring swings
        rig.write_text(good.replace("(22, 0.0, 0.06)", "(20, 30.0, 12.0)"), encoding="utf-8")
        out = self.build("jointcheck", "--validate", code=1)
        self.assertRegex(out, r"springs: up t=0\.0: tail_phys leaves hips by 2\d\.\d\d px \(its position clamp is 30\.0 px")
        rig.write_text(good, encoding="utf-8")

        # a clip that slides the forearm off its elbow for a moment
        clips.write_text(own + '\n\n@clip("slip", 1.0, loop=False, ground=None, group="action")\ndef _slip(t):\n'
                         '    return add(stance(t), T("forearm_l", 0, -6 * smooth_pulse(t, 0.2, 0.8), 0))\n', encoding="utf-8")
        out = self.build("jointcheck", "--validate", code=1)
        self.assertIn("forearm_l leaves arm_l", out)
        rows = json.loads((self.pipe / "build/jointcheck.json").read_text(encoding="utf-8"))["open"]
        self.assertEqual({(row["clip"], row["bone"]) for row in rows}, {("slip", "forearm_l")})
        rig.write_text(good + '\nJOINT_FREE = {("slip", "forearm_l")}\n', encoding="utf-8")
        self.build("jointcheck", "--validate")

    def test_a_smooth_ramp_paints_between_the_palette_steps(self):
        paint, palette = self.pipe / "mob/paint.py", self.pipe / "palette.json"
        banded = int(re.search(r"(\d+) colours", self.build("texture", "--validate"))[1])
        paint.write_text(paint.read_text(encoding="utf-8").replace('ctx.ramp("hide", ', 'ctx.ramp("hide", smooth=True, '), encoding="utf-8")
        self.assertIn('set "strict": false', self.build("texture", "--validate", code=1))
        palette.write_text(palette.read_text(encoding="utf-8").replace('"strict": true', '"strict": false'), encoding="utf-8")
        smooth = int(re.search(r"(\d+) colours", self.build("texture", "--validate"))[1])
        self.assertGreater(smooth, 5 * banded)
        # a stripe on one arm only is still found in the blended look
        paint.write_text(paint.read_text(encoding="utf-8").replace(
            "    rgb[marks[\"O\"]]", "    rgb[(ctx.P[..., 0] < -4) & (ctx.P[..., 1] > 10)] = (200, 30, 30)\n    rgb[marks[\"O\"]]"), encoding="utf-8")
        self.assertRegex(self.build("texture", "--validate", code=1), r"arm_l/\w*arm_r: \d+ of \d+ mirrored texels differ")

    def test_a_long_ramp_needs_strict_off(self):
        palette = self.pipe / "palette.json"
        stock = json.loads(palette.read_text(encoding="utf-8"))
        ends = [[int(stock["ramps"]["hide"][i][k:k + 2], 16) for k in (1, 3, 5)] for i in (0, -1)]
        stock["ramps"]["hide"] = ["#" + "".join(f"{round(a + (b - a) * i / 8):02X}" for a, b in zip(*ends)) for i in range(9)]
        for strict, code in ((True, 1), (False, 0)):
            palette.write_text(json.dumps(stock | {"strict": strict}), encoding="utf-8")
            out = self.build("texture", "--validate", code=code)
            self.assertEqual("ramp hide has 9 steps" in out, strict, out)
            self.assertIn(f"texture validate: {code} error(s)", out)


if __name__ == "__main__":
    unittest.main()
