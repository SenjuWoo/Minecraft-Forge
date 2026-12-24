package @PACKAGE@.kit;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.annotation.Nullable;
import net.minecraft.core.BlockPos;
import net.minecraft.core.particles.BlockParticleOption;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;
import software.bernie.geckolib.animatable.GeoEntity;

/**
 * A data-driven boss attack state machine (toolkit: kit PROJECT boss). Server side only.
 *
 * <p>Every attack is one row ({@link Attack}): a clip, its length in ticks and the ticks on which it connects, all taken
 * from the pipeline-generated {@code gen/<Mob>Clips} constants ({@code X}, {@code X_TICKS}, {@code X_CONTACT}). The
 * clip is triggered on the {@code action} controller when the attack starts; damage lands when the machine's own tick
 * counter reaches a contact tick, so the server never waits for the client. Tick 0 is the tick the attack started on;
 * contact tick c fires c ticks later. The client draws the clip behind that by the controller's blend ticks (guide animation).
 *
 * <p>Tick the machine once per server tick from the entity's {@code tick()} (server side, not while dying; a NoAI
 * subject never runs {@code customServerAiStep}); let {@link BossAttackGoal} start attacks.
 */
public final class AttackMachine<E extends Mob & GeoEntity> {
    /** The animation controller attack clips are triggered on (the geomob entity registers it). */
    public static final String CONTROLLER = "action";

    @FunctionalInterface
    public interface Contact<E> {
        /** @param index which contact tick of the row fired (0 for the first) */
        void hit(E boss, @Nullable LivingEntity target, int index);
    }

    @FunctionalInterface
    public interface Hook<E> {
        void run(E boss, @Nullable LivingEntity target);
    }

    @FunctionalInterface
    public interface Condition<E> {
        boolean test(E boss, LivingEntity target);
    }

    /**
     * One attack. Ranges are measured from the boss's edge (centre distance minus half the boss's width), so they do
     * not change when the hitbox grows. Phases are a bit set: bit n allows phase n.
     */
    public record Attack<E>(String id, String clip, int ticks, int[] contacts, int cooldown, double minRange, double maxRange,
                            int weight, int phases, @Nullable Condition<E> when, @Nullable Contact<E> onContact,
                            @Nullable Hook<E> onStart, @Nullable Hook<E> onEnd, boolean rooted) {
        public static <E> Builder<E> of(String id, String clip, int ticks) {
            return new Builder<>(id, clip, ticks);
        }

        public boolean allows(int phase) {
            return (phases & (1 << phase)) != 0;
        }

        /** Ticks before the first contact: the wind-up, during which the boss still turns toward its target. */
        public int windup() {
            return contacts.length == 0 ? ticks : contacts[0];
        }
    }

    public static final class Builder<E> {
        private final String id;
        private final String clip;
        private final int ticks;
        private int[] contacts = new int[0];
        private int cooldown = 40;
        private double minRange = 0;
        private double maxRange = 3;
        private int weight = 1;
        private int phases = ~0;
        private Condition<E> when;
        private Contact<E> onContact;
        private Hook<E> onStart;
        private Hook<E> onEnd;
        private boolean rooted;

        private Builder(String id, String clip, int ticks) {
            this.id = id;
            this.clip = clip;
            this.ticks = ticks;
        }

        public Builder<E> contacts(int... ticks) {
            this.contacts = ticks.clone();
            return this;
        }

        public Builder<E> cooldown(int ticks) {
            this.cooldown = ticks;
            return this;
        }

        public Builder<E> range(double min, double max) {
            this.minRange = min;
            this.maxRange = max;
            return this;
        }

        public Builder<E> weight(int weight) {
            this.weight = weight;
            return this;
        }

        public Builder<E> phases(int... allowed) {
            this.phases = 0;
            for (int phase : allowed) {
                this.phases |= 1 << phase;
            }
            return this;
        }

        public Builder<E> when(Condition<E> condition) {
            this.when = condition;
            return this;
        }

        public Builder<E> onContact(Contact<E> contact) {
            this.onContact = contact;
            return this;
        }

