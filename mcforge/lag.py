"""`lag`: tell server tick lag from frame-rate lag and point at the cause (read-only).

High FPS with slow or frozen mobs, crops, furnaces and redstone is the integrated server falling behind, not
rendering. Three inputs, each optional:

- a game log (latest.log, debug.log or a launcher console paste): the vanilla "Can't keep up!" lines, read with
  the rule that writes them (MinecraftServer.runServer, 1.20.3+): it warns when the server is more than 2 s behind
  schedule and at least 300 completed ticks (15 s of game time) after the previous warning, then forgives the
  backlog. Each warning therefore closes a window whose completed ticks and average TPS follow from its wall time
  and its backlog; a backlog far above what a steady overload at that rate builds over 300 ticks means freezes;
- a spark `.sparkprofile`: where the Server thread spends its time, split into tick work, waiting for chunks
  inside the tick, waiting for chunks between ticks (tasks queued by an off-thread getChunk) and idle;
- an instance folder: thread budget (Distant Horizons, C2ME, CPU threads), view and simulation distance and
  mods that are commonly heavy on the server tick.
"""
from __future__ import annotations

from collections import defaultdict
import datetime as dt
import gzip
import io
import json
import os
from pathlib import Path
import re
import zipfile
import zlib

from . import spark

MAX_LOG_BYTES = 64 * 1024 * 1024
GZIP_MAGIC = bytes((0x1F, 0x8B))
UTF16_BOMS = (bytes((0xFF, 0xFE)), bytes((0xFE, 0xFF)))
TICK_MS = 50
WARN_TICKS = 300  # OVERLOADED_WARNING_INTERVAL (10 s) + 100 ticks, counted on the tick schedule
WARN_THRESHOLD_MS = 2000  # OVERLOADED_THRESHOLD (1 s) + 20 ticks

CANT_KEEP_UP = re.compile(r"Can't keep up! Is the server overloaded\? Running (\d+)ms or (\d+) ticks behind")
TIME = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})(?:[.,](\d{1,3}))?")
START = re.compile(r"Starting integrated minecraft server|Starting minecraft server version|Done \([\d.]+s\)! For help")
JOIN = re.compile(r"\]: \S.* joined the game")
SPARK_TIMEOUT = "Timed out waiting for world statistics"

# Mods whose entities or block entities commonly dominate a server tick in large packs (substring of the JAR
# name, lower case). Presence is a lead to measure, not a verdict.
TICK_HEAVY = {
    "mca": "villager AI, brains and dialogue per villager (MCA Reborn and its addons)",
    "minecolonies": "citizen AI, pathfinding and colony requests",
    "townstead": "MCA town simulation",
    "create": "kinetic networks and contraptions",
    "mekanism": "machine and pipe networks",
    "alexsmobs": "many custom mob AIs",
    "mowziesmobs": "boss and mob AI",
    "cataclysm": "boss AI and structures",
    "irons_spellbooks": "spell entities and AI",
    "valkyrienskies": "ship physics",
    "physicsmod": "server-side physics objects",
    "ae2": "ME networks",
    "sophisticatedstorage": "storage upgrades that tick",
    "lootr": "per-player loot containers",
    "distanthorizons": "LOD world generation through the server's chunk system",
}


def _seconds(line: str, day: int) -> float | None:
    m = TIME.search(line)
    if not m:
        return None
    h, mi, s, ms = int(m[1]), int(m[2]), int(m[3]), int((m[4] or "0").ljust(3, "0"))
    # 12-hour launcher consoles print "08:16:20 PM"; a 24-hour value with PM stays as it is.
    if " PM]" in line[:40] and h < 12:
        h += 12
    elif " AM]" in line[:40] and h == 12:
        h = 0
    return day * 86400 + h * 3600 + mi * 60 + s + ms / 1000


