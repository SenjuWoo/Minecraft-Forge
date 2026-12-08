import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
import zlib

from mcforge.study import study, study_jar, summary_lines
from tests.test_links import ClassFile

MODS_TOML = 'modLoader="javafml"\nloaderVersion="[4,)"\nlicense="MIT"\n[[mods]]\nmodId="refmod"\nversion="1.0.0"\ndisplayName="Ref"\n'


def png(width, height):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IEND", b"")


def geo(cubes, rotated=0, bones=2):
    rows = [{"name": "root", "pivot": [0, 0, 0], "cubes": []}]
    for index in range(1, bones):
        rows.append({"name": f"b{index}", "parent": "root" if index == 1 else f"b{index - 1}", "pivot": [0, 0, 0], "cubes": []})
    for index in range(cubes):
        cube = {"origin": [0, 0, 0], "size": [1, 2, 3], "uv": [0, 0]}
        if index < rotated:
            cube["rotation"] = [0, 22.5, 0]
        rows[index % bones]["cubes"].append(cube)
    return {"format_version": "1.12.0", "minecraft:geometry": [{"description": {"identifier": "geometry.x", "texture_width": 128,
                                                                             "texture_height": 64}, "bones": rows}]}


def clips():
    return {"format_version": "1.8.0", "animations": {
        "idle": {"loop": True, "animation_length": 2.0, "bones": {"root": {"rotation": {"0.0": [0, 0, 0], "1.0": [0, 5, 0], "2.0": [0, 0, 0]}}}},
        "slam": {"animation_length": 1.5, "bones": {"b1": {"rotation": {"0.0": {"post": [0, 0, 0], "lerp_mode": "catmullrom"},
                                                                         "0.5": {"post": [40, 0, 0], "lerp_mode": "catmullrom"}},
                                                           "position": [0, 1, 0]}},
                 "sound_effects": {"0.5": {"effect": "slam"}}, "timeline": {"0.5": "contact;"}}}}


def write_jar(path: Path, members: dict):
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body if isinstance(body, bytes) else json.dumps(body) if not isinstance(body, str) else body)


