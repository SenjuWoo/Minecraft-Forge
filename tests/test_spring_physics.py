"""The spring solver every generated mob ships, compiled and run: SpringBones.java and BoneMath.java are the kit's own
files; Minecraft, GeckoLib and JOML are small stand-ins with the same semantics, and the clock is the test's.

Each scenario is a defect that once reached a client: peaks that grew with the frame rate, a lerped teleport that threw
the springs to 27 times their clamp, a chain that hung crooked on a diagonal tilt, a follower that drifted from its source.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import unittest

from mcforge.workbench import check_java, java_candidates
from tests.test_v100 import ROOT, Temp

STUBS = {
    "org/joml/Vector4f": "public class Vector4f { public float x, y, z, w; public Vector4f(float x, float y, float z, float w) { this.x = x; this.y = y; this.z = z; this.w = w; } }",
    "org/joml/Vector3f": """public class Vector3f {
    public float x, y, z;
    public Vector3f() {}
    public Vector3f(float x, float y, float z) { set(x, y, z); }
    public Vector3f(Vector3f v) { set(v); }
    public Vector3f set(float a, float b, float c) { x = a; y = b; z = c; return this; }
    public Vector3f set(Vector3f v) { return set(v.x, v.y, v.z); }
    public Vector3f zero() { return set(0, 0, 0); }
    public Vector3f add(Vector3f v) { return add(v.x, v.y, v.z); }
    public Vector3f add(float a, float b, float c) { return set(x + a, y + b, z + c); }
    public Vector3f mul(float s) { return set(x * s, y * s, z * s); }
    public Vector3f div(float s) { return mul(1f / s); }
    public Vector3f fma(float s, Vector3f v) { return add(s * v.x, s * v.y, s * v.z); }
    public Vector3f lerp(Vector3f v, float t) { return set(x + (v.x - x) * t, y + (v.y - y) * t, z + (v.z - z) * t); }
    public Vector3f cross(Vector3f v) { return set(y * v.z - z * v.y, z * v.x - x * v.z, x * v.y - y * v.x); }
    public float dot(Vector3f v) { return x * v.x + y * v.y + z * v.z; }
    public float lengthSquared() { return dot(this); }
    public float length() { return (float) Math.sqrt(dot(this)); }
    public Vector3f normalize() { return div(length()); }
}""",
    # m[row][column], column vectors: M * v, and translate/rotate/scale post-multiply as JOML does
    "org/joml/Matrix4f": """public class Matrix4f {
    double[][] m = new double[4][4];
    public Matrix4f() { identity(); }
    public Matrix4f identity() { for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) m[i][j] = i == j ? 1 : 0; return this; }
    public Matrix4f set(Matrix4f o) { for (int i = 0; i < 4; i++) m[i] = o.m[i].clone(); return this; }
    static double[][] times(double[][] a, double[][] b) {
        double[][] r = new double[4][4];
        for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) for (int k = 0; k < 4; k++) r[i][j] += a[i][k] * b[k][j];
        return r;
    }
    Matrix4f post(double[][] b) { m = times(m, b); return this; }
    public Matrix4f mulLocal(Matrix4f left) { m = times(left.m, m); return this; }
    public Matrix4f translate(float x, float y, float z) { return post(new double[][] {{1, 0, 0, x}, {0, 1, 0, y}, {0, 0, 1, z}, {0, 0, 0, 1}}); }
    public Matrix4f scale(float x, float y, float z) { return post(new double[][] {{x, 0, 0, 0}, {0, y, 0, 0}, {0, 0, z, 0}, {0, 0, 0, 1}}); }
    public Matrix4f rotateX(float a) { double c = Math.cos(a), s = Math.sin(a); return post(new double[][] {{1, 0, 0, 0}, {0, c, -s, 0}, {0, s, c, 0}, {0, 0, 0, 1}}); }
    public Matrix4f rotateY(float a) { double c = Math.cos(a), s = Math.sin(a); return post(new double[][] {{c, 0, s, 0}, {0, 1, 0, 0}, {-s, 0, c, 0}, {0, 0, 0, 1}}); }
    public Matrix4f rotateZ(float a) { double c = Math.cos(a), s = Math.sin(a); return post(new double[][] {{c, -s, 0, 0}, {s, c, 0, 0}, {0, 0, 1, 0}, {0, 0, 0, 1}}); }
    public Vector4f transform(Vector4f v) {
        double[] r = new double[4];
        for (int i = 0; i < 4; i++) r[i] = m[i][0] * v.x + m[i][1] * v.y + m[i][2] * v.z + m[i][3] * v.w;
        v.x = (float) r[0]; v.y = (float) r[1]; v.z = (float) r[2]; v.w = (float) r[3];
        return v;
    }
    public Matrix3f get3x3(Matrix3f out) { for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) out.m[i][j] = m[i][j]; return out; }
}""",
    "org/joml/Matrix3f": """public class Matrix3f {
    double[][] m = new double[3][3];
    double minor(int i, int j) {
        int a = (i + 1) % 3, b = (i + 2) % 3, c = (j + 1) % 3, d = (j + 2) % 3;
        return m[a][c] * m[b][d] - m[a][d] * m[b][c];
    }
    public float determinant() { return (float) (m[0][0] * minor(0, 0) + m[0][1] * minor(0, 1) + m[0][2] * minor(0, 2)); }
    public Matrix3f invert() {
        double det = determinant();
        double[][] r = new double[3][3];
        for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) r[j][i] = minor(i, j) / det;
        m = r;
        return this;
    }
    public Vector3f transform(Vector3f v) {
        return v.set((float) (m[0][0] * v.x + m[0][1] * v.y + m[0][2] * v.z), (float) (m[1][0] * v.x + m[1][1] * v.y + m[1][2] * v.z),
                (float) (m[2][0] * v.x + m[2][1] * v.y + m[2][2] * v.z));
    }
}""",
    "net/minecraft/util/Mth": """public class Mth {
    public static final float DEG_TO_RAD = (float) (Math.PI / 180);
    public static float clamp(float v, float a, float b) { return v < a ? a : Math.min(v, b); }
    public static double clamp(double v, double a, double b) { return v < a ? a : Math.min(v, b); }
    public static float wrapDegrees(float v) { return (float) wrapDegrees((double) v); }
    public static double wrapDegrees(double v) { double d = v % 360; return d >= 180 ? d - 360 : d < -180 ? d + 360 : d; }
    public static float rotLerp(float t, float a, float b) { return a + t * wrapDegrees(b - a); }
}""",
    "net/minecraft/world/phys/Vec3": "public class Vec3 { public final double x, y, z; public Vec3(double x, double y, double z) { this.x = x; this.y = y; this.z = z; } }",
    "net/minecraft/world/entity/LivingEntity": """public class LivingEntity {
    public double x, y, z, xo, yo, zo;
    public float yBodyRot = 180, yBodyRotO = 180;      // facing -z: model axes are world axes
    public int tickCount = 100, hurtTime, deathTime;
    public double getX() { return x; }
    public double getY() { return y; }
    public double getZ() { return z; }
    public boolean isInWater() { return false; }
    public net.minecraft.world.phys.Vec3 getPosition(float t) { return new net.minecraft.world.phys.Vec3(xo + (x - xo) * t, yo + (y - yo) * t, zo + (z - zo) * t); }
    public void tickTo(double a, double b, double c) { xo = x; yo = y; zo = z; x = a; y = b; z = c; tickCount++; }
}""",
    "software/bernie/geckolib/cache/object/GeoBone": """public class GeoBone {
    public static class Snapshot {
        public float getRotX() { return 0; } public float getRotY() { return 0; } public float getRotZ() { return 0; }
        public float getOffsetX() { return 0; } public float getOffsetY() { return 0; } public float getOffsetZ() { return 0; }
        public float getScaleX() { return 1; } public float getScaleY() { return 1; } public float getScaleZ() { return 1; }
    }
    final GeoBone parent; final float px, py, pz; final Snapshot rest = new Snapshot();
    float rx, ry, rz, x, y, z, sx = 1, sy = 1, sz = 1;
    boolean hidden; String name; final java.util.List<GeoBone> children = new java.util.ArrayList<>();
    public GeoBone(GeoBone parent, float px, float py, float pz) {
        this.parent = parent; this.px = px; this.py = py; this.pz = pz;
        if (parent != null) parent.children.add(this);
    }
    public GeoBone named(String name) { this.name = name; return this; }
    public String getName() { return name; }
    public java.util.List<GeoBone> getChildBones() { return children; }
    public boolean isHidden() { return hidden; }
    public void setHidden(boolean v) { hidden = v; }
    public void updateRotation(float a, float b, float c) { rx = a; ry = b; rz = c; }
    public void updatePosition(float a, float b, float c) { x = a; y = b; z = c; }
    public void updateScale(float a, float b, float c) { sx = a; sy = b; sz = c; }
    public GeoBone getParent() { return parent; }
    public Snapshot getInitialSnapshot() { return rest; }
    public float getPivotX() { return px; } public float getPivotY() { return py; } public float getPivotZ() { return pz; }
    public float getRotX() { return rx; } public float getRotY() { return ry; } public float getRotZ() { return rz; }
    public float getPosX() { return x; } public float getPosY() { return y; } public float getPosZ() { return z; }
    public float getScaleX() { return sx; } public float getScaleY() { return sy; } public float getScaleZ() { return sz; }
    public void setRotX(float v) { rx = v; } public void setRotY(float v) { ry = v; } public void setRotZ(float v) { rz = v; }
    public void setPosX(float v) { x = v; } public void setPosY(float v) { y = v; } public void setPosZ(float v) { z = v; }
    public void setScaleX(float v) { sx = v; } public void setScaleY(float v) { sy = v; } public void setScaleZ(float v) { sz = v; }
}""",
    "software/bernie/geckolib/animation/AnimationProcessor": """public class AnimationProcessor<T> {
    public final java.util.Map<String, software.bernie.geckolib.cache.object.GeoBone> bones = new java.util.HashMap<>();
    public software.bernie.geckolib.cache.object.GeoBone getBone(String name) { return bones.get(name); }
}""",
    "probe/kit/DevTrace": """public class DevTrace {
    public static final boolean ENABLED = false;
    public static String tag() { return "none"; }
    public static void log(String kind, String fields) {}
}""",
    "probe/kit/Clock": "public class Clock { public static long nanos = 1; }",
    "probe/kit/Probe": """import java.util.List;
