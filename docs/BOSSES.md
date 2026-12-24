# Boss encounters (`kit PROJECT boss --mob NAME`)

`kit PROJECT boss --mob NAME` adds the plumbing of a boss fight to a mob made by `kit PROJECT geomob --mob NAME` (NeoForge 1.21.1,
GeckoLib 4.9): a boss bar, health phases, an attack state machine timed to animation clips, camera shake, looping fight music, an
advancement and a loot table. Its four example attacks prove the plumbing; they are not a fight. Design the fight: what the player
must read, learn and answer, how the arena takes part, and what changes between phases besides numbers. Add as many attacks, phases
and mechanics as that needs, and replace any kit class that gets in the way.

## What the kit writes

| File | Owner afterwards | What it is |
|---|---|---|
| `kit/BossFight.java` | shared by every boss | `ServerBossEvent` wrapper: bar progress from health each tick, ordered health phases with a one-shot `onPhase(int)`, an invulnerable transition window, name from the custom name, phase in NBT, the synced "engaged" flag |
| `kit/AttackMachine.java` | shared | the attack table runner: weighted pick among rows whose range, phase, cooldown and condition fit; contacts fire on their exact tick; helpers `hitCone`, `hitRing`, `shockwave`, `leapAt`, `push` |
| `kit/BossAttackGoal.java` | shared | the one combat goal: approach, ask the machine, stand still for rooted rows, turn toward the target only during the wind-up |
| `kit/BossShake.java`, `kit/client/ScreenShake.java` | shared | camera shake through a vanilla entity event (ids 100 light, 101 heavy) and `ViewportEvent.ComputeCameraAngles`; no payload |
| `kit/BossMusicSource.java`, `kit/client/BossMusic.java` | shared | looping music for an engaged boss in range, fade in 1 s, fade out 3 s, vanilla music held off through `SelectMusicEvent`; no packets |
| `<mob>/<Mob>Entity.java` | the project | the boss variant of the geomob entity, written only when the entity is missing or still byte-identical to the geomob output; otherwise the kit leaves it alone and prints numbered integration steps |
| `<mob>/<Mob>Attacks.java` | the project | the attack table: the one file to edit to add attacks |
| `<mob>/<Mob>BossContent.java` | the project | registers the `music.<mob>` sound event (self-registering, the geomob registration class is not edited) |
| `gen/<Mob>Clips.java` | the pipeline | replaced by a boss placeholder only while it is the untouched geomob placeholder |
| `testing/<Mob>BossTests.java` | the project | GameTests, when the test mod exists |
| `advancement/slay_<mob>.json`, `loot_table/entities/<mob>.json`, `sounds.json` entry, lang keys | the project | written only where nothing is in the way; the loot table only replaces the empty geomob placeholder |

A second run creates nothing and lists every file as kept. `--force` rewrites the Java the kit owns or wrote, never
data, never pipeline output.

## The attack table

One row per attack, built with `row(id, clip, ticks)` and these columns:

| Column | Meaning |
|---|---|
| `id` | name for cooldowns and scripted starts (`machine().start(id, target)`) |
| `clip`, `ticks` | `<Mob>Clips.X` and `X_TICKS`: the clip triggered on the `action` controller and how long the row holds the machine |
| `contacts(X_CONTACT)` | ticks after the start on which `onContact(boss, target, index)` fires |
| `cooldown(t)` | ticks before the row may start again, counted from its end |
| `range(min, max)` | blocks from the boss's edge (centre distance minus half its width) to the target's centre |
| `weight(w)` | relative chance among the rows that fit right now |
| `phases(p, ...)` | phases that may use the row (1 = full health, 2 below 66 %, 3 below 33 %) |
| `when(...)` | optional extra condition: line of sight, on the ground, target airborne |
| `rooted()` | the boss stands still while the row runs |
| `onStart`, `onEnd` | optional hooks; `onEnd` also runs when a phase change interrupts the row |