def read_text(path: Path, limit: int = MAX_LOG_BYTES) -> str:
    """A log or dump as text: a rolled `.log.gz` is unpacked (bounded), UTF-16 (PowerShell `>` redirection, with or
    without a BOM) and UTF-8 with a BOM are decoded as such, anything else as UTF-8 with replacement characters (a
    Latin-1 byte in a player name must not hide the ASCII lines around it)."""
    path = Path(path)
    if path.stat().st_size > limit:
        raise ValueError(f"{path.name} larger than {limit} bytes")
    data = path.read_bytes()
    if data[:2] == GZIP_MAGIC:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
            data = packed.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"{path.name} unpacks to more than {limit} bytes")
    if data[:2] in UTF16_BOMS:
        return data.decode("utf-16", errors="replace")
    sample = data[:4096]
    if len(sample) >= 4 and sample.count(0) > len(sample) // 4:  # UTF-16 without a BOM: every other byte is zero
        return data.decode("utf-16-le" if sample[1] == 0 else "utf-16-be", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def read_log(path: Path) -> dict:
    path = Path(path)
    text = read_text(path)
    events, day, last = [], 0, None
    for line in text.splitlines():
        kind = None
        m = CANT_KEEP_UP.search(line)
        if m:
            kind = "warn"
        elif SPARK_TIMEOUT in line:
            kind = "spark_timeout"
        elif START.search(line):
            kind = "start"
        elif JOIN.search(line):
            kind = "join"
        if not kind:
            continue
        t = _seconds(line, day)
        if t is None:
            continue
        if last is not None and t < last - 3600:  # past midnight
            day += 1
            t += 86400
        last = t
        ev = {"kind": kind, "t": t, "line": line.strip()[:240]}
        if m:
            ev["behind_ms"], ev["behind_ticks"] = int(m[1]), int(m[2])
        events.append(ev)
    return analyse_events(events)


def analyse_events(events: list[dict]) -> dict:
    """Windows between warnings with completed ticks, average TPS and a freeze verdict."""
    windows, anchor, joined = [], None, False
    joins = [e for e in events if e["kind"] == "join"]
    for ev in events:
        # The warning schedule starts with the server and never resets for later players: only a server start and
        # the first join after it (spawn loading ends there in single player) move the window start.
        if ev["kind"] == "start":
            anchor, joined = ev["t"], False
            continue
        if ev["kind"] == "join":
            if not joined:
                anchor, joined = ev["t"], True
            continue
        if ev["kind"] != "warn":
            continue
        if anchor is None:
            anchor = ev["t"]
            windows.append({"at": _clock(ev["t"]), "behind_ms": ev["behind_ms"], "note": "no start point before it"})
            continue
        wall_ms = (ev["t"] - anchor) * 1000
        behind = ev["behind_ms"]
        anchor = ev["t"]
        if wall_ms <= 0:
            continue
        ticks = max(0.0, (wall_ms - behind) / TICK_MS)
        tps = ticks * 1000 / wall_ms
        row = {"at": _clock(ev["t"]), "wall_s": round(wall_ms / 1000, 1), "behind_ms": behind,
               "ticks_done": round(ticks), "avg_tps": round(tps, 1)}
        # A steady overload at this rate builds this backlog by the 300th tick, when the next warning may fire.
        steady = WARN_TICKS * TICK_MS * (20 / tps - 1) if tps > 0 else float("inf")
        if wall_ms < 3000:
            row["pattern"] = "join or world load (spawn chunks); not gameplay"
        elif behind > 1.5 * steady + WARN_THRESHOLD_MS:
            row["pattern"] = "freeze"
            row["detail"] = (f"{behind / 1000:.1f} s behind after {ticks:.0f} ticks; a steady {tps:.1f} TPS builds about "
                             f"{steady / 1000:.1f} s by the time it may warn, so most of it came from ticks that took seconds")
        elif ticks <= WARN_TICKS * 1.1:
            row["pattern"] = "overload or freeze (warned at the first chance; the log cannot tell which)"
        else:
            row["pattern"] = "steady overload"
        windows.append(row)
    gameplay = [w for w in windows if "avg_tps" in w and not w.get("pattern", "").startswith("join")]
    warns = [e for e in events if e["kind"] == "warn"]
    loading = [w for w in windows if w.get("pattern", "").startswith("join")]
    if gameplay:
        verdict = ("freezes: the server thread stops for seconds at a time" if any(w["pattern"] == "freeze" for w in gameplay)
                   else "server tick lag")
    elif warns:
        # A warning whose window has no start (or only join/world-load windows) is still lag: never "no tick lag".
        behind = max(e["behind_ms"] for e in warns)
        verdict = (f"behind {behind} ms during join or world load only" if len(loading) == len(warns)
                   else f"behind {behind} ms, window unknown")
    else:
        verdict = "no tick lag in this log"
    return {"warnings": len(warns), "joins": len(joins), "windows": windows,
            "spark_timeouts": len([e for e in events if e["kind"] == "spark_timeout"]), "verdict": verdict}


def _clock(t: float) -> str:
    t %= 86400
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:06.3f}"


