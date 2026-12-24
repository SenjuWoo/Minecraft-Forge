# Verified API facts: NeoForge 21.1.265 / Minecraft 1.21.1 / GeckoLib 4.9.3

Signatures and behaviours that finished mods needed, each read from the pinned sources or bytecode and then compiled and run. They save the "look everything up first" task of a new mob project: spot-check the rows you depend on instead of rediscovering them. On another version, treat every row as a lead and re-verify it:

```text
minecraft-forge gradle PROJECT createMinecraftArtifacts        # once: prepares the NeoForge sources jar
minecraft-forge sources --project PROJECT "LivingIncomingDamageEvent"
javap -p -cp <geckolib jar from the Gradle cache> software.bernie.geckolib.cache.object.GeoBone
```

The compiler is the final authority: a row a build contradicts is wrong for your version.

## GeckoLib 4.9.3

Use the build your target pack ships (`inventory --instance PATH`). `libs --add geckolib --project PROJECT --version 4.9.3` resolves the NeoForge file's Modrinth version id (`Grwn5rUB`); a bare version number in a Gradle coordinate can resolve another loader's file.

4.9.4 (2026-11 reference pack): `GeoRenderer`, `GeoEntityRenderer`, `GeoObjectRenderer` and `AutoGlowingGeoLayer` keep every method signature of 4.9.3, and `GeoGlowingTextureMeta` and `BakedModelFactory$Builtin` are byte-identical (compared with `javap -c -p`), so the glow, UV and kit rows below hold and a mod built on 4.9.3 loads on 4.9.4. Pin the version the target pack ships for a new mod.

## GeckoLib: GeoBone

| Need | Signature |
|---|---|
| Rotation | `setRotX/Y/Z(float)` radians, `updateRotation(x, y, z)`, `getRotX/Y/Z()` |
| Position | `setPosX/Y/Z(float)` model px, `updatePosition(...)`; **position X is negated at render** (`translate(-posX/16, posY/16, posZ/16)`) |
| Scale | `setScaleX/Y/Z(float)`, `updateScale(...)`; **scale is inherited by child bones** |
| Visibility | `setHidden(boolean)`, `setChildrenHidden(boolean)`, `isHidden()` |
| Rest pose | `getInitialSnapshot()` -> `BoneSnapshot`: `getRotX()`, `getOffsetX()`, `getScaleX()` ... |
| Pivot | `getPivotX/Y/Z()` |
| Tree | `getParent()`, `getChildBones()`, `getCubes()`, `getName()` |
| Tracking | `setTrackingMatrices(true)`, `getWorldPosition()`, `getModelPosition()`, `getLocalSpaceMatrix()`, `getWorldSpaceMatrix()` |