        public Builder<E> onStart(Hook<E> hook) {
            this.onStart = hook;
            return this;
        }

        public Builder<E> onEnd(Hook<E> hook) {
            this.onEnd = hook;
            return this;
        }

        public Builder<E> rooted() {
            this.rooted = true;
            return this;
        }

        public Attack<E> build() {
            for (int contact : contacts) {
                if (contact < 0 || contact >= ticks) {
                    throw new IllegalArgumentException(id + ": contact tick " + contact + " is outside the clip (0.." + (ticks - 1) + ")");
                }
            }
            return new Attack<>(id, clip, ticks, contacts, cooldown, minRange, maxRange, weight, phases, when, onContact, onStart, onEnd, rooted);
        }
    }

    private final E boss;
    private final List<Attack<E>> table;
    private final int gap;
    private final Map<String, Long> readyAt = new HashMap<>();
    private final List<Wave> waves = new ArrayList<>();
    @Nullable
    private Attack<E> current;
    @Nullable
    private LivingEntity target;
    private int tick;
    private long pausedUntil;
    private int phase = 1;
    // Evidence for GameTests and traces: where the last contact landed and how long the last attack held the machine.
    private int lastContactTick = -1;
    private int lastRunTicks = -1;
    private int contactsFired;

    /** @param gap ticks of rest after every attack before the next may start */
    public AttackMachine(E boss, List<Attack<E>> table, int gap) {
        this.boss = boss;
        this.table = List.copyOf(table);
        this.gap = gap;
    }

    public List<Attack<E>> table() {
        return table;
    }

    public boolean isBusy() {
        return current != null;
    }

    @Nullable
    public Attack<E> current() {
        return current;
    }

    /** Ticks since the running attack started (meaningful while {@link #isBusy()}). */
    public int elapsed() {
        return tick;
    }

    public void setPhase(int phase) {
        this.phase = phase;
    }

    /** No new attack until this many ticks from now (phase transitions, stuns). */
    public void pause(int ticks) {
        pausedUntil = Math.max(pausedUntil, boss.level().getGameTime() + ticks);
    }

    public int lastContactTick() {
        return lastContactTick;
    }

    public int lastRunTicks() {
        return lastRunTicks;
    }

    public int contactsFired() {
        return contactsFired;
    }

    /** Picks a fitting attack by weight and starts it. Never starts while an attack runs. */
    public boolean tryStart(LivingEntity target) {
        long now = boss.level().getGameTime();
        if (current != null || now < pausedUntil || !target.isAlive()) {
            return false;
        }
        double reach = Math.sqrt(boss.distanceToSqr(target)) - boss.getBbWidth() / 2.0;
        int total = 0;
        List<Attack<E>> fit = new ArrayList<>();
        for (Attack<E> attack : table) {
            if (attack.weight() > 0 && attack.allows(phase) && now >= readyAt.getOrDefault(attack.id(), 0L)
                    && reach >= attack.minRange() && reach <= attack.maxRange()
                    && (attack.when() == null || attack.when().test(boss, target))) {
                fit.add(attack);
                total += attack.weight();
            }
        }
        if (fit.isEmpty()) {
            return false;
        }
        int roll = boss.getRandom().nextInt(total);
        for (Attack<E> attack : fit) {
            roll -= attack.weight();
            if (roll < 0) {
                begin(attack, target);
                return true;
            }
        }
        return false;
    }

    /** Starts one attack by id, ignoring range, weight and cooldown (scripted moves, GameTests). Still refuses while busy. */
    public boolean start(String id, @Nullable LivingEntity target) {
        if (current != null) {
            return false;
        }
        for (Attack<E> attack : table) {
            if (attack.id().equals(id)) {
                begin(attack, target);
                return true;
            }
        }
        throw new IllegalArgumentException("no attack " + id);
    }

    private void begin(Attack<E> attack, @Nullable LivingEntity target) {
        current = attack;
        this.target = target;
        tick = 0;
        boss.triggerAnim(CONTROLLER, attack.clip());
        if (attack.onStart() != null) {
            attack.onStart().run(boss, target);
        }
    }

