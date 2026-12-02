package @PACKAGE@.kit.client;

import @PACKAGE@.kit.BossShake;
import net.minecraft.client.Minecraft;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.Entity;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.fml.event.lifecycle.FMLClientSetupEvent;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.ViewportEvent;

/**
 * Client camera shake for boss hits (toolkit: kit PROJECT boss). Client side only.
 *
 * <p>A shake adds "trauma" scaled by the listener's distance to the source; trauma decays every client tick and the
 * camera offset is trauma squared times a maximum angle, so small hits barely register and heavy ones snap. The offset
 * is smooth noise on render time (game time plus partial tick), applied in {@code ViewportEvent.ComputeCameraAngles}.
 * {@code @EventBusSubscriber} routes the mod-bus setup event and the game-bus events by type (NeoForge 21.1).
 */
@EventBusSubscriber(modid = "@MODID@", value = Dist.CLIENT)
public final class ScreenShake {
    /** Strength and audible radius (blocks) of each shake id. */
    private static final float LIGHT = 0.35f;
    private static final float LIGHT_RADIUS = 16f;
    private static final float HEAVY = 0.8f;
    private static final float HEAVY_RADIUS = 32f;
    /** Degrees at full trauma; trauma lost per tick. */
    private static final float MAX_YAW = 4f;
    private static final float MAX_PITCH = 3f;
    private static final float MAX_ROLL = 5f;
    private static final float DECAY = 0.045f;

    private static float trauma;

    private ScreenShake() {
    }

    @SubscribeEvent
    public static void setup(FMLClientSetupEvent event) {
        event.enqueueWork(() -> {
            BossShake.clientSink = ScreenShake::onEvent;
        });
    }

    private static void onEvent(Entity source, byte id) {
        boolean heavy = id == BossShake.HEAVY;
        add(source, heavy ? HEAVY : LIGHT, heavy ? HEAVY_RADIUS : LIGHT_RADIUS);
    }

    /** Adds a shake of {@code strength} (0..1) that falls off linearly to nothing at {@code radius} blocks. */
    public static void add(Entity source, float strength, float radius) {
        Entity listener = Minecraft.getInstance().getCameraEntity();
        if (listener == null) {
            return;
        }
        float falloff = 1f - Mth.clamp(listener.distanceTo(source) / radius, 0f, 1f);
        trauma = Mth.clamp(trauma + strength * falloff, 0f, 1f);
    }

    @SubscribeEvent
    public static void tick(ClientTickEvent.Post event) {
        if (trauma > 0 && !Minecraft.getInstance().isPaused()) {
            trauma = Math.max(0f, trauma - DECAY);
        }
    }

    @SubscribeEvent
    public static void camera(ViewportEvent.ComputeCameraAngles event) {
        Minecraft minecraft = Minecraft.getInstance();
        if (trauma <= 0 || minecraft.level == null) {
            return;
        }
        float amount = trauma * trauma;
        double t = (minecraft.level.getGameTime() + event.getPartialTick()) * 0.9;
        // Three incommensurate sine pairs per axis read as noise without a noise table.
        event.setYaw(event.getYaw() + amount * MAX_YAW * (float) (Math.sin(t * 1.7) * 0.6 + Math.sin(t * 3.1 + 1.3) * 0.4));
        event.setPitch(event.getPitch() + amount * MAX_PITCH * (float) (Math.sin(t * 2.3 + 0.7) * 0.6 + Math.sin(t * 4.3) * 0.4));
        event.setRoll(event.getRoll() + amount * MAX_ROLL * (float) (Math.sin(t * 1.9 + 2.1) * 0.7 + Math.sin(t * 3.7 + 0.4) * 0.3));
    }
}
