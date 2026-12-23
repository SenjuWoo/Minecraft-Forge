// Placeholder written by the Minecraft Forge toolkit (kit geomob). The asset pipeline regenerates this file
// (build_assets.py rig): do not edit it by hand once the pipeline is in use.
package @PACKAGE@.gen;

import @PACKAGE@.kit.SpringBones;
import java.util.List;

/** Bone names and spring constants of the @NAME@ rig. */
public final class @PASCAL@Rig {
    private @PASCAL@Rig() {}

    /** The bone the head look is added to; no clip keys it. */
    public static final String LOOK = "head_look";

    /** Swap groups (alternative bones in one place); the model shows one member of each. */
    public static final List<List<String>> SWAP_GROUPS = List.of();

    public static final List<SpringBones.Def> SPRINGS = List.of();

    /** Bones that carry a share of sprung bones' motion; written after the springs. */
    public static final List<SpringBones.Follow> FOLLOWS = List.of();

    /** The model's reach at rest, in blocks around the feet; 0 until the pipeline measures the model. */
    public static final float MODEL_RADIUS = 0f, MODEL_BOTTOM = 0f, MODEL_TOP = 0f;
    /** The same over every clip: the entity's culling box. */
    public static final float REACH_RADIUS = 0f, REACH_BOTTOM = 0f, REACH_TOP = 0f;
}
