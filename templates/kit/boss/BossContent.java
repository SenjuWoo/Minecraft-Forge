package @PACKAGE@.@NAME@;

import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.sounds.SoundEvent;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.neoforge.registries.DeferredHolder;
import net.neoforged.neoforge.registries.RegisterEvent;

/**
 * Registration the @NAME@ boss adds (toolkit: kit PROJECT boss --mob @NAME@): the music sound event. Self-registering like
 * {@link @PASCAL@Content}, so the mob's registration class is never edited. The sound file is
 * assets/@MODID@/sounds/music/@NAME@.ogg, declared in sounds.json as music.@NAME@ with "stream": true.
 */
@EventBusSubscriber(modid = @PASCAL@BossContent.MOD_ID)
public final class @PASCAL@BossContent {
    public static final String MOD_ID = "@MODID@";
    public static final DeferredHolder<SoundEvent, SoundEvent> MUSIC = DeferredHolder.create(Registries.SOUND_EVENT, id("music.@NAME@"));

    private @PASCAL@BossContent() {
    }

    private static ResourceLocation id(String path) {
        return ResourceLocation.fromNamespaceAndPath(MOD_ID, path);
    }

    @SubscribeEvent
    public static void register(RegisterEvent event) {
        event.register(Registries.SOUND_EVENT, id("music.@NAME@"), () -> SoundEvent.createVariableRangeEvent(id("music.@NAME@")));
    }
}
