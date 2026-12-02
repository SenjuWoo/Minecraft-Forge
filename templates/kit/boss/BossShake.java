package @PACKAGE@.kit;

import java.util.function.BiConsumer;
import net.minecraft.world.entity.Entity;

/**
 * Camera shake without a network payload (toolkit: kit PROJECT boss). The server broadcasts a vanilla entity event
 * ({@code Level.broadcastEntityEvent}); every client tracking the boss receives it in {@code Entity.handleEntityEvent},
 * which forwards it here and on to the client-only {@code kit.client.ScreenShake} through {@link #clientSink}.
 *
 * <p>In the entity: {@code if (!BossShake.handle(this, id)) super.handleEntityEvent(id);}
 */
public final class BossShake {
    // Vanilla 1.21.1 entity events use ids up to 65 (EntityEvent); these sit well above that range.
    public static final byte LIGHT = 100;
    public static final byte HEAVY = 101;

    /** Set by kit.client.ScreenShake at client setup; common code never loads a client class. */
    public static BiConsumer<Entity, Byte> clientSink = (entity, id) -> {};

    private BossShake() {
    }

    /** Server: shake the screens of players near {@code source}. No effect on the client side. */
    public static void send(Entity source, byte strength) {
        source.level().broadcastEntityEvent(source, strength);
    }

    /** Client: true when the event was a shake (do not pass it to super). */
    public static boolean handle(Entity entity, byte id) {
        if (id == LIGHT || id == HEAVY) {
            clientSink.accept(entity, id);
            return true;
        }
        return false;
    }
}
