package @PACKAGE@.kit.client;

import @PACKAGE@.kit.BossMusicSource;
import javax.annotation.Nullable;
import net.minecraft.client.Minecraft;
import net.minecraft.client.resources.sounds.AbstractTickableSoundInstance;
import net.minecraft.client.resources.sounds.SoundInstance;
import net.minecraft.sounds.SoundEvent;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.SelectMusicEvent;

/**
 * Boss music without packets (toolkit: kit PROJECT boss). Client side only.
 *
 * <p>Every {@link #SCAN_TICKS} client ticks the loaded entities are scanned for an engaged, living {@link BossMusicSource}
 * within its range of the camera. While one is found its track loops (fading in over one second); when none is left
 * (the fight ended, the boss died, the player walked away) the track fades out over {@link #FADE_OUT_TICKS} and stops.
 * Vanilla situational music is cancelled through {@code SelectMusicEvent} while a track plays and resumes afterwards.
 */
@EventBusSubscriber(modid = "@MODID@", value = Dist.CLIENT)
public final class BossMusic {
    public static final int SCAN_TICKS = 5;
    public static final int FADE_IN_TICKS = 20;
    public static final int FADE_OUT_TICKS = 60;

    @Nullable
    private static Track playing;
    private static int scan;

    private BossMusic() {
    }

    /** True while a boss track plays and is not fading out. A track whose sound file is missing never starts, so
     *  vanilla music is not held off for it. */
    public static boolean isPlaying() {
        return playing != null && playing.started && !playing.releasing && !playing.isStopped();
    }

    @SubscribeEvent
    public static void tick(ClientTickEvent.Post event) {
        Minecraft minecraft = Minecraft.getInstance();
        if (minecraft.level == null || minecraft.player == null) {
            if (playing != null) {
                minecraft.getSoundManager().stop(playing);   // left the world: no fade, nothing left to hear it
                playing = null;
            }
            return;
        }
        if (playing != null && (playing.isStopped() || !minecraft.getSoundManager().isActive(playing) && playing.started)) {
            playing = null;
        }
        if (--scan > 0) {
            return;
        }
        scan = SCAN_TICKS;
        SoundEvent wanted = find(minecraft);
        if (wanted == null) {
            if (playing != null) {
                playing.releasing = true;
            }
        } else if (playing == null || playing.releasing || !playing.getLocation().equals(wanted.getLocation())) {
            if (playing != null) {
                playing.releasing = true;   // a different boss: the old track fades while the new one rises
            }
            playing = new Track(wanted);
            minecraft.getSoundManager().play(playing);
        }
    }

    @Nullable
    private static SoundEvent find(Minecraft minecraft) {
        Entity camera = minecraft.getCameraEntity() != null ? minecraft.getCameraEntity() : minecraft.player;
        SoundEvent best = null;
        double bestDistance = Double.MAX_VALUE;
        for (Entity entity : minecraft.level.entitiesForRendering()) {
            if (entity instanceof BossMusicSource source && entity.isAlive() && source.bossMusicEngaged()) {
                double distance = entity.distanceToSqr(camera);
                double range = source.bossMusicRange();
                if (distance <= range * range && distance < bestDistance && !(camera instanceof Player player && player.isSpectator())) {
                    best = source.bossMusic();
                    bestDistance = distance;
                }
            }
        }
        return best;
    }

    /** Quiet vanilla music while a boss track plays: a null music stops the current track and holds the next one. */
    @SubscribeEvent
    public static void selectMusic(SelectMusicEvent event) {
        if (isPlaying()) {
            event.setMusic(null);
        }
    }

    /** A looping, non-positional music track with a volume ramp; {@code releasing} fades it out and stops it. */
    private static final class Track extends AbstractTickableSoundInstance {
        boolean releasing;
        boolean started;

        Track(SoundEvent sound) {
            super(sound, SoundSource.MUSIC, SoundInstance.createUnseededRandom());
            this.looping = true;
            this.delay = 0;
            this.volume = 0.01f;
            this.relative = true;   // follows the listener, like vanilla music
            this.attenuation = SoundInstance.Attenuation.NONE;
        }

        /** The ramp starts near silence; without this the sound engine skips a sound whose start volume is zero. */
        @Override
        public boolean canStartSilent() {
            return true;
        }

        @Override
        public void tick() {
            started = true;
            if (releasing) {
                volume -= 1f / FADE_OUT_TICKS;
                if (volume <= 0f) {
                    volume = 0f;
                    stop();
                }
            } else {
                volume = Math.min(1f, volume + 1f / FADE_IN_TICKS);
            }
        }
    }
}
