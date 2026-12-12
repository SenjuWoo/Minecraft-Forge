"""1.15.2: lessons of the next character mob - mirrored-part paint symmetry, reference compare sheets, the springs scene
and its tuner default, audio onset cuts and quiet-file check, face framing, GameTest batch and mock-player notes."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest

from mcforge import pipeline
from mcforge.scaffold import init_project
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


class Templates(unittest.TestCase):
    def test_devshots_springs_scene_and_face_framing(self):
        scenes = (ROOT / "templates/devshots/DevScenes.java").read_text(encoding="utf-8")
        engine = (ROOT / "templates/devshots/DevShots.java").read_text(encoding="utf-8")
        self.assertIn('DevShots.named("springs")', scenes)
        self.assertIn("e.setDeltaMovement(vx, 0, 0);", scenes)     # the walk loop plays while the subject glides
        self.assertIn("Script shotFramedAt(String name, float yaw, float pitch, double factor, double aimFrac)", engine)

    def test_devshots_world_cleanup_shrinks_slimes_before_the_kill(self):
        scenes = (ROOT / "templates/devshots/DevScenes.java").read_text(encoding="utf-8")
        shrink = scenes.index("execute as @e[type=minecraft:slime] run data merge entity @s {Size:0}")
        self.assertIn("execute as @e[type=minecraft:magma_cube] run data merge entity @s {Size:0}", scenes)
        first = scenes.index('.cmd("kill @e[type=!minecraft:player]")')
        self.assertLess(shrink, first)
        self.assertGreater(scenes.count('.cmd("kill @e[type=!minecraft:player]")'), 1)

    def test_geomob_model_hides_swap_variants(self):
        model = (ROOT / "templates/kit/geomob/Model.java").read_text(encoding="utf-8")
        self.assertIn("for (List<String> group : @PASCAL@Rig.SWAP_GROUPS)", model)
        self.assertIn("bone.setHidden(i != shown);", model)
        self.assertIn("protected int variant(@PASCAL@Entity entity, List<String> group)", model)
        placeholder = (ROOT / "templates/kit/geomob/Rig.java").read_text(encoding="utf-8")
        self.assertIn("public static final List<List<String>> SWAP_GROUPS = List.of();", placeholder)

    def test_arena_template_names_batch_cross_talk(self):
        arena = (ROOT / "templates/testing/src/gameTest/java/ArenaTests.java").read_text(encoding="utf-8")
        for needle in ('@BeforeBatch(batch = "targeting")', "isCreative() == true", "makeMockPlayer(GameType.SURVIVAL)"):
            self.assertIn(needle, arena)

    def test_skeleton_documents_paint_order_and_asymmetry(self):
        paint = (ROOT / "templates/pipeline/mob/paint.py").read_text(encoding="utf-8")
        look = (ROOT / "templates/pipeline/mob/look.py").read_text(encoding="utf-8")
        self.assertIn("line decals (straps, seams,\ntrims, web lines) LAST", paint)
        self.assertIn("ASYMMETRIC: set = set()", look)


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class Pipeline(Temp):
    def setUp(self):
        super().setUp()
        (self.root / "mod").mkdir()
        self.project = self.root / "mod" / "source"
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        self.pipe = Path(pipeline.add_pipeline(self.project, "critter", example=True)["pipeline"])
        self.env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT),
                        MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))

    def build(self, *args, ok=True):
        done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), *args], capture_output=True, text=True,
                              env=self.env, timeout=900)
        if ok:
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        return done

    def snippet(self, code: str) -> str:
        script = self.pipe / "_snippet.py"
        script.write_text("import sys, json\nsys.path.insert(0, %r)\n" % str(self.pipe) + textwrap.dedent(code), encoding="utf-8")
        done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=self.env, cwd=self.pipe, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        return done.stdout

    def test_one_sided_paint_fails_and_asymmetric_parts_pass(self):
        self.build("all", "--validate")
        repaint = """
            import numpy as np
            from PIL import Image
            from lib import paths, painter
            fj = painter.load_faces()
            png = paths.TEX / f"{paths.MOB}.png"
            img = np.array(Image.open(png).convert("RGBA"))
            for c in fj["cubes"]:
                if c["blob"] == "ear_l":
                    for f, (u, v, w, h) in c["uv"].items():
                        img[v:v + h, u:u + w, :3] = (0x1B, 0x14, 0x20)      # an eye ramp colour on one ear only
            Image.fromarray(img).save(png)
            print("RESULT", painter.validate(None))
        """
        out = self.snippet(repaint)
        self.assertIn("ear_l/ear_r", out)
        self.assertIn("RESULT 1", out)
        look = self.pipe / "mob/look.py"
        look.write_text(look.read_text(encoding="utf-8") + '\nASYMMETRIC = {"ear"}\n', encoding="utf-8")
        out = self.snippet(repaint)
        self.assertNotIn("ear_l/ear_r", out)
        self.assertIn("RESULT 0", out)

    def test_rig_lists_swap_groups_and_model_check_finds_pierced_plates(self):
        self.build("rig")
        rig = (self.project / "src/main/java/dev/example/probe/gen/CritterRig.java").read_text(encoding="utf-8")
        self.assertIn("public static final List<List<String>> SWAP_GROUPS = List.of(SWAP_EYES);", rig)
        out = json.loads(self.snippet("""
            from lib.modeltools import pierced_plates
            plate = {"origin": [-3.0, 24.4, -4.3], "size": [6.0, 2.0, 0.2], "uv": {}}
            closed = {"origin": [-3.0, 24.4, -4.33], "size": [6.0, 2.0, 0.2], "uv": {}}
            snout = {"origin": [-1.0, 24.38, -4.47], "size": [2.0, 0.5, 1.0], "uv": {}}
            behind = {"origin": [-3.0, 24.0, -4.0], "size": [6.0, 2.0, 1.0], "uv": {}}
            bones = [{"name": "head", "cubes": [snout, behind]}, {"name": "eyes_open", "cubes": [plate]},
                     {"name": "eyes_closed", "cubes": [closed]}]
            swaps = {"eyes": ["eyes_open", "eyes_closed"]}
            print(json.dumps({"hit": pierced_plates(bones, swaps),
                              "clean": pierced_plates([bones[0] | {"cubes": [behind]}, *bones[1:]], swaps)}))
        """).strip().splitlines()[-1])
        self.assertEqual(len(out["hit"]), 2)          # each eye plate once; open/closed siblings never count
        self.assertTrue(all("head" in e for e in out["hit"]))
        self.assertEqual(out["clean"], [])

    def test_reference_compare_sheet(self):
        self.build("all")
        reference = self.pipe.parent / "reference" / "front.png"
        reference.parent.mkdir()
        from PIL import Image
        Image.new("RGB", (200, 300), (120, 80, 60)).save(reference)
        look = self.pipe / "mob/look.py"
        look.write_text(look.read_text(encoding="utf-8")
                        + '\nREFERENCES = [{"view": "front", "ref": "reference/front.png", "box": [10, 10, 190, 290]}]\n',
                        encoding="utf-8")
        self.build("sheets", "--validate")
        compare = self.project.parent / "media/look/compare_front.png"
        self.assertTrue(compare.is_file())
        with Image.open(compare) as a, Image.open(self.project.parent / "media/look/front.png") as b:
            self.assertGreater(a.width, b.width)
        look.write_text(look.read_text(encoding="utf-8").replace("reference/front.png", "reference/missing.png"), encoding="utf-8")
        failed = self.build("sheets", "--validate", ok=False)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("missing.png", failed.stdout)

    def test_springs_reads_the_springs_scene_by_default(self):
        self.build("rig")
        log = self.root / "client.log"
        log.write_text("MCFORGE-TRACE spring id=walk name=tail_phys peak=0.99 max=1.0 clamp=1.000 scene=walk\n"
                       "MCFORGE-TRACE spring id=springs name=tail_phys peak=0.75 max=1.0 clamp=1.000 scene=springs\n",
                       encoding="utf-8")
        out = self.build("springs", "--validate", f"log={log}", ok=False).stdout
        self.assertIn("measuring the springs scene", out)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to export audio")
    def test_split_export_refuses_a_name_another_take_writes(self):
        out = self.snippet("""
            import numpy as np, wave
            from lib import audiotools as A, paths
            stage = paths.PIPE / "audio" / "export" / "sfx"
            stage.mkdir(parents=True, exist_ok=True)
            def take(name, hits):
                x = np.zeros(A.SR)
                for at in hits:
                    i = int(at * A.SR)
                    x[i:i + 2000] = 0.5 * np.sin(np.arange(2000) * 0.3) * np.exp(-np.arange(2000) / 400)
                with wave.open(str(stage / f"{name}.wav"), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(A.SR)
                    w.writeframes((x * 32767).astype("<i2").tobytes())
            take("step", [0.1, 0.5])
            take("step_1", [0.2])
            sounds = paths.PIPE / "mob" / "sounds.py"
            sounds.write_text(sounds.read_text(encoding="utf-8") + "\\nCUTS = {'step': {'onset': True, 'max_s': 0.3, 'split': True}}\\n", encoding="utf-8")
            print("RESULT", A.export(None))
            print("FILES", len(list(A.FOLDER.glob("*.ogg"))) if A.FOLDER.exists() else 0)
        """)
        self.assertIn("RESULT 1", out)
        self.assertIn("FILES 0", out)                  # a clash writes nothing
        self.assertIn("step_1.ogg", out)

    def test_audio_onset_cut_split_and_length_cap(self):
        out = json.loads(self.snippet("""
            import numpy as np
            from lib import audiotools as A
            sr = A.SR
            x = np.zeros(2 * sr)
            for at in (0.3, 1.05, 1.6):                    # three hits in one 2 s take
                i = int(at * sr)
                x[i:i + 2000] = np.sin(np.arange(2000) * 0.3) * np.exp(-np.arange(2000) / 400)
            found = [round(o / sr, 2) for o in A.onsets(x)]
            one = A.pieces(x, {"onset": True, "max_s": 0.4})
            split = A.pieces(x, {"split": True, "max_s": 0.3})
            print(json.dumps({"onsets": found, "one": len(one[0]) / sr, "tail": float(abs(one[0][-1])),
                              "split": [round(len(p) / sr, 2) for p in split], "none": len(A.pieces(x, {})[0]) / sr}))
        """).strip().splitlines()[-1])
        self.assertEqual(out["onsets"], [0.3, 1.05, 1.6])
        self.assertAlmostEqual(out["one"], 0.4, places=3)
        self.assertLess(out["tail"], 1e-6)             # faded at the cut
        self.assertEqual(out["split"], [0.3, 0.3, 0.3])
        self.assertEqual(out["none"], 2.0)


if __name__ == "__main__":
    unittest.main()