# --- spark profile ------------------------------------------------------------------------------------------

TICK_FRAMES = ("MinecraftServer.tickServer", "IntegratedServer.tickServer", "DedicatedServer.tickServer")
WAIT_FRAME = "MinecraftServer.waitUntilNextTick"
CHUNK_WAIT = ("ServerChunkCache.getChunkBlocking",)
TICK_PARTS = ("ServerLevel.tickNonPassenger", "ServerLevel.tickChunk", "Level.tickBlockEntities", "ServerChunkCache.tick",
              "ServerLevel.tickCustomSpawners", "PersistentEntitySectionManager.tick", "ServerLevel.runBlockEvents",
              "ServerFunctionManager.tick", "LevelTicks.tick", "PlayerList.tick", "ServerConnectionListener.tick")
FUNCTION_TICK = "ServerFunctionManager.tick"
FUNCTIONS = "datapack functions"
SELECTOR_FRAMES = ("EntitySelector.findEntities", "EntitySelector.findPlayers")
SAVE_FRAME = "Entity.saveWithoutId"
# A mixin handler merged into a platform class keeps its mod in the method name: handler$abc000$modid$name.
MERGED = re.compile(r"^(?:handler|redirect|wrapOperation|wrapMethod|wrapWithCondition|modify\w*|localvar|constant|args)"
                    r"\$[a-z0-9]{3,}\$([a-z0-9_]+)\$")
IDLE_LEAVES = ("Unsafe.park", "LockSupport.parkNanos", "LockSupport.park", "Thread.sleep", "Thread.sleep0", "Object.wait",
               "Thread.yield", "Thread.onSpinWait")


def read_profile(path: Path, thread: str = "Server thread", top: int = 15) -> dict:
    data = spark.load(path)
    th = next((t for t in data["threads"] if t["name"] == thread), None)
    if th is None:
        names = sorted(t["name"] for t in data["threads"])[:40]
        raise ValueError(f"not a spark profile or no {thread!r} thread in it: {path}"
                         + (f" (threads: {', '.join(names)})" if names else ""))
    src = data["class_sources"]
    cats = defaultdict(float)
    tick_mods, wait_mods = defaultdict(float), defaultdict(float)
    tick_frames, own = defaultdict(float), defaultdict(float)
    mod_ids = set(src.values())
    total = nbt_ms = 0.0
    # (node, in_tick, in_wait, chunk_wait, mods already counted on this path, frame below tickChildren,
    #  nearest mod frame above, inside a tick function, inside an entity selector, inside the selector's entity save)
    stack = [(n, False, False, False, frozenset(), None, None, False, False, False) for n in spark.roots(th)]
    # Flattened nodes are reached by index: a node that refers to itself or an ancestor must not loop forever.
    visited: set[int] = set()
    while stack:
        node, in_tick, in_wait, chunk, seen, below, owner, in_fn, in_sel, in_save = stack.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        name = spark.frame(node)
        kids = spark.children(th, node)
        in_tick = in_tick or name in TICK_FRAMES
        in_wait = in_wait or name == WAIT_FRAME
        chunk = chunk or name in CHUNK_WAIT
        mod = spark.source_of(node["cls"], src)
        if mod and mod not in seen:
            (tick_mods if in_tick else wait_mods)[mod] += node["t"]
            seen = seen | {mod}
        merged = MERGED.match(node["m"])
        owner = mod or (merged.group(1) if merged and merged.group(1) in mod_ids else None) or owner
        if in_tick and below is None and name in TICK_PARTS:
            below = name
        in_fn = in_fn or name == FUNCTION_TICK
        in_save = in_save or (in_sel and name == SAVE_FRAME)
        in_sel = in_sel or name in SELECTOR_FRAMES
        self_t = max(0.0, node["t"] - sum(k["t"] for k in kids))
        if self_t:
            total += self_t
            idle = name in IDLE_LEAVES
            if in_tick:
                key = "tick: waiting for a chunk" if chunk else "tick: work"
                tick_frames[below or "other tick work"] += self_t
                # Work a datapack function asked for is the function's, whatever mod frames the lookup passes through.
                if in_fn or owner:
                    own[FUNCTIONS if in_fn else owner] += self_t
                if in_save and in_fn:
                    nbt_ms += self_t
            elif in_wait:
                key = ("between ticks: waiting for a chunk (off-thread getChunk tasks)" if chunk
                       else "between ticks: idle" if idle else "between ticks: tasks")
            else:
                key = "other"
            cats[key] += self_t
        for k in kids:
            stack.append((k, in_tick, in_wait, chunk, seen, below, owner, in_fn, in_sel, in_save))
    total = total or 1.0
    pct = lambda d: [[k, round(100 * v / total, 1)] for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:top] if v]
    meta = data["meta"]
    secs = (meta.get("end", 0) - meta.get("start", 0)) / 1000 if meta.get("end") else None
    return {"thread": thread, "sampled_ms": round(total), "seconds": secs, "ticks": meta.get("ticks"),
            "avg_tps": round(meta["ticks"] / secs, 1) if secs and meta.get("ticks") else None,
            "split_percent": pct(cats), "tick_parts_percent": pct(tick_frames),
            "mods_in_tick_percent": pct(tick_mods), "mods_between_ticks_percent": pct(wait_mods),
            "mods_own_work_percent": pct(own), "nbt_selector_percent": round(100 * nbt_ms / total, 1)}