Damage reads the `ATTACK_DAMAGE` attribute times a factor, so one number in `createAttributes` tunes the table. The
examples: a quick melee cone (light shake), a heavy slam (ring AoE with falloff, heavy shake, plus an expanding ground
shockwave from phase 2), a leap (contact 0 take-off, contact 1 landing ring), and a phase-2-only fireball volley.

## Clip contact ticks drive damage

The asset pipeline exports each clip twice: the animation for GeckoLib and `gen/<Mob>Clips.java` for the server.
`X_TICKS = round(seconds * 20)`; `X_CONTACT` exists only when the clip has `events={"contact": [...]}`, one entry per
hit, in seconds. Use lengths and event times in multiples of 0.05 s so the rounding is exact. Tick 0 is the tick the
attack starts on; contact tick c fires c ticks later. The client blends into the clip for the `action` controller's 2 ticks
first, so the drawn contact frame shows 2 ticks after the hit unless the event sits 0.1 s behind it (`guide animation clips`). The
server never waits for the client. The boss placeholder timings, as `mob/clips.py` lines:

```python
@clip("slam", 1.6, loop=False, ground=None, events={"contact": [0.85]}, group="action")     # SLAM_TICKS 32, SLAM_CONTACT {17}
@clip("leap", 1.4, loop=False, ground=None, events={"contact": [0.4, 1.1]}, group="action") # LEAP_TICKS 28, LEAP_CONTACT {8, 22}
@clip("cast", 1.2, loop=False, ground=None, events={"contact": [0.6]}, group="action")      # CAST_TICKS 24, CAST_CONTACT {12}
@clip("phase", 2.0, loop=False, ground=None, group="action")                                  # PHASE_TICKS 40
```

Keep `attack` (with its contact) and `death`. Full-body clips may use the default grounding instead of `ground=None`.

## Adding an attack

1. Author the clip in `mob/clips.py` with its `contact` events; run `build_assets.py anim`.
2. Add one row to `<Mob>Attacks.table()` using `<Mob>Clips.X`, `X_TICKS`, `X_CONTACT`.
3. Nothing else: the entity registers every row's clip as a triggerable animation, and the machine picks it up.
4. Add a GameTest that starts it by id and checks its effect on its contact tick.

## Phase rules

- Thresholds are health fractions, descending (`PHASES = {0.66f, 0.33f}`); crossing the n-th enters phase n + 2.
- Phases only go forward. One hit that crosses both thresholds fires phase 2, then phase 3, once each. Healing and
  loading a saved boss never fire `onPhase` again.
- On a phase change the entity interrupts the running attack, plays the `phase` clip, pauses new attacks and refuses
  damage for `PHASE_TICKS` (damage that bypasses invulnerability still lands).
- The flinch clip shares the `action` controller, so it plays only while no attack runs.

## Music and shake

- The server keeps an "engaged" flag in synced entity data (alive and a target, or hurt by a mob within the last
  100 ticks). `BossMusic` scans loaded entities every 5 client ticks; nothing else crosses the network.
- The track is `assets/<modid>/sounds/music/<mob>.ogg`, `stream: true`, category music (the music slider applies).
- Shake falls off linearly with distance (light 16 blocks, heavy 32) and is drawn as trauma squared.

## What was proven, at which tier

| Claim | Tier | Evidence |
|---|---|---|
| Files, placeholders, ownership rules, idempotent re-run, data never overwritten | toolkit unit tests | `tests/test_kit_boss.py` |
| The kit's Java compiles against NeoForge 21.1.265 and GeckoLib 4.9.3 | compile, package | proof project `verify` |
| Bar follows health; phase 2 fires exactly once, blocks damage, survives a save; the slam lands on its contact tick and frees the machine after its clip; a player's kill grants the advancement and the bar leaves with the body | headless GameTest server | `<Mob>BossTests` in the proof project's GameTest report |
| Shake, music, fade, vanilla music held off, clip sync with damage | not proven | needs a client run (`verify PROJECT --client`) and a person listening and watching |
| Feel: timing, readability, difficulty | not proven | playtest |