    /** Ends the running attack early (phase change, death): its onEnd still runs so it can undo what onStart did. */
    public void interrupt() {
        if (current != null) {
            finish();
        }
    }

    /** Once per server tick. Contacts fire on exactly their tick; the machine frees itself after the row's total ticks. */
    public void tick() {
        tickWaves();
        if (current == null) {
            return;
        }
        int[] contacts = current.contacts();
        for (int i = 0; i < contacts.length && current != null; i++) {   // a callback may interrupt the attack
            if (contacts[i] == tick) {
                lastContactTick = tick;
                contactsFired++;
                if (current.onContact() != null) {
                    current.onContact().hit(boss, target, i);
                }
            }
        }
        if (current != null && ++tick >= current.ticks()) {
            finish();
        }
    }

    private void finish() {
        Attack<E> done = current;
        LivingEntity hit = target;
        lastRunTicks = tick;
        current = null;
        target = null;
        long now = boss.level().getGameTime();
        readyAt.put(done.id(), now + done.cooldown());
        pausedUntil = Math.max(pausedUntil, now + gap);
        if (done.onEnd() != null) {
            done.onEnd().run(boss, hit);
        }
    }

    // ------------------------------------------------------------------ helpers for typical boss attacks

    /** Living things a boss attack may hit: alive, not the boss, not allied, not spectators or creative players. */
    public static boolean hittable(Mob boss, LivingEntity other) {
        return other != boss && other.isAlive() && other.attackable() && !boss.isAlliedTo(other)
                && !(other instanceof Player player && (player.isSpectator() || player.isCreative()));
    }

    /** The boss's facing on the ground plane (its body yaw). */
    public static Vec3 facing(Mob boss) {
        float yaw = boss.getYRot() * Mth.DEG_TO_RAD;
        return new Vec3(-Mth.sin(yaw), 0, Mth.cos(yaw));
    }

    /** Melee in front of the boss: everything within {@code range} blocks of its edge and {@code halfAngle} degrees of its facing. */
    public static int hitCone(Mob boss, double range, float halfAngle, float damage, double knockback) {
        Vec3 forward = facing(boss);
        double reach = range + boss.getBbWidth() / 2.0;
        double cos = Math.cos(halfAngle * Mth.DEG_TO_RAD);
        int hits = 0;
        for (LivingEntity other : boss.level().getEntitiesOfClass(LivingEntity.class, boss.getBoundingBox().inflate(reach, 1.0, reach),
                living -> hittable(boss, living))) {
            Vec3 to = other.position().subtract(boss.position()).multiply(1, 0, 1);
            double distance = to.length();
            if (distance > reach + other.getBbWidth() / 2.0 || (distance > 1.0e-4 && to.scale(1 / distance).dot(forward) < cos)) {
                continue;
            }
            if (other.hurt(boss.damageSources().mobAttack(boss), damage)) {
                push(boss, other, knockback, 0.1);
                hits++;
            }
        }
        return hits;
    }

    /**
     * AoE around the boss: full damage at the centre falling to {@code edgeFactor} of it at {@code radius}, knockback
     * outward with a lift. Only things on or near the boss's level are hit (a jump over the slam dodges it).
     */
    public static int hitRing(Mob boss, double radius, float damage, float edgeFactor, double knockback, double lift) {
        int hits = 0;
        for (LivingEntity other : boss.level().getEntitiesOfClass(LivingEntity.class, boss.getBoundingBox().inflate(radius, 1.0, radius),
                living -> hittable(boss, living))) {
            double distance = other.position().subtract(boss.position()).horizontalDistance();
            if (distance > radius || Math.abs(other.getY() - boss.getY()) > 1.5) {
                continue;
            }
            float falloff = (float) Mth.lerp(distance / radius, 1.0, edgeFactor);
            if (other.hurt(boss.damageSources().mobAttack(boss), damage * falloff)) {
                push(boss, other, knockback * falloff, lift);
                hits++;
            }
        }
        return hits;
    }