import net.minecraft.world.entity.LivingEntity;
import org.joml.*;
import software.bernie.geckolib.animation.AnimationProcessor;
import software.bernie.geckolib.cache.object.GeoBone;

public class Probe {
    interface Path { double x(double seconds); }

    static AnimationProcessor<Object> rig(float tiltX, float tiltZ) {
        AnimationProcessor<Object> p = new AnimationProcessor<>();
        GeoBone root = new GeoBone(null, 0, 0, 0), body = new GeoBone(root, 0, 12, 0);
        body.setRotX(tiltX);
        body.setRotZ(tiltZ);
        p.bones.put("body", body);
        p.bones.put("tail_phys", new GeoBone(body, 0, 12, 3));
        p.bones.put("cover_phys", new GeoBone(body, 0, 12, 3));
        return p;
    }

    /** Play a path of the entity along x at one frame rate; returns {largest |rotation| in degrees, largest use}. */
    static double[] play(List<SpringBones.Def> defs, AnimationProcessor<Object> p, Path path, double fps, double seconds) {
        return play(defs, p, path, s -> 0, fps, seconds);
    }

    /** `sway` moves the body bone once per game tick (px): its acceleration is a spike one frame long. */
    static double[] play(List<SpringBones.Def> defs, AnimationProcessor<Object> p, Path path, Path sway, double fps, double seconds) {
        LivingEntity e = new LivingEntity();
        SpringBones.State state = new SpringBones.State();
        double most = 0, use = 0;
        int ticks = 0;
        e.x = e.xo = path.x(0);
        for (int f = 0; f / fps < seconds; f++) {
            double t = f / fps;
            for (; ticks < (int) Math.floor(t * 20 + 1e-9); ticks++) e.tickTo(path.x((ticks + 1) / 20.0), 0, 0);
            p.getBone("body").setPosX((float) sway.x(ticks / 20.0));
            Clock.nanos += (long) (1e9 / fps);
            SpringBones.apply(e, p, defs, state, (float) (t * 20 - ticks), 1f, 1f);
            GeoBone b = p.getBone("tail_phys");
            most = Math.max(most, Math.toDegrees(Math.max(Math.abs(b.getRotX()), Math.abs(b.getRotZ()))));
            use = Math.max(use, state.amplitude("tail"));
        }
        return new double[] {most, use};
    }

