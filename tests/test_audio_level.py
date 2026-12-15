"""audio-check --level: integrated loudness per file against a target with FFmpeg's ebur128, a named skip without it."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from mcforge import audiocheck
from tests.test_v130 import ogg

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = """[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:         {lufs} LUFS
    Threshold: -30.0 LUFS

  Loudness range:
    LRA:         0.0 LU

  True peak:
    Peak:       {peak} dBFS
"""


class AudioLevel(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "local/test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        (self.project / "mcforge-project.json").write_text(json.dumps({"mod_id": "probe"}), encoding="utf-8")
        self.sounds = self.project / "src/main/resources/assets/probe/sounds"
        self.sounds.mkdir(parents=True)
        events = {"mob.roar": {"sounds": ["probe:roar"]}, "mob.hum": {"sounds": ["probe:hum"]}, "mob.tick": {"sounds": ["probe:tick"]}}
        (self.sounds.parent / "sounds.json").write_text(json.dumps(events), encoding="utf-8")

    def fake_ffmpeg(self, measured: dict):
        """subprocess.run stand-in: the ebur128 summary FFmpeg prints for each file name."""
        def run(command, **_):
            name = Path(command[command.index("-i") + 1]).stem
            lufs, peak = measured[name]
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="noise\n" + SUMMARY.format(lufs=lufs, peak=peak))
        return run

    def test_files_beyond_tolerance_are_problems_and_short_ones_are_skipped(self):
        (self.sounds / "roar.ogg").write_bytes(ogg(samples=88200))
        (self.sounds / "hum.ogg").write_bytes(ogg(samples=88200))
        (self.sounds / "tick.ogg").write_bytes(ogg(samples=4410))          # 0.1 s: under the 400 ms gate
        run = self.fake_ffmpeg({"roar": ("-15.2", "-0.4"), "hum": ("-24.5", "-9.0")})
        with patch.object(audiocheck.shutil, "which", return_value="ffmpeg"), patch.object(audiocheck.subprocess, "run", side_effect=run):
            result = audiocheck.check_audio(self.project, measure=False, levels=True)
        self.assertEqual(result["level"]["status"], "measured")
        self.assertEqual((result["level"]["measured"], result["level"]["beyond_tolerance"]), (2, 1))
        rows = {Path(row["file"]).stem: row for row in result["files"]}
        self.assertEqual(rows["roar"]["level"]["deviation_lu"], 0.8)
        self.assertEqual(rows["hum"]["level"]["deviation_lu"], -8.5)
        self.assertIn("skipped", rows["tick"]["level"])
        self.assertEqual(len(result["problems"]), 1)
        self.assertIn("hum.ogg: integrated loudness -24.5 LUFS is -8.5 LU", result["problems"][0])
        self.assertIn("volume=+8.5dB", result["problems"][0])
        self.assertTrue(any("roar.ogg: true peak -0.4 dBTP" in warning for warning in result["warnings"]))
        self.assertEqual(result["status"], "problems")

    def test_without_ffmpeg_the_level_check_is_a_named_skip(self):
        (self.sounds / "roar.ogg").write_bytes(ogg())
        with patch.object(audiocheck.shutil, "which", return_value=None):
            result = audiocheck.check_audio(self.project, measure=False, levels=True)
        self.assertEqual(result["level"]["status"], "skipped")
        self.assertIn("FFmpeg", result["level"]["fix"])
        self.assertFalse(any("loudness" in problem for problem in result["problems"]))

    def test_cli_flags_and_bounds(self):
        from mcforge import __main__ as cli
        with patch.object(audiocheck.shutil, "which", return_value=None):
            args = cli.parser().parse_args(["audio-check", str(self.project), "--level", "--target-lufs", "-20", "--tolerance", "2"])
            self.assertEqual((args.level, args.target_lufs, args.tolerance), (True, -20.0, 2.0))
            with self.assertRaisesRegex(ValueError, "--target-lufs"):
                audiocheck.check_audio(self.project, measure=False, levels=True, target_lufs=5)
            (self.sounds / "roar.ogg").write_bytes(ogg())
            (self.sounds / "hum.ogg").write_bytes(ogg())
            (self.sounds / "tick.ogg").write_bytes(ogg())
            import contextlib
            import io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["audio-check", str(self.project), "--no-loudness", "--level", "--json"])
            self.assertEqual(code, 0)                                    # no FFmpeg is a named skip, not a failure
            self.assertEqual(json.loads(out.getvalue())["level"]["status"], "skipped")

    @unittest.skipUnless(shutil.which("ffmpeg"), "real FFmpeg is not on PATH")
    def test_real_ffmpeg_measures_a_generated_tone(self):
        ffmpeg = shutil.which("ffmpeg")
        for name, volume in (("roar", "0.5"), ("hum", "0.02")):
            done = subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=44100",
                                   "-af", f"volume={volume}", "-ac", "1", "-c:a", "libvorbis", str(self.sounds / f"{name}.ogg")],
                                  capture_output=True, text=True)
            if done.returncode != 0:
                self.skipTest(f"this FFmpeg cannot encode Vorbis: {done.stderr.strip()[-200:]}")
        result = audiocheck.check_audio(self.project, measure=False, levels=True, target_lufs=-28, tolerance=3)
        # lavfi sine has amplitude 1/8: x0.5 is about -27.7 LUFS mono, x0.02 about 28 dB lower
        rows = {Path(row["file"]).stem: row["level"] for row in result["files"]}
        self.assertLess(abs(rows["roar"]["lufs"] - rows["hum"]["lufs"] - 27.96), 1.5)   # 0.5 vs 0.02 is 27.96 dB
        self.assertIn("hum.ogg", " ".join(result["problems"]))
        self.assertNotIn("roar.ogg: integrated", " ".join(result["problems"]))


if __name__ == "__main__":
    unittest.main()
