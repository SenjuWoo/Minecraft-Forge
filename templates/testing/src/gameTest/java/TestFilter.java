package @PACKAGE@.testing;

import com.mojang.logging.LogUtils;
import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import net.minecraft.gametest.framework.GameTest;
import net.minecraft.gametest.framework.GameTestServer;
import net.minecraft.gametest.framework.TestFunction;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.fml.util.ObfuscationReflectionHelper;
import net.neoforged.neoforge.event.server.ServerAboutToStartEvent;
import net.neoforged.neoforge.gametest.GameTestHolder;
import net.neoforged.neoforge.gametest.GameTestHooks;
import org.objectweb.asm.Type;
import org.slf4j.Logger;

/**
 * {@code verify PROJECT --tests NAME[,NAME]}: the game-test server keeps only the named GameTests.
 *
 * <p>NeoForge 1.21.1 selects GameTests by namespace only; the server copies the registered tests before any mod event,
 * then batches them in {@code initServer} after {@link ServerAboutToStartEvent}. This trims that copy. A name is a
 * method ({@code mobStands}), a {@code @GameTestHolder} class ({@code ArenaTests}) or both ({@code ArenaTests.mobStands}),
 * case-insensitive; a test name as the server logs it works too. Without the MCFORGE_TESTS environment variable (set
 * only by a filtered verify) nothing changes.
 */
@EventBusSubscriber(modid = TestMod.MODID)
public final class TestFilter {
    private static final Logger LOGGER = LogUtils.getLogger();
    private static final Type HOLDER = Type.getType(GameTestHolder.class);

    private TestFilter() {
    }

    @SubscribeEvent
    public static void keepSelected(ServerAboutToStartEvent event) {
        String wanted = System.getenv("MCFORGE_TESTS");
        if (wanted == null || wanted.isBlank() || !(event.getServer() instanceof GameTestServer server)) {
            return;
        }
        List<String> names = Arrays.stream(wanted.split(",")).map(name -> name.trim().toLowerCase(Locale.ROOT))
                .filter(name -> !name.isEmpty()).toList();
        Set<String> selected = new HashSet<>(names);
        // Test names carry no class with @PrefixGameTestTemplate(false): resolve class tokens through the holder classes.
        ModList.get().getAllScanData().stream().flatMap(data -> data.getAnnotations().stream())
                .filter(annotation -> HOLDER.equals(annotation.annotationType()))
                .map(annotation -> annotation.clazz().getClassName()).distinct()
                .forEach(className -> addClassTests(className, names, selected));
        List<TestFunction> tests = ObfuscationReflectionHelper.getPrivateValue(GameTestServer.class, server, "testFunctions");
        int total = tests.size();
        tests.removeIf(test -> !selected.contains(test.testName().toLowerCase(Locale.ROOT)));
        LOGGER.info("MCFORGE-TESTS kept={} of={} filter={} tests={}", tests.size(), total, wanted,
                tests.stream().map(TestFunction::testName).toList());
    }

    private static void addClassTests(String className, List<String> names, Set<String> selected) {
        Class<?> holder;
        try {
            holder = Class.forName(className, false, TestFilter.class.getClassLoader());
        } catch (ClassNotFoundException error) {
            return;
        }
        String simple = holder.getSimpleName().toLowerCase(Locale.ROOT);
        for (String name : names) {
            int dot = name.indexOf('.');
            String type = dot < 0 ? name : name.substring(0, dot);
            String member = dot < 0 ? null : name.substring(dot + 1);
            if (!type.equals(simple)) {
                continue;
            }
            for (Method method : holder.getDeclaredMethods()) {
                GameTest test = method.getAnnotation(GameTest.class);
                if (test != null && (member == null || member.equals(method.getName().toLowerCase(Locale.ROOT)))) {
                    selected.add(((GameTestHooks.prefixGameTestTemplate(method) ? simple + "." : "")
                            + method.getName()).toLowerCase(Locale.ROOT));
                }
            }
        }
    }
}
