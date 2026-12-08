"""1.8.0 `lag`: Can't-keep-up windows, freeze verdict, spark server-thread split, thread-dump chunk waiters, plan route."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from mcforge import lag
from mcforge.plan import plan

ROOT = Path(__file__).resolve().parents[1]


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(fn: int, payload: bytes) -> bytes:
    return _varint(fn << 3 | 2) + _varint(len(payload)) + payload


def _node(cls: str, method: str, ms: float, kids=()) -> bytes:
    body = _varint(1 << 3 | 1) + struct.pack("<d", ms) + _field(3, cls.encode()) + _field(4, method.encode())
    return body + b"".join(_field(2, k) for k in kids)


def _profile(path: Path):
    park = _node("jdk.internal.misc.Unsafe", "park", 30)
    blocked = _node("net.minecraft.server.MinecraftServer", "waitUntilNextTick", 40, [
        _node("net.minecraft.server.MinecraftServer", "pollTask", 40, [
            _node("net.minecraft.server.level.ServerChunkCache", "getChunkBlocking", 40, [
                _node("jdk.internal.misc.Unsafe", "park", 40)])])])
    idle = _node("net.minecraft.server.MinecraftServer", "waitUntilNextTick", 30, [park])
    tick = _node("net.minecraft.server.MinecraftServer", "tickServer", 30, [
        _node("net.minecraft.server.level.ServerLevel", "tickNonPassenger", 30, [
            _node("dev.example.mobs.BigMob", "tick", 30)])])
    root = _node("net.minecraft.server.MinecraftServer", "runServer", 100, [blocked, idle, tick])
    thread = _field(1, b"Server thread") + _field(3, root)
    meta = _varint(2 << 3) + _varint(1_000_000) + _varint(11 << 3) + _varint(1_010_000) + _varint(12 << 3) + _varint(150)
    sources = _field(1, b"dev.example.mobs.BigMob") + _field(2, b"bigmobs")
    path.write_bytes(gzip.compress(_field(1, meta) + _field(2, thread) + _field(3, sources)))


DUMP = '''"Server thread" #236 prio=4 os_prio=-1 runnable
   java.lang.Thread.State: TIMED_WAITING (parking)
\tat jdk.internal.misc.Unsafe.park(java.base@21/Native Method)
\tat net.minecraft.server.level.ServerChunkCache.getChunkBlocking(minecraft@1.21.1/ServerChunkCache.java:2258)

"DH-World Gen Thread[5]" #478 prio=5 os_prio=0 waiting on condition
   java.lang.Thread.State: WAITING (parking)
\tat java.util.concurrent.CompletableFuture.join(java.base@21/CompletableFuture.java:2117)
\tat net.minecraft.server.level.ServerChunkCache.getChunkOffThread(minecraft@1.21.1/ServerChunkCache.java:2185)
\tat net.minecraft.server.level.ServerChunkCache.getChunk(minecraft@1.21.1/ServerChunkCache.java)
\tat net.minecraft.world.level.Level.getChunk(minecraft@1.21.1/Level.java:202)
\tat net.minecraft.world.level.StructureManager.hasAnyStructureAt(minecraft@1.21.1/StructureManager.java:157)
\tat dev.example.biomes.BigPumpkinFeature.place(biomes@1.0/BigPumpkinFeature.java:36)

"c2me-worker-1" #300 prio=5 runnable
\tat java.lang.Thread.run(java.base@21/Thread.java:1583)
'''


class CantKeepUpWindows(unittest.TestCase):
    def test_launcher_paste_with_one_large_backlog_is_a_freeze(self):
        # 61 s after joining, 21.1 s behind: 798 ticks, 13.1 TPS; a steady 13.1 TPS warns with about 7.9 s.
        text = ("[01/12/2026 20:15:19 PM] [Server thread/INFO] [minecraft/MinecraftServer]: Steve joined the game\n"
                "[01/12/2026 20:16:05 PM] [20:16:05] [spark-java-sampler-0-4/WARN] [spark/]: Timed out waiting for world statistics\n"
                "[01/12/2026 20:16:20 PM] [Server thread/WARN] [minecraft/MinecraftServer]: Can't keep up! Is the server "
                "overloaded? Running 21108ms or 422 ticks behind\n")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "console.txt"
            log.write_text(text, encoding="utf-8")
            result = lag.read_log(log)
        window = result["windows"][0]
        self.assertEqual(window["ticks_done"], 798)
        self.assertEqual(window["avg_tps"], 13.1)
        self.assertEqual(window["pattern"], "freeze")
        self.assertEqual(result["spark_timeouts"], 1)
        self.assertTrue(result["verdict"].startswith("freezes"))

    def test_steady_overload_and_join_window(self):
        events = [{"kind": "join", "t": 0.0},
                  {"kind": "warn", "t": 1.0, "behind_ms": 3000, "behind_ticks": 60},
                  # 10 TPS steady: 400 ticks in 40 s leaves 20 s behind; expected by tick 300 is 15 s -> steady
                  {"kind": "warn", "t": 41.0, "behind_ms": 20000, "behind_ticks": 400}]
        result = lag.analyse_events(events)
        self.assertTrue(result["windows"][0]["pattern"].startswith("join"))
        self.assertEqual(result["windows"][1]["pattern"], "steady overload")
        self.assertEqual(result["verdict"], "server tick lag")

    def test_latest_log_times_and_midnight(self):
        text = ("[23:59:50] [Server thread/INFO] [minecraft/MinecraftServer]: Alex joined the game\n"
                "[00:00:40] [Server thread/WARN] [minecraft/MinecraftServer]: Can't keep up! Is the server overloaded? "
                "Running 5000ms or 100 ticks behind\n")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "latest.log"
            log.write_text(text, encoding="utf-8")
            window = lag.read_log(log)["windows"][0]
        self.assertEqual(window["wall_s"], 50.0)
        self.assertEqual(window["ticks_done"], 900)


    def test_a_later_player_does_not_reset_the_window_and_12_am_is_midnight(self):
        events = [{"kind": "start", "t": 0.0}, {"kind": "join", "t": 5.0},
                  {"kind": "warn", "t": 65.0, "behind_ms": 3000, "behind_ticks": 60},
                  {"kind": "join", "t": 300.0},
                  {"kind": "warn", "t": 325.0, "behind_ms": 3000, "behind_ticks": 60}]
        self.assertEqual(lag.analyse_events(events)["windows"][1]["wall_s"], 260.0)
        self.assertAlmostEqual(lag._seconds("[02/12/2026 12:00:20 AM] x", 0), 20.0)
        self.assertAlmostEqual(lag._seconds("[02/12/2026 12:00:20 PM] x", 0), 12 * 3600 + 20.0)


class Profile(unittest.TestCase):
    def test_server_thread_split_separates_chunk_waits_between_ticks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.sparkprofile"
            _profile(path)
            result = lag.read_profile(path)
        split = dict(result["split_percent"])
        self.assertEqual(split["between ticks: waiting for a chunk (off-thread getChunk tasks)"], 40.0)
        self.assertEqual(split["between ticks: idle"], 30.0)
        self.assertEqual(split["tick: work"], 30.0)
        self.assertEqual(result["mods_in_tick_percent"][0][0], "bigmobs")
        self.assertEqual(result["avg_tps"], 15.0)
        found = lag.findings(None, result, None)
        self.assertTrue(any("between ticks" in f["what"] for f in found))

    def test_truncated_profile_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.sparkprofile"
            path.write_bytes(bytes([0x0A, 0xFF]))
            with self.assertRaisesRegex(ValueError, "not a readable spark profile"):
                lag.read_profile(path)


class Dumps(unittest.TestCase):
    def test_off_thread_chunk_waiter_names_the_mod_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "d1.jstack").write_text(DUMP, encoding="utf-8")
            (Path(tmp) / "notes.md").write_text("not a dump", encoding="utf-8")
            result = lag.read_dumps([Path(tmp)])
        self.assertEqual(result["skipped_not_dumps"], ["notes.md"])
        self.assertEqual(result["server_thread"], {"waiting for a chunk (getChunkBlocking)": 1})
        waiter = result["chunk_waiters"][0]
        self.assertEqual(waiter["thread"], "DH-World Gen Thread[N]")
        self.assertEqual(waiter["caller"], "dev.example.biomes.BigPumpkinFeature.place")
        self.assertEqual(waiter["through"], "net.minecraft.world.level.StructureManager.hasAnyStructureAt")
        self.assertEqual(len(result["chunk_waiters"]), 1)

    def test_gzip_utf16_and_latin1_logs_are_read(self):
        import gzip
        text = ("[23:59:50] [Server thread/INFO] [minecraft/MinecraftServer]: Alex joined the game\n"
                "[00:00:40] [Server thread/WARN] [minecraft/MinecraftServer]: Can't keep up! Is the server overloaded? "
                "Running 5000ms or 100 ticks behind\n")
        encodings = {"rolled.log.gz": gzip.compress(text.encode()), "bom.txt": text.encode("utf-16"),
                     "nobom.txt": text.encode("utf-16-le"), "latin.log": text.replace("Alex", "J\xf6rg").encode("latin-1")}
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in encodings.items():
                with self.subTest(name=name):
                    log = Path(tmp) / name
                    log.write_bytes(data)
                    self.assertEqual(lag.read_log(log)["windows"][0]["ticks_done"], 900)
            bomb = Path(tmp) / "big.gz"
            bomb.write_bytes(gzip.compress(b"x" * 2048))
            with self.assertRaisesRegex(ValueError, "unpacks to more"):
                lag.read_text(bomb, limit=1024)


class Instance(unittest.TestCase):
    def test_thread_budget_and_distance_are_leads(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = Path(tmp)
            (inst / "config").mkdir()
            (inst / "mods").mkdir()
            (inst / "options.txt").write_text("renderDistance:12\nsimulationDistance:12\n", encoding="utf-8")
            (inst / "config" / "DistantHorizons.toml").write_text(
                '[common.multiThreading]\n\tnumberOfThreads = 64\n\tthreadRunTimeRatio = "1.0"\n', encoding="utf-8")
            (inst / "config" / "c2me.toml").write_text("globalExecutorParallelism = 4\n", encoding="utf-8")
            (inst / "mods" / "minecolonies-1.21.1.jar").write_bytes(b"")
            info = lag.read_instance(inst)
        self.assertEqual(info["distant_horizons"]["numberOfThreads"], "64")
        self.assertIn("minecolonies", info["tick_heavy_present"])
        rows = lag.findings(None, None, info)
        self.assertTrue(rows and all(r.get("kind") == "lead" for r in rows))

    def test_prism_game_folder_is_read_and_findings_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = Path(tmp) / "Pack"
            game = inst / ".minecraft"
            (game / "mods").mkdir(parents=True)
            (inst / "instance.cfg").write_text("InstanceType=OneSix\n", encoding="utf-8")
            (game / "options.txt").write_text("renderDistance:12\nsimulationDistance:12\n", encoding="utf-8")
            (game / "mods" / "minecolonies-1.21.1.jar").write_bytes(b"")
            info = lag.read_instance(inst)
            self.assertEqual((info["instance"], info["simulationDistance"], info["mods"]), (str(inst), 12, 1))
            run = subprocess.run([sys.executable, "-m", "mcforge", "lag", "--instance", str(inst)], cwd=ROOT,
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            (game / "options.txt").write_text("renderDistance:8\nsimulationDistance:6\n", encoding="utf-8")
            (game / "mods" / "minecolonies-1.21.1.jar").unlink()
            clean = subprocess.run([sys.executable, "-m", "mcforge", "lag", "--instance", str(inst)], cwd=ROOT,
                                   capture_output=True, text=True)
            self.assertEqual((clean.returncode, clean.stdout.strip().splitlines()[-1]), (0, "no finding"), clean.stdout)


class Routing(unittest.TestCase):
    def test_tick_lag_phrasing_routes_to_lag_without_a_new_project(self):
        result = plan("my fps is high but my tickrate is hella low, mobs ai lags")
        self.assertFalse(result["mod_needed"])
        self.assertEqual([s.get("route") for s in result["steps"]], ["server tick lag"])
        self.assertIn("performance", result["steps"][0]["guide"])

    def test_lag_as_a_word_in_a_mod_request_still_creates_a_project(self):
        for request in ("create a new neoforge mod with a mob that does not cause lag", "my sword lags when I swing"):
            with self.subTest(request=request):
                result = plan(request)
                self.assertTrue(result["mod_needed"])
                self.assertNotIn("server tick lag", [step.get("route") for step in result["steps"]])

    def test_cli_requires_an_input_and_guide_exists(self):
        run = subprocess.run([sys.executable, "-m", "mcforge", "lag"], cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        guide = subprocess.run([sys.executable, "-m", "mcforge", "guide", "performance"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(guide.returncode, 0)
        self.assertIn("Can't keep up", guide.stdout)
        caps = json.loads(subprocess.run([sys.executable, "-m", "mcforge", "capabilities"], cwd=ROOT,
                                         capture_output=True, text=True).stdout)
        self.assertIn("lag", json.dumps(caps["commands"]))


if __name__ == "__main__":
    unittest.main()
