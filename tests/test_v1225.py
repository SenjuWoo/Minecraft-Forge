"""1.22.5: a model drawn at another density than 16 px per block is measured in real blocks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

from mcforge import pipeline
from mcforge.scaffold import init_project
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class PixelsPerBlock(Temp):
    def setUp(self):
        super().setUp()
        self.project = self.root / "mod" / "source"
        self.project.parent.mkdir()
        init_project(self.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        self.pipe = Path(pipeline.add_pipeline(self.project, "imp")["pipeline"])
        self.rig = self.pipe / "mob/rig.py"
        self.stub = self.rig.read_text(encoding="utf-8")

    def build(self, code=0):
        env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT), MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))
        for step in ("rig", "model", "anim"):
            done = subprocess.run([sys.executable, "-B", str(self.pipe / "build_assets.py"), step], capture_output=True, text=True,
                                  env=env, timeout=300)
            if code:
                break
        self.assertEqual(done.returncode != 0, bool(code), done.stdout + done.stderr)
        return done.stdout + done.stderr

    def constants(self):
        java = next(self.project.rglob("ImpRig.java")).read_text(encoding="utf-8")
        return {name: float(value) for name, value in re.findall(r"\b((?:MODEL|REACH)_[A-Z]+) = (-?[\d.]+)f", java)}, java

    def measured(self):
        """Radius and top of the stand-in in model pixels, read from the exported geometry (it has no turned parts)."""
        geo = json.loads(next(self.project.rglob("imp.geo.json")).read_text(encoding="utf-8"))
        cubes = [c for b in geo["minecraft:geometry"][0]["bones"] for c in b.get("cubes", [])]
        side = [max(abs(c["origin"][k]), abs(c["origin"][k] + c["size"][k])) for c in cubes for k in (0, 2)]
        return (max((x * x + z * z) ** 0.5 for x, z in zip(side[::2], side[1::2])),
                max(c["origin"][1] + c["size"][1] for c in cubes))

    def test_bounds_are_real_blocks_at_28_5_px_and_unchanged_at_16(self):
        self.build()
        plain, java = self.constants()
        radius, top = self.measured()
        self.assertAlmostEqual(plain["MODEL_RADIUS"], radius / 16, delta=0.0051)
        self.assertAlmostEqual(plain["MODEL_TOP"], top / 16, delta=0.0051)
        self.assertNotIn("px per block", java)

        self.rig.write_text(self.stub + "\nPX_PER_BLOCK = 16\n", encoding="utf-8")
        self.build()
        self.assertEqual(self.constants()[1], java)

        self.rig.write_text(self.stub + "\nPX_PER_BLOCK = 28.5\n", encoding="utf-8")
        self.build()
        scaled, java = self.constants()
        self.assertAlmostEqual(scaled["MODEL_RADIUS"], radius / 28.5, delta=0.0051)
        self.assertAlmostEqual(scaled["MODEL_TOP"], top / 28.5, delta=0.0051)
        for name, value in plain.items():                      # the clips' reach too, not the rest pose alone
            self.assertAlmostEqual(scaled[name], value * 16 / 28.5, delta=0.011, msg=name)
        self.assertGreater(plain["REACH_TOP"], 0)
        self.assertIn("28.5 px per block", java)

    def test_a_density_that_is_no_size_is_refused_by_name(self):
        for value in ("0", "-16", "'28.5'", "float('nan')", "True"):
            self.rig.write_text(self.stub + f"\nPX_PER_BLOCK = {value}\n", encoding="utf-8")
            self.assertIn("PX_PER_BLOCK", self.build(code=1), value)


if __name__ == "__main__":
    unittest.main()
