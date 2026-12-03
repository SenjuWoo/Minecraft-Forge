"""Pack inspection fixes: dependency defaults, unreadable metadata, range semantics, bounded and hostile inputs."""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import tracemalloc
import unittest
from unittest import mock
import zipfile

from mcforge import __main__ as cli
from mcforge import inventory, lag, launchers, links, packcompat, preflight, spark, study
from tests.test_lag import _field, _node, _varint
from tests.test_links import ClassFile
from tests.test_preflight import toml

NEO = {"loader": "NeoForge", "loader_version": "21.1.265", "minecraft": "1.21.1"}


def write_zip(path: Path, entries: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as handle:
        for name, content in entries.items():
            handle.writestr(name, content if isinstance(content, (bytes, str)) else json.dumps(content))
    return path


def run_cli(argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def flat_node(cls: str, method: str, ms: float, refs=()) -> bytes:
    return _node(cls, method, ms) + b"".join(_varint(9 << 3) + _varint(ref) for ref in refs)


def profile(path: Path, thread: bytes) -> Path:
    path.write_bytes(gzip.compress(_field(2, thread)))
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mods = self.root / "mods"
        self.mods.mkdir()

    def jar(self, name: str, entries: dict) -> Path:
        return write_zip(self.mods / name, entries)

    def deps(self, platform):
        return preflight.resolve_dependencies(sorted(self.mods.glob("*.jar")), platform)


class Dependencies(Base):
    def test_neoforge_dependency_without_type_is_required_forge_without_mandatory_is_not(self):
        self.jar("alpha.jar", {"META-INF/neoforge.mods.toml": toml([("alpha", "1.0.0")], [{"modId": "libmissing", "versionRange": "[1,)"}])})
        rows = self.deps(NEO)
        self.assertEqual([(row["needs"], row["type"], row["status"]) for row in rows], [("libmissing", "required", "missing")])
        (self.mods / "alpha.jar").unlink()
        self.jar("beta.jar", {"META-INF/mods.toml": toml([("beta", "1.0.0")], [{"modId": "libmissing", "versionRange": "[1,)"}])})
        self.assertEqual(self.deps({"loader": "Forge", "loader_version": "52.0.1", "minecraft": "1.21.1"}), [])

    def test_fabric_mod_needs_the_fabric_api_mod(self):
        self.jar("alpha.jar", {"fabric.mod.json": {"schemaVersion": 1, "id": "alpha", "version": "1.0.0", "depends": {"fabric": "*"}}})
        fabric = {"loader": "Fabric", "loader_version": "0.16.0", "minecraft": "1.21.1"}
        self.assertEqual([(row["needs"], row["status"]) for row in self.deps(fabric)], [("fabric", "missing")])
        self.jar("api.jar", {"fabric.mod.json": {"schemaVersion": 1, "id": "apibundle", "version": "1.0.0", "provides": ["fabric"]}})
        self.assertEqual(self.deps(fabric), [])

    def test_deploy_range_check_is_the_loader_range_check(self):
        check = launchers.version_in_range
        for version, spec in (("1.0", "[1.0.0,)"), ("1.0.0-beta", "[1.0.0,)"), ("2.0", "1.5"), ("0.1", "1.5"), ("3", "[1,2),[3]")):
            self.assertEqual(check(version, spec), preflight.in_range(version, spec), (version, spec))
        self.assertTrue(check("1.0", "[1.0.0,)"))
        self.assertFalse(check("1.0.0-beta", "[1.0.0,)"))

    def test_deploy_reads_the_dependency_type_in_any_case(self):
        built = self.jar("built.jar", {"META-INF/neoforge.mods.toml": toml([("alpha", "1.0.0")], [{"modId": "libmissing", "type": "REQUIRED"}])})
        self.assertEqual([(row["mod_id"], row["status"]) for row in launchers.dependency_report(built, {})], [("libmissing", "missing")])


class Metadata(Base):
    def test_unparseable_mods_toml_is_a_read_error_and_an_unreadable_row(self):
        self.jar("broken.jar", {"META-INF/neoforge.mods.toml": "modLoader = [unclosed"})
        result = preflight.preflight(mods_dir=self.mods, links=False)
        self.assertEqual([row["file"] for row in result["unreadable"]], ["broken.jar"])
        self.assertGreaterEqual(result["read_errors"], 1)
        self.assertIn("unreadable: 1 JARs", "\n".join(preflight.summary_lines(result)))

    def test_wrongly_typed_mixin_config_and_refmap_are_errors_not_a_crash(self):
        self.jar("alpha.jar", {"META-INF/neoforge.mods.toml": toml([("alpha", "1.0.0")], configs=["alpha.mixins.json"]),
                               "alpha.mixins.json": {"package": "dev.alpha.mixin", "mixins": 5, "refmap": "alpha.refmap.json"},
                               "alpha.refmap.json": {"mappings": [1]}})
        result = preflight.preflight(mods_dir=self.mods, links=False)
        text = "\n".join(result["errors"])
        self.assertIn('"mixins" is not a list', text)
        self.assertIn('"mappings" is not an object', text)

    def test_summaries_list_the_first_read_errors(self):
        self.jar("alpha.jar", {"META-INF/neoforge.mods.toml": toml([("alpha", "1.0.0")], configs=["alpha.mixins.json"]),
                               "alpha.mixins.json": {"package": "dev.alpha.mixin", "mixins": ["Missing"]}})
        lines = preflight.summary_lines(preflight.preflight(mods_dir=self.mods, links=False))
        self.assertTrue(any("alpha.jar: alpha.mixins.json: listed mixin Missing is not in the JAR" in line for line in lines), lines)
        self.jar("bad.jar", {"dev/bad/A.class": b"not a class"})
        result = links.check_jars([self.mods / "bad.jar"])
        self.assertTrue(any(line.startswith("  read error: bad.jar: dev/bad/A.class") for line in links.summary_lines(result)))

    def test_unicode_digits_do_not_reach_int(self):
        self.assertEqual(preflight.compare_versions("1.²", "1.²"), 0)
        self.jar("alpha.jar", {"META-INF/versions/²/dev/alpha/A.class": ClassFile("dev/alpha/A").build(),
                               "dev/alpha/B.class": ClassFile("dev/alpha/B").build()})
        self.assertEqual(links.check_jars([self.mods / "alpha.jar"])["classes"], 1)


class Classes(Base):
    def test_mixin_descriptor_without_the_annotation_is_not_a_mixin(self):
        api = ClassFile("dev/alpha/api/Api", access=0x0601).method("run", "()V", access=0x0401)
        impl = ClassFile("dev/beta/Impl", interfaces=["dev/alpha/api/Api"]).field("kind", "Lorg/spongepowered/asm/mixin/Mixin;")
        self.assertIsNone(links.parse_class(impl.build())[6])
        self.jar("alpha.jar", {"dev/alpha/api/Api.class": api.build()})
        self.jar("beta.jar", {"dev/beta/Impl.class": impl.build()})
        rows = links.check_mods_dir(self.mods)["problems"]
        self.assertEqual([(row["kind"], row["member"]) for row in rows], [("abstract-missing", "run")])

    def test_interface_index_zero_is_one_class_error(self):
        data = bytearray(ClassFile("dev/alpha/A", interfaces=["dev/alpha/I"]).build())
        position = links._pool(bytes(data))[5]
        data[position + 8:position + 10] = b"\x00\x00"
        with self.assertRaisesRegex(ValueError, "index 0"):
            links.parse_class(bytes(data))
        self.jar("alpha.jar", {"dev/alpha/A.class": bytes(data), "dev/alpha/B.class": ClassFile("dev/alpha/B").build()})
        result = links.check_jars([self.mods / "alpha.jar"])
        self.assertEqual((result["classes"], len(result["errors"])), (1, 1))


class LastLaunch(Base):
    def test_a_folder_named_like_a_crash_report_is_skipped(self):
        game = self.root / "game"
        (game / "logs").mkdir(parents=True)
        log = game / "logs" / "latest.log"
        log.write_text("[12:00:00] [Server thread/INFO] [minecraft/MinecraftServer]: Stopping!\n", encoding="utf-8")
        old = time.time() - 600
        os.utime(log, (old, old))
        (game / "crash-reports" / "crash-2026-01-01_00.00.00-client.txt").mkdir(parents=True)
        result = preflight.last_launch(game)
        self.assertEqual(result["kind"], "clean")
        self.assertIn("crash-2026-01-01_00.00.00-client.txt", result["skipped"][0])

    def test_a_long_line_of_brackets_is_linear(self):
        started = time.perf_counter()
        preflight.classify("[" * 240_000 + "\n" + "[a] [b] [STDERR/]: [" * 20_000)
        self.assertLess(time.perf_counter() - started, 2.0)


class Lag(Base):
    def test_one_warning_without_a_window_start_is_still_lag(self):
        result = lag.analyse_events([{"kind": "warn", "t": 10.0, "behind_ms": 4200, "behind_ticks": 84}])
        self.assertEqual(result["verdict"], "behind 4200 ms, window unknown")

    def test_tick_function_tag_of_the_wrong_type_skips_that_jar(self):
        bad = self.jar("bad.jar", {"data/minecraft/tags/function/tick.json": {"values": 5}})
        good = self.jar("good.jar", {"data/minecraft/tags/function/tick.json": {"values": ["alpha:tick"]},
                                     "data/alpha/function/tick.mcfunction": "kill @e[nbt={Tags:[\"x\"]}]\n"})
        self.assertEqual([row["jar"] for row in lag.tick_functions([bad, good])], ["good.jar"])

    def test_a_valid_flattened_profile_reads_like_the_nested_one(self):
        server = "net.minecraft.server.MinecraftServer"
        flat = _field(1, b"Server thread") + b"".join(_field(3, node) for node in (
            flat_node(server, "runServer", 100, [1, 2]), flat_node(server, "tickServer", 60),
            flat_node(server, "waitUntilNextTick", 40, [3]), flat_node("jdk.internal.misc.Unsafe", "park", 40))) \
            + _varint(5 << 3) + _varint(0)
        nested = _field(1, b"Server thread") + _field(3, _node(server, "runServer", 100, [
            _node(server, "tickServer", 60), _node(server, "waitUntilNextTick", 40, [_node("jdk.internal.misc.Unsafe", "park", 40)])]))
        read = [lag.read_profile(profile(self.root / f"{name}.sparkprofile", body))["split_percent"]
                for name, body in (("flat", flat), ("nested", nested))]
        self.assertEqual(dict(read[0]), {"tick: work": 60.0, "between ticks: idle": 40.0})
        self.assertEqual(read[0], read[1])

    def test_a_self_referencing_flattened_node_ends(self):
        thread = _field(1, b"Server thread") + _field(3, flat_node("net.minecraft.server.MinecraftServer", "runServer", 10, [0])) \
            + _varint(5 << 3) + _varint(0)
        result = lag.read_profile(profile(self.root / "loop.sparkprofile", thread))
        self.assertEqual(result["thread"], "Server thread")

    def test_a_reference_past_the_node_list_names_the_profile(self):
        thread = _field(1, b"Server thread") + _field(3, flat_node("a.B", "c", 1, [7])) + _varint(5 << 3) + _varint(0)
        path = profile(self.root / "ref.sparkprofile", thread)
        with self.assertRaisesRegex(ValueError, "ref.sparkprofile"):
            spark.load(path)

    def test_missing_server_thread_exits_two(self):
        path = profile(self.root / "render.sparkprofile", _field(1, b"Render thread") + _field(3, _node("a.B", "c", 1)))
        with self.assertRaisesRegex(ValueError, "no 'Server thread' thread.*render.sparkprofile"):
            lag.read_profile(path)
        code, _, error = run_cli(["lag", "--profile", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("render.sparkprofile", json.loads(error)["error"])


class Spark(Base):
    def test_decompressed_size_is_capped(self):
        path = self.root / "big.sparkprofile"
        path.write_bytes(gzip.compress(b"\x00" * 10_000))
        with mock.patch.object(spark, "MAX_DECOMPRESSED_BYTES", 1000):
            with self.assertRaisesRegex(ValueError, "decompresses past 1000 bytes.*big.sparkprofile"):
                spark.load(path)

    def test_truncated_gzip_names_the_file(self):
        path = self.root / "cut.sparkprofile"
        path.write_bytes(gzip.compress(_field(2, _field(1, b"Server thread")) * 50)[:-12])
        with self.assertRaisesRegex(ValueError, "cut.sparkprofile"):
            spark.load(path)

    def test_deep_nesting_loads(self):
        inner = _node("a.B", "leaf", 1)
        for _ in range(3000):
            inner = _node("a.B", "step", 1, [inner])
        path = profile(self.root / "deep.sparkprofile", _field(1, b"Server thread") + _field(3, inner))
        self.assertEqual(lag.read_profile(path)["sampled_ms"], 1)


class Study(Base):
    def test_classes_are_not_kept_in_memory(self):
        entries = {}
        for number in range(30):
            item = ClassFile(f"dev/alpha/C{number}")
            for part in range(16):
                item.field(f"f{part}" + "x" * 65_000, "I")
            entries[f"dev/alpha/C{number}.class"] = item.build()
        path = self.jar("big.jar", entries)
        tracemalloc.start()
        try:
            report = study.study_jar(path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(report["code"]["classes"], 30)
        self.assertLess(peak, 15 * 1024 * 1024)  # 30 classes of about 1 MiB each were all held before

    def test_truncation_and_oversize_classes_are_reported(self):
        path = self.jar("alpha.jar", {f"dev/alpha/C{n}.class": ClassFile(f"dev/alpha/C{n}").build() for n in range(3)})
        with mock.patch.object(study, "MAX_CLASSES", 2):
            self.assertIn("truncated at 2 classes (1 more not read)", study.study_jar(path)["errors"])
        with mock.patch.object(study, "MAX_CLASS_BYTES", 10):
            self.assertIn("skipped 3 classes over the 10 byte size limit", study.study_jar(path)["errors"])

    def test_only_the_minecraft_tick_tag_counts(self):
        path = self.jar("alpha.jar", {"data/alpha/tags/function/tick.json": {"values": ["alpha:a"]},
                                      "data/minecraft/tags/function/sub/tick.json": {"values": ["alpha:a"]}})
        self.assertEqual(study.study_jar(path)["data"]["tick_tags"], 0)


class MissingInputs(Base):
    def test_a_path_that_does_not_exist_is_a_usage_error(self):
        absent = self.root / "absent.jar"
        for call in (lambda: inventory.inspect_jar(absent), lambda: study.study([absent]),
                     lambda: inventory.inventory(self.root / "no-instance")):
            with self.assertRaisesRegex(ValueError, "No such"):
                call()
        self.assertEqual(run_cli(["jar", str(absent)])[0], 2)
        self.assertEqual(run_cli(["study", str(absent)])[0], 2)


class PackCompat(Base):
    def test_a_one_element_format_list_is_that_format(self):
        self.assertTrue(packcompat._in_range([34], (34, 0)))
        self.assertFalse(packcompat._in_range([34], (35, 0)))

    def test_broken_zips_name_their_file(self):
        bad = self.root / "bad.zip"
        bad.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ValueError, "bad.zip"):
            packcompat._Source(bad)
        pack = write_zip(self.root / "pack.zip", {"pack.mcmeta": {"pack": {"pack_format": 34}}})
        with self.assertRaisesRegex(ValueError, "--mod-jar .*bad.zip"):
            packcompat.build(pack, "1.21.1", out=self.root / "out", mod_jars=[bad])

    def test_mod_jar_reads_are_bounded(self):
        state = "assets/alpha/blockstates/lamp.json"
        pack = write_zip(self.root / "pack.zip", {state: {"variants": {"lit=true,glow=1": {"model": "alpha:block/lamp"}}}})
        mod_jar = write_zip(self.root / "mod.jar", {state: {"variants": {"lit=true": {"model": "alpha:block/lamp"}}}})
        self.assertEqual(len(packcompat.build(pack, "1.21.1", out=self.root / "o1", mod_jars=[mod_jar])["blockstates"]), 1)
        with mock.patch.object(packcompat, "MAX_ENTRY_BYTES", 10):
            self.assertEqual(packcompat.build(pack, "1.21.1", out=self.root / "o2", mod_jars=[mod_jar])["blockstates"], [])

    def test_instance_must_exist_and_look_like_one(self):
        pack = write_zip(self.root / "pack.zip", {"pack.mcmeta": {"pack": {"pack_format": 34}}})
        absent, plain = self.root / "absent", self.root / "plain"
        plain.mkdir()
        for target in (absent, plain):
            with self.assertRaisesRegex(ValueError, "Instance not found|Not a launcher instance"):
                packcompat.build(pack, "1.21.1", instance=target, apply=True)
        self.assertFalse(absent.exists())
        self.assertEqual(list(plain.iterdir()), [])


class Modrinth(unittest.TestCase):
    def test_relative_root_keeps_profile_names(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        connection = sqlite3.connect(root / "app.db")
        connection.execute("CREATE TABLE profiles (path TEXT, name TEXT, game_version TEXT)")
        connection.execute("INSERT INTO profiles VALUES ('alpha', 'Alpha Pack', '1.21.1')")
        connection.commit()
        connection.close()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(root)
        self.assertEqual(launchers._modrinth_database(Path("."))["alpha"]["name"], "Alpha Pack")


if __name__ == "__main__":
    unittest.main()