Bone transform, in Blockbench pixel space (front -Z, +X the model's own right side), from `GeoRenderer.renderRecursively` and `RenderUtil`:

```text
M_bone = T(-posX, posY, posZ) * T(pivot) * Rz(rz) * Ry(ry) * Rx(rx) * S(sx, sy, sz) * T(-pivot)
point  = M_root * ... * M_parent * M_bone * p
world  = entity position + Ry(180 - bodyYaw) * (p / 16 * renderScale)      (+ 0.01 block lift)
```

- **Cubes are the default baker's limit, not the renderer's.** `Bone.polyMesh()` (`poly_mesh` in the geometry JSON) is parsed and `BakedModelFactory.Builtin.constructBone` ignores it. `new GeoQuad(GeoVertex[] vertices, Vector3f normal, Direction)` takes any four corners, `renderCube` draws every quad of a `GeoCube`, and `BakedModelFactory.register(String namespace, BakedModelFactory)` replaces the baker for one namespace. One normal per quad; per-vertex normals need `createVerticesOfQuad` overridden. The kit's `MeshModels` does both (run in a 4.9.3 client: smooth light, no holes with culling on, glow and clips as on cubes). `positions`, `normals` and `uvs` are read with `getAsDouble` per entry, so they must be flat lists; the rows of a Bedrock file fail to load. The first polygon's corner count sizes the whole index array, so every polygon needs the same count.
- The loader stores pivots, rotations and cube corners Blockbench-true: it negates the JSON pivot x, rotation x and y, and converts `origin [-x1, y0, z0]` back to `x0`.
- `AnimationProcessor.tickAnimation` runs before `GeoModel.setCustomAnimations`. Bones a clip keys are set every frame. Bones nobody keyed ease back to rest only when their changed-marker is clear, and a value written in `setCustomAnimations` keeps its marker: **write procedural bones absolutely from `getInitialSnapshot()`**; adding to the current value accumulates.
- **Tracked matrices are a frame late and their rotation part is off.** `RenderUtil.translateMatrix` builds an identity-plus-translation matrix and adds it; `GeoEntityRenderer` uses it twice, so `getWorldSpaceMatrix()` has the right translation but its 3x3 is `R*S + 2*I` (local-space matrix: `+ 1*I`) and `m33 = 3`. `getWorldPosition()` is correct. The world matrix adds the un-interpolated entity position (it steps once per tick). For same-frame anchors multiply the bone chain yourself (`kit PROJECT bonemath`).
- **The tracked world matrix's origin is the pivot.** `renderRecursively` captures the world matrix after `translateToPivotPoint` and before `translateAwayFromPivotPoint`, so `getWorldSpaceMatrix().transformPosition(0, 0, 0)` is the bone pivot in world space; transforming the pivot's own model coordinates counts it twice (a hand-off trace read 4 px off while the drawing was right).
- An overlay pass that calls `reRender` with tracked bones overwrites their tracked matrices with the overlay's pose stack; the kit's `CubePasses` turns tracking off for the pass and restores it.

## GeckoLib: Faces and UV (per-face UV, `"uv": {"north": {"uv": [u, v], "uv_size": [w, h]}}`)

From `BakedModelFactory$VertexSet` and `GeoQuad.build` (bytecode), confirmed with a UV test texture in a client. Direction in which u and v grow, in Blockbench space, seen from outside:

| Face | u grows toward | v grows toward |
|---|---|---|
| north (-Z, the front) | -X | down |
| south (+Z) | +X | down |
| east (+X) | -Z | down |
| west (-X) | +Z | down |
| up | -X | -Z |
| down | -X | +Z |

On the four side faces that reads left to right, top to bottom. No east/west swap, no U flip. A face without a UV entry builds no quad (`buildQuad` returns null, `renderCube` skips it): omit buried faces.

## GeckoLib: Model, renderer, layers

- `GeoModel<T>`: `getModelResource(T)`, `getTextureResource(T)`, `getAnimationResource(T)`, overridable `getRenderType(T, ResourceLocation)`, `setCustomAnimations(T, long instanceId, AnimationState<T>)`, `getAnimationProcessor().getBone(String)` (null when absent), `getBakedModel(ResourceLocation)`.
- `GeoEntityRenderer<T extends Entity & GeoAnimatable>(EntityRendererProvider.Context, GeoModel<T>)`: `withScale(float)`, `addRenderLayer(GeoRenderLayer<T>)`, `getRenderType(T, ResourceLocation, MultiBufferSource, float)`, `getPackedOverlay(T, float u, float partialTick)`, `getDeathMaxRotation(T)` (protected), `preRender(...)`, `scaleModelForRender(...)`.
- `GeoRenderer.reRender(BakedGeoModel, PoseStack, MultiBufferSource, T, RenderType, VertexConsumer, float partialTick, int light, int overlay, int argb)`: the last argument is an ARGB colour.
- `GeoRenderLayer<T>`: `render(PoseStack, T, BakedGeoModel, RenderType, MultiBufferSource, VertexConsumer, float partialTick, int light, int overlay)`.
- **A second geometry on the same model:** `GeoModel.getBakedModel(other)` calls `AnimationProcessor.setActiveModel` when the location changes, so the processor's bone map becomes the other model's bones and a layer reads its own rest pose back. Fetch extra geometries with `GeckoLibCache.getBakedModels().get(location)` and copy bone state from `getGeoModel().getAnimationProcessor()` (`kit PROJECT layer`).
- `AutoGlowingGeoLayer<T>(GeoRenderer<T>)` reads `<texture>_glowmask.png` beside whatever texture the model returns. The glow texture is built by `GeoGlowingTextureMeta.createImageMask(base, out)`: each mask texel with alpha copies the base texture's colour at that texel with the mask's alpha. The mask's own colour is ignored: paint the glow colour into the base texture. Every texture variant needs one; it must have the base texture's dimensions (`Glowmask texture dimensions do not match base texture dimensions!`) and at least one non-transparent texel (`Invalid glow layer texture provided, must have at least one pixel!` crashes texture registration).
- Babies are not scaled for you (`isBaby()` only affects limb swing).
- `GeoObjectRenderer.preRender` runs `scaleModelForRender` and translates by (0.5, 0.51, 0.5) on every call, also on the `reRender` a glow or overlay layer makes (4.9.3 and 4.9.4): the layer draws half a block away. Override `preRender` and call super only when `!isReRender`. Thin membranes and blades seen from both sides: return `RenderType.entityCutoutNoCull(texture)` from `getRenderType`.

## GeckoLib: Animation

- `AnimationController<T>(T, String name, int transitionTicks, AnimationStateHandler<T>)`; chainable `.triggerableAnim(String, RawAnimation)`, `.setCustomInstructionKeyframeHandler(...)`, `.setSoundKeyframeHandler(...)`, `.setParticleKeyframeHandler(...)`, `.setAnimationSpeedHandler(Function<T, Double>)`, `.setAnimationSpeed(double)`; `stop()`, `forceAnimationReset()`, `hasAnimationFinished()`, `isPlayingTriggeredAnimation()`.
- `RawAnimation.begin().thenPlay(name) / thenLoop / thenPlayAndHold / thenPlayXTimes(name, n) / thenWait(ticks)`.
- `AnimationState<T>`: `setAndContinue(RawAnimation)`, `isMoving()` (true only when the mean of |x| and |z| motion per tick is 0.015 or more, so a slow stalker counts as standing; the kit reads `walkAnimation.speed()` instead), `getPartialTick()`, `getAnimationTick()`, `getController()`, `getData(DataTicket<D>)`, `getAnimatable()`.
- `GeoEntity.triggerAnim(String controller, String anim)` and `stopTriggeredAnim(...)`: a server call syncs to clients. `GeckoLibUtil.createInstanceCache(GeoAnimatable)`.
- `DataTickets.ENTITY_MODEL_DATA` -> `EntityModelData` record: `netHeadYaw()`, `headPitch()` in degrees, already signed for GeckoLib: add them to the rest rotation.
- Clip `"timeline": {"0.275": "step_l#0;"}` (seconds) entries are custom instruction keyframes; the handler gets `CustomInstructionKeyframeEvent<T>` -> `getKeyframeData().getInstructions()`. They fire on the client only: time server effects with tick constants. The drawn pose runs `transitionTicks` behind them (`guide animation clips`).
- One-shot clips hold their last frame after they finish until another clip plays on that controller.
- Items: `GeoItem` (`SingletonGeoAnimatable`), `GeoItem.registerSyncedAnimatable(this)`, renderer through `createGeoRenderer(Consumer<GeoRenderProvider>)` and `GeoItemRenderer<T>`.

## NeoForge: Entities and combat

| Topic | Fact |
|---|---|
| Synced data | `SynchedEntityData.defineId(Class, EntityDataSerializer<T>)`; `defineSynchedData(SynchedEntityData.Builder)` with `builder.define(accessor, value)`; `entityData.set(key, value)` |
| Attributes | `EntityAttributeCreationEvent.put(type, builder.build())` (mod bus); `Mob.createMobAttributes()` |
| Spawn egg | `DeferredSpawnEggItem(Supplier<EntityType<? extends Mob>>, int background, int foreground, Item.Properties)` |
| Spawn placement | `RegisterSpawnPlacementsEvent.register(type, SpawnPlacementTypes.ON_GROUND, Heightmap.Types, predicate, Operation)` (mod bus) |
| Owner, persistence | `OwnableEntity` (`getOwnerUUID()`, `level()`, default `getOwner()`); `Mob.removeWhenFarAway(double)` gets the distance **squared**; `requiresCustomPersistence()`, `setPersistenceRequired()` |
| Damage sources | `damageSources().generic()` bypasses armour (`minecraft:bypasses_armor`); `mobAttack(attacker)` does not; `genericKill()` for a lethal test hit |
| AI tick order | `Mob.serverAiStep`: navigation tick, then `customServerAiStep()`, then move control tick; `customServerAiStep` never runs with NoAI, `tick()` always does |
| Natural spawns | data: `data/<ns>/neoforge/biome_modifier/*.json` with `"type": "neoforge:add_spawns"`, `biomes`, `spawners` (`type`, `weight`, `minCount`, `maxCount`); `#c:is_snowy` and the other `c:` biome tags cover modded biomes |
| Taming | `TamableAnimal`: `tame(Player)`, `isTame()`, `setTame(boolean, boolean applySideEffects)`, `isOrderedToSit()`, `setInSittingPose(boolean)`, `getOwnerUUID()`; owner target goals need `OwnableEntity` and refuse while ordered to sit |
| Anger | `NeutralMob`: `getRemainingPersistentAngerTime()`, `setPersistentAngerTarget(UUID)`, `startPersistentAngerTimer()`, `addPersistentAngerSaveData`, `readPersistentAngerSaveData(Level, CompoundTag)`, `updatePersistentAnger(ServerLevel, boolean)` |
| Melee | `Mob.doHurtTarget(Entity)`, `isWithinMeleeAttackRange(LivingEntity)`, `getAttackBoundingBox()` (override for reach) |
| Knockback | `LivingEntity.knockback(double strength, double x, double z)`: direction is from the target toward the attacker (it subtracts); add lift to `deltaMovement.y` afterwards and set `hurtMarked = true` so players receive it |
| Damage in | `LivingIncomingDamageEvent` (cancellable): `getSource()`, `getAmount()`, `setAmount(float)`, `setInvulnerabilityTicks(int)` |
| Drops | `LivingDropsEvent` (cancellable): `getDrops()` -> `Collection<ItemEntity>`; `Mob.dropCustomDeathLoot(ServerLevel, DamageSource, boolean)` |
| Death timing | `LivingEntity.tickDeath()` is protected: `deathTime++`, removal at 20; override to wait for a death clip plus the blend ticks of its controller |
| Boss bar | `ServerBossEvent(Component, BossEvent.BossBarColor, BossEvent.BossBarOverlay)`: `setProgress(float)`, `setName(Component)`, `addPlayer(ServerPlayer)`, `removePlayer(ServerPlayer)`, `removeAllPlayers()`; feed it from `Entity.startSeenByPlayer(ServerPlayer)` / `stopSeenByPlayer(ServerPlayer)`, update progress in `tick()` (not `customServerAiStep`, which stops while dying), clear it in `remove(RemovalReason)` |
| One-shot signal to tracking clients | `Level.broadcastEntityEvent(Entity, byte)` -> `Entity.handleEntityEvent(byte)` on each client (60 is the vanilla death poof); no payload registration needed for a strength byte |
| Camera shake | `ViewportEvent.ComputeCameraAngles` (game bus, client): `getYaw/setYaw`, `getPitch/setPitch`, `getRoll/setRoll`, `getPartialTick()`; add offsets, never replace |
| Fight music | `SelectMusicEvent` (game bus, client): `setMusic(null)` holds vanilla situational music off; play the track as an `AbstractTickableSoundInstance` through `Minecraft.getSoundManager().play(...)` / `stop(...)` and fade by volume in its `tick()` |
| Falls, projectiles | `LivingFallEvent` (`setDistance`, `setDamageMultiplier`); `ProjectileImpactEvent` (`getRayTraceResult()`, `getProjectile()`) |
| Thrown things | `ThrowableProjectile(EntityType, Level)` / `(EntityType, LivingEntity, Level)` are protected; `getDefaultGravity()`; `ThrownItemRenderer(Context)` renders `ItemSupplier.getItem()` |
| Riding | override `Entity.getPassengerAttachmentPoint(Entity, EntityDimensions, float)` (protected); `canAddPassenger(Entity)`; `getControllingPassenger()` (`Mob` returns only a Mob passenger); a player always leaves by sneaking |
| Holding an entity | make it a passenger of the holder (clients get position and relationship for free; a per-tick teleport rubber-bands players); cancel `EntityMountEvent` while held (dismount attempts can count as struggle presses); a passenger taller than the seat is squashed by the renderer, never moved through the ground. An invisible rider with `canControlVehicle` false lets the host's own AI act |
| Synced state on any entity | a data attachment with `AttachmentType.Builder#sync` (21.1.265) reaches every tracking client; mob effects on a non-player are not sent to other clients (`LivingEntity#onEffectAdded`), so a client overlay cannot key on an effect. A per-entity attachment also works on every vanilla and modded mob and on players, where a replacement entity cannot |
| Water | `LivingEntity.canBreatheUnderwater()` is final and reads `#minecraft:can_breathe_under_water`; `Attributes.WATER_MOVEMENT_EFFICIENCY` |
| Type tags | `data/minecraft/tags/entity_type/<name>.json`: `powder_snow_walkable_mobs`, `freeze_immune_entity_types`, `can_breathe_under_water` |
| Persistence | `Mob.removeWhenFarAway(double)`; `PersistenceRequired` for placed ones |
| Tracking rate | `EntityType.Builder.updateInterval(1)` sends positions every tick (default 3): smoother for one-of-a-kind mobs whose client physics reads motion |
| Dimensions | `Entity.changeDimension(DimensionTransition)`; `teleportTo(x, y, z)` |

## NeoForge: Items, data, networking

| Topic | Fact |
|---|---|
| Smelting lookup | `RecipeManager.getRecipeFor(RecipeType.SMELTING, new SingleRecipeInput(stack), level)` -> `Optional<RecipeHolder<T>>`; `AbstractCookingRecipe.getResultItem(registryAccess)` |
| Crops, drops | `CropBlock.getMaxAge()/getAge(state)/isMaxAge(state)/getStateForAge(age)`; `Block.getDrops(state, level, pos, blockEntity, entity, tool)` |
| Food | `FoodProperties.Builder` `nutrition`, `saturationModifier`, `fast`, `alwaysEdible`, `effect(Supplier, probability)`, `usingConvertsTo` |
| Containers in NBT | `SimpleContainer.createTag(registryAccess)` / `fromTag(list, registryAccess)`; `ItemStack.save(registryAccess)` / `parseOptional(registryAccess, tag)` |
| Data components | `DeferredRegister.createDataComponents(Registries.DATA_COMPONENT_TYPE, modid)`, `registerComponentType(name, builder -> builder.persistent(codec).networkSynchronized(streamCodec))`; `DataComponents.CUSTOM_MODEL_DATA`, `CONTAINER` (`ItemContainerContents.fromItems(List<ItemStack>)`), `MAX_DAMAGE`, `JUKEBOX_PLAYABLE` |
| Item model overrides | `{"predicate": {"custom_model_data": n}}` works with the `CUSTOM_MODEL_DATA` component |
| Attribute modifiers | `ItemAttributeModifierEvent`: `addModifier(Holder<Attribute>, AttributeModifier, EquipmentSlotGroup)`, `removeModifier(...)` (game bus) |
| Attachments | `AttachmentType.builder(Supplier<T>)`, `.serialize(Codec<T>)`, `.copyOnDeath()` (needs a serializer), `.sync(StreamCodec)`; registry `NeoForgeRegistries.ATTACHMENT_TYPES`; `setData` on the server pushes the sync |
| Saved data | `SavedData.Factory<T>(Supplier<T>, BiFunction<CompoundTag, HolderLookup.Provider, T>)`; `save(CompoundTag, HolderLookup.Provider)`; `serverLevel.getDataStorage().computeIfAbsent(factory, name)` on the overworld |
| Payloads | `RegisterPayloadHandlersEvent.registrar(version)` -> `playToClient / playToServer / playBidirectional(CustomPacketPayload.Type<T>, StreamCodec<? super RegistryFriendlyByteBuf, T>, IPayloadHandler<T>)`; `PacketDistributor.sendToPlayer / sendToServer` |
| Menus | `IMenuTypeExtension.create((int id, Inventory inv, RegistryFriendlyByteBuf buf) -> ...)`; `serverPlayer.openMenu(provider, buf -> ...)` |
| Loot modifiers | `LootModifier(LootItemCondition[])`, `codecStart(instance)`, `doApply(ObjectArrayList<ItemStack>, LootContext)`; JSON in `data/<ns>/loot_modifiers/` plus `data/neoforge/loot_modifiers/global_loot_modifiers.json` |
| Data maps | `DataMapType.builder(id, registryKey, codec).synced(codec, false).build()`, `RegisterDataMapTypesEvent.register(type)`; JSON `data/<ns>/data_maps/item/<name>.json` |
| Jukebox | `record JukeboxSong(Holder<SoundEvent> soundEvent, Component description, float lengthInSeconds, int comparatorOutput)`; data `data/<ns>/jukebox_song/<name>.json` (`sound_event`, `description`, `length_in_seconds`, `comparator_output` 0-15); `Item.Properties.jukeboxPlayable(ResourceKey<JukeboxSong>)` |
| Paintings | `record PaintingVariant(int width, int height, ResourceLocation assetId)`; data `data/<ns>/painting_variant/<name>.json`, texture `textures/painting/<asset>.png`, tag `minecraft:painting_variant/placeable` |
| Creative tabs | `BuildCreativeModeTabContentsEvent.getTabKey()`, `accept(ItemStack)` |
| Config | `ModConfigSpec`; client screen: `container.registerExtensionPoint(IConfigScreenFactory.class, ConfigurationScreen::new)` |
| Common tags | `Tags.Items.TOOLS` (`c:tools`), `MELEE_WEAPON_TOOLS`, `ARMORS`; `Tags.Biomes.IS_SNOWY` (`c:is_snowy`; frozen_river is not in it) |
| Block break as a player | `CommonHooks.fireBlockBreak(Level, GameType, ServerPlayer, BlockPos, BlockState)` posts `BlockEvent.BreakEvent`; `ServerPlayerGameMode.destroyBlock(BlockPos)` is the full vanilla path |
| Light without a block | place `Blocks.LIGHT.defaultBlockState().setValue(LightBlock.LEVEL, n)` only into air, remember the position, remove it on every exit path |

## NeoForge: Client

| Topic | Fact |
|---|---|
| Renderers | `EntityRenderersEvent.RegisterRenderers.registerEntityRenderer(type, provider)` (mod bus, client) |
| Particles | `RegisterParticleProvidersEvent.registerSpriteSet(ParticleType<T>, SpriteParticleRegistration<T>)`; a liquid drip needs its own type (vanilla `DripParticle` tints water in code) |
| Keys, HUD | `RegisterKeyMappingsEvent.register(KeyMapping)`; `RegisterGuiLayersEvent.registerAbove(VanillaGuiLayers.HOTBAR, id, layer)` |
| World render | `RenderLevelStageEvent`: `getStage()`, `getPoseStack()`, `getPartialTick()`, `getCamera()`; stages `AFTER_ENTITIES`, `AFTER_TRANSLUCENT_BLOCKS`, `AFTER_PARTICLES`, `AFTER_WEATHER` |
| Item decorations | `RegisterItemDecorationsEvent.register(ItemLike, IItemDecorator)` |
| Item in the world | `ItemRenderer.renderStatic(LivingEntity, ItemStack, ItemDisplayContext, boolean leftHand, PoseStack, MultiBufferSource, Level, int light, int overlay, int seed)` |
| Custom render type | the `RenderType` constructor is public: `new RenderType(name, DefaultVertexFormat.NEW_ENTITY, VertexFormat.Mode.QUADS, 1536, false, true, setup, clear) {}` |
| Any mob's look | cancel `RenderLivingEvent.Pre` (and `GeoRenderEvent.Entity.Pre` for GeckoLib mobs) and draw your own model in place: replaces the look of every vanilla and modded mob without per-mob assets; keep the host recognisable by scale and a colour sampled from its own texture |
| Layer on every renderer | `EntityRenderersEvent.AddLayers`: add a layer to each `LivingEntityRenderer` and player skin; an overlay that needs no UVs re-renders the posed parent model with a scrolling texture (charged-creeper technique) |
| Entity lighting | `com.mojang.blaze3d.platform.Lighting`: `DIFFUSE_LIGHT_0 = normalize(0.2, 1, -0.7)`, `DIFFUSE_LIGHT_1 = normalize(-0.2, 1, 0.7)`; `shade = min(1, 0.6 (max(0, n.L0) + max(0, n.L1)) + 0.4)` |
| First launch | a new game directory opens `AccessibilityOnboardingScreen` before `TitleScreen`; set `options.onboardAccessibility = false` |
| Subscribers | `@EventBusSubscriber(modid = ..., value = Dist.CLIENT)` routes mod-bus and game-bus events by type on 21.1.265; the `bus` parameter is deprecated for removal |

## NeoForge: Worldgen and tests

| Topic | Fact |
|---|---|
| Structures | `Structure(StructureSettings)`, `simpleCodec(...)`, `findGenerationPoint(GenerationContext)` -> `Optional<GenerationStub>`; `ChunkGenerator.getBaseColumn(x, z, heightAccessor, randomState)` returns the noise column including aquifer fluids |
| Templates | `data/<ns>/structure/<name>.nbt`, `DataVersion` 3955 (`SharedConstants.WORLD_VERSION`); entities are allowed in templates |
| GameTest | `GameTestHelper.absolutePos` offsets from the structure block; the bundled arena's floor is relative y = 1, mobs stand at y = 2; `makeMockServerPlayerInLevel()` returns a `ServerPlayer` in the test level (deprecated for removal: check on newer builds) |
| Chest season | `ChestRenderer` reads the calendar (24-26 December); mirror the check with a test override rather than the clock |
