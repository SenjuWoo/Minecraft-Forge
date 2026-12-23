"""The client classes a mob project gets, compiled against small stand-ins and run: the model glue, the second-geometry
layer, the trace lines and the screenshot script.

A compile against the real game (the neoforge-1.21.1 target job) proves the signatures; only a run shows that the glue
is still called: a follower that stays at rest, both eye variants drawn at once, trace lines without their scene.
"""
from __future__ import annotations

import json
import re
import unittest

from tests.test_spring_physics import JDK, SOLVER, STUBS, compile_templates, run_java
from tests.test_v100 import Temp

LOG = {
    "com/mojang/logging/LogUtils": "public class LogUtils { public static org.slf4j.Logger getLogger() { return new org.slf4j.Logger(); } }",
    "org/slf4j/Logger": """public class Logger {
    public void info(String text, Object... values) {
        for (Object value : values) text = text.replaceFirst("\\\\{}", java.util.regex.Matcher.quoteReplacement(String.valueOf(value)));
        System.out.println(text);
    }
    public void error(String text, Object... values) { info("ERROR " + text, values); }
}""",
    "net/minecraft/resources/ResourceLocation": """public record ResourceLocation(String getNamespace, String getPath) implements Comparable<ResourceLocation> {
    public static ResourceLocation fromNamespaceAndPath(String a, String b) { return new ResourceLocation(a, b); }
    public static ResourceLocation parse(String s) { return new ResourceLocation(s.split(":")[0], s.split(":")[1]); }
    public String toString() { return getNamespace + ":" + getPath; }
    public int compareTo(ResourceLocation o) { return toString().compareTo(o.toString()); }
}""",
}