# --- thread dumps -------------------------------------------------------------------------------------------

PLATFORM_FRAMES = ("java.", "jdk.", "sun.", "net.minecraft.", "com.mojang.", "net.neoforged.", "cpw.mods.",
                   "org.spongepowered.", "com.llamalad7.mixinextras.")
MAX_DUMP_FILES = 500


def read_dumps(paths: list[Path]) -> dict:
    """jstack / jcmd Thread.print dumps taken during a freeze: who waits on a chunk the server thread must make.

    An off-thread ServerChunkCache.getChunk queues the request on the server thread and joins it; the first non-game
    frame below that join is the mod whose code asked. The server thread itself is counted as waiting when it sits
    in getChunkBlocking."""
    files = []
    for p in paths:
        p = Path(p)
        files += sorted(f for f in p.iterdir() if f.is_file()) if p.is_dir() else [p]
    files = files[:MAX_DUMP_FILES]
    waiters, server = defaultdict(int), defaultdict(int)
    skipped = []
    for f in files:
        try:
            text = read_text(f)
        except (OSError, ValueError, EOFError, zlib.error):
            text = ""
        if "java.lang.Thread.State" not in text and '"Server thread"' not in text:
            skipped.append(f.name)
            continue
        for block in text.replace("\r\n", "\n").split("\n\n"):
            if not block.startswith('"'):
                continue
            name = block.split('"')[1]
            frames = [ln.strip()[3:].split("(")[0] for ln in block.splitlines() if ln.strip().startswith("at ")]
            if name == "Server thread":
                server["waiting for a chunk (getChunkBlocking)" if any(fr.endswith("getChunkBlocking") for fr in frames)
                       else "other"] += 1
                continue
            idx = next((i for i, fr in enumerate(frames) if fr.endswith("ServerChunkCache.getChunkOffThread")), None)
            if idx is None:
                continue
            caller = next((fr for fr in frames[idx + 1:] if not fr.startswith(PLATFORM_FRAMES)), "game code only")
            via = next((fr for fr in frames[idx + 1:] if fr.startswith("net.minecraft.") and "ServerChunkCache" not in fr
                        and not fr.startswith("net.minecraft.world.level.Level.")), "")
            waiters[(re.sub(r"\d+", "N", name), caller, via)] += 1
    return {"dumps": len(files) - len(skipped), "skipped_not_dumps": skipped[:20], "server_thread": dict(server),
            "chunk_waiters": [{"thread": t, "caller": c, "through": v, "samples": n}
                              for (t, c, v), n in sorted(waiters.items(), key=lambda kv: -kv[1])[:20]]}


# --- instance ---------------------------------------------------------------------------------------------

def _toml_value(text: str, key: str) -> str | None:
    m = re.search(rf"(?m)^\s*{re.escape(key)}\s*=\s*\"?([^\"\n#]+)\"?", text)
    return m[1].strip() if m else None


