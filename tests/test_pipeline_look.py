"""Asset pipeline look: oriented parts (lib/voxel.py Frame) and the painter's detail helpers.

The rotation convention is proven against the toolkit's own readers of GeckoLib geometry (mcforge.geckopose, used by
the preview, and mcforge.modelcheck); old-style parts must keep building byte-identical output (tests/pipeline_golden.py
holds the 1.8.0 example and the hashes of what it built)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

from mcforge import geckopose, modelcheck, pipeline, preview
from mcforge.scaffold import init_project
from tests import pipeline_fixture
from tests.test_v100 import ROOT

HAVE_NUMPY = importlib.util.find_spec("numpy") is not None and importlib.util.find_spec("PIL") is not None
TEMPLATE = ROOT / "templates/pipeline"
FIXTURE = ROOT / "tests/fixtures/pipeline/wisp"


def load_template(name):
    """A pipeline lib module that has no lib imports (voxel, sdf), loaded on its own."""
    spec = importlib.util.spec_from_file_location(f"pipeline_look_{name}", TEMPLATE / "lib" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed for the pipeline templates")
class Frames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.V = load_template("voxel")
        cls.S = load_template("sdf")

    def test_along_turns_the_chosen_axis_onto_the_segment_and_local_inverts_it(self):
        import numpy as np
        a, b = (-2.5, 11.2, 0.4), (-1.0, 6.0, -1.5)
        f = self.V.Frame.along(a, b, "-y")
        tip = np.array(f.local(b))
        self.assertTrue(np.allclose(tip[[0, 2]], [a[0], a[2]], atol=1e-3))           # straight down from a in local space
        self.assertAlmostEqual(float(np.linalg.norm(tip - a)), float(np.linalg.norm(np.subtract(b, a))), places=3)
        self.assertTrue(np.allclose(f.to_world(tip), b, atol=2e-3))
        self.assertTrue(np.allclose(f.to_local(f.to_world([[1.0, 2.0, 3.0]])), [[1.0, 2.0, 3.0]], atol=1e-9))
        self.assertEqual(self.V.Frame.along(a, (a[0], 0.0, a[2]), "-y").rotation, (0.0, 0.0, 0.0))
        with self.assertRaisesRegex(ValueError, "axis"):
            self.V.Frame.along(a, b, "up")

    def test_mirror_gives_the_x_negated_corners(self):
        import numpy as np
        f = self.V.Frame((-3.0, 20.0, 1.0), (12.0, -25.0, 40.0))
        lo, hi = (-4.0, 17.0, 0.0), (-2.0, 21.0, 2.0)
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        mirrored = f.mirror().to_world(corners * [-1, 1, 1])
        self.assertEqual(f.mirror().rotation, (12.0, 25.0, -40.0))
        self.assertTrue(np.allclose(mirrored, f.to_world(corners) * [-1, 1, 1], atol=1e-9))

    def test_oriented_capsule_needs_far_fewer_cubes_than_world_aligned(self):
        a, b = (0.0, 0.0, 0.0), (5.0, 9.0, 4.0)
        world = self.S.capsule(a, b, 1.6, 1.1)
        f = self.V.Frame.along(a, b, "+y")
        local = self.S.capsule(a, f.local(b), 1.6, 1.1)
        aligned, _, _ = self.V.voxel_blob(self.V.Placer(), "limb", world, 0.5, "root", 2)
        oriented, clashes, _ = self.V.voxel_blob(self.V.Placer(), "limb", local, 0.5, "root", 2, frame=f)
        self.assertEqual(clashes, 0)
        self.assertTrue(all(c.frame == f for c in oriented))
        self.assertGreaterEqual(len(aligned), 2.5 * len(oriented), (len(aligned), len(oriented)))

    def test_rotated_box_face_points_and_normals_are_model_space(self):
        import numpy as np
        f = self.V.Frame((1.0, 2.0, -1.0), (0.0, 0.0, 30.0))
        cube = self.V.Cube("plate", "plate", "root", (0.0, 0.0, -2.0), (2.0, 4.0, 0.0), list(self.V.FACES), 2, frame=f)
        P = self.V.face_points(cube, "east", 4, 8)
        n = self.V.face_normal(cube, "east")
        self.assertTrue(np.allclose(n, [np.cos(np.radians(30)), np.sin(np.radians(30)), 0.0]))
        self.assertTrue(np.allclose((P - f.to_world([2.0, 0.0, -2.0])) @ n, 0.0, atol=1e-9))   # on the turned east plane
        local = f.to_local(P)
        self.assertTrue(np.allclose(local[..., 0], 2.0))
        self.assertTrue(((local[..., 1] > 0) & (local[..., 1] < 4) & (local[..., 2] > -2) & (local[..., 2] < 0)).all())
        plain = self.V.Cube("plate", "plate", "root", (0.0, 0.0, -2.0), (2.0, 4.0, 0.0), list(self.V.FACES), 2)
        self.assertTrue(np.allclose(self.V.face_points(plain, "east", 4, 8), local))

    def test_quarter_turns_are_emitted_axis_aligned(self):
        f = self.V.Frame((0.0, 0.0, 0.0), (0.0, 90.0, 0.0))
        cubes, _ = self.V.box_part(self.V.Placer(), "slab", (0.0, 0.0, 0.0), (4.0, 1.0, 2.0), "root", 2,
                                   faces=["north", "south", "east", "west", "up"], frame=f)
        self.assertIsNone(cubes[0].frame)
        self.assertEqual((cubes[0].lo, cubes[0].hi), ((0.0, 0.0, -4.0), (2.0, 1.0, 0.0)))
        # Ry(90) turns local east (+x) to -z (north) and local south (+z) to +x (east); the hidden bottom stays hidden
        self.assertEqual(cubes[0].faces, ["north", "south", "east", "west", "up"])

    def test_cross_frame_coplanar_faces_are_clashes_model_check_cannot_see(self):
        V = self.V
        placer = V.Placer()
        V.box_part(placer, "block", (0.0, 0.0, 0.0), (4.0, 4.0, 4.0), "root", 2)
        # a rotation about x keeps the east face world-aligned: flush with the block's east face, so it z-fights
        _, clashes = V.box_part(placer, "fin", (2.0, 1.0, 1.0), (4.0, 3.0, 3.0), "root", 2, frame=V.Frame((3.0, 2.0, 2.0), (30.0, 0.0, 0.0)))
        self.assertGreater(clashes, 0)
        self.assertGreater(placer.last_framed, 0)
        # the same pair placed the other way round: the axis-aligned block meets the framed face already placed
        reverse = V.Placer()
        V.box_part(reverse, "fin", (2.0, 1.0, 1.0), (4.0, 3.0, 3.0), "root", 2, frame=V.Frame((3.0, 2.0, 2.0), (30.0, 0.0, 0.0)))
        self.assertGreater(V.box_part(reverse, "block", (0.0, 0.0, 0.0), (4.0, 4.0, 4.0), "root", 2)[1], 0)
        self.assertGreater(reverse.last_framed, 0)
        # about y the east face turns away and the up/down faces stay at other heights: no clash
        _, none = V.box_part(V.Placer(), "fin", (2.0, 1.0, 1.0), (4.0, 3.0, 3.0), "root", 2, frame=V.Frame((3.0, 2.0, 2.0), (0.0, 30.0, 0.0)))
        clean = V.Placer()
        V.box_part(clean, "block", (0.0, 0.0, 0.0), (4.0, 4.0, 4.0), "root", 2)
        self.assertEqual(V.box_part(clean, "fin", (2.0, 1.0, 1.0), (4.0, 3.0, 3.0), "root", 2,
                                    frame=V.Frame((3.0, 2.0, 2.0), (0.0, 30.0, 0.0)))[1], 0)
        self.assertEqual(none, 0)
        # two parts sharing one frame are compared like axis-aligned ones
        same = V.Placer()
        g = V.Frame((0.0, 0.0, 0.0), (10.0, 20.0, 30.0))
        V.box_part(same, "a", (0.0, 0.0, 0.0), (2.0, 2.0, 2.0), "root", 2, frame=g)
        self.assertGreater(V.box_part(same, "b", (0.5, 0.5, 0.0), (1.5, 1.5, 3.0), "root", 2, frame=g)[1], 0)   # shared north plane
        # a framed blob searches sub-pixel offsets until its faces clear the axis-aligned block
        blob = V.Placer()
        V.box_part(blob, "block", (0.0, 0.0, 0.0), (4.0, 4.0, 4.0), "root", 2)
        shape = self.S.box((2.0, 1.0, 1.0), (4.0, 3.0, 3.0))
        _, clashes, off = V.voxel_blob(blob, "fin", shape, 1.0, "root", 2, frame=V.Frame((3.0, 2.0, 2.0), (30.0, 0.0, 0.0)))
        self.assertEqual(clashes, 0)
        self.assertGreater(off, 0)

    def test_transformed_shape_is_the_local_shape_where_geckolib_draws_it(self):
        import numpy as np
        f = self.V.Frame((0.0, 0.0, 0.0), (0.0, 0.0, 90.0))
        rod = self.S.box((-0.5, 0.0, -0.5), (0.5, 6.0, 0.5))
        world = self.S.transformed(rod, f)
        self.assertLess(float(world(np.array(-3.0), np.array(0.0), np.array(0.0))), 0)    # +y turned to -x
        self.assertGreater(float(world(np.array(0.0), np.array(3.0), np.array(0.0))), 0)
        self.assertTrue(np.allclose(world.bounds, ((-6.0, -0.5, -0.5), (0.0, 0.5, 0.5)), atol=1e-9))


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class PipelineLook(unittest.TestCase):
    """Runs a scaffolded pipeline (mob "critter", the name the golden hashes were made with)."""

    @classmethod
    def setUpClass(cls):
        scratch = ROOT / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=scratch)
        root = Path(cls.temp.name)
        (root / "mod").mkdir()
        cls.project = root / "mod" / "source"
        init_project(cls.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        cls.pipe = Path(pipeline_fixture.add_pipeline(cls.project, "critter", example="wisp")["pipeline"])
        cls.env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT), MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))
        cls.assets = cls.project / "src/main/resources/assets/probe"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def build(self, *args):
        done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), *args], capture_output=True, text=True,
                              env=self.env, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        return done.stdout

    def snippet(self, code: str):
        """Run code inside the pipeline (lib and mob importable); its last stdout line is JSON."""
        script = self.pipe / "_probe.py"
        script.write_text("import sys, json\nsys.path.insert(0, %r)\n" % str(self.pipe) + textwrap.dedent(code), encoding="utf-8")
        done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=self.env, timeout=600, cwd=self.pipe)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def restore_example(self):
        for name in ("model.py", "paint.py", "rig.py"):
            (self.pipe / "mob" / name).write_bytes((FIXTURE / name).read_bytes())
        (self.pipe / "palette.json").write_bytes((FIXTURE / "palette.json").read_bytes())

    def test_1_old_style_parts_build_byte_identical_output(self):
        from tests import pipeline_golden as G
        from PIL import Image
        import numpy as np
        try:
            for name, text in (("model.py", G.MODEL), ("paint.py", G.PAINT), ("rig.py", G.RIG)):
                (self.pipe / "mob" / name).write_text(text, encoding="utf-8", newline="\n")
            (self.pipe / "palette.json").write_text(G.PALETTE, encoding="utf-8", newline="\n")
            self.build("rig")
            self.build("model")
            self.build("texture")
            sha = lambda data: hashlib.sha256(data).hexdigest()
            rgba = lambda path: sha(np.asarray(Image.open(path).convert("RGBA")).tobytes())
            got = {"geo": sha((self.assets / "geo/entity/critter.geo.json").read_bytes()),
                   "faces": sha((self.pipe / "build/critter_faces.json").read_bytes()),
                   "texture_rgba": rgba(self.assets / "textures/entity/critter.png"),
                   "glowmask_rgba": rgba(self.assets / "textures/entity/critter_glowmask.png")}
            self.assertEqual(got, G.HASHES)
        finally:
            self.restore_example()

    def test_2_rotation_convention_matches_the_preview_and_model_check(self):
        out = self.snippet("""
            import numpy as np
            from lib import modeltools, render
            from lib.voxel import Cube, FACES, Frame
            f = Frame((2.5, 7.0, -1.5), (23.0, -41.0, 67.0))
            cube = Cube("fin", "fin", "b", (1.0, 4.0, -3.0), (4.0, 9.5, -0.5), list(FACES), 2, frame=f)
            cube.uv = {face: (0, 0, 2, 2) for face in FACES}
            geo = {"format_version": "1.12.0", "minecraft:geometry": [{"description": {"identifier": "geometry.t",
                   "texture_width": 16, "texture_height": 16}, "bones": [{"name": "b", "pivot": [-3.0, 5.0, 1.0],
                   "cubes": [modeltools._cube_json(cube)]}]}]}
            open("_frame.geo.json", "w").write(json.dumps(geo))
            lo, hi = cube.lo, cube.hi
            corners = f.to_world([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
            m = render.Model("_frame.geo.json")
            C = m.bones["b"]["cube_mats"][0]
            ours_render = [(C @ np.array([x, y, z, 1.0]))[:3].tolist() for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
            print(json.dumps({"corners": corners.tolist(), "render": ours_render, "json": geo["minecraft:geometry"][0]["bones"][0]["cubes"][0]}))
        """)
        geo_path = self.pipe / "_frame.geo.json"
        cube_json = out["json"]
        self.assertEqual((cube_json["pivot"], cube_json["rotation"]), ([-2.5, 7.0, -1.5], [-23.0, 41.0, 67.0]))
        # the preview: geckopose loads the geometry and geo_boxes turns each box with matrix + offset
        geometry = geckopose.load_geometry(geo_path)
        boxes = preview.geo_boxes(geometry, [[0, 0, 0, 255] * 16] * 16, (16, 16), geckopose.bone_matrices(geometry))
        box = boxes[0]
        theirs = []
        for x in (box["min"][0], box["max"][0]):
            for y in (box["min"][1], box["max"][1]):
                for z in (box["min"][2], box["max"][2]):
                    w = preview._apply(box["matrix"], (x, y, z))
                    theirs.append([w[i] + box["offset"][i] for i in range(3)])
        for mine, preview_corner, render_corner in zip(out["corners"], theirs, out["render"]):
            for a, b, c in zip(mine, preview_corner, render_corner):
                self.assertAlmostEqual(a, b, places=6)
                self.assertAlmostEqual(a, c, places=6)
        # model-check reads the same frame back (Blockbench values) and keeps the cube in its own rotation frame
        boxes = modelcheck.load_boxes(geo_path)[1]
        self.assertEqual(boxes[0]["frame"], (((2.5, 7.0, -1.5), (23.0, -41.0, 67.0)),))
        self.assertEqual(modelcheck.check_model(geo_path)["z_fighting"], [])

    def test_3_example_uses_frames_builds_validates_and_stays_clean(self):
        self.restore_example()
        self.build("rig")
        out = self.build("model", "--validate")
        self.assertIn("z_fighting=0", out)
        geo = self.assets / "geo/entity/critter.geo.json"
        self.assertEqual(modelcheck.check_model(geo)["z_fighting"], [])
        cubes = [c for b in json.loads(geo.read_text(encoding="utf-8"))["minecraft:geometry"][0]["bones"] for c in b.get("cubes", [])]
        rotated = [c for c in cubes if c.get("rotation")]
        self.assertLess(len(cubes), 168)                     # the 1.8.0 example: 168 cubes for the same creature
        self.assertGreater(len(rotated), 20)
        report = json.loads((self.pipe / "build/critter_report.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(r.get("frame_clashes", 0) for r in report), 0)
        self.assertIn("texture validate: 0 error(s)", self.build("texture", "--validate"))
        # painter contexts of oriented parts: model-space P on the turned faces, normals turned with them
        result = self.snippet("""
            import numpy as np
            from lib import painter, modeltools
            from lib.voxel import face_points, face_normal
            fj, ctxs = painter.contexts()
            again = painter.contexts()
            checked = boxes = 0
            for c, ctx, (u, v, w, h) in ctxs:
                if ctx.cube.frame is None:
                    continue
                checked += 1
                assert np.allclose(ctx.P, face_points(ctx.cube, ctx.face, w, h))
                local = ctx.cube.frame.to_local(ctx.P)
                lo, hi = np.array(ctx.cube.lo), np.array(ctx.cube.hi)
                assert ((local >= lo - 1e-6) & (local <= hi + 1e-6)).all(), c["name"]
                n = face_normal(ctx.cube, ctx.face)
                if ctx.part.kind == "box":
                    boxes += 1
                    assert np.allclose(ctx.N, n, atol=1e-6)
                else:
                    assert (ctx.N @ n > -0.25).all(), c["name"]
            print(json.dumps({"checked": checked, "boxes": boxes, "cached": again is painter.contexts() and again[1] is ctxs}))
        """)
        self.assertGreater(result["checked"], 40)
        self.assertGreater(result["boxes"], 0)
        self.assertTrue(result["cached"])
        # the look-dev renderer and preview draw the rotated cubes
        self.build("sheets")
        self.assertTrue((self.pipe.parent / "media/look/sheet.png").is_file())

    def test_4_paint_bones_ramps_and_layers(self):
        self.restore_example()
        self.build("rig")
        self.build("model")
        out = self.snippet("""
            import numpy as np
            from lib import painter
            fj, ctxs = painter.contexts()
            base, glow, _ = painter.paint()
            again, _, _ = painter.paint()
            head_rects = [(u, v, w, h) for c, ctx, (u, v, w, h) in ctxs if c["bone"] == "head"]
            only, _, _ = painter.paint(bones={"head"})
            inside = np.zeros(base.shape[:2], bool)
            for u, v, w, h in head_rects:
                inside[v:v + h, u:u + w] = True
            plate = {tuple(int(x) for x in col) for col in ctxs[0][1].ramps["plate"]}
            other = np.array([[10, 20, 30], [40, 50, 60], [70, 80, 90]], np.float32)
            toned, _, _ = painter.paint(ramps={"plate": other})
            changed = (toned != base).any(-1)
            was_plate = np.array([[tuple(int(x) for x in base[i, j, :3]) in plate and base[i, j, 3] > 0 for j in range(base.shape[1])]
                                  for i in range(base.shape[0])])
            layer = painter.paint_layer("", lambda c, ctx: np.full(ctx.P.shape[:2] + (4,), 200, np.uint8) if c["mat"] == "plate" else None)
            plate_rects = np.zeros(base.shape[:2], bool)
            for c, ctx, (u, v, w, h) in ctxs:
                if c["mat"] == "plate":
                    plate_rects[v:v + h, u:u + w] = True
            print(json.dumps({
                "same": bool((base == again).all()),
                "outside_clear": bool((only[~inside][:, 3] == 0).all()),
                "inside_same": bool((only[inside] == base[inside]).all()),
                "changed_is_plate": bool((changed == was_plate).all()), "changed": int(changed.sum()),
                "layer_rects": bool(((layer[..., 3] > 0) == plate_rects).all()), "layer": int((layer[..., 3] > 0).sum())}))
        """)
        self.assertTrue(out["same"])
        self.assertTrue(out["outside_clear"])
        self.assertTrue(out["inside_same"])
        self.assertTrue(out["changed_is_plate"])
        self.assertGreater(out["changed"], 100)
        self.assertTrue(out["layer_rects"])
        self.assertGreater(out["layer"], 100)

    def test_5_paint_helpers_are_deterministic_palette_steps(self):
        out = self.snippet("""
            import numpy as np
            from lib import painter, sdf
            from lib.modeltools import Part
            from lib.voxel import Cube, FACES, face_points
            ramps = {"plate": np.array([[10, 10, 10], [100, 100, 100], [200, 200, 200]], np.float32)}
            part = Part("plate", "root", "box", "plate", lo=(-2.0, 0.0, -1.0), hi=(2.0, 2.0, 1.0), tpp=2)
            cube = Cube("plate", "plate", "root", part.lo, part.hi, list(FACES), 2, "plate", {f: (0, 0, 1, 1) for f in FACES})
            def ctx_for(face, w, h):
                P = face_points(cube, face, w, h)
                N = np.broadcast_to(np.array({"north": (0, 0, -1), "south": (0, 0, 1)}[face], np.float32), P.shape).copy()
                return painter.Ctx(part, cube, face, P, N, np.ones((h, w), np.float32), np.full((h, w), 0.5, np.float32), ramps)
            north = ctx_for("north", 8, 4)
            res = {}
            # stamp: an asymmetric glyph; on the north face column 0 of the bitmap is at +X, the face's texel column 2
            masks = north.stamp(["X..Y", ".X.."], center=(0.0, 1.0, -1.0), normal=(0, 0, -1), size=0.5)
            res["stamp"] = {k: np.argwhere(m).tolist() for k, m in masks.items()}
            by_axis = north.stamp(["X..Y", ".X.."], center=(0.0, 1.0, -1.0), normal="-z", size=0.5)
            res["stamp_axis"] = all((by_axis[k] == masks[k]).all() for k in masks)
            res["stamp_back"] = {k: int(m.sum()) for k, m in ctx_for("south", 8, 4).stamp(["X..Y", ".X.."], (0.0, 1.0, -1.0), (0, 0, -1)).items()}
            ids, border = north.cells(1.5, seed=3)
            ids2, border2 = north.cells(1.5, seed=3)
            res["cells"] = [str(ids.dtype), str(border.dtype), list(ids.shape), bool((ids == ids2).all() and (border == border2).all()),
                            bool((border >= 0).all()), len(np.unique(north.cells(0.6, seed=3)[0]))]
            b = north.bands("y", period=1.0, width=0.5, offset=0.0)
            res["bands"] = [str(b.dtype), list(b.shape), b[:, 0].tolist(), bool((b == north.bands("y", 1.0, 0.5)).all())]
            single = north.bands("x", width=1.0, offset=-0.5)
            res["band_single"] = single[0].tolist()
            wear = north.edge_wear()
            res["wear"] = [str(wear.dtype), wear.astype(int).tolist()]
            res["wear_amount"] = bool((north.edge_wear(amount=0.5, seed=1) == north.edge_wear(amount=0.5, seed=1)).all())
            res["cavity"] = [str(north.cavity().dtype), int(north.cavity().sum())]
            shifted = north.ramp("plate", thresholds=(0.3, 0.7), shift=np.ones((4, 8), int))
            res["shift"] = [north.ramp("plate", thresholds=(0.3, 0.7))[0, 0].tolist(), shifted[0, 0].tolist(),
                            north.ramp("plate", thresholds=(0.3, 0.7), shift=np.full((4, 8), 5))[0, 0].tolist()]
            # curvature of a sphere of radius 3 is 1/3 (sdf.ellipsoid with equal radii is a true distance)
            ball = Part("ball", "root", "blob", "plate", sdf.ellipsoid((0, 0, 0), (3, 3, 3)))
            d = np.array([[0.3, 0.9, -0.3], [-0.8, 0.1, 0.6], [0.0, -1.0, 0.0]]); d /= np.linalg.norm(d, axis=-1, keepdims=True)
            P = (d * 3.1)[None]; N = d[None].astype(np.float32)
            bctx = painter.Ctx(ball, cube, "north", P, N, np.ones((1, 3), np.float32), np.ones((1, 3), np.float32), ramps)
            res["curvature"] = bctx.curvature().tolist()
            res["wear_ball"] = int(bctx.edge_wear(radius=1.5).sum())
            print(json.dumps(res))
        """)
        # texel (row, col) = glyph (row + 1, col + 2) for this face, centre and size
        self.assertEqual(out["stamp"], {"X": [[1, 2], [2, 3]], "Y": [[1, 5]]})
        self.assertEqual(out["stamp_back"], {"X": 0, "Y": 0})                       # nothing prints through to the back
        self.assertTrue(out["stamp_axis"])
        dtype_ids, dtype_border, shape, same, positive, many = out["cells"]
        self.assertEqual((dtype_ids, dtype_border, shape, same, positive), ("int64", "float32", [4, 8], True, True))
        self.assertGreater(many, 3)
        self.assertEqual(out["bands"][:2], ["bool", [4, 8]])
        self.assertEqual(out["bands"][2], [False, True, False, True])               # y 1.75, 1.25, 0.75, 0.25 mod 1 < 0.5
        self.assertTrue(out["bands"][3])
        self.assertEqual(out["band_single"], [False, False, False, True, True, False, False, False])   # x in [-0.5, 0.5)
        self.assertEqual(out["wear"][0], "bool")
        self.assertEqual(out["wear"][1][0], [1] * 8)                                # every border texel of a box face
        self.assertEqual(out["wear"][1][1], [1, 0, 0, 0, 0, 0, 0, 1])
        self.assertTrue(out["wear_amount"])
        self.assertEqual(out["cavity"], ["bool", 0])
        self.assertEqual(out["shift"], [[100.0, 100.0, 100.0], [200.0, 200.0, 200.0], [200.0, 200.0, 200.0]])
        for value in out["curvature"][0]:
            self.assertAlmostEqual(value, 1 / 3, delta=0.03)
        self.assertEqual(out["wear_ball"], 0)

    def test_6_framed_part_on_a_turned_bone_must_be_local(self):
        out = self.snippet("""
            from lib import modeltools
            from lib.modeltools import Frame, Part
            from lib.sdf import capsule
            f = Frame((0, 10, 0), (20, 0, 0))
            bad = Part("p", "socket", "blob", "hide", capsule((0, 10, 0), (0, 14, 0), 1, 1), frame=f)
            errors = []
            try:
                modeltools.check_part(bad, {"socket"})
            except ValueError as e:
                errors.append(str(e))
            modeltools.check_part(Part("p", "socket", "blob", "hide", bad.shape, frame=f, local=True), {"socket"})
            modeltools.check_part(Part("p", "socket", "blob", "hide", bad.shape, local=False), {"socket"})   # unframed: unchanged
            print(json.dumps(errors))
        """)
        self.assertEqual(len(out), 1)
        self.assertIn("local=True", out[0])

    def test_7_mob_hooks_extra_checks_and_textures(self):
        self.restore_example()
        try:
            with open(self.pipe / "mob/model.py", "a", encoding="utf-8") as f:
                f.write("\n\ndef validate_extra():\n    return ['probe geometry rule']\n")
            with open(self.pipe / "mob/paint.py", "a", encoding="utf-8") as f:
                f.write("\n\ndef extra_textures(geo, name, base, glow):\n    return {name + '_probe': base}\n\n\n"
                        "def validate_extra():\n    return ['probe texture rule']\n")
            self.build("rig")
            done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), "model", "--validate"], capture_output=True,
                                  text=True, env=self.env, timeout=600)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("MODEL ERROR: probe geometry rule", done.stdout)
            done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), "texture", "--validate"], capture_output=True,
                                  text=True, env=self.env, timeout=600)
            self.assertIn("TEXTURE ERROR: probe texture rule", done.stdout)
            tex = self.assets / "textures/entity"
            self.assertEqual((tex / "critter_probe.png").read_bytes(), (tex / "critter.png").read_bytes())
        finally:
            self.restore_example()
            (self.assets / "textures/entity/critter_probe.png").unlink(missing_ok=True)

    def test_8_a_cross_frame_clash_model_check_misses_is_separated(self):
        self.restore_example()
        try:
            model = self.pipe / "mob/model.py"
            source = model.read_text(encoding="utf-8")
            marker = "    return p\n"
            self.assertIn(marker, source)
            # a plain box and a box turned about x whose east face lies flush on the plain box's east face
            extra = ('    p.append(Part("probe_block", "hips", "box", "plate", lo=(5.0, 0.0, 6.0), hi=(7.0, 2.0, 8.0)))\n'
                     '    p.append(Part("probe_fin", "hips", "box", "plate", lo=(6.0, 0.5, 6.5), hi=(7.0, 1.5, 7.5), '
                     'frame=Frame((6.5, 1.0, 7.0), (30.0, 0.0, 0.0))))\n')
            model.write_text(source.replace(marker, extra + marker), encoding="utf-8")
            self.build("rig")
            done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), "model", "--validate"], capture_output=True,
                                  text=True, env=self.env, timeout=600)
            self.assertEqual(done.returncode, 0, done.stdout)
            rows = {row["blob"]: row for row in json.loads((self.pipe / "build/critter_faces.json").read_text(encoding="utf-8"))["cubes"]
                    if row["blob"].startswith("probe")}
            self.assertGreater(rows["probe_fin"].get("inflate", 0), rows["probe_block"].get("inflate", 0))    # the smaller one grew
        finally:
            self.restore_example()

    def test_9_blockbench_edit_round_trip_becomes_the_source(self):
        """media/<mob>.bbmodel saved from Blockbench (5.0 layout: groups in a top-level list) -> bbimport -> model and
        texture come from it; an untouched round trip is the generated output; a foreign group is refused; drop
        returns to the generators."""
        import base64
        import io
        from PIL import Image
        self.restore_example()
        media = Path(self.snippet("from lib import paths; print(json.dumps(str(paths.MEDIA)))")) / "critter.bbmodel"
        edited = self.pipe / "mob" / "edited" / "critter.bbmodel"
        geo, tex = self.assets / "geo/entity/critter.geo.json", self.assets / "textures/entity/critter.png"
        try:
            self.build("all")
            gen_geo, gen_tex = geo.read_bytes(), tex.read_bytes()
            bb = json.loads(media.read_text(encoding="utf-8"))
            # Blockbench 5 layout: group data in "groups", only {uuid, children} in the outliner
            groups = []

            def split(nodes):
                out = []
                for node in nodes:
                    if isinstance(node, dict):
                        groups.append({k: v for k, v in node.items() if k != "children"} | {"children": []})
                        out.append({"uuid": node["uuid"], "isOpen": False, "children": split(node["children"])})
                    else:
                        out.append(node)
                return out
            bb["outliner"], bb["groups"] = split(bb["outliner"]), groups
            bb["meta"]["format_version"] = "5.0"
            media.write_text(json.dumps(bb), encoding="utf-8")
            out = self.build("texture")
            self.assertIn("was changed in Blockbench and is kept", out)
            self.assertNotIn("moved on", out)                   # same cubes: the kept save is the current model
            self.assertEqual(json.loads(media.read_text(encoding="utf-8"))["groups"], groups)
            # the generators change the cubes after the Blockbench save: the kept file is behind and the message says so
            model = self.pipe / "mob/model.py"
            source = model.read_text(encoding="utf-8")
            marker = "    return p\n"
            self.assertIn(marker, source)
            model.write_text(source.replace(marker, '    p.append(Part("probe_block", "hips", "box", "plate", lo=(5.0, 0.0, 6.0), '
                                                    'hi=(7.0, 2.0, 8.0)))\n' + marker), encoding="utf-8")
            try:
                self.build("model")
                out = self.build("texture")
            finally:
                model.write_text(source, encoding="utf-8")
            count = len(bb["elements"])
            self.assertIn(f"moved on since ({count + 1} cubes now, {count} in the kept file)", out)
            self.assertIn("delete media/critter.bbmodel and build/critter_bbmodel.sha256", out)
            self.assertEqual(json.loads(media.read_text(encoding="utf-8"))["groups"], groups)   # still kept, never overwritten
            self.build("model")
            out = self.build("texture")
            self.assertIn("was changed in Blockbench and is kept", out)
            self.assertNotIn("moved on", out)
            self.build("bbimport")
            self.assertTrue(edited.is_file())
            out = self.build("all", "--validate")
            self.assertIn("from the Blockbench edit", out)
            self.assertEqual(geo.read_bytes(), gen_geo)
            self.assertEqual(np_rgba(tex), np_rgba_bytes(gen_tex))
            # paint and move one cube in the edit: both reach the game files
            first = bb["elements"][0]
            first["from"][1] += 40          # clear of the body (a 1 px move makes a z-fight, which validate refuses)
            first["to"][1] += 40
            texture = bb["textures"][0]
            img = Image.open(io.BytesIO(base64.b64decode(texture["source"].split(",", 1)[1]))).convert("RGBA")
            u, v = (int(x) for x in next(f for f in first["faces"].values() if f["texture"] is not None)["uv"][:2])
            img.putpixel((u, v), (255, 0, 0, 255))
            buffer = io.BytesIO()
            img.save(buffer, "PNG")
            texture["source"] = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
            media.write_text(json.dumps(bb), encoding="utf-8")
            self.build("bbimport")
            self.build("all", "--validate")
            self.assertEqual(Image.open(tex).convert("RGBA").getpixel((u, v)), (255, 0, 0, 255))
            cubes = [c for b in json.loads(geo.read_text(encoding="utf-8"))["minecraft:geometry"][0]["bones"] for c in b.get("cubes", [])]
            self.assertEqual(cubes[0]["origin"][1], first["from"][1])
            # saved again in Blockbench after the import: texture keeps it for the next bbimport
            saved = json.dumps(bb | {"name": "critter-resaved"})
            media.write_text(saved, encoding="utf-8")
            self.assertIn("since the import and is kept", self.build("texture"))
            self.assertEqual(media.read_text(encoding="utf-8"), saved)
            # textures at twice the UV size (base and glow) import and validate
            for t in bb["textures"]:
                img = Image.open(io.BytesIO(base64.b64decode(t["source"].split(",", 1)[1]))).convert("RGBA")
                buffer = io.BytesIO()
                img.resize((img.width * 2, img.height * 2), Image.NEAREST).save(buffer, "PNG")
                t["source"] = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
            media.write_text(json.dumps(bb), encoding="utf-8")
            self.build("bbimport")
            self.build("all", "--validate")
            with Image.open(tex) as built:
                self.assertEqual(built.size, (bb["resolution"]["width"] * 2, bb["resolution"]["height"] * 2))
            # dezfight growth survives the export and the import (a lost inflate z-fights again)
            got = self.snippet("""
                import base64
                from lib import bbedit, modeltools, painter, rigtools
                fj = painter.load_faces("")
                fj["cubes"][0]["inflate"] = 0.03
                png = base64.b64decode(json.load(open(bbedit.media_path(), encoding="utf-8"))["textures"][0]["source"].split(",", 1)[1])
                cubes = bbedit.convert(painter.bbmodel("critter", fj, png), rigtools.manifest())[0]
                geo = modeltools.geo_json(cubes, *fj["texture"])
                print(json.dumps([cubes[0].inflate, bbedit.faces_rows(cubes, *fj["texture"])["cubes"][0].get("inflate"),
                                  sum(1 for b in geo["minecraft:geometry"][0]["bones"] for c in b.get("cubes", []) if c.get("inflate"))]))
            """)
            self.assertEqual(got, [0.03, 0.03, 1])
            # a group the rig does not know is refused and nothing changes
            groups.append({"name": "wing", "uuid": "00000000-0000-0000-0000-00000000beef", "origin": [0, 0, 0], "rotation": [0, 0, 0]})
            bb["outliner"].append({"uuid": groups[-1]["uuid"], "children": []})
            media.write_text(json.dumps(bb), encoding="utf-8")
            before = edited.read_bytes()
            done = subprocess.run([sys.executable, str(self.pipe / "build_assets.py"), "bbimport"], capture_output=True, text=True,
                                  env=self.env, timeout=600)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("'wing' is not a bone of mob/rig.py", done.stdout)
            self.assertEqual(edited.read_bytes(), before)
            # drop: the generators are the source again
            self.build("bbimport", "drop")
            media.unlink()
            self.build("all")
            self.assertEqual(geo.read_bytes(), gen_geo)
        finally:
            for path in (edited, edited.with_suffix(".bbmodel.dropped")):
                if path.exists():
                    path.unlink()
            self.restore_example()


def np_rgba(path):
    from PIL import Image
    return Image.open(path).convert("RGBA").tobytes()


def np_rgba_bytes(data):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(data)).convert("RGBA").tobytes()


if __name__ == "__main__":
    unittest.main()