MOB = {name: body for name, body in STUBS.items() if name not in ("probe/kit/DevTrace", "probe/kit/Probe")} | LOG | {
    "software/bernie/geckolib/animatable/GeoAnimatable": "public interface GeoAnimatable {}",
    "software/bernie/geckolib/constant/DataTickets": "public class DataTickets { public static final Class<software.bernie.geckolib.model.data.EntityModelData> ENTITY_MODEL_DATA = software.bernie.geckolib.model.data.EntityModelData.class; }",
    "software/bernie/geckolib/model/data/EntityModelData": "public record EntityModelData(float netHeadYaw, float headPitch) {}",
    "software/bernie/geckolib/animation/AnimationState": """public record AnimationState<T>(Object data, float getPartialTick) {
    public <D> D getData(Class<D> ticket) { return ticket.cast(data); }
}""",
    "software/bernie/geckolib/model/GeoModel": """import net.minecraft.resources.ResourceLocation;
public abstract class GeoModel<T> {
    public final software.bernie.geckolib.animation.AnimationProcessor<T> processor = new software.bernie.geckolib.animation.AnimationProcessor<>();
    public abstract ResourceLocation getModelResource(T a);
    public abstract ResourceLocation getTextureResource(T a);
    public abstract ResourceLocation getAnimationResource(T a);
    public void setCustomAnimations(T a, long id, software.bernie.geckolib.animation.AnimationState<T> state) {}
    public software.bernie.geckolib.animation.AnimationProcessor<T> getAnimationProcessor() { return processor; }
}""",
    "software/bernie/geckolib/cache/object/BakedGeoModel": "public record BakedGeoModel(java.util.List<GeoBone> topLevelBones) {}",
    "software/bernie/geckolib/cache/GeckoLibCache": """public class GeckoLibCache {
    public static final java.util.Map<net.minecraft.resources.ResourceLocation, software.bernie.geckolib.cache.object.BakedGeoModel> MODELS = new java.util.HashMap<>();
    public static java.util.Map<net.minecraft.resources.ResourceLocation, software.bernie.geckolib.cache.object.BakedGeoModel> getBakedModels() { return MODELS; }
}""",
    "net/minecraft/client/renderer/RenderType": "public class RenderType {}",
    "net/minecraft/client/renderer/MultiBufferSource": "public interface MultiBufferSource { com.mojang.blaze3d.vertex.VertexConsumer getBuffer(RenderType type); }",
    "com/mojang/blaze3d/vertex/PoseStack": """public class PoseStack {
    public record Pose(org.joml.Matrix3f normal) {}
    public final org.joml.Matrix4f pose = new org.joml.Matrix4f();
    public Pose last() { return new Pose(pose.get3x3(new org.joml.Matrix3f())); }
}""",
    "com/mojang/blaze3d/vertex/VertexConsumer": """public interface VertexConsumer {
    VertexConsumer addVertex(float x, float y, float z);
    VertexConsumer setColor(int r, int g, int b, int a);
    VertexConsumer setUv(float u, float v);
    VertexConsumer setUv1(int u, int v);
    VertexConsumer setUv2(int u, int v);
    VertexConsumer setNormal(float x, float y, float z);
    void addVertex(float x, float y, float z, int color, float u, float v, int overlay, int light, float nx, float ny, float nz);
}""",
    "software/bernie/geckolib/renderer/GeoRenderer": """import com.mojang.blaze3d.vertex.*;
import net.minecraft.client.renderer.*;
public interface GeoRenderer<T> {
    software.bernie.geckolib.model.GeoModel<T> getGeoModel();
    void reRender(software.bernie.geckolib.cache.object.BakedGeoModel model, PoseStack pose, MultiBufferSource source, T animatable, RenderType type,
                  VertexConsumer buffer, float partialTick, int light, int overlay, int colour);
}""",
    "software/bernie/geckolib/renderer/layer/GeoRenderLayer": """import com.mojang.blaze3d.vertex.*;
import net.minecraft.client.renderer.*;
public abstract class GeoRenderLayer<T> {
    private final software.bernie.geckolib.renderer.GeoRenderer<T> renderer;
    public GeoRenderLayer(software.bernie.geckolib.renderer.GeoRenderer<T> renderer) { this.renderer = renderer; }
    public software.bernie.geckolib.renderer.GeoRenderer<T> getRenderer() { return renderer; }
    public software.bernie.geckolib.model.GeoModel<T> getGeoModel() { return renderer.getGeoModel(); }
    public void render(PoseStack pose, T animatable, software.bernie.geckolib.cache.object.BakedGeoModel model, RenderType type,
                       MultiBufferSource source, VertexConsumer buffer, float partialTick, int light, int overlay) {}
}""",
    "probe/sentinel/SentinelEntity": """public class SentinelEntity extends net.minecraft.world.entity.LivingEntity
        implements software.bernie.geckolib.animatable.GeoAnimatable {
    public Object clientState;
    public boolean isDeadOrDying() { return deathTime > 0; }
}""",
    "probe/sentinel/client/SentinelRenderer": "public class SentinelRenderer { public static final float SCALE = 1f; }",
    "probe/gen/SentinelRig": """import java.util.List;
import probe.kit.SpringBones;
public class SentinelRig {
    public static final String LOOK = "head_look";
    public static final List<List<String>> SWAP_GROUPS = List.of(List.of("eyes_open", "eyes_shut"), List.of("fist", "palm", "point"));
    public static final List<SpringBones.Def> SPRINGS = List.of(new SpringBones.Def("tail_phys", 110, 8, 22, 0, 0.1f, 0, -3, 0, 0.3f));
    public static final List<SpringBones.Follow> FOLLOWS = List.of(new SpringBones.Follow("cover_phys", "tail_phys", "tail_phys", 0.5f));
}""",
    "probe/sentinel/client/Probe": """import com.mojang.blaze3d.vertex.*;
import java.util.*;
import net.minecraft.client.renderer.*;
import net.minecraft.resources.ResourceLocation;
import org.joml.Vector3f;
import probe.kit.*;
import probe.sentinel.SentinelEntity;
import software.bernie.geckolib.animation.AnimationState;
import software.bernie.geckolib.cache.GeckoLibCache;
import software.bernie.geckolib.cache.object.*;
import software.bernie.geckolib.model.GeoModel;
import software.bernie.geckolib.model.data.EntityModelData;
import software.bernie.geckolib.renderer.GeoRenderer;

public class Probe {
    static final List<String> SWAPS = List.of("eyes_open", "eyes_shut", "fist", "palm", "point");

    static <M extends SentinelModel> M rig(M model) {
        GeoBone root = bone(model, null, "root", 0), body = bone(model, root, "body", 12);
        for (String name : List.of("head_look", "tail_phys", "cover_phys")) bone(model, body, name, 12);
        for (String name : SWAPS) bone(model, body, name, 12);
        return model;
    }

    static GeoBone bone(SentinelModel model, GeoBone parent, String name, float y) {
        GeoBone bone = new GeoBone(parent, 0, y, 3).named(name);
        model.processor.bones.put(name, bone);
        return bone;
    }

    static String shown(SentinelModel model) {
        return String.join(" ", SWAPS.stream().filter(name -> !model.processor.getBone(name).isHidden()).toList());
    }

    static void play(SentinelModel model, SentinelEntity e, double from, double seconds) {
        for (int f = 0; f / 60.0 < seconds; f++) {
            double t = f / 60.0;
            if (f % 3 == 0) e.tickTo(2 * Math.sin((from + t + 0.05) * 2.4), 0, 0);
            Clock.nanos += 16_666_667L;
            model.setCustomAnimations(e, 1, new AnimationState<>(new EntityModelData(30, 20), (f % 3) / 3f));
        }
    }

    /** The normals one layer writes for a face that points down, through both ways a renderer adds a vertex. */
    static String normals(SentinelModel model, SentinelEntity e, boolean flat) {
        List<String> seen = new ArrayList<>();
        VertexConsumer sink = new VertexConsumer() {
            public VertexConsumer addVertex(float x, float y, float z) { return this; }
            public VertexConsumer setColor(int r, int g, int b, int a) { return this; }
            public VertexConsumer setUv(float u, float v) { return this; }
            public VertexConsumer setUv1(int u, int v) { return this; }
            public VertexConsumer setUv2(int u, int v) { return this; }
            public VertexConsumer setNormal(float x, float y, float z) { seen.add(String.format(Locale.ROOT, "[%.3f, %.3f, %.3f]", x, y, z)); return this; }
            public void addVertex(float x, float y, float z, int c, float u, float v, int o, int l, float nx, float ny, float nz) { setNormal(nx, ny, nz); }
        };
        GeoRenderer<SentinelEntity> renderer = new GeoRenderer<>() {
            public GeoModel<SentinelEntity> getGeoModel() { return model; }
            public void reRender(BakedGeoModel m, PoseStack p, MultiBufferSource s, SentinelEntity a, RenderType t, VertexConsumer out, float pt, int l, int o, int c) {
                out.addVertex(0, 0, 0).setColor(1, 1, 1, 1).setUv(0, 0).setUv1(0, 0).setUv2(0, 0).setNormal(0, -1, 0);
                out.addVertex(0, 0, 0, 1, 0, 0, 0, 0, 0, -1, 0);
            }
        };
        ResourceLocation shell = ResourceLocation.parse("probe:shell");
        SharedBoneLayer<SentinelEntity> layer = new SharedBoneLayer<>(renderer, shell, shell, t -> new RenderType());
        if (flat) layer.flatLight = true;
        PoseStack pose = new PoseStack();
        pose.pose.rotateX((float) (Math.PI / 2)).scale(2, 2, 2);        // the entity lies on its back: its up is +z
        layer.render(pose, e, null, null, t -> sink, null, 0, 0, 0);
        return seen.toString();
    }

    public static void main(String[] args) {
        SentinelModel model = rig(new SentinelModel());
        SentinelModel blink = rig(new SentinelModel() {
            @Override
            protected int variant(SentinelEntity entity, List<String> group) { return group.contains("eyes_shut") ? 1 : 0; }
        });
        SentinelEntity e = new SentinelEntity();
        System.setProperty("mcforge.trace.tag", "glide");
        play(model, e, 0, 3.3);
        GeoBone tail = model.processor.getBone("tail_phys"), cover = model.processor.getBone("cover_phys");
        String moved = String.format(Locale.ROOT, "%.6f, %.6f", tail.getRotZ(), cover.getRotZ());
        System.setProperty("mcforge.trace.tag", "rest");
        play(model, e, 3.3, 2.2);
        play(blink, new SentinelEntity(), 0, 0.1);

        // the second geometry of a layer: a top bone and its child, both named like the main model's
        GeoBone shell = new GeoBone(null, 0, 0, 0).named("body"), child = new GeoBone(shell, 0, 0, 0).named("eyes_shut");
        GeckoLibCache.MODELS.put(ResourceLocation.parse("probe:shell"), new BakedGeoModel(List.of(shell)));
        model.processor.getBone("body").setRotX(0.4f);
        String own = normals(model, e, false), flat = normals(model, e, true);
        GeoBone look = model.processor.getBone("head_look");
        System.out.printf(Locale.ROOT, "FACTS {\\"moved\\": [%s], \\"shown\\": \\"%s\\", \\"blink\\": \\"%s\\", \\"look\\": [%.4f, %.4f], \\"own\\": %s, "
                + "\\"flat\\": %s, \\"layer_pose\\": %.3f, \\"layer_hidden\\": %b}%n", moved, shown(model), shown(blink), Math.toDegrees(look.getRotX()),
                Math.toDegrees(look.getRotY()), own, flat, shell.getRotX(), child.isHidden());
    }
}""",
}

