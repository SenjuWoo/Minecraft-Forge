package @PACKAGE@.testing;

import @PACKAGE@.@NAME@.@PASCAL@Attacks;
import @PACKAGE@.@NAME@.@PASCAL@Content;
import @PACKAGE@.@NAME@.@PASCAL@Entity;
import @PACKAGE@.gen.@PASCAL@Clips;
import net.minecraft.advancements.AdvancementHolder;
import net.minecraft.gametest.framework.GameTest;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.animal.Pig;
import net.neoforged.neoforge.gametest.GameTestHolder;
import net.neoforged.neoforge.gametest.PrefixGameTestTemplate;

/**
 * Server-side proof of the @NAME@ boss (toolkit: kit PROJECT boss --mob @NAME@). Yours to extend: one test per rule.
 * Bosses are spawned without free will, so nothing starts on its own; the machine and the bar still tick.
 * Shake and music are client effects: prove them in a client run (verify PROJECT --client).
 */
@GameTestHolder("@MODID@")
@PrefixGameTestTemplate(false)
public final class @PASCAL@BossTests {
    private static @PASCAL@Entity boss(GameTestHelper helper) {
        return helper.spawnWithNoFreeWill(@PASCAL@Content.TYPE.get(), ArenaTests.STAND);
    }

    // The bar shows health as a fraction, every tick.
    @GameTest(template = "arena", timeoutTicks = 100)
    public static void bossBarTracksHealth(GameTestHelper helper) {
        @PASCAL@Entity boss = boss(helper);
        helper.runAfterDelay(2, () -> boss.setHealth(boss.getMaxHealth() * 0.8f));
        helper.runAfterDelay(6, () -> {
            float progress = boss.fight().event().getProgress();
            helper.assertTrue(Math.abs(progress - 0.8f) < 0.01f, "bar shows " + progress + " at 80 % health");
            boss.setHealth(boss.getMaxHealth() * 0.7f);
        });
        helper.runAfterDelay(10, () -> {
            float progress = boss.fight().event().getProgress();
            helper.assertTrue(Math.abs(progress - 0.7f) < 0.01f, "bar shows " + progress + " at 70 % health");
            helper.assertTrue(boss.fight().phase() == 1, "70 % is above the first threshold, phase " + boss.fight().phase());
            helper.succeed();
        });
    }

    // Below 66 % phase 2 starts exactly once, the transition blocks damage, and the phase survives a save.
    @GameTest(template = "arena", timeoutTicks = 100)
    public static void phaseTwoFiresExactlyOnce(GameTestHelper helper) {
        @PASCAL@Entity boss = boss(helper);
        helper.runAfterDelay(2, () -> boss.setHealth(boss.getMaxHealth() * 0.6f));
        helper.runAfterDelay(6, () -> {
            helper.assertTrue(boss.fight().phase() == 2, "phase " + boss.fight().phase() + " at 60 % health");
            helper.assertTrue(boss.fight().phaseCallbacks() == 1, "onPhase fired " + boss.fight().phaseCallbacks() + " times");
            helper.assertTrue(boss.fight().isTransitioning(), "no transition window after the phase change");
            helper.assertFalse(boss.hurt(boss.damageSources().generic(), 4f), "the boss took damage during its transition");
            boss.setHealth(boss.getMaxHealth() * 0.5f);
        });
        helper.runAfterDelay(12, () -> {
            helper.assertTrue(boss.fight().phase() == 2 && boss.fight().phaseCallbacks() == 1,
                    "phase " + boss.fight().phase() + ", callbacks " + boss.fight().phaseCallbacks() + " after a second hit above 33 %");
            CompoundTag saved = boss.saveWithoutId(new CompoundTag());
            @PASCAL@Entity copy = @PASCAL@Content.TYPE.get().create(helper.getLevel());
            helper.assertTrue(copy != null, "the type made no entity");
            copy.load(saved);
            helper.assertTrue(copy.fight().phase() == 2, "loaded phase " + copy.fight().phase());
            helper.assertTrue(copy.fight().phaseCallbacks() == 0, "loading replayed onPhase");
            helper.succeed();
        });
    }

