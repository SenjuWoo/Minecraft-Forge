# Server tick lag

High FPS while mobs stand still, crops stop growing, furnaces stall and blocks reappear after you break them is the
server falling behind, not rendering. In single player the integrated server runs on its own thread (`Server thread`)
beside the render thread; frame-rate settings, shader packs and upscalers do not touch it. This guide covers telling the
two apart, measuring the server, the causes found so far and their fixes. Rendering and world-streaming performance:
`guide libraries` (performance section).

## Tell it apart

| Symptom | Thread | First check |
|---|---|---|
| Low or uneven FPS, smooth mobs | Render | F3 frame graph; `libraries` guide |
| High FPS, mobs/animals/villagers frozen or slow, rubber-banding items | Server | `Can't keep up!` lines in the log; spark TPS/MSPT |
| Both stutter at the same moment | GC or disk | GC pauses in the JVM log; one is starving the other of CPU |

`lag --log logs/latest.log` (or a launcher console paste) reads the warnings for you; gzipped and UTF-16 logs are read
too. It prints a summary (`--json` for every row) and exits 1 when it has findings, 0 when the inputs are clean.

## Reading "Can't keep up!"

The rule that writes the line (`MinecraftServer.runServer`, 1.20.3+, read in the 1.21.1 sources): it warns when the
server is more than 2 s behind schedule (1 s plus 20 ticks) and at least 300 completed ticks (10 s plus 100 ticks of
game time) after the previous warning, then forgives the whole backlog. So:

- each warning closes a window: completed ticks = (wall time - backlog) / 50 ms, average TPS = ticks / wall time;
- a steady overload at T TPS reaches about `15 s x (20 / T - 1)` of backlog by the 300th tick, when it may warn
  again; a backlog well above that means a few ticks took seconds: **freezes**, not a slow server;
- few warnings do not mean little lag: at 8 TPS the next warning comes after about 37 s of wall time;
- the warning right after joining a world is spawn loading, not gameplay.

`lag` prints each window with its ticks, average TPS and the verdict (freeze, steady overload, or ambiguous when it
warned at the first chance).

## MSPT hides freezes

`getAverageTickTimeNanos` (what spark and most TPS mods call MSPT) times `tickServer` only. Work the server thread does
between ticks - running tasks other threads queued, including chunk loads - is outside it. A server can show
15-30 ms MSPT and still stop for 20 s. Measure ticks per wall-clock second (count tick events against
`System.currentTimeMillis`) next to MSPT; when they disagree, the time is between ticks.

## Measure

1. Copy the affected world; never profile the only copy. Keep the player where the lag happens (no teleport, no
   spectator: spectators do not drive spawning and mob AI the same way).
2. spark: `/spark profiler start --thread * --interval 10`, play, `/spark profiler stop --save-to-file`, then
   `lag --profile config/spark/<file>.sparkprofile`. spark already runs a server-thread-only background profiler;
   stop it first or the saved file is that one. `lag` splits the server thread into tick work, chunk waits inside the
   tick, chunk waits between ticks and idle, then the tick itself into its parts (entities, scheduled block and fluid
   ticks, chunk ticks, datapack functions, players) and into work per mod.
   - "work by the nearest mod frame" charges each sample to the closest mod on its stack, counting mixin handlers
     merged into game classes (`handler$abc000$modid$name`), and charges everything a datapack function asked for
     to "datapack functions".
   - "mods on the stack" is inclusive time. A mod that only wraps a game call (an entity getter, the level tick)
     appears there with all the work it wraps (over half the tick inclusive with under 1% of its own is a normal
     reading for a wrapper). Read the first list for the cause and the second for who is involved.
3. Thread dumps during a freeze: the JDK's `jstack PID` (or `jcmd PID Thread.print`) every 2-3 s for a minute, then
   `lag --dumps FOLDER`. A profile shows that the server thread waits; only a dump of the other threads shows who it
   waits for. `jstack` attaches read-only and ships with the JDK the instance runs.