def read_instance(instance: Path) -> dict:
    from .launchers import game_dir
    out = {"instance": str(instance), "cpu_threads": os.cpu_count()}
    inst = game_dir(Path(instance))  # Prism/MultiMC keep options.txt, config/ and mods/ in .minecraft/ (or minecraft/)
    opts = inst / "options.txt"
    if opts.exists():
        for line in opts.read_text(encoding="utf-8", errors="replace").splitlines():
            k, _, v = line.partition(":")
            if k in ("renderDistance", "simulationDistance"):
                out[k] = int(v) if v.isascii() and v.isdigit() else v
    dh = inst / "config" / "DistantHorizons.toml"
    if dh.exists():
        t = dh.read_text(encoding="utf-8", errors="replace")
        out["distant_horizons"] = {k: _toml_value(t, k) for k in (
            "numberOfThreads", "threadRunTimeRatio", "threadPriority", "enableDistantGeneration", "chunkGeneratorMode",
            "distantGeneratorMode", "lodChunkRenderDistanceRadius", "limitIfServerUnhealthy")}
    c2me = inst / "config" / "c2me.toml"
    if c2me.exists():
        out["c2me"] = {"globalExecutorParallelism": _toml_value(c2me.read_text(encoding="utf-8", errors="replace"),
                                                                "globalExecutorParallelism")}
    mods = inst / "mods"
    names = sorted(p.name.lower() for p in mods.glob("*.jar")) if mods.is_dir() else []
    out["mods"] = len(names)
    out["tick_functions"] = tick_functions(sorted(mods.glob("*.jar"))) if mods.is_dir() else []
    out["tick_heavy_present"] = {k: v for k, v in TICK_HEAVY.items() if any(n.startswith(k) or f"-{k}" in n or f"_{k}" in n
                                                                            for n in names)}
    return out


TICK_TAG = re.compile(r"data/minecraft/tags/functions?/tick\.json")
CALL = re.compile(r"\bfunction\s+([a-z0-9_.-]+:[a-z0-9_./-]+)")
TYPED = re.compile(r"(?:^|,)\s*type\s*=\s*[^!\s]")
MAX_FUNCTION_BYTES = 1024 * 1024
MAX_FUNCTIONS_PER_JAR = 5000


def _selectors(line: str):
    """(selector letter, bracket text) of every @x[...] in a command line."""
    at = 0
    while (at := line.find("@", at)) >= 0:
        kind, start = line[at + 1:at + 2], at + 2
        at += 1
        if not kind or kind not in "aenprs" or line[start:start + 1] != "[":
            continue
        depth = 0
        for end in range(start, len(line)):
            depth += line[end] in "[{"
            depth -= line[end] in "]}"
            if depth == 0:
                yield kind, line[start + 1:end]
                break


