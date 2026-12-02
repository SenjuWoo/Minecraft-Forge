"""`lag`: datapack tick functions with nbt= selectors, and mod attribution that does not blame a wrapper frame."""
from __future__ import annotations

import gzip
from pathlib import Path
import tempfile
import unittest
import zipfile

from mcforge import lag
from tests.test_lag import _field, _node, _varint


def _function_profile(path: Path):
    """Half of the tick inside a tick function whose selector serialises entities; the entity getter is wrapped by a
    mod frame (wrapmod) that does no work of its own. The other half is a real mod's entity tick."""
    save = _node("net.minecraft.world.entity.Entity", "saveWithoutId", 48)
    selector = _node("net.minecraft.commands.arguments.selector.EntitySelector", "findEntities", 50, [
        _node("dev.example.wrap.WrappedEntityGetter", "get", 50, [save])])
    functions = _node("net.minecraft.server.ServerFunctionManager", "tick", 50, [selector])
    entities = _node("net.minecraft.server.level.ServerLevel", "tickNonPassenger", 50, [
        _node("dev.example.mobs.BigMob", "tick", 50)])
    tick = _node("net.minecraft.server.MinecraftServer", "tickServer", 100, [functions, entities])
    root = _node("net.minecraft.server.MinecraftServer", "runServer", 100, [tick])
    thread = _field(1, b"Server thread") + _field(3, root)
    meta = _varint(2 << 3) + _varint(1_000_000) + _varint(11 << 3) + _varint(1_010_000) + _varint(12 << 3) + _varint(150)
    sources = (_field(3, _field(1, b"dev.example.mobs.BigMob") + _field(2, b"bigmobs"))
               + _field(3, _field(1, b"dev.example.wrap.WrappedEntityGetter") + _field(2, b"wrapmod")))
    path.write_bytes(gzip.compress(_field(1, meta) + _field(2, thread) + sources))


def _pack_jar(path: Path, commands: str, tag: str = "data/minecraft/tags/function/tick.json",
              function: str = "data/demo/function/tick.mcfunction"):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(tag, '{"values": ["demo:tick"]}')
        archive.writestr(function, commands)


class TickFunctionTests(unittest.TestCase):
    def test_profile_reports_function_share_and_nbt_selector_share(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.sparkprofile"
            _function_profile(path)
            prof = lag.read_profile(path)
        parts = dict(prof["tick_parts_percent"])
        self.assertEqual(parts["ServerFunctionManager.tick"], 50.0)
        self.assertEqual(prof["nbt_selector_percent"], 48.0)
        rows = lag.findings(None, prof, None)
        row = next(r for r in rows if "tick functions" in r["what"])
        self.assertIn("50.0%", row["evidence"])
        self.assertIn("nbt=", row["fix"])

    def test_own_work_is_not_charged_to_a_wrapper_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.sparkprofile"
            _function_profile(path)
            prof = lag.read_profile(path)
        own = dict(prof["mods_own_work_percent"])
        self.assertEqual(own.get("bigmobs"), 50.0)
        self.assertEqual(own.get("datapack functions"), 50.0)
        self.assertNotIn("wrapmod", own)  # every sample under it is inside a platform frame it only forwards to
        self.assertEqual(dict(prof["mods_in_tick_percent"])["wrapmod"], 50.0)  # the inclusive list is unchanged
        text = "\n".join(lag.summary_lines({"profile": prof, "findings": lag.findings(None, prof, None)}))
        self.assertIn("ServerFunctionManager.tick 50.0%", text)
        self.assertIn("bigmobs 50.0%", text)

    def test_instance_lists_tick_functions_with_nbt_selectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "mods"
            mods.mkdir()
            _pack_jar(mods / "untyped.jar", "tag @e[nbt={Item:{id:\"minecraft:bucket\"}}] add seen\n"
                                            "# execute as @e[nbt={a:1b}] run say no\nsay hi\n")
            _pack_jar(mods / "typed.jar", "execute as @e[type=item,nbt={Item:{id:\"minecraft:bow\"}}] run say hi\n",
                      tag="data/minecraft/tags/functions/tick.json", function="data/demo/functions/tick.mcfunction")
            _pack_jar(mods / "plain.jar", "say hi\n")
            inst = lag.read_instance(Path(tmp))
        rows = {row["jar"]: row for row in inst["tick_functions"]}
        self.assertEqual(set(rows), {"untyped.jar", "typed.jar"})
        self.assertEqual((rows["untyped.jar"]["nbt_selectors"], rows["untyped.jar"]["untyped"]), (1, 1))
        self.assertEqual((rows["typed.jar"]["nbt_selectors"], rows["typed.jar"]["untyped"]), (1, 0))
        self.assertEqual(rows["untyped.jar"]["function"], "demo:tick")
        found = lag.findings(None, None, inst)
        row = next(r for r in found if "nbt=" in r["what"])
        self.assertIn("untyped.jar", row["evidence"])
        self.assertNotIn("typed.jar,", row["evidence"].replace("untyped.jar", ""))

    def test_nearest_selector_counts_and_long_chains_are_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "mods"
            mods.mkdir()
            _pack_jar(mods / "nearest.jar", "execute as @n[nbt={a:1b}] run say hi\n")
            with zipfile.ZipFile(mods / "chain.jar", "w") as archive:
                archive.writestr("data/minecraft/tags/function/tick.json", '{"values": ["demo:f0"]}')
                for index in range(300):
                    archive.writestr(f"data/demo/function/f{index}.mcfunction",
                                     f"function demo:f{index + 1}\n" if index < 299 else "kill @e[nbt={a:1b}]\n")
            rows = {row["jar"]: row for row in lag.tick_functions(sorted(mods.glob("*.jar")))}
        self.assertEqual((rows["nearest.jar"]["nbt_selectors"], rows["nearest.jar"]["untyped"]), (1, 1))
        self.assertEqual(rows["chain.jar"]["function"], "demo:f299")


if __name__ == "__main__":
    unittest.main()