4. `lag --instance INSTANCE` (a Prism or MultiMC instance folder works too: its game folder is read): CPU threads,
   Distant Horizons and C2ME thread counts, render and simulation distance, mods that are commonly heavy on the
   tick, and the tick functions in `mods/` that select entities by `nbt=`. These are leads, not measurements.
5. Change one thing, repeat the same run, compare.

## Causes and fixes

**Off-thread getChunk from world generation (measured, NeoForge 1.21.1, 2026-12).** A worldgen feature asked the
ServerLevel's `StructureManager.hasAnyStructureAt` instead of the `WorldGenLevel` it was given. Features run off the
server thread (C2ME workers, Distant Horizons' generator), so the call became `ServerChunkCache.getChunkOffThread`:
the worker blocks on `CompletableFuture.join` and the server thread must produce that chunk up to
`STRUCTURE_REFERENCES` before it ticks again. Under Distant Horizons' FEATURES generation the chunk exists only in DH's
own region, so the server generates structure data from scratch: 11-21 s freezes every half minute while LODs were
built, average MSPT 15-30 ms the whole time.
- Signature: profile shows the server thread in `getChunkBlocking` under `pollTask` / `managedBlock` between ticks
  (about a third of its time in that run); dumps show `DH-World Gen Thread[N]` (or `c2me-worker-N`) parked in
  `CompletableFuture.join` below `ServerChunkCache.getChunkOffThread`, with the mod's feature class a few frames down.
- Fix: patch the caller. A mixin `@Redirect` on the call that answers from the region (`context.level().getChunk(x, z,
  ChunkStatus.STRUCTURE_REFERENCES).hasAnyStructureReferences()`, the same test `hasAnyStructureAt` makes) removes the
  blocking call and keeps the feature. `@Pseudo` with string targets needs no compile dependency on the mod; read the
  call's owner and descriptor with `javap -c` on the class first. Report it upstream.
- Workarounds while waiting: pre-generate the area (Chunky), DH `chunkGeneratorMode` below FEATURES, or a data pack
  that empties the feature. Fewer generator threads only make freezes rarer.

**Tick functions with `nbt=` selectors (measured, NeoForge 1.21.1, 2026-12).** A mod that is a data pack in a JAR
put two commands in its `minecraft:tick` function that select with `@e[nbt={...}]` and no `type=`. An NBT test
serialises the whole entity (`Entity.saveWithoutId`), so every loaded entity and the player (recipe book, every mod's
attachments and capability data) were written to NBT twice per tick: 49.9% of the server thread, 15.9 TPS at 63 ms
MSPT. Without the mod, same world and position: 19.3 TPS at 42 ms.
- Signature: tick parts show `ServerFunctionManager.tick` high and `lag` reports the share spent in entity
  serialisation for selectors; `lag --instance` names the JAR and function.
- Fix: selectors filter in order, so `type=`, `tag=` or `distance=` before `nbt=` cuts the candidates; a function
  that needs one item should tag it once and select the tag. For an installed mod: remove it, or shadow the function
  with a data pack. A typed scan over dropped items still cost 8.5% of the tick in the same pack.

**Thread budget (lead).** Distant Horizons generator threads x `threadRunTimeRatio` plus C2ME workers near the CPU
thread count leave the server and render threads competing with background generation; on Windows the integrated
server thread can run at a lower OS priority than DH's pool. Settings tuned for LOD fill speed in flight were measured
on frame rate only; check TPS too before keeping them.

**Too much ticking (lead).** Simulation distance sets the ticking area: `(2s + 1)^2` chunks (12 -> 625, 8 -> 289,
6 -> 169). Village and colony mods (villager brains, citizens, pathfinding), kinetic and machine networks and boss
mobs scale with it. Render distance is separate and does not tick. Entity counts per type (a census over
`level.getAllEntities()`) find farms and spawners gone wrong.

**What does not help.** More heap (ZGC already runs pauseless; allocation was not the limit), FPS mods, shader
settings, upscalers. They change the render thread.

## Proving a fix

Same world copy, same position, same run length before and after; record the warnings, ticks per wall second, the
profile split and a dump sample. A run without warnings is only a pass if it covered the situation that froze (for
DH: terrain where LODs were still being generated).
