package @PACKAGE@.kit;

import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.blaze3d.vertex.VertexConsumer;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;
import net.minecraft.core.Direction;
import net.minecraft.world.phys.Vec3;
import org.joml.Matrix3f;
import org.joml.Matrix4f;
import org.joml.Vector3f;
import software.bernie.geckolib.cache.object.BakedGeoModel;
import software.bernie.geckolib.cache.object.GeoBone;
import software.bernie.geckolib.cache.object.GeoCube;
import software.bernie.geckolib.cache.object.GeoQuad;
import software.bernie.geckolib.cache.object.GeoVertex;
import software.bernie.geckolib.loading.json.raw.Bone;
import software.bernie.geckolib.loading.json.raw.ModelProperties;
import software.bernie.geckolib.loading.json.raw.PolyMesh;
import software.bernie.geckolib.loading.object.BakedModelFactory;
import software.bernie.geckolib.loading.object.BoneStructure;
import software.bernie.geckolib.loading.object.GeometryTree;

/**
 * Real meshes in GeckoLib models (toolkit: kit PROJECT mesh). GeckoLib 4.9.3 reads a bone's {@code poly_mesh} and its own
 * baker drops it. {@link #register} puts a baker in front of it for this mod's models: every {@code poly_mesh} becomes one
 * extra {@link GeoCube} at the end of its bone's list, holding any number of quads with any four corners. Bones, clips,
 * springs, hidden bones, layers and glow passes treat it like a cube.
 *
 * <p>Two calls: {@code MeshModels.register(MOD_ID)} on the client before the first resource load (the kit's client class does
 * it), and {@link #render} first thing in the renderer's {@code renderCube}. Without the second one a mesh is still drawn,
 * with one normal per quad (faceted light) instead of its own vertex normals.
 *
 * <p>Layout, written by the asset pipeline: {@code positions}, {@code normals} and {@code uvs} are flat number lists (GeckoLib
 * reads each entry as a number and fails on the nested rows of a Bedrock file), x mirrored like cube origins; {@code polys}
 * are quads of four {@code [position, normal, uv]} index triples, counter-clockwise from outside; UVs are texels from the top
 * left corner unless {@code normalized_uvs} is true.
 */
public final class MeshModels implements BakedModelFactory {
    /** Marks a mesh by identity, so the check in {@link #render} costs nothing on ordinary cubes. */
    private static final Vec3 MESH = new Vec3(0, 0, 0);
    /** Floats per corner: position, normal, u, v. */
    private static final int STRIDE = 8;
    private static final Map<GeoQuad[], float[]> CORNERS = Collections.synchronizedMap(new WeakHashMap<>());

    private final BakedModelFactory base;

    private MeshModels(BakedModelFactory base) {
        this.base = base;
    }

    /** Bake this namespace's models with meshes. Safe to call once per mob. */
    public static synchronized void register(String namespace) {
        BakedModelFactory current = BakedModelFactory.getForNamespace(namespace);
        if (!(current instanceof MeshModels)) {
            BakedModelFactory.register(namespace, new MeshModels(current));
        }
    }

    /** Draws a mesh with its vertex normals; false for an ordinary cube, which the caller then draws itself. */
    public static boolean render(PoseStack poseStack, GeoCube cube, VertexConsumer buffer, int packedLight, int packedOverlay, int colour) {
        if (cube.pivot() != MESH) {
            return false;
        }
        float[] data = CORNERS.get(cube.quads());
        if (data == null) {
            return false;
        }
        Matrix4f pose = poseStack.last().pose();
        Matrix3f normals = poseStack.last().normal();
        Vector3f point = new Vector3f();
        Vector3f normal = new Vector3f();
        for (int i = 0; i < data.length; i += STRIDE) {
            pose.transformPosition(data[i], data[i + 1], data[i + 2], point);
            normals.transform(data[i + 3], data[i + 4], data[i + 5], normal).normalize();
            buffer.addVertex(point.x, point.y, point.z, colour, data[i + 6], data[i + 7], packedOverlay, packedLight,
                    normal.x, normal.y, normal.z);
        }
        return true;
    }