    public static void main(String[] args) {
        List<SpringBones.Def> tail = List.of(new SpringBones.Def("tail_phys", 110, 8, 22, 0, 0.1f, 0, -3, 0, 0.3f));
        Path glide = s -> 2 * java.lang.Math.sin(s * 2.4);
        StringBuilder out = new StringBuilder("{");
        for (int fps : new int[] {60, 144, 1000}) {
            double[] r = play(tail, rig(0, 0), glide, fps, 8);
            out.append(String.format(java.util.Locale.ROOT, "\\"glide%d\\": [%.4f, %.4f], ", fps, r[0], r[1]));
        }
        for (int fps : new int[] {250, 1000}) {
            double[] r = play(tail, rig(0, 0), s -> 0, s -> 1.5 * java.lang.Math.sin(s * 9), fps, 8);
            out.append(String.format(java.util.Locale.ROOT, "\\"sway%d\\": [%.4f, %.4f], ", fps, r[0], r[1]));
        }
        // still, then six blocks further: the client shows a teleport as three ticks of travel
        double[] jump = play(tail, rig(0, 0), s -> 6 * java.lang.Math.min(1, java.lang.Math.max(0, (s - 2) / 0.15)), 60, 5);
        out.append(String.format(java.util.Locale.ROOT, "\\"teleport\\": [%.4f, %.4f], ", jump[0], jump[1]));

        // a tail that also hangs, under a body tilted on two axes: where does the bone's own down point in the model?
        List<SpringBones.Def> hang = List.of(new SpringBones.Def("tail_phys", 110, 8, 22, 0, 0, 0, -3, 0, 1, 1, 1, -120, 120));
        AnimationProcessor<Object> tilted = rig(0.7f, -0.5f);
        play(hang, tilted, s -> 0, 60, 3);
        Matrix4f m = BoneMath.model(tilted.getBone("tail_phys"));
        Vector3f a = BoneMath.apply(m, 0, 12, 3), b = BoneMath.apply(m, 0, 11, 3);
        out.append(String.format(java.util.Locale.ROOT, "\\"hang\\": [%.5f, %.5f, %.5f], ", b.x - a.x, b.y - a.y, b.z - a.z));

        AnimationProcessor<Object> p = rig(0, 0);
        play(List.of(new SpringBones.Def("tail_phys", 110, 8, 22, 0, 0.1f, 2, -3, 0, 0.3f)), p, glide, 60, 3.3);
        SpringBones.follow(p, List.of(new SpringBones.Follow("cover_phys", "tail_phys", "tail_phys", 0.5f)));
        GeoBone source = p.getBone("tail_phys"), cover = p.getBone("cover_phys");
        out.append(String.format(java.util.Locale.ROOT, "\\"follow\\": [%.6f, %.6f, %.6f, %.6f]}", source.getRotZ(), cover.getRotZ(),
                source.getScaleY() - 1, cover.getScaleY() - 1));
        System.out.println(out);
    }
}""",
}


def jdk() -> Path | None:
    """Any JDK that knows records (16 or newer)."""
    for home in java_candidates():
        info = check_java(home)
        if info["jdk"] and (info["major"] or 0) >= 16 and info.get("exit_code") == 0:
            return home
    return None


JDK = jdk()


def compile_templates(case: Temp, stubs: dict[str, str], templates: dict[str, str]) -> Path:
    """Compile stand-ins (path -> body without its package line) with shipped templates (path -> file under templates/).

    The mob is `probe:sentinel` in package `probe`; the spring solver reads the test's clock."""
    source, classes = case.root / "src", case.root / "classes"
    for name, body in stubs.items():
        path = source / (name + ".java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"package {name.rsplit('/', 1)[0].replace('/', '.')};\n" + body, encoding="utf-8")
    for name, template in templates.items():
        text = (ROOT / "templates" / template).read_text(encoding="utf-8")
        for key, value in (("@PACKAGE@", "probe"), ("@NAME@", "sentinel"), ("@PASCAL@", "Sentinel"), ("@MODID@", "probe")):
            text = text.replace(key, value)
        if name.endswith("SpringBones"):
            text, clocks = re.subn(r"System\.nanoTime\(\)", "Clock.nanos", text)
            case.assertEqual(clocks, 1)
        path = source / (name + ".java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    built = subprocess.run([str(JDK / "bin/javac"), "-encoding", "UTF-8", "-d", str(classes), *map(str, source.rglob("*.java"))],
                           capture_output=True, text=True)
    case.assertEqual(built.returncode, 0, built.stderr[-3000:])
    return classes


def run_java(case: Temp, classes: Path, main: str, *flags: str) -> str:
    ran = subprocess.run([str(JDK / "bin/java"), "-Xshare:auto", *flags, "-cp", str(classes), main], capture_output=True, text=True,
                         cwd=case.root)
    case.assertEqual(ran.returncode, 0, ran.stderr[-3000:])
    return ran.stdout


SOLVER = {f"probe/kit/{name}": f"kit/common/{name}.java" for name in ("SpringBones", "BoneMath")}


@unittest.skipUnless(JDK, "no JDK 16 or newer to compile the kit's solver with")
class SpringPhysics(Temp):
    def test_the_shipped_solver_moves_as_the_guide_says(self):
        facts = json.loads(run_java(self, compile_templates(self, STUBS, SOLVER), "probe.kit.Probe"))

        slow, usual, fast = (facts[f"glide{fps}"][0] for fps in (60, 144, 1000))
        self.assertGreater(slow, 2.0, "the tail does not swing at all")
        self.assertLess(slow, 22.0, "the rotation passed its clamp")
        self.assertLess(max(slow, usual, fast) / min(slow, usual, fast), 1.1, f"peaks depend on the frame rate: {facts}")
        self.assertLess(facts["sway1000"][0] / facts["sway250"][0], 1.5, f"one-frame spikes count several times over: {facts}")
        self.assertLess(facts["teleport"][1], 1.0, "a teleport threw the spring past its clamp")
        for got, want in zip(facts["hang"], (0.0, -1.0, 0.0)):
            self.assertAlmostEqual(got, want, places=2, msg=f"the hanging part does not point at world down: {facts['hang']}")
        rotation, copied, stretch, half = facts["follow"]
        self.assertGreater(min(abs(rotation), abs(stretch)), 1e-3)
        self.assertAlmostEqual(copied, rotation / 2, places=5)
        self.assertAlmostEqual(half, stretch / 2, places=5)


if __name__ == "__main__":
    unittest.main()