    // A started attack lands on its contact tick, refuses a second attack meanwhile and frees the machine after its clip.
    @GameTest(template = "arena", timeoutTicks = @PASCAL@Clips.SLAM_TICKS + 60)
    public static void slamLandsOnItsContactTick(GameTestHelper helper) {
        @PASCAL@Entity boss = boss(helper);
        Pig target = helper.spawnWithNoFreeWill(EntityType.PIG, ArenaTests.STAND.east(2));
        helper.runAfterDelay(2, () -> {
            helper.assertTrue(boss.machine().start(@PASCAL@Attacks.SLAM, target), "the machine did not start the slam");
            helper.assertFalse(boss.machine().start(@PASCAL@Attacks.SWIPE, target), "a second attack started while the slam ran");
            helper.assertTrue(boss.machine().isBusy(), "the machine is not busy after starting");
        });
        // Wall-clock bracket around the contact tick (one tick of slack each side for the entity/test tick order):
        // nothing has landed shortly before it, exactly one contact shortly after it.
        helper.runAfterDelay(2 + @PASCAL@Clips.SLAM_CONTACT[0] - 2, () -> {
            helper.assertTrue(boss.machine().contactsFired() == 0, "the slam landed before its contact tick");
            helper.assertTrue(target.getHealth() == target.getMaxHealth(), "the target was hurt before the contact tick");
        });
        helper.runAfterDelay(2 + @PASCAL@Clips.SLAM_CONTACT[0] + 3, () ->
                helper.assertTrue(boss.machine().contactsFired() == 1, "the slam has not landed just after its contact tick"));
        helper.runAfterDelay(2 + @PASCAL@Clips.SLAM_TICKS + 4, () -> {
            helper.assertFalse(boss.machine().isBusy(), "the machine is still busy after the clip");
            helper.assertTrue(boss.machine().contactsFired() == 1, "contacts fired: " + boss.machine().contactsFired());
            helper.assertTrue(boss.machine().lastContactTick() == @PASCAL@Clips.SLAM_CONTACT[0],
                    "contact on tick " + boss.machine().lastContactTick() + ", clip says " + @PASCAL@Clips.SLAM_CONTACT[0]);
            helper.assertTrue(boss.machine().lastRunTicks() == @PASCAL@Clips.SLAM_TICKS,
                    "the attack held the machine " + boss.machine().lastRunTicks() + " ticks, clip is " + @PASCAL@Clips.SLAM_TICKS);
            helper.assertTrue(target.getHealth() < target.getMaxHealth(), "the slam ring missed a target two blocks away");
            helper.succeed();
        });
    }

    // A player's kill grants the advancement, the body leaves after the death clip and the bar is gone for everyone.
    @SuppressWarnings("removal")
    @GameTest(template = "arena", timeoutTicks = @PASCAL@Clips.DEATH_TICKS + 60)
    public static void killGrantsAdvancementAndRemovesBar(GameTestHelper helper) {
        @PASCAL@Entity boss = boss(helper);
        ServerPlayer player = helper.makeMockServerPlayerInLevel();
        helper.runAfterDelay(2, () -> {
            boss.startSeenByPlayer(player);
            helper.assertTrue(boss.fight().event().getPlayers().contains(player), "the watching player has no bar");
            boss.hurt(boss.damageSources().playerAttack(player), boss.getMaxHealth() * 10f);
            helper.assertTrue(boss.isDeadOrDying(), "the boss survived a lethal hit");
        });
        // The client blends into the clip before it plays, so the body has to outlast the clip's own length.
        helper.runAfterDelay(2 + @PASCAL@Clips.DEATH_TICKS + 3, () ->
                helper.assertFalse(boss.isRemoved(), "the body left before the death clip had played"));
        helper.runAfterDelay(2 + @PASCAL@Clips.DEATH_TICKS + 10, () -> {
            try {
                helper.assertTrue(boss.isRemoved(), "the body is still there after the death clip");
                helper.assertTrue(boss.fight().event().getPlayers().isEmpty(), "the bar outlived the boss");
                AdvancementHolder slay = helper.getLevel().getServer().getAdvancements()
                        .get(ResourceLocation.fromNamespaceAndPath("@MODID@", "slay_@NAME@"));
                helper.assertTrue(slay != null, "advancement @MODID@:slay_@NAME@ is not loaded");
                helper.assertTrue(player.getAdvancements().getOrStartProgress(slay).isDone(), "the kill did not grant slay_@NAME@");
            } finally {
                helper.getLevel().getServer().getPlayerList().remove(player);
            }
            helper.succeed();
        });
    }
}
