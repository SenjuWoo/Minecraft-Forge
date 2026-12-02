package @PACKAGE@.kit;

import java.util.EnumSet;
import java.util.function.BooleanSupplier;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.ai.goal.Goal;
import software.bernie.geckolib.animatable.GeoEntity;

/**
 * The one combat goal of a boss (toolkit: kit PROJECT boss): walk toward the target, ask the {@link AttackMachine} for an
 * attack, stand still during attacks that are rooted, and turn toward the target only during the wind-up (before the
 * first contact tick), so a committed swing can be dodged by stepping aside.
 *
 * <p>Add it in the entity constructor after {@code super(...)}: {@code registerGoals} runs inside Mob's constructor,
 * before the machine field exists.
 */
public class BossAttackGoal<E extends Mob & GeoEntity> extends Goal {
    /** Degrees per tick the boss turns toward its target while winding up. */
    public static final float WINDUP_TURN = 20f;

    private final E boss;
    private final AttackMachine<E> machine;
    private final double speed;
    private final BooleanSupplier allowed;
    private int repath;

    /** @param allowed false pauses the goal's attacks (phase transitions) while the goal keeps facing its target */
    public BossAttackGoal(E boss, AttackMachine<E> machine, double speed, BooleanSupplier allowed) {
        this.boss = boss;
        this.machine = machine;
        this.speed = speed;
        this.allowed = allowed;
        setFlags(EnumSet.of(Flag.MOVE, Flag.LOOK));
    }

    @Override
    public boolean canUse() {
        LivingEntity target = boss.getTarget();
        return target != null && target.isAlive();
    }

    @Override
    public boolean canContinueToUse() {
        return canUse() || machine.isBusy();
    }

    @Override
    public boolean requiresUpdateEveryTick() {
        return true;
    }

    @Override
    public void start() {
        repath = 0;
    }

    @Override
    public void stop() {
        boss.getNavigation().stop();
    }

    @Override
    public void tick() {
        LivingEntity target = boss.getTarget();
        AttackMachine.Attack<E> running = machine.current();
        if (running != null) {
            if (running.rooted()) {
                boss.getNavigation().stop();
            }
            if (target != null && machine.elapsed() < running.windup()) {
                face(target);
            }
            return;
        }
        if (target == null) {
            return;
        }
        boss.getLookControl().setLookAt(target, 30f, 30f);
        if (allowed.getAsBoolean() && machine.tryStart(target)) {
            AttackMachine.Attack<E> started = machine.current();
            if (started != null && started.rooted()) {
                boss.getNavigation().stop();
            }
            return;
        }
        if (--repath <= 0) {
            repath = 4 + boss.getRandom().nextInt(7);
            boss.getNavigation().moveTo(target, speed);
        }
    }

    private void face(LivingEntity target) {
        double dx = target.getX() - boss.getX();
        double dz = target.getZ() - boss.getZ();
        float yaw = (float) (Mth.atan2(dz, dx) * Mth.RAD_TO_DEG) - 90f;
        float turned = Mth.approachDegrees(boss.getYRot(), yaw, WINDUP_TURN);
        boss.setYRot(turned);
        boss.setYBodyRot(turned);
        boss.setYHeadRot(turned);
    }
}