    @Override
    public BakedGeoModel constructGeoModel(GeometryTree tree) {
        BakedGeoModel model = base.constructGeoModel(tree);
        Map<String, GeoBone> bones = new HashMap<>();
        collect(model.topLevelBones(), bones);
        for (BoneStructure bone : tree.topLevelBones().values()) {
            addMeshes(bone, bones, tree.properties());
        }
        return model;
    }

    @Override
    public GeoBone constructBone(BoneStructure bone, ModelProperties properties, GeoBone parent) {
        return base.constructBone(bone, properties, parent);
    }

    @Override
    public GeoCube constructCube(software.bernie.geckolib.loading.json.raw.Cube cube, ModelProperties properties, GeoBone bone) {
        return base.constructCube(cube, properties, bone);
    }

    private static void collect(List<GeoBone> from, Map<String, GeoBone> into) {
        for (GeoBone bone : from) {
            into.put(bone.getName(), bone);
            collect(bone.getChildBones(), into);
        }
    }

    private static void addMeshes(BoneStructure structure, Map<String, GeoBone> bones, ModelProperties properties) {
        Bone raw = structure.self();
        GeoBone bone = bones.get(raw.name());
        if (raw.polyMesh() != null && bone != null) {
            GeoCube mesh = bake(raw.name(), raw.polyMesh(), properties);
            if (mesh != null) {
                bone.getCubes().add(mesh);
            }
        }
        for (BoneStructure child : structure.children().values()) {
            addMeshes(child, bones, properties);
        }
    }

    private static GeoCube bake(String bone, PolyMesh mesh, ModelProperties properties) {
        double[] positions = mesh.positions();
        double[] normals = mesh.normals();
        double[] uvs = mesh.uvs();
        double[][][] polys = mesh.polysUnion() == null ? new double[0][][] : mesh.polysUnion().union();
        if (positions == null || normals == null || uvs == null || polys.length == 0) {
            return null;
        }
        boolean normalized = Boolean.TRUE.equals(mesh.normalizedUVs());
        double width = normalized ? 1 : properties.textureWidth();
        double height = normalized ? 1 : properties.textureHeight();
        GeoQuad[] quads = new GeoQuad[polys.length];
        float[] data = new float[polys.length * 4 * STRIDE];
        int at = 0;
        for (int q = 0; q < polys.length; q++) {
            if (polys[q].length != 4) {
                throw new IllegalArgumentException("poly_mesh of bone " + bone + ": polygon " + q + " has " + polys[q].length
                        + " corners; write quads (a triangle repeats its last corner)");
            }
            GeoVertex[] corners = new GeoVertex[4];
            Vector3f mean = new Vector3f();
            for (int c = 0; c < 4; c++) {
                int p = (int) polys[q][c][0] * 3;
                int n = (int) polys[q][c][1] * 3;
                int t = (int) polys[q][c][2] * 2;
                Vector3f point = new Vector3f((float) (-positions[p] / 16), (float) (positions[p + 1] / 16), (float) (positions[p + 2] / 16));
                Vector3f normal = new Vector3f((float) -normals[n], (float) normals[n + 1], (float) normals[n + 2]);
                float u = (float) (uvs[t] / width);
                float v = (float) (uvs[t + 1] / height);
                corners[c] = new GeoVertex(point, u, v);
                mean.add(normal);
                float[] row = {point.x, point.y, point.z, normal.x, normal.y, normal.z, u, v};
                System.arraycopy(row, 0, data, at, STRIDE);
                at += STRIDE;
            }
            if (mean.lengthSquared() < 1e-8f) {
                mean.set(0, 1, 0);
            }
            mean.normalize();
            quads[q] = new GeoQuad(corners, mean, Direction.getNearest(mean.x, mean.y, mean.z));
        }
        CORNERS.put(quads, data);
        return new GeoCube(quads, MESH, Vec3.ZERO, new Vec3(1, 1, 1), 0, false);
    }
}