CLIENT = LOG | {
    "net/minecraft/core/BlockPos": """public record BlockPos(int getX, int getY, int getZ) { public static final BlockPos ZERO = new BlockPos(0, 0, 0); }""",
    "net/minecraft/core/Holder": "public record Holder<T>(T value) {}",
    "net/minecraft/core/HolderSet": "public class HolderSet<T> { public static <T> HolderSet<T> direct(Holder<T> holder) { return new HolderSet<>(); } }",
    "net/minecraft/core/Registry": """public class Registry<T> {
    public Holder<T> getHolderOrThrow(net.minecraft.resources.ResourceKey<T> key) { throw new IllegalStateException("not in this test"); }
}""",
    "net/minecraft/core/RegistryAccess": "public class RegistryAccess { public <T> Registry<T> registryOrThrow(net.minecraft.resources.ResourceKey<Registry<T>> key) { return new Registry<>(); } }",
    "net/minecraft/core/registries/Registries": """import net.minecraft.core.Registry;
import net.minecraft.resources.ResourceKey;
public class Registries {
    public static final ResourceKey<Registry<net.minecraft.world.level.levelgen.presets.WorldPreset>> WORLD_PRESET = new ResourceKey<>();
    public static final ResourceKey<Registry<net.minecraft.world.level.levelgen.structure.Structure>> STRUCTURE = new ResourceKey<>();
    public static final ResourceKey<Registry<net.minecraft.world.level.Level>> DIMENSION = new ResourceKey<>();
}""",
    "net/minecraft/core/registries/BuiltInRegistries": """import java.util.*;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.EntityType;
public class BuiltInRegistries {
    public static class Types { public ResourceLocation getKey(EntityType<?> type) { return type.id(); } }
    public static class Sounds { public Set<ResourceLocation> keySet() { return new HashSet<>(List.of(ResourceLocation.parse("probe:sentinel.step"),
            ResourceLocation.parse("minecraft:entity.pig.ambient"), ResourceLocation.parse("probe:sentinel.idle"))); } }
    public static final Types ENTITY_TYPE = new Types();
    public static final Sounds SOUND_EVENT = new Sounds();
}""",
    "net/minecraft/resources/ResourceKey": """public class ResourceKey<T> {
    public static <T> ResourceKey<T> create(ResourceKey<net.minecraft.core.Registry<T>> registry, ResourceLocation id) { return new ResourceKey<>(); }
}""",
    "net/minecraft/world/Difficulty": "public enum Difficulty { NORMAL }",
    "net/minecraft/world/level/GameRules": "public class GameRules {}",
    "net/minecraft/world/level/GameType": "public enum GameType { CREATIVE }",
    "net/minecraft/world/level/WorldDataConfiguration": "public class WorldDataConfiguration { public static final WorldDataConfiguration DEFAULT = null; }",
    "net/minecraft/world/level/LevelSettings": "public record LevelSettings(String a, GameType b, boolean c, net.minecraft.world.Difficulty d, boolean e, GameRules f, WorldDataConfiguration g) {}",
    "net/minecraft/world/level/levelgen/WorldOptions": "public record WorldOptions(long seed, boolean structures, boolean bonus) {}",
    "net/minecraft/world/level/levelgen/Heightmap": "public class Heightmap { public enum Types { WORLD_SURFACE } }",
    "net/minecraft/world/level/levelgen/presets/WorldPreset": "public class WorldPreset { public Object createWorldDimensions() { return null; } }",
    "net/minecraft/world/level/levelgen/presets/WorldPresets": "public class WorldPresets { public static final net.minecraft.resources.ResourceKey<WorldPreset> NORMAL = null, FLAT = null; }",
    "net/minecraft/world/level/levelgen/structure/Structure": "public class Structure {}",
    "net/minecraft/world/level/Level": """public class Level {
    public final java.util.List<net.minecraft.world.entity.Entity> entities = new java.util.ArrayList<>();
    public Iterable<net.minecraft.world.entity.Entity> entitiesForRendering() { return entities; }
}""",
    "net/minecraft/server/level/ServerLevel": """import net.minecraft.core.*;
import net.minecraft.world.level.levelgen.structure.Structure;
public class ServerLevel extends net.minecraft.world.level.Level {
    public record Found(BlockPos getFirst) {}
    public static class Generator { public Found findNearestMapStructure(ServerLevel l, HolderSet<Structure> s, BlockPos p, int r, boolean b) { return null; } }
    public static class Source { public Generator getGenerator() { return new Generator(); } }
    public Source getChunkSource() { return new Source(); }
    public RegistryAccess registryAccess() { return new RegistryAccess(); }
    public int getHeight(net.minecraft.world.level.levelgen.Heightmap.Types type, int x, int z) { return 0; }
    public Iterable<net.minecraft.world.entity.Entity> getAllEntities() { return entities; }
}""",
    "net/minecraft/server/MinecraftServer": """import net.minecraft.server.level.ServerLevel;
public class MinecraftServer {
    final ServerLevel level = new ServerLevel();
    public void execute(Runnable task) { task.run(); }
    public ServerLevel overworld() { return level; }
    public ServerLevel getLevel(net.minecraft.resources.ResourceKey<net.minecraft.world.level.Level> key) { return level; }
}""",
    "net/minecraft/world/entity/EntityType": """import net.minecraft.resources.ResourceLocation;
public record EntityType<T extends Entity>(ResourceLocation id) {
    public static final EntityType<Entity> ARMOR_STAND = new EntityType<>(ResourceLocation.parse("minecraft:armor_stand"));
    public Entity create(net.minecraft.world.level.Level level) { return new Entity(this); }
}""",
    "net/minecraft/world/entity/Entity": """public class Entity {
    final EntityType<?> type;
    public double x = 0.5, y = -60, z = 0.5, xo, yo, zo, vx;
    public float yRotO, xRotO;
    public Entity(EntityType<?> type) { this.type = type; }
    public EntityType<?> getType() { return type; }
    public double getX() { return x; } public double getY() { return y; } public double getZ() { return z; }
    public float getBbHeight() { return 2f; } public float getBbWidth() { return 1f; }
    public net.minecraft.world.phys.AABB getBoundingBoxForCulling() { return new net.minecraft.world.phys.AABB(x - 0.5, y, z - 0.5, x + 0.5, y + 2, z + 0.5); }
    public boolean isRemoved() { return false; }
    public net.minecraft.world.level.Level level() { return null; }
    public void setPos(double a, double b, double c) { x = a; y = b; z = c; }
    public void setDeltaMovement(double a, double b, double c) { vx = a; }
    public void setYRot(float v) {} public void setXRot(float v) {}
}""",
    "net/minecraft/world/phys/AABB": """public class AABB {
    public final double minX, minY, minZ, maxX, maxY, maxZ;
    public AABB(double a, double b, double c, double d, double e, double f) { minX = a; minY = b; minZ = c; maxX = d; maxY = e; maxZ = f; }
    public double getXsize() { return maxX - minX; } public double getYsize() { return maxY - minY; }
}""",
    "net/minecraft/client/gui/screens/Screen": "public class Screen {}",
    "net/minecraft/client/gui/screens/AccessibilityOnboardingScreen": "public class AccessibilityOnboardingScreen extends Screen {}",
    "net/minecraft/client/gui/screens/PauseScreen": "public class PauseScreen extends Screen {}",
    "net/minecraft/client/gui/screens/TitleScreen": "public class TitleScreen extends Screen {}",
    "net/minecraft/client/Screenshot": "public class Screenshot { public static void grab(java.io.File dir, String name, Object target, java.util.function.Consumer<Object> done) {} }",
    "net/minecraft/client/Minecraft": """import java.util.function.Function;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.world.entity.Entity;
public class Minecraft {
    public static class Option<T> { T value; Option(T value) { this.value = value; } public T get() { return value; } public void set(T v) { value = v; } }
    public static class Options {
        public boolean onboardAccessibility, pauseOnLostFocus, hideGui;
        final Option<Integer> fov = new Option<>(70); final Option<Boolean> subtitles = new Option<>(false);
        public void save() {} public Option<Integer> fov() { return fov; } public Option<Boolean> showSubtitles() { return subtitles; }
    }
    public static class Connection { public void sendCommand(String command) { System.out.println("CMD " + command); } }
    public static class Player extends Entity { public final Connection connection = new Connection(); Player() { super(null); } }
    public static class Flows { public void createFreshLevel(String n, net.minecraft.world.level.LevelSettings s, net.minecraft.world.level.levelgen.WorldOptions o,
            Function<net.minecraft.core.RegistryAccess, Object> f, Screen parent) {} }
    static final Minecraft INSTANCE = new Minecraft();
    public static Minecraft getInstance() { return INSTANCE; }
    public final java.io.File gameDirectory = new java.io.File(".");
    public final Options options = new Options();
    public final net.minecraft.world.level.Level level = new net.minecraft.world.level.Level();
    public final Player player = new Player();
    public final net.minecraft.server.MinecraftServer server = new net.minecraft.server.MinecraftServer();
    public Screen screen;
    public boolean stopped;
    public void stop() { stopped = true; }
    public void setScreen(Screen s) { screen = s; }
    public Flows createWorldOpenFlows() { return new Flows(); }
    public net.minecraft.server.MinecraftServer getSingleplayerServer() { return server; }
    public static class Window { public int getWidth() { return 1280; } public int getHeight() { return 800; } }
    public Window getWindow() { return new Window(); }
    public Object getMainRenderTarget() { return null; }
    public void setCameraEntity(Entity e) {}
    public int getFps() { return 60; }
}""",
    "net/neoforged/api/distmarker/Dist": "public enum Dist { CLIENT }",
    "net/neoforged/bus/api/SubscribeEvent": "public @interface SubscribeEvent {}",
    "net/neoforged/fml/common/EventBusSubscriber": "public @interface EventBusSubscriber { String modid(); net.neoforged.api.distmarker.Dist[] value(); }",
    "net/neoforged/neoforge/client/event/ClientTickEvent": "public class ClientTickEvent { public static class Post extends ClientTickEvent {} }",
    "probe/testing/TestMod": 'public class TestMod { public static final String MODID = "probe_tests"; }',
    "probe/testing/Probe": """import java.util.Locale;
import net.minecraft.client.Minecraft;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.*;
import probe.kit.DevTrace;

/** Plays the shipped script tick by tick as the client event bus does, and prints what the game would see. */
public class Probe {
    public static void main(String[] args) {
        Minecraft mc = Minecraft.getInstance();
        Entity subject = new Entity(new EntityType<>(ResourceLocation.parse(DevShots.SUBJECT)));
        mc.level.entities.add(subject);
        mc.server.overworld().entities.add(subject);
        String tag = "";
        double x = subject.x, vx = 0;
        for (int tick = 0; !mc.stopped && tick < 5000; tick++) {
            DevShots.onClientTick(null);
            if (!DevTrace.tag().equals(tag)) System.out.println("TAG " + (tag = DevTrace.tag()));
            if (subject.x != x || subject.vx != vx) System.out.printf(Locale.ROOT, "AT %d %.4f %.4f%n", tick, x = subject.x, vx = subject.vx);
        }
        System.out.println("STOPPED " + mc.stopped + " subtitles " + mc.options.showSubtitles().get());
        for (DevShots.Step step : new DevShots.Script().shotFramedAt("face", 0f, 0f, 1.0, 0.9).steps) step.action().accept(mc);
    }
}""",
}


