package @PACKAGE@.@NAME@.client;

import @PACKAGE@.@NAME@.@PASCAL@Entity;
import @PACKAGE@.gen.@PASCAL@Rig;
import @PACKAGE@.kit.SpringBones;
import java.util.List;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.util.Mth;
import software.bernie.geckolib.animation.AnimationProcessor;
import software.bernie.geckolib.animation.AnimationState;
import software.bernie.geckolib.cache.object.GeoBone;
import software.bernie.geckolib.constant.DataTickets;
import software.bernie.geckolib.model.GeoModel;
import software.bernie.geckolib.model.data.EntityModelData;

/**
 * Model glue (toolkit: kit PROJECT geomob @NAME@). Yours to edit.
 *
 * <p>{@code setCustomAnimations} runs after the keyframes each frame and drives the procedural bones no clip keys:
 * head look, swap groups and springs. Bone rotations are radians; write them absolutely from the rest snapshot.
 *
 * <p>Swap groups (eyes open / closed, hand poses, held props) are alternative bones in one place: every variant is
 * in the geometry, so the model must hide all but one each frame or they draw on top of each other (closed eyelids
 * through open eyes). {@link #variant} picks the shown member; the first is the default.
 */
public class @PASCAL@Model extends GeoModel<@PASCAL@Entity> {
    public static final ResourceLocation GEO = ResourceLocation.fromNamespaceAndPath("@MODID@", "geo/entity/@NAME@.geo.json");
    public static final ResourceLocation TEXTURE = ResourceLocation.fromNamespaceAndPath("@MODID@", "textures/entity/@NAME@.png");
    public static final ResourceLocation ANIMATIONS = ResourceLocation.fromNamespaceAndPath("@MODID@", "animations/entity/@NAME@.animation.json");
    /** Development hook: -Dmcforge.uvtest=true swaps in the pipeline's UV test texture for orientation screenshots. */
    private static final ResourceLocation UV_TEST = ResourceLocation.fromNamespaceAndPath("@MODID@", "textures/entity/@NAME@_uvtest.png");

    @Override
    public ResourceLocation getModelResource(@PASCAL@Entity animatable) {
        return GEO;
    }

    @Override
    public ResourceLocation getTextureResource(@PASCAL@Entity animatable) {
        return Boolean.getBoolean("mcforge.uvtest") ? UV_TEST : TEXTURE;
    }

    @Override
    public ResourceLocation getAnimationResource(@PASCAL@Entity animatable) {
        return ANIMATIONS;
    }

    @Override
    public void setCustomAnimations(@PASCAL@Entity entity, long instanceId, AnimationState<@PASCAL@Entity> state) {
        super.setCustomAnimations(entity, instanceId, state);
        AnimationProcessor<@PASCAL@Entity> processor = getAnimationProcessor();
        GeoBone look = processor.getBone(@PASCAL@Rig.LOOK);
        EntityModelData data = state.getData(DataTickets.ENTITY_MODEL_DATA);
        if (look != null && data != null && !entity.isDeadOrDying()) {
            // EntityModelData already carries the sign GeckoLib needs: add it to the rest rotation
            look.setRotX(look.getInitialSnapshot().getRotX() + Mth.clamp(data.headPitch(), -40f, 40f) * Mth.DEG_TO_RAD);
            look.setRotY(look.getInitialSnapshot().getRotY() + Mth.clamp(data.netHeadYaw(), -70f, 70f) * Mth.DEG_TO_RAD);
        }
        for (List<String> group : @PASCAL@Rig.SWAP_GROUPS) {
            int shown = variant(entity, group);
            for (int i = 0; i < group.size(); i++) {
                GeoBone bone = processor.getBone(group.get(i));
                if (bone != null) {
                    bone.setHidden(i != shown);
                }
            }
        }
        if (!(entity.clientState instanceof SpringBones.State)) {
            entity.clientState = new SpringBones.State();
        }
        SpringBones.apply(entity, processor, @PASCAL@Rig.SPRINGS, (SpringBones.State) entity.clientState, state.getPartialTick(),
                @PASCAL@Renderer.SCALE, 1f);
        SpringBones.follow(processor, @PASCAL@Rig.FOLLOWS);
    }

    /**
     * Which member of a swap group to show this frame (index into the group). Drive it from synced entity state,
     * never a client-only timer the server cannot see when timing matters. A blink, for example:
     * {@code return group == @PASCAL@Rig.SWAP_EYES && entity.tickCount % 90 < 3 ? 1 : 0;}
     */
    protected int variant(@PASCAL@Entity entity, List<String> group) {
        return 0;
    }
}
