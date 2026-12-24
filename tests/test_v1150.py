"""1.15.0: lessons of the Caretaker, Poyster, Bunni and Valkyerae builds - mod metadata without template text, receipts
that keep each tier's evidence, archived client logs and world-scoped devlog checks, verify --repeat, a blockout
skeleton instead of a finished example in mob/, and pipeline fixes (dezfight frames, smooth-surface AO, specular
chips, band ramps, read-only spring validation, arm signs, kept channels, pose validators, stale outputs, synthesised
sounds, draped plates)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest

from mcforge import devlog, javagen, pipeline, scaffold
from mcforge.scaffold import init_project
from tests import pipeline_fixture
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


class Metadata(Temp):
    def test_metadata_replaces_template_text_and_ignores_the_devshots_run(self):
        project = self.root / "mod"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1",
                     description="Small test mod", authors="Example Author")
        toml = (project / "src/main/templates/META-INF/neoforge.mods.toml").read_text(encoding="utf-8")
        self.assertIn("description='''Small test mod'''", toml)
        self.assertIn('authors="Example Author"', toml)
        self.assertNotIn("Example mod description", toml)
        self.assertIn("run-devshots/", (project / ".gitignore").read_text(encoding="utf-8"))
        self.assertEqual(scaffold.metadata_warnings(project), [])

    def test_default_description_is_the_name_and_template_text_is_warned(self):
        project = self.root / "mod"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        toml = project / "src/main/templates/META-INF/neoforge.mods.toml"
        self.assertIn("description='''Probe Mod.'''", toml.read_text(encoding="utf-8"))
        toml.write_text(toml.read_text(encoding="utf-8").replace("Probe Mod.", "Example mod description."), encoding="utf-8")
        self.assertTrue(any("example description" in w for w in scaffold.metadata_warnings(project)))

    def test_text_fields_refuse_quotes_and_line_breaks(self):
        for bad in ('say "hi"', "two\nlines", "back\\slash", "Costs $5", "uses <% x %>"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "--description"):
                init_project(self.root / "m", "probe", "dev.example.probe", "Probe", target_id="neoforge-1.21.1", description=bad)


class Generators(unittest.TestCase):
    def test_neoforge_subscribers_have_no_deprecated_bus(self):
        text = (ROOT / "mcforge/javagen.py").read_text(encoding="utf-8")
        self.assertNotIn("bus = EventBusSubscriber.Bus.MOD", text)
        self.assertIn('"@EventBusSubscriber(modid = {0}.MOD_ID, value = Dist.CLIENT)"', text)
        self.assertTrue(javagen)

    def test_kit_actions_and_tick_driven_timers(self):
        machine = (ROOT / "templates/kit/common/ActionMachine.java").read_text(encoding="utf-8")
        for needle in ("isDeadOrDying()", 'end("died")', "HISTORY = 24", "public String describe()"):
            self.assertIn(needle, machine)
        geomob = (ROOT / "templates/kit/geomob/Entity.java").read_text(encoding="utf-8")
        self.assertNotIn("protected void customServerAiStep", geomob)
        boss = (ROOT / "templates/kit/boss/Entity.java").read_text(encoding="utf-8")
        self.assertLess(boss.index("public void tick()"), boss.index("machine.tick();"))
        self.assertNotIn("protected void customServerAiStep", boss)

    def test_overlay_passes_keep_tracked_matrices_and_traces_carry_the_scene(self):
        passes = (ROOT / "templates/kit/common/CubePasses.java").read_text(encoding="utf-8")
        self.assertEqual(passes.count("setTrackingMatrices(false)"), 2)
        self.assertEqual(passes.count("setTrackingMatrices(true)"), 2)
        for path in ("templates/kit/common/DevTrace.java", "templates/devshots/DevShots.java"):
            self.assertIn('" scene="', (ROOT / path).read_text(encoding="utf-8"))
        client = (ROOT / "templates/kit/geomob/Client.java").read_text(encoding="utf-8")
        self.assertIn("-3.5f", client)


class Devlog(Temp):
    def project(self) -> Path:
        project = self.root / "mod"
        project.mkdir()
        (project / "mcforge-project.json").write_text(json.dumps({"mod_id": "probe", "package": "dev.example.probe"}), encoding="utf-8")
        logs = project / "build/mcforge/logs"
        logs.mkdir(parents=True)
        line = "[12:00:00] [Render thread/INFO] [dev.example.probe.DevShots/]: "
        (logs / "lay-normal.log").write_text(line + "MCFORGE-TRACE locate found=1 ms=40 scene=lay\n"
                                             + line + "MCFORGE-DEVSHOTS done 3 subject=probe:x scenes=lay\n", encoding="utf-8")
        (project / "devlog-rules.json").write_text(json.dumps({"gates": {"final": [
            {"kind": "locate", "equals": {"found": "1"}, "world": "normal"},
            {"kind": "egg", "count_min": 1, "world": "flat"}]}}), encoding="utf-8")
        return project

    def test_run_picks_the_archived_log_and_skips_other_world_checks(self):
        result = devlog.check_devlog(self.project(), run="lay-normal")
        self.assertEqual(result["status"], "passed", result["problems"])
        self.assertEqual(result["world"], "normal")
        self.assertEqual(len(result["skipped"]), 1)

    def test_world_typo_is_a_rule_problem(self):
        project = self.project()
        rules = project / "devlog-rules.json"
        rules.write_text(rules.read_text(encoding="utf-8").replace('"world": "flat"', '"world": "flatt"'), encoding="utf-8")
        result = devlog.check_devlog(project, run="lay-normal")
        self.assertNotEqual(result["status"], "passed")
        self.assertTrue(any("flatt" in p for p in result["problems"]), result["problems"])

    def test_unknown_run_names_the_archived_ones(self):
        with self.assertRaisesRegex(ValueError, "lay-normal"):
            devlog.check_devlog(self.project(), run="nest-flat")


class Verify(Temp):
    def test_missing_project_inside_a_project_says_pass_dot(self):
        from mcforge.verification import verify_project
        (self.root / "mcforge-project.json").write_text("{}", encoding="utf-8")
        old = os.getcwd()
        os.chdir(self.root)
        try:
            with self.assertRaisesRegex(ValueError, "pass . as PATH"):
                verify_project(self.root / self.root.name)   # `verify source` typed inside source/
            with self.assertRaises(ValueError) as typo:
                verify_project(self.root / "sourse")
            self.assertNotIn("pass . as PATH", str(typo.exception))
        finally:
            os.chdir(old)

    def test_check_refuses_repeat(self):
        done = subprocess.run([sys.executable, "-m", "mcforge", "verify", str(self.root), "--check", "--repeat", "3"],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--repeat", done.stdout + done.stderr)

    def test_repeat_is_bounded(self):
        done = subprocess.run([sys.executable, "-m", "mcforge", "verify", str(self.root), "--repeat", "0"],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--repeat", done.stdout + done.stderr)


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class Pipeline(Temp):
    def setUp(self):
        super().setUp()
        (self.root / "mod").mkdir()
        self.project = self.root / "mod" / "source"
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        self.env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT),
                        MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))

    def build(self, pipe: Path, *args, ok=True):
        done = subprocess.run([sys.executable, str(pipe / "build_assets.py"), *args], capture_output=True, text=True,
                              env=self.env, timeout=900)
        if ok:
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        return done

    def snippet(self, pipe: Path, code: str) -> str:
        script = pipe / "_snippet.py"
        script.write_text("import sys, json\nsys.path.insert(0, %r)\n" % str(pipe) + textwrap.dedent(code), encoding="utf-8")
        done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=self.env, cwd=pipe, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        return done.stdout

    def test_default_is_a_blockout_skeleton_that_builds_and_example_is_opt_in(self):
        result = pipeline.add_pipeline(self.project, "blob")
        pipe = Path(result["pipeline"])
        rig = (pipe / "mob/rig.py").read_text(encoding="utf-8")
        self.assertNotIn("(\"tail\"", rig)
        self.assertIn("blockout skeleton, not a design", rig)
        self.assertFalse((pipe / "examples").exists())
        self.assertIn("no design", result["next"][-1])
        out = self.build(pipe, "all", "--validate").stdout
        self.assertIn("[sounds] exit=0", out)
        # every generator recorded its inputs; an input change makes the rest stale
        self.assertIn("0 stale", self.build(pipe, "stale").stdout)
        palette = pipe / "palette.json"
        palette.write_text(palette.read_text(encoding="utf-8").replace("#4A4A50", "#4A4A51"), encoding="utf-8")
        self.build(pipe, "texture")
        stale = self.build(pipe, "stale", ok=False)
        self.assertEqual(stale.returncode, 1)
        self.assertIn("STALE: sprites", stale.stdout)
        self.assertNotIn("STALE: texture", stale.stdout)
        other = Path(pipeline_fixture.add_pipeline(self.project, "wisp", self.root / "mod" / "example-pipe", example="wisp")["pipeline"])
        self.assertIn('("tail", "hips"', (other / "mob/rig.py").read_text(encoding="utf-8"))

    def test_lib_fixes(self):
        pipe = Path(pipeline_fixture.add_pipeline(self.project, "critter", example="wisp")["pipeline"])
        self.build(pipe, "rig")
        out = json.loads(self.snippet(pipe, """
            import numpy as np
            from lib import palette, voxel, sfxsynth
            from lib.modeltools import surface_plates
            from lib.sdf import superellipsoid
            # band medians reproduce flat cel bands, shadow hue shift included
            px = np.array([[202, 128, 121]] * 40 + [[221, 150, 139]] * 40 + [[238, 175, 155]] * 40 + [[245, 201, 183]] * 40, float)
            bands = palette.ramp_from_bands(px, 4)
            # dezfight groups by the rest frame: two unrotated bones share it (swap variants), a rotated one does not
            chains = voxel.rest_chains([{"name": "root", "parent": None, "pivot": [0, 0, 0], "rotation": [0, 0, 0]},
                                        {"name": "a", "parent": "root", "pivot": [0, 4, 0], "rotation": [0, 0, 0]},
                                        {"name": "b", "parent": "root", "pivot": [0, 4, 0], "rotation": [0, 0, 0]},
                                        {"name": "c", "parent": "root", "pivot": [0, 4, 0], "rotation": [10, 0, 0]}])
            mk = lambda bone: voxel.Cube(bone, "p", bone, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), list(voxel.FACES), 2)
            same = [mk("a"), mk("b")]
            grown = voxel.dezfight(same, bone_chains=chains)
            plates = surface_plates("apron", "torso", "plate", superellipsoid((0, 16, 0), (4.4, 4.4, 2.9), 2.8),
                                    bands=(18.5, 16.5, 14.5, 12.5), half_width=lambda y: 3.2, cols=(-1.0, 0.0, 1.0),
                                    z_range=(-10.0, 2.0))
            take = sfxsynth.normalise(sfxsynth.modal_hit(np.random.default_rng(1)))
            print(json.dumps({"bands": bands, "same_frame": chains["a"] == chains["b"], "rotated": chains["c"] != chains["a"],
                              "grown": grown, "plates": len(plates), "peak": float(np.abs(take).max())}))
        """).strip().splitlines()[-1])
        self.assertEqual(out["bands"], ["#CA8079", "#DD968B", "#EEAF9B", "#F5C9B7"])
        self.assertTrue(out["same_frame"] and out["rotated"])
        self.assertEqual(out["grown"], 1)
        self.assertGreaterEqual(out["plates"], 2)
        self.assertLessEqual(out["peak"], 10 ** (-1 / 20) + 1e-6)

    def test_clip_validators_and_read_only_spring_validate(self):
        pipe = Path(pipeline_fixture.add_pipeline(self.project, "critter", example="wisp")["pipeline"])
        self.build(pipe, "all", "--validate")
        clips = pipe / "mob/clips.py"
        good = clips.read_text(encoding="utf-8")
        # the old template's backward elbows fail the pose rules
        clips.write_text(good.replace('R("forearm_l", 8), R("forearm_r", 8)', 'R("forearm_l", -8), R("forearm_r", -8)'), encoding="utf-8")
        bad = self.build(pipe, "anim", "--validate", ok=False)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("outside 0..150", bad.stdout)
        clips.write_text(good, encoding="utf-8")
        # springs --validate only reads: spring_gains.json is not written
        log = self.root / "client.log"
        log.write_text("MCFORGE-TRACE spring id=walk name=tail_phys peak=0.99 max=1.0 clamp=1.000 scene=walk\n", encoding="utf-8")
        gains = pipe / "spring_gains.json"
        before = gains.read_bytes() if gains.exists() else None
        self.build(pipe, "springs", "--validate", f"log={log}", ok=False)
        self.assertEqual(gains.read_bytes() if gains.exists() else None, before)
        # a channel a clip names in keep= is written even when it stays at rest
        clips.write_text(good.replace('@clip("hurt", 0.4, loop=False, ground=None, group="action")',
                                      '@clip("hurt", 0.4, loop=False, ground=None, group="action", keep=("tail",))'), encoding="utf-8")
        self.build(pipe, "anim")
        anim = json.loads((self.project / "src/main/resources/assets/probe/animations/entity/critter.animation.json").read_text(encoding="utf-8"))
        self.assertIn("tail", anim["animations"]["hurt"]["bones"])
        java = (self.project / "src/main/java/dev/example/probe/gen/CritterClips.java").read_text(encoding="utf-8")
        self.assertIn("EVENT_TICKS", java)
        self.assertIn("List<String> ACTIONS = List.of(ATTACK, HURT)", java)


if __name__ == "__main__":
    unittest.main()
