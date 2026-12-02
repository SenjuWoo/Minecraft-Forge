package @PACKAGE@.kit;

import java.util.function.IntConsumer;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.network.syncher.EntityDataAccessor;
import net.minecraft.server.level.ServerBossEvent;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.DamageTypeTags;
import net.minecraft.world.BossEvent;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Mob;

/**
 * Server side of a boss encounter (toolkit: kit PROJECT boss): the boss bar, ordered health phases with a one-shot
 * callback and an optional invulnerable transition, and the synced "engaged" flag the client music reads.
 *
 * <p>Wire it from the entity: {@code tick()} from the server branch of {@code Mob.tick()} (not from
 * {@code customServerAiStep}, which stops while the mob is dying), {@code startSeenByPlayer} / {@code stopSeenByPlayer}
 * / {@code remove} / {@code setCustomName} forwarded, {@code save} / {@code load} from the NBT methods. The engaged
 * accessor must be defined by the entity class itself ({@code SynchedEntityData.defineId} warns when another class
 * defines it), so it is passed in here.
 */
public final class BossFight {
    /** Ticks after the last hit or lost target during which the fight still counts as engaged (music holds). */
    public static final int ENGAGED_GRACE = 100;
    private static final String PHASE_KEY = "kit_boss_phase";

    private final Mob boss;
    private final ServerBossEvent event;
    private final float[] thresholds;
    private final int transitionTicks;
    private final IntConsumer onPhase;
    private final EntityDataAccessor<Boolean> engaged;
    private int phase = 1;
    private int transition;
    private int engagedUntil = -1;
    private int phaseCallbacks;

    /**
     * @param thresholds      health fractions, descending (0.66, 0.33): crossing the n-th one enters phase n + 2
     * @param transitionTicks invulnerable ticks after each phase change (0 for none), usually the transition clip's length
     * @param onPhase         called once per phase entered, in order, on the server
     * @param engaged         the entity's own synced boolean (defined in the entity class, default false)
     */
    public BossFight(Mob boss, BossEvent.BossBarColor color, BossEvent.BossBarOverlay overlay, float[] thresholds,
                     int transitionTicks, IntConsumer onPhase, EntityDataAccessor<Boolean> engaged) {
        this.boss = boss;
        this.event = new ServerBossEvent(boss.getDisplayName(), color, overlay);
        this.thresholds = thresholds.clone();
        this.transitionTicks = transitionTicks;
        this.onPhase = onPhase;
        this.engaged = engaged;
    }

    public void tick() {
        float max = boss.getMaxHealth();
        float fraction = max > 0 ? Math.max(0f, boss.getHealth() / max) : 0f;
        event.setProgress(boss.isDeadOrDying() ? 0f : fraction);
        if (transition > 0) {
            transition--;
        }
        if (!boss.isDeadOrDying()) {
            // Phases only go forward: healing never re-enters an earlier one, and one big hit fires each skipped phase in order.
            int target = 1;
            for (float threshold : thresholds) {
                if (fraction < threshold) {
                    target++;
                }
            }
            while (phase < target) {
                phase++;
                phaseCallbacks++;
                transition = transitionTicks;
                onPhase.accept(phase);
            }
        }
        if (boss.isAlive() && (boss.getTarget() != null || boss.getLastHurtByMob() != null)) {
            engagedUntil = boss.tickCount + ENGAGED_GRACE;
        }
        boolean now = boss.isAlive() && boss.tickCount < engagedUntil;
        if (boss.getEntityData().get(engaged) != now) {
            boss.getEntityData().set(engaged, now);
        }
    }

    /** True while a phase transition plays: the entity's {@code hurt} refuses damage that does not bypass invulnerability. */
    public boolean isTransitioning() {
        return transition > 0;
    }

    /** Call first in {@code hurt}: true means ignore this hit. */
    public boolean blocks(DamageSource source) {
        return isTransitioning() && !source.is(DamageTypeTags.BYPASSES_INVULNERABILITY);
    }

    public int phase() {
        return phase;
    }

    /** How many times {@code onPhase} fired since the entity was created (GameTests use it to prove "exactly once"). */
    public int phaseCallbacks() {
        return phaseCallbacks;
    }

    public ServerBossEvent event() {
        return event;
    }

    public void startSeenByPlayer(ServerPlayer player) {
        event.addPlayer(player);
    }

    public void stopSeenByPlayer(ServerPlayer player) {
        event.removePlayer(player);
    }

    /** From {@code setCustomName} and after loading: the bar shows the boss's display name. */
    public void syncName() {
        event.setName(boss.getDisplayName());
    }

    /** From {@code remove}: the bar disappears for everyone, whatever the removal reason (death, discard, unload). */
    public void end() {
        event.setProgress(0f);
        event.removeAllPlayers();
    }

    public void save(CompoundTag tag) {
        tag.putInt(PHASE_KEY, phase);
    }

    /** A loaded phase is restored silently: {@code onPhase} does not fire again for phases already played. */
    public void load(CompoundTag tag) {
        if (tag.contains(PHASE_KEY)) {
            phase = Math.max(1, Math.min(thresholds.length + 1, tag.getInt(PHASE_KEY)));
        }
        syncName();
    }
}
