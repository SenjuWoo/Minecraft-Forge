"""1.12.0 fragile set: truncated spark profiles, the running-game check, malformed version ranges, whole-word styles,
model-check outside build output, the blob mob's head look after a Blockbench round trip, entity retextures, and one
ai-tools rollback."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest import mock

from mcforge import aitools, content, launchers, lag, modelcheck, packs, pixelart, preflight
from tests.test_lag import _profile
from tests.test_preflight import Temp as PackTemp, mod
from tests.test_v100 import Temp


class SparkTruncation(Temp):
    def test_a_cut_off_uncompressed_profile_is_an_error_not_less_data(self):
        whole = self.root / "whole.sparkprofile"
        _profile(whole)
        raw = gzip.decompress(whole.read_bytes())
        self.assertEqual(lag.read_profile(whole)["mods_in_tick_percent"][0][0], "bigmobs")
        for cut in (20, 120):
            with self.subTest(cut=cut):
                short = self.root / f"cut{cut}.sparkprofile"
                short.write_bytes(raw[:-cut])
                with self.assertRaisesRegex(ValueError, "truncated|not a readable spark profile"):
                    lag.read_profile(short)


class RunningGame(unittest.TestCase):
    def test_a_sibling_instance_with_a_longer_name_is_not_this_game(self):
        # The process list this platform's branch reads (PowerShell rows are tab-separated, ps rows space-separated).
        sep = "\t" if os.name == "nt" else " "
        lines = [f"4242{sep}/jdk/bin/java -cp x net.minecraft.client.main.Main --gameDir /atl/instances/Pack2 --x",
                 f"4343{sep}/jdk/bin/java --gameDir \"/atl/instances/Other\""]
        done = subprocess.CompletedProcess([], 0, stdout="\n".join(lines), stderr="")
        with mock.patch.object(launchers.subprocess, "run", return_value=done):
            self.assertEqual(launchers.running_games(Path("/atl/instances/Pack")), [])
            self.assertEqual(launchers.running_games(Path("/atl/instances/Pack2")), [4242])
            self.assertEqual(launchers.running_games(Path("/atl/instances/Other")), [4343])


class VersionRanges(PackTemp):
    def test_a_malformed_range_is_a_blocking_row(self):
        # Maven VersionRange.createFromVersionSpec: a trailing comma is consumed, unbracketed text is a soft version,
        # bounds must keep version order and restrictions must not overlap.
        for spec, valid in (("[21.1.0,", False), ("(1.2)", False), ("[1,2,3]", False), ("[1,2),x", False),
                            ("[2.0,1.0]", False), ("[1.0,1.0)", False), ("[1,3),[2,4)", False),
                            ("[1,2),", True), ("1.2,3", True), ("1.0)", True), ("[1.0,1.0]", True),
                            ("[1.2,)", True), ("(,2.0]", True), ("[1.2]", True), ("1.2", True), ("*", True), ("[1,2),[3,)", True)):
            self.assertEqual(preflight.range_valid(spec), valid, spec)
        self.jar("a.jar", mod("alpha", deps=[{"modId": "beta", "type": "required", "versionRange": "[2.0,"}]))
        self.jar("b.jar", mod("beta", "2.5"))
        rows = self.deps()
        self.assertEqual([(row["needs"], row["status"]) for row in rows], [("beta", "bad_range")])
        self.assertIn("bad_range", preflight.BLOCKING_DEPENDENCIES)


class StyleWords(unittest.TestCase):
    def test_styles_come_from_whole_words(self):
        expected = {"stone_furnace": "stone", "x_furniture": "stone", "pigment_block": "stone", "cloak_rack": "stone",
                    "blender": "stone", "clamp": "stone", "oak_planks": "wood", "iron_ingots": "metal", "fur_cap": "leather",
                    "ruby_block": "ruby", "jungle_leaves": "organic", "cobblestone_wall": "stone"}
        self.assertEqual({name: pixelart.resolve_style("auto", name) for name in expected}, expected)
        self.assertEqual(pixelart.resolve_style("gem", "oak_plank"), "gem")


class ModelCheckFolders(Temp):
    def test_build_and_run_copies_are_not_checked_twice(self):
        model = {"textures": {"all": "probe:block/x"}, "elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": {}}]}
        for folder in ("src/main/resources/assets/probe/models/block", "build/resources/main/assets/probe/models/block",
                       "run/config/models/block"):
            path = self.root / folder / "x.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(model), encoding="utf-8")
        found = [path.relative_to(self.root).as_posix() for path in modelcheck._model_files(self.root)]
        self.assertEqual(found, ["src/main/resources/assets/probe/models/block/x.json"])


class EntityRetexture(Temp):
    def test_an_entity_texture_is_refused(self):
        with self.assertRaisesRegex(ValueError, "entity textures are UV layouts"):
            packs.create_pack(self.root / "pack", "resource", "Skins", "1.21.1", retexture=["entity/zombie/zombie"])


class BlobHeadLook(Temp):
    def test_a_blob_mob_keeps_its_head_look_after_a_blockbench_round_trip(self):
        project = self.make("neoforge-1.21.1")
        content.add_content(project, "mob", "m_blob", shape="blob")
        model = next(project.rglob("MBlobEntityModel.java"))
        self.assertIn("body.yRot = netHeadYaw", model.read_text(encoding="utf-8"))
        content.import_bbmodel(project, project / "blockbench/m_blob.bbmodel", entity="m_blob", force=True)
        self.assertIn("body.yRot = netHeadYaw", model.read_text(encoding="utf-8"))


class AiToolsRollback(Temp):
    def test_force_keeps_only_the_copy_it_just_moved_aside(self):
        older = [self.root / f"blockbench-headless.bak-2026120{index}000000" for index in (1, 2)]
        keep = self.root / "blockbench-headless.bak-20261208000000"
        for folder in (*older, keep):
            (folder / ".git" / "objects").mkdir(parents=True)
            locked = folder / ".git" / "objects" / "pack"
            locked.write_bytes(b"x")
            locked.chmod(0o444)  # git objects are read-only on Windows
        other = self.root / "minecraft-modding.bak-20261201000000"
        other.mkdir()
        removed = aitools._prune_asides(self.root, "blockbench-headless", keep)
        self.assertEqual(sorted(Path(path).name for path in removed), sorted(path.name for path in older))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), sorted([keep.name, other.name]))


if __name__ == "__main__":
    unittest.main()
