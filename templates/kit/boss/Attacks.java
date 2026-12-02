package @PACKAGE@.@NAME@;

import @PACKAGE@.gen.@PASCAL@Clips;
import @PACKAGE@.kit.AttackMachine;
import @PACKAGE@.kit.AttackMachine.Attack;
import @PACKAGE@.kit.BossShake;
import java.util.List;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.projectile.SmallFireball;
import net.minecraft.world.phys.Vec3;

/**
 * The @NAME@'s attack table (toolkit: kit PROJECT boss --mob @NAME@). Yours: add an attack by adding a row; the entity
 * registers every row's clip on its action controller and the machine picks rows by weight among those that fit.
 *
 * <p>Columns, once:
 * <pre>
 * row(id, clip, ticks)  id for cooldowns and scripted starts; the clip and its length from gen/@PASCAL@Clips (X, X_TICKS)
 * .contacts(X_CONTACT)  ticks after the start on which onContact fires (the clip's "contact" events), index 0, 1, ...
 * .cooldown(t)          ticks before this row may start again (counted from its end)
 * .range(min, max)      blocks from the boss's edge to the target's centre in which the row may start
 * .weight(w)            relative chance among the rows that fit right now
 * .phases(p, ...)       boss phases that may use it (1 = full health; 2 below 66 %; 3 below 33 %)
 * .when((boss, target) -> ...)  optional extra condition (line of sight, on the ground, target airborne)
 * .rooted()             the boss stands still while the row runs
 * .onContact((boss, target, index) -> ...)  the effect, once per contact tick; target may be null on a scripted start
 * .onStart / .onEnd     optional hooks around the row (onEnd also runs when a phase change interrupts it)
 * </pre>
 * Damage scales with the ATTACK_DAMAGE attribute so one number in createAttributes tunes the whole table.
 */
public final class @PASCAL@Attacks {
    public static final String SWIPE = "swipe";
    public static final String SLAM = "slam";
    public static final String LEAP = "leap";
    public static final String VOLLEY = "volley";
    /** Ticks of rest after every attack. */
    public static final int GAP = 8;

    private @PASCAL@Attacks() {
    }

    private static AttackMachine.Builder<@PASCAL@Entity> row(String id, String clip, int ticks) {
        return Attack.of(id, clip, ticks);
    }

    private static float damage(@PASCAL@Entity boss, float factor) {
        return (float) boss.getAttributeValue(Attributes.ATTACK_DAMAGE) * factor;
    }

    public static List<Attack<@PASCAL@Entity>> table() {
        return List.of(
                // Quick melee: a cone in front, light shake.
                row(SWIPE, @PASCAL@Clips.ATTACK, @PASCAL@Clips.ATTACK_TICKS).contacts(@PASCAL@Clips.ATTACK_CONTACT)
                        .cooldown(10).range(0, 3).weight(6).phases(1, 2, 3).rooted()
                        .onContact((boss, target, index) -> {
                            AttackMachine.hitCone(boss, 3.0, 60f, damage(boss, 1.0f), 0.6);
                            BossShake.send(boss, BossShake.LIGHT);
                        }).build(),
                // Heavy slam: ring AoE with falloff and a heavy shake; from phase 2 a ground shockwave follows.
                row(SLAM, @PASCAL@Clips.SLAM, @PASCAL@Clips.SLAM_TICKS).contacts(@PASCAL@Clips.SLAM_CONTACT)
                        .cooldown(80).range(0, 5).weight(3).phases(1, 2, 3).rooted()
                        .onContact((boss, target, index) -> {
                            AttackMachine.hitRing(boss, 5.0, damage(boss, 1.5f), 0.4f, 1.2, 0.45);
                            if (boss.fight().phase() >= 2) {
                                boss.machine().shockwave(10.0, 0.5, damage(boss, 0.6f), 0.8);
                            }
                            BossShake.send(boss, BossShake.HEAVY);
                        }).build(),
                // Leap: contact 0 is the take-off, contact 1 the landing; the flight time is the gap between them.
                row(LEAP, @PASCAL@Clips.LEAP, @PASCAL@Clips.LEAP_TICKS).contacts(@PASCAL@Clips.LEAP_CONTACT)
                        .cooldown(120).range(6, 16).weight(2).phases(1, 2, 3).rooted()
                        .when((boss, target) -> boss.onGround())
                        .onContact((boss, target, index) -> {
                            int[] contacts = @PASCAL@Clips.LEAP_CONTACT;
                            if (index == 0 && target != null && contacts.length > 1) {
                                AttackMachine.leapAt(boss, target, contacts[1] - contacts[0], 2.0);
                            } else if (index == 1 || contacts.length == 1) {
                                AttackMachine.hitRing(boss, 4.0, damage(boss, 1.2f), 0.3f, 1.0, 0.4);
                                BossShake.send(boss, BossShake.HEAVY);
                            }
                        }).build(),
                // Phase 2+ only: a fan of three fireballs at a target in sight.
                row(VOLLEY, @PASCAL@Clips.CAST, @PASCAL@Clips.CAST_TICKS).contacts(@PASCAL@Clips.CAST_CONTACT)
                        .cooldown(100).range(5, 24).weight(3).phases(2, 3).rooted()
                        .when((boss, target) -> boss.hasLineOfSight(target))
                        .onContact((boss, target, index) -> volley(boss, target)).build());
    }

    private static void volley(@PASCAL@Entity boss, LivingEntity target) {
        if (target == null) {
            return;
        }
        Vec3 aim = new Vec3(target.getX() - boss.getX(), target.getY(0.5) - boss.getY(0.5), target.getZ() - boss.getZ());
        for (int i = -1; i <= 1; i++) {
            SmallFireball fireball = new SmallFireball(boss.level(), boss, aim.yRot(i * 0.14f).normalize());
            fireball.setPos(fireball.getX(), boss.getY(0.5) + 0.5, fireball.getZ());
            boss.level().addFreshEntity(fireball);
        }
    }
}