@unittest.skipUnless(JDK, "no JDK 16 or newer to compile the kit with")
class MobKit(Temp):
    def test_the_model_drives_swaps_springs_followers_and_the_layer_follows_it(self):
        classes = compile_templates(self, MOB, SOLVER | {
            "probe/kit/DevTrace": "kit/common/DevTrace.java", "probe/kit/SharedBoneLayer": "kit/common/SharedBoneLayer.java",
            "probe/sentinel/client/SentinelModel": "kit/geomob/Model.java"})
        out = run_java(self, classes, "probe.sentinel.client.Probe", "-Dmcforge.trace=true")
        facts = json.loads(re.search(r"^FACTS (.*)$", out, re.M)[1])

        self.assertEqual(facts["shown"], "eyes_open fist", "each swap group shows its first member and hides the rest")
        self.assertEqual(facts["blink"], "eyes_shut fist", "variant() picks the member")
        for got, want in zip(facts["look"], (20, 30)):
            self.assertAlmostEqual(got, want, places=3)
        tail, cover = facts["moved"]
        self.assertGreater(abs(tail), 1e-3, "the model does not run the springs")
        self.assertAlmostEqual(cover, tail / 2, places=5, msg="the model does not run the followers")

        # the second geometry takes the main model's pose, and its light only when asked
        self.assertEqual((facts["layer_pose"], facts["layer_hidden"]), (0.4, True))
        self.assertEqual(facts["own"], [[0, -1, 0]] * 2)
        self.assertEqual(facts["flat"], [[0, 0, 1]] * 2, "every face is lit as one that faces the entity's up")

        # spring trace lines belong to the scene the script named
        rows = re.findall(r"^MCFORGE-TRACE spring id=(\w+) name=tail_phys peak=(\S+) max=(\S+) clamp=1\.000 scene=(\w+)$", out, re.M)
        self.assertEqual({(tag, scene) for tag, _, _, scene in rows}, {("glide", "glide"), ("rest", "rest")}, out[-2000:])
        self.assertGreater(max(float(most) for tag, _, most, _ in rows if tag == "glide"), 0.05)


