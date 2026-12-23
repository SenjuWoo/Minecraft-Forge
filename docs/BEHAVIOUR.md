# Mob behaviour (NeoForge 1.21.1)

Goals, state machines, sequences and the vanilla traps finished mobs ran into. The build order is in `guide mobs`; boss fights are
in `guide boss`; signatures in `guide api`.

## Rules that held

- The server decides everything from tick counts; the client draws. Hits land at the clip's contact tick, items spawn at theirs, and a `MCFORGE-TRACE` line can compare where the server spawned something with where the client drew the source.
- Start from the vanilla base that gives the most for free (`TamableAnimal` for owner, sit and follow; `NeutralMob` for anger; `AbstractHorse` for riding) and note what its side effects cost (`guide api`, `guide entities`).
- Goals that script an action take the movement flags and hold the mob still; random idle actions run only when nothing else does.
- Goals run on alternate ticks. In 1.21.1 `Mob.serverAiStep` calls the full `goalSelector.tick()` (it evaluates `canUse` and `canContinueToUse`, and ticks every running goal) only when `tickCount + getId()` is even; on the other ticks only running goals whose `requiresUpdateEveryTick()` is true get `tick()`. A throttle `tickCount % N == 0` with an even N in `canUse` (or in a goal's `tick()`) therefore never fires for a mob with an odd entity id, and a game-time modulo only moves the problem (a pick-up GameTest passed one run and failed the next; a scan cooldown of 20 acted as 40). Throttle with a deadline instead: `long now = mob.level().getGameTime(); if (now < nextTry) return false; nextTry = now + N;`, and return true from `requiresUpdateEveryTick()` in a goal whose `tick()` counts ticks. `adjustedTickDelay` halves delays for the same reason.
- Protectors and guardians: the goal "a hostile is targeting someone I protect" goes in the target selector at priority 1 and `HurtByTargetGoal` at 2. A running priority-1 `HurtByTargetGoal` is never interrupted, so the mob kept fighting whatever hit it while a villager next to it was attacked. Exclude the mob itself from the protected set (`e.getTarget() != this`) so its own attackers never outrank a monster chasing someone else; keep "protected", "ignored" and "hunters" as entity type tags so packs can extend them.
- One-shot actions (hug, cook, offer, lay, harvest): `kit PROJECT actions` writes `ActionMachine`, timed from the generated clip table. Tick it from `tick()` on the server, never from `customServerAiStep` (a NoAI subject never runs it, so a devshots burst or a statue freezes mid-action), end the action when the mob is dying, and put its `describe()` (state plus the last 24 transitions) in every behaviour GameTest message.
- Standing on an exact spot (a nest, a mark): vanilla navigation stops about a block short and re-pathing never settles. Path while far, below about 2.5 blocks hand over to the move control (`setWantedPosition(centre, 1.0)`), and on the align step snap once (navigation stop, cardinal yaw, zero motion, `setWantedPosition(centre, 0.0)`); three timing flakes in 20 runs went to none.
- Per-instance client state (springs, chain nodes, blink timers) lives in a client-only field of the entity typed `Object`, never in a static.
- Natural spawns, loot and structures are data (biome modifiers, tags, loot tables, structure sets) so a pack can retune them. A mob that belongs to a place gets a home block inside a structure (`kit PROJECT home`, `build_assets.py world`, `guide worldgen`), never an entity stored in the template.
- Config values read in GameTests need safe getters (defaults before the config loads).
- A sequence (a ride, a scene, a ritual) is a server table of (phase, tick) -> effects built from the generated clip tick constants; the entity counts ticks and never waits for the client. One abort path restores everything (blocks, props, wardrobe, camera, items), with a GameTest per abort cause.
- Find blocks the mob needs (food, plants, stations) with a POI type on the right block state (`PoiManager` search), not by scanning blocks every few ticks; the POI updates itself when the block grows or is used.
- Never sync a world position as a float: at large coordinates it is off by about 0.1 block. A seat or camera uses an entity's own double position.
- A boss: one per structure through its home block, no biome spawns; music as a looping streamed sound started and stopped on the client with boss-bar membership. "At most one per world, only after X" is a server spawner gated on SavedData, not a biome modifier.
- Effects on any mob (possession, curses, merges) live in a data attachment on the host, not in a replacement entity: the host keeps its model, loot and identity, and it works on modded mobs and players.
- A titan: author at a native size near 42 px and scale the renderer (1.75 gives a 4.6-block boss); detail density is then per screen, not per block.
- A creature of any block: texture it at runtime from the block atlas (per-face sprites, procedural UV from rest-pose positions, block tint) instead of baking per block; hand-made variants seed the painter with the vanilla block texture.
- One-of-a-kind companions: `updateInterval(1)` on the entity type makes client-side motion reading smooth.

Vanilla traps read in the 1.21.1 sources:

- **A rideable flyer turns gravity off while airborne.** On a dedicated server (`allow-flight=false`, the default) `ServerGamePacketListenerImpl.handleMoveVehicle` marks a vehicle that hovers with gravity on as floating, and `tick()` kicks the rider after 80 ticks at default gravity ("kicked for floating a vehicle too long"). The integrated server allows flight (`IntegratedServer.initServer`), so singleplayer and devshots runs never show the kick: test the mount on a dedicated server. `setNoGravity(true)` while the mount flies, false when it lands.
- **Anger that ends.** `NeutralMob.updatePersistentAnger(level, true)` never counts the anger timer down while the target is a player, so the fight never ends on its own; pass false for a timed fight.
- **Squid set their own velocity.** `Squid.aiStep` overwrites delta movement every tick, so a pull, drag or knockback through `setDeltaMovement`/`push` does not move them (or mobs built on them); move them by position or leave them out.
- **GeckoLib babies render full-sized.** `GeoEntityRenderer` scales by `LivingEntity.getScale()` (the `SCALE` attribute) only, not `getAgeScale()`; a baby needs its own scale in the renderer's `scaleModelForRender`.
- **`PathNavigation.isDone()` is also true with no path** (`path == null`): an arrival check that trusts it reads a failed path as "arrived"; check the distance too.

## Wading and swimming

- `LivingEntity.canBreatheUnderwater()` is final in 1.21.1: put the entity type in the `minecraft:can_breathe_under_water` entity type tag.
- A mob that walks on the bottom instead of floating: raise `getFluidJumpThreshold()` to the depth it wades, and call
  `getNavigation().setCanFloat(false)` after the goals are added (`FloatGoal` switches it on).