    /** Knockback away from the boss. {@code LivingEntity.knockback} takes the direction toward the attacker. */
    public static void push(Mob boss, LivingEntity other, double strength, double lift) {
        if (strength <= 0) {
            return;
        }
        other.knockback(strength, boss.getX() - other.getX(), boss.getZ() - other.getZ());
        other.setDeltaMovement(other.getDeltaMovement().add(0, lift, 0));
        other.hurtMarked = true;   // players only receive the new motion when this is set
    }

    /**
     * Jumps so that the boss lands on the target's current position after about {@code flightTicks}: vertical speed
     * from gravity (0.08 per tick), horizontal speed corrected for the 0.91 air drag per tick. Call it on the take-off
     * contact; put the landing effect on a later contact {@code flightTicks} after it.
     */
    public static void leapAt(Mob boss, LivingEntity target, int flightTicks, double maxSpeed) {
        Vec3 to = target.position().subtract(boss.position()).multiply(1, 0, 1);
        double distance = to.length();
        double vertical = 0.04 * flightTicks + 0.04;
        double horizontal = distance < 1.0e-4 ? 0 : Math.min(maxSpeed, distance * 0.09 / (1 - Math.pow(0.91, flightTicks)));
        Vec3 direction = distance < 1.0e-4 ? Vec3.ZERO : to.scale(1 / distance);
        boss.setDeltaMovement(direction.x * horizontal, vertical, direction.z * horizontal);
        boss.hasImpulse = true;
        boss.getNavigation().stop();
    }

    /**
     * A ground shockwave: a ring that expands from the boss's feet by {@code speed} blocks per tick up to {@code maxRadius},
     * hitting each living thing once as the ring passes under it (jumping over it dodges). Ticked by this machine.
     */
    public void shockwave(double maxRadius, double speed, float damage, double knockback) {
        waves.add(new Wave(boss.position(), maxRadius, speed, damage, knockback));
    }

    private void tickWaves() {
        if (waves.isEmpty() || !(boss.level() instanceof ServerLevel level)) {
            return;
        }
        Iterator<Wave> it = waves.iterator();
        while (it.hasNext()) {
            Wave wave = it.next();
            double inner = wave.radius;
            wave.radius = Math.min(wave.maxRadius, wave.radius + wave.speed);
            double outer = wave.radius;
            AABB box = new AABB(wave.centre, wave.centre).inflate(outer + 1, 1.5, outer + 1);
            for (LivingEntity other : level.getEntitiesOfClass(LivingEntity.class, box, living -> hittable(boss, living))) {
                double distance = other.position().subtract(wave.centre).horizontalDistance();
                if (distance >= inner - 0.5 && distance <= outer + 0.5 && other.onGround() && Math.abs(other.getY() - wave.centre.y) < 1.5
                        && wave.hit.add(other.getId()) && other.hurt(boss.damageSources().mobAttack(boss), wave.damage)) {
                    push(boss, other, wave.knockback, 0.35);
                }
            }
            // Dust from the block under the ring: one burst per block of circumference.
            int points = Math.max(6, (int) (outer * 2 * Math.PI));
            for (int i = 0; i < points; i++) {
                double angle = i * 2 * Math.PI / points;
                double x = wave.centre.x + Math.cos(angle) * outer;
                double z = wave.centre.z + Math.sin(angle) * outer;
                BlockState ground = level.getBlockState(BlockPos.containing(x, wave.centre.y - 0.5, z));
                if (!ground.isAir()) {
                    level.sendParticles(new BlockParticleOption(ParticleTypes.BLOCK, ground), x, wave.centre.y + 0.1, z, 2, 0.1, 0.05, 0.1, 0.1);
                }
            }
            if (wave.radius >= wave.maxRadius) {
                it.remove();
            }
        }
    }

    private static final class Wave {
        final Vec3 centre;
        final double maxRadius;
        final double speed;
        final float damage;
        final double knockback;
        final Set<Integer> hit = new HashSet<>();
        double radius;

        Wave(Vec3 centre, double maxRadius, double speed, float damage, double knockback) {
            this.centre = centre;
            this.maxRadius = maxRadius;
            this.speed = speed;
            this.damage = damage;
            this.knockback = knockback;
        }
    }
}
