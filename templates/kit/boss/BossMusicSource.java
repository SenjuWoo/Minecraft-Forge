package @PACKAGE@.kit;

import net.minecraft.sounds.SoundEvent;

/**
 * An entity that carries boss music (toolkit: kit PROJECT boss). The client-only {@code kit.client.BossMusic} scans loaded
 * entities for this interface every few ticks; nothing is sent over the network beyond the entity's own synced data.
 */
public interface BossMusicSource {
    /** The looping track (register it with {@code stream: true} in sounds.json; music is long). */
    SoundEvent bossMusic();

    /** Blocks from the listener within which the track plays. */
    default double bossMusicRange() {
        return 48.0;
    }

    /** Client side: read synced data only (BossFight keeps an engaged flag in the entity's synced data). */
    boolean bossMusicEngaged();
}