class StudyTest(unittest.TestCase):
    def jar(self, members):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "refmod-1.0.0.jar"
        write_jar(path, {"META-INF/neoforge.mods.toml": MODS_TOML, **members})
        return path

    def test_models_clips_and_assets_are_counted(self):
        report = study_jar(self.jar({
            "assets/refmod/geo/entity/warden_king.geo.json": geo(12, rotated=5, bones=4),
            "assets/refmod/geo/small.geo.json": geo(2),
            "assets/refmod/animations/entity/warden_king.animation.json": clips(),
            "assets/refmod/textures/entity/warden_king.png": png(128, 64),
            "assets/refmod/textures/entity/warden_king_glow.png": png(128, 64),
            "assets/refmod/textures/block/stone.png": png(16, 16),
            "assets/refmod/sounds.json": {"entity.king.roar": {"sounds": ["refmod:king/roar"]}, "music.king_theme": {"sounds": [{"name": "refmod:king/theme", "stream": True}]}},
            "assets/refmod/sounds/king/roar.ogg": b"OggS", "assets/refmod/sounds/king/theme.ogg": b"OggS",
            "assets/refmod/particles/ember.json": {"textures": ["refmod:ember"]},
            "data/refmod/structure/arena.nbt": b"\x1f\x8b", "data/refmod/loot_table/entities/warden_king.json": {},
            "data/refmod/advancement/slay.json": {}, "data/refmod/worldgen/structure/arena.json": {}}))
        summary = report["summary"]
        self.assertEqual((summary["geo_models"], summary["cubes_max"], summary["bones_max"]), (2, 12, 4))
        top = summary["largest_models"][0]
        self.assertEqual((top["cubes"], top["rotated_cubes"], top["depth"], top["texture"]), (12, 5, 3, [128, 64]))
        self.assertEqual((summary["clips_total"], summary["smooth_clips"], summary["clips_with_sound_or_particle_keys"]), (2, 1, 1))
        self.assertEqual(report["clips"][0]["keyframes"], 3)
        self.assertEqual(report["clips"][1]["keyframes"], 3)
        self.assertEqual((summary["entity_textures"], summary["glow_textures"], summary["largest_texture"]), (2, 1, [128, 64]))
        self.assertEqual((summary["sound_events"], summary["sound_files"], summary["music_events"]), (2, 2, 1))
        self.assertEqual(report["data"]["structures"], 1)
        self.assertEqual(report["data"]["loot_tables"], 1)
        self.assertEqual(report["errors"], [])

    def test_geckolib_5_layout_counts_models_and_clips(self):
        report = study_jar(self.jar({"assets/refmod/geckolib/models/entity/king.geo.json": geo(3),
                                     "assets/refmod/geckolib/animations/entity/king.animation.json": clips()}))
        self.assertEqual((report["summary"]["geo_models"], report["summary"]["clips_total"]), (1, 2))

    def test_entity_textures_in_generator_style_folders(self):
        report = study_jar(self.jar({
            "assets/refmod/textures/entities/golem.png": png(256, 256),
            "assets/refmod/textures/entities/golemglow.png": png(256, 256),
            "assets/refmod/textures/moth.png": png(64, 64),
            "assets/refmod/textures/item/gem.png": png(16, 16)}))
        self.assertEqual(report["textures"]["entity"], 2)
        self.assertEqual(report["textures"]["glow"], 1)
        self.assertEqual(report["textures"]["unsorted"], 1)

    def test_boss_bar_through_a_wrapper_and_a_shared_base_class(self):
        bar = ClassFile("ref/BossInfo", "net/minecraft/server/level/ServerBossEvent").build()
        base = ClassFile("ref/BossBase", "net/minecraft/world/entity/monster/Monster")
        base.field("bar", "Lref/BossInfo;")
        king = ClassFile("ref/KingEntity", "ref/BossBase")
        goal = ClassFile("ref/KingEntity$SlamGoal", "net/minecraft/world/entity/ai/goal/Goal")
        grunt = ClassFile("ref/GruntEntity", "net/minecraft/world/entity/monster/Monster")
        direct = ClassFile("ref/LichEntity", "net/minecraft/world/entity/monster/Monster")
        direct.field("bar", "Lnet/minecraft/server/level/ServerBossEvent;")
        report = study_jar(self.jar({"ref/BossInfo.class": bar, "ref/BossBase.class": base.build(), "ref/KingEntity.class": king.build(),
                                     "ref/KingEntity$SlamGoal.class": goal.build(), "ref/GruntEntity.class": grunt.build(),
                                     "ref/LichEntity.class": direct.build()}))
        mobs = {row["class"]: row for row in report["mobs"]}
        self.assertTrue(mobs["KingEntity"]["boss_bar"], "inherited through BossBase, which holds the wrapper")
        self.assertTrue(mobs["LichEntity"]["boss_bar"])
        self.assertFalse(mobs["GruntEntity"]["boss_bar"])
        self.assertEqual(mobs["KingEntity"]["inner_goals"], 1)
        self.assertEqual(report["code"]["boss_bar_mobs"], 3)   # BossBase itself, King, Lich
        self.assertEqual(report["code"]["goal_classes"], 1)

    def test_datapack_functions_and_a_tick_tag_are_counted(self):
        report = study_jar(self.jar({"data/bosses/function/tick.mcfunction": "say hi\n", "data/bosses/function/hard/spawn.mcfunction": "say x\n",
                                     "data/minecraft/tags/function/tick.json": {"values": ["bosses:tick"]},
                                     "data/minecraft/tags/function/load.json": {"values": []}}))
        self.assertEqual((report["data"]["functions"], report["data"]["tick_tags"]), (2, 1))
        self.assertIn("functions 2 (runs every tick", "\n".join(summary_lines({"jars": [report]})))

    def test_a_base_class_bar_behind_a_gate_counts_only_for_mobs_that_override_it(self):
        # One mod family keeps the bar on a base every mob extends and shows it only where hasBossBar() is overridden.
        bar = ClassFile("ref/BossInfo", "net/minecraft/server/level/ServerBossEvent").build()
        base = ClassFile("ref/ModEntity", "net/minecraft/world/entity/PathfinderMob")
        base.field("bossInfo", "Lref/BossInfo;")
        base.method("hasBossBar", "()Z")
        boss = ClassFile("ref/GolemEntity", "ref/ModEntity")
        boss.method("hasBossBar", "()Z")
        minion = ClassFile("ref/ImpEntity", "ref/ModEntity")
        elite = ClassFile("ref/GolemKingEntity", "ref/GolemEntity")   # inherits the override
        report = study_jar(self.jar({"ref/BossInfo.class": bar, "ref/ModEntity.class": base.build(), "ref/GolemEntity.class": boss.build(),
                                     "ref/ImpEntity.class": minion.build(), "ref/GolemKingEntity.class": elite.build()}))
        mobs = {row["class"]: row for row in report["mobs"]}
        self.assertTrue(mobs["GolemEntity"]["boss_bar"])
        self.assertTrue(mobs["GolemKingEntity"]["boss_bar"])
        self.assertFalse(mobs["ImpEntity"]["boss_bar"], "the base gates its bar; Imp does not override the gate")
        self.assertEqual(report["code"]["boss_bar_mobs"], 3)   # ModEntity (holds it), Golem, GolemKing

    def test_a_broken_archive_is_reported_not_raised(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "broken.jar"
        path.write_bytes(b"not a zip")
        report = study([path])
        self.assertTrue(report["jars"][0]["errors"])
        self.assertTrue(summary_lines(report))


    def test_unopened_inputs_exit_one_and_report_once(self):
        import contextlib
        import io
        from mcforge import __main__ as cli
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        good = folder / "good.jar"
        write_jar(good, {"META-INF/neoforge.mods.toml": MODS_TOML})
        for name, body in (("empty.jar", b""), ("text.jar", b"not a zip")):
            (folder / name).write_bytes(body)
        (folder / "folder.jar").mkdir()
        for name, expected in (("good.jar", 0), ("empty.jar", 1), ("text.jar", 1), ("folder.jar", 1)):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = cli.main(["study", str(folder / name)])
            self.assertEqual(code, expected, (name, out.getvalue()))
            if expected:
                self.assertIn("not read:", out.getvalue())
        report = study([folder / "text.jar"])
        self.assertEqual(len(report["jars"][0]["errors"]), 1, report["jars"][0]["errors"])
        self.assertFalse(report["jars"][0]["opened"])
        self.assertTrue(study([good])["jars"][0]["opened"])

    def test_a_missing_file_is_a_usage_error_naming_it(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.assertRaisesRegex(ValueError, "No such file: .*absent.jar"):
            study([folder / "absent.jar"])

if __name__ == "__main__":
    unittest.main()