@unittest.skipUnless(JDK, "no JDK 16 or newer to compile the kit with")
class ScreenshotScript(Temp):
    def play(self, scenes: str) -> tuple[str, list[str], list[str]]:
        """(output, scene tags in order, shots without their prefix) of the shipped script under a scene filter."""
        out = run_java(self, self.classes, "probe.testing.Probe", "-Dmcforge.devshots=true", "-Dmcforge.trace=true",
                       f"-Dmcforge.devshots.scenes={scenes}")
        self.assertIn("STOPPED true", out)
        self.assertNotIn("ERROR", out)
        done = out.split("MCFORGE-DEVSHOTS done")[0]
        return out, re.findall(r"^TAG (\w+)", out, re.M), re.findall(r"shot devshots_(\w+)\.png", done)

    def test_a_plain_run_and_the_scenes_that_must_be_named(self):
        self.classes = compile_templates(self, CLIENT, {
            "probe/testing/DevShots": "devshots/DevShots.java", "probe/testing/DevScenes": "devshots/DevScenes.java",
            "probe/kit/DevTrace": "kit/common/DevTrace.java"})
        out, tags, shots = self.play("")
        self.assertEqual(tags, ["none", "turntable", "uv", "night", "none"], "springs and audio run only when named")
        self.assertEqual(len(shots), 18)
        self.assertNotRegex(out, r"(?m)^AT |^CMD playsound")

        # springs: the subject glides on a sine, 2 blocks each way, and its motion is the path's own speed
        out, tags, shots = self.play("springs")
        self.assertEqual((tags, shots), (["none", "springs", "none"], ["springs_end"]))
        path = [(int(tick), float(x), float(vx)) for tick, x, vx in re.findall(r"^AT (\d+) (\S+) (\S+)$", out, re.M)]
        self.assertGreater(len(path), 230)
        self.assertEqual((min(x for _, x, _ in path), max(x for _, x, _ in path)), (-1.5, 2.5))
        self.assertEqual(path[-1][1:], (0.5, 0.0), "the subject is left in motion")
        for (t0, x0, v0), (t1, x1, v1) in zip(path[:-2], path[1:-1]):
            self.assertAlmostEqual((x1 - x0) / (t1 - t0), (v0 + v1) / 2, delta=0.002)

        out, tags, _ = self.play("audio")
        self.assertEqual(tags, ["none", "audio", "none"])
        self.assertEqual(re.findall(r"^CMD playsound (\S+)", out, re.M), ["probe:sentinel.idle", "probe:sentinel.step"])
        self.assertIn("subtitles true", out)

        # shotFramedAt("face", yaw 0, pitch 0, 1.0, 0.9): the eye is level with 90 % of a 2-block subject at y -60
        camera = re.findall(r"^CMD tp @s (\S+) (\S+) (\S+) (\S+) (\S+)$", out, re.M)[-1]
        self.assertAlmostEqual(float(camera[1]) + 1.62, -60 + 1.8, places=2)


if __name__ == "__main__":
    unittest.main()