def tick_functions(jars) -> list[dict]:
    """Functions the minecraft:tick tag runs every tick (and the functions they call) that select entities by nbt=.
    untyped counts @e and @n selectors with nbt= and no positive type= filter: those serialise every loaded entity.
    At most MAX_FUNCTIONS_PER_JAR functions are followed per JAR."""
    rows = []
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as archive:
                names = {info.filename: info for info in archive.infolist()}
                queue = []
                for name, info in names.items():
                    if TICK_TAG.fullmatch(name) and info.file_size <= MAX_FUNCTION_BYTES:
                        values = json.loads(archive.read(name)).get("values", [])
                        queue += [v.get("id") if isinstance(v, dict) else v for v in values]
                done = set()
                while queue and len(done) < MAX_FUNCTIONS_PER_JAR:
                    fid = queue.pop(0)
                    if not isinstance(fid, str) or fid in done or fid.startswith("#") or ":" not in fid:
                        continue
                    done.add(fid)
                    namespace, path = fid.split(":", 1)
                    info = (names.get(f"data/{namespace}/function/{path}.mcfunction")
                            or names.get(f"data/{namespace}/functions/{path}.mcfunction"))
                    if info is None or info.file_size > MAX_FUNCTION_BYTES:
                        continue
                    nbt = untyped = 0
                    for line in archive.read(info).decode("utf-8", "replace").splitlines():
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        queue += CALL.findall(line)
                        for kind, body in _selectors(line):
                            if "nbt=" in body and kind != "s":
                                nbt += 1
                                untyped += kind in "en" and not TYPED.search(body)
                    if nbt:
                        rows.append({"jar": Path(jar).name, "function": fid, "nbt_selectors": nbt, "untyped": untyped})
        except (OSError, ValueError, KeyError, AttributeError, TypeError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
            continue
    return rows


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --- verdict ------------------------------------------------------------------------------------------------

def findings(log: dict | None, prof: dict | None, inst: dict | None, dumps: dict | None = None) -> list[dict]:
    rows = []
    for w in (dumps or {}).get("chunk_waiters", [])[:3]:
        rows.append({"what": f"{w['thread']} blocks the server thread on chunk generation",
                     "evidence": f"{w['samples']} dump(s): {w['caller']}" + (f" via {w['through']}" if w["through"] else ""),
                     "fix": "that code asks the ServerLevel (or its StructureManager) from a generation thread; it must ask "
                            "the WorldGenLevel it was given. Fix or patch that mod (a mixin redirecting the call to the "
                            "region), or keep the generator that runs it (Distant Horizons FEATURES mode) away from those "
                            "biomes; tuning thread counts only changes how often it happens"})
    if log and log.get("windows"):
        rows.append({"what": log["verdict"], "evidence": [w for w in log["windows"] if "avg_tps" in w][:6]})
    split = dict(prof["split_percent"]) if prof and "split_percent" in prof else {}
    between_chunk = split.get("between ticks: waiting for a chunk (off-thread getChunk tasks)", 0)
    tick_chunk = split.get("tick: waiting for a chunk", 0)
    if between_chunk >= 5:
        rows.append({"what": "server thread blocked on chunk generation between ticks",
                     "evidence": f"{between_chunk}% of the server thread in getChunkBlocking inside tasks another thread queued "
                                 "(off-thread getChunk); average MSPT does not include this time, so it hides the freezes",
                     "fix": "find who requests chunks off-thread: thread dumps during a freeze (--dumps; threads in "
                            "CompletableFuture.join under ServerChunkCache.getChunkOffThread name the mod). Pre-generated "
                            "terrain (Chunky) and fewer generator threads make it rarer; only fixing the caller removes it"})
    if tick_chunk >= 5:
        rows.append({"what": "a tick waits for chunk generation", "evidence": f"{tick_chunk}% in getChunkBlocking inside the tick",
                     "fix": "something in the tick loads unloaded chunks (structure search, mob pathing to far targets, "
                            "a mod scanning terrain); the mods_in_tick list names it"})
    functions = dict(prof.get("tick_parts_percent") or []).get(FUNCTION_TICK, 0) if prof else 0
    if functions >= 10:
        rows.append({"what": "datapack tick functions take a large share of the server thread",
                     "evidence": f"{FUNCTION_TICK} {functions}%; entity serialisation for nbt= selectors "
                                 f"{prof.get('nbt_selector_percent', 0)}%",
                     "fix": "lag --instance PATH lists the tick functions with nbt= selectors. A selector with nbt= "
                            "serialises every candidate entity each tick: put type=, tag= or distance= before it, "
                            "or remove the pack or mod that ships the function"})
    if prof and split.get("tick: work", 0) >= 60:
        top = ", ".join(f"{m} {p}%" for m, p in (prof.get("mods_own_work_percent") or prof["mods_in_tick_percent"])[:5])
        rows.append({"what": "tick work is the limit", "evidence": f"tick work {split['tick: work']}%; heaviest mods: {top}",
                     "fix": "reduce what ticks: entity counts (census), simulation distance, the heaviest mod's settings"})
    untyped = [row for row in (inst or {}).get("tick_functions", []) if row["untyped"]]
    if untyped:
        rows.append({"what": "tick functions select entities by nbt= without a type filter (lead, not a measurement)",
                     "evidence": ", ".join(f"{row['jar']} {row['function']} ({row['untyped']} selector(s))" for row in untyped[:6]),
                     "fix": "each such selector serialises every loaded entity and player every tick; a spark profile "
                            f"shows the cost under {FUNCTION_TICK}. Remove the mod or add type= to the selector"})
    if inst:
        cpu = inst.get("cpu_threads") or 0
        dh = inst.get("distant_horizons") or {}
        dh_threads = _num(dh.get("numberOfThreads")) or 0
        ratio = _num(dh.get("threadRunTimeRatio")) or 1.0
        c2 = _num((inst.get("c2me") or {}).get("globalExecutorParallelism")) or 0
        busy = dh_threads * ratio + c2
        if cpu and busy >= cpu - 3:
            rows.append({"kind": "lead", "what": "worker threads may leave no core for the server and render threads",
                         "evidence": f"Distant Horizons {dh_threads:g} x {ratio:g} + C2ME {c2:g} on {cpu} CPU threads",
                         "fix": "keep DH threads x run-time ratio + C2ME workers at or below about half the CPU threads "
                                "while playing; raise them only for a pre-generation session"})
        sim = inst.get("simulationDistance")
        if isinstance(sim, int) and sim > 8 and inst.get("tick_heavy_present"):
            rows.append({"kind": "lead", "what": "simulation distance with tick-heavy mods",
                         "evidence": f"simulationDistance {sim} ticks {(2 * sim + 1) ** 2} chunks around the player",
                         "fix": "simulation distance 6-8 cuts ticking chunks to 169-289; render distance is separate"})
    return rows


def run(log: Path | None = None, profile: Path | None = None, instance: Path | None = None,
        dumps: list[Path] | None = None) -> dict:
    result = {}
    if dumps:
        result["dumps"] = read_dumps(dumps)
    if log:
        result["log"] = read_log(log)
    if profile:
        result["profile"] = read_profile(profile)
    if instance:
        result["instance"] = read_instance(instance)
    result["findings"] = findings(result.get("log"), result.get("profile"), result.get("instance"), result.get("dumps"))
    return result


def summary_lines(result: dict) -> list[str]:
    out = []
    log = result.get("log")
    if log:
        out.append(f"log: {log['warnings']} Can't-keep-up warning(s); {log['verdict']}")
        for w in log["windows"]:
            if "avg_tps" in w:
                out.append(f"  {w['at']}  {w['wall_s']:>6} s  behind {w['behind_ms']:>6} ms  {w['ticks_done']:>5} ticks  "
                           f"{w['avg_tps']:>5} TPS  {w['pattern']}")
        if log.get("spark_timeouts"):
            out.append(f"  spark timed out waiting for the server thread {log['spark_timeouts']}x (it was blocked)")
    prof = result.get("profile")
    if prof and "split_percent" in prof:
        out.append(f"profile: {prof['thread']} {prof['seconds']} s, {prof['ticks']} ticks, {prof['avg_tps']} TPS")
        out += [f"  {p:5.1f}%  {k}" for k, p in prof["split_percent"]]
        if prof.get("tick_parts_percent"):
            out.append("  tick parts: " + ", ".join(f"{k} {p}%" for k, p in prof["tick_parts_percent"][:6]))
        if prof.get("mods_own_work_percent"):
            out.append("  work by the nearest mod frame: " + ", ".join(f"{m} {p}%" for m, p in prof["mods_own_work_percent"][:8]))
        out.append("  mods on the stack (inclusive; a mod that wraps a platform call shows the work it wraps): "
                   + ", ".join(f"{m} {p}%" for m, p in prof["mods_in_tick_percent"][:8]))
    elif prof:
        out.append(f"profile: {prof.get('error')}")
    dumps = result.get("dumps")
    if dumps:
        out.append(f"dumps: {dumps['dumps']}; server thread {dumps['server_thread']}")
        for w in dumps["chunk_waiters"][:8]:
            out.append(f"  {w['samples']:>4}  {w['thread']} <- {w['caller']}" + (f"  (via {w['through']})" if w["through"] else ""))
    inst = result.get("instance")
    if inst:
        dh = inst.get("distant_horizons") or {}
        out.append(f"instance: {inst['mods']} mods, {inst['cpu_threads']} CPU threads, render {inst.get('renderDistance')} / "
                   f"simulation {inst.get('simulationDistance')}, DH threads {dh.get('numberOfThreads')} x "
                   f"{dh.get('threadRunTimeRatio')}, C2ME {(inst.get('c2me') or {}).get('globalExecutorParallelism')}")
        if inst.get("tick_heavy_present"):
            out.append("  tick-heavy mods present: " + ", ".join(sorted(inst["tick_heavy_present"])))
    for f in result.get("findings", []):
        if isinstance(f.get("evidence"), list):
            continue
        label = "LEAD (configuration, not measured)" if f.get("kind") == "lead" else "FINDING"
        out.append(f"{label} {f['what']}: {f['evidence']}")
        if f.get("fix"):
            out.append(f"  fix: {f['fix']}")
    if not result.get("findings"):
        out.append("no finding")
    return out
