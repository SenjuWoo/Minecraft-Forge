"""1.22.0: real meshes - the surfaces lib/mesh.py makes, the winged test creature through the whole pipeline, the toolkit's own
readers of poly_mesh, and the kit class that bakes and draws them."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

from mcforge import geckopose, kit, modelcheck, preview, study
from mcforge.pixelart import blank, png_bytes, put
from mcforge.scaffold import init_project
from tests import pipeline_fixture
from tests.test_kit_runs import MOB
from tests.test_spring_physics import JDK, compile_templates, run_java
from tests.test_v100 import ROOT, Temp
from tests.test_v140 import HAVE_NUMPY


def library_snippet(code: str, folder=ROOT / "templates/pipeline"):
    """Run code beside the shipped lib/ (no project needed) or a pipeline's own; its last line is JSON."""
    done = subprocess.run([sys.executable, "-W", "error::RuntimeWarning", "-c",
                           "import sys, json, math\nsys.path.insert(0, %r)\nsys.dont_write_bytecode = True\nimport numpy as np\n"
                           "from lib import mesh, sdf, voxel\n" % str(folder) + textwrap.dedent(code)],
                          capture_output=True, text=True, timeout=300, env=dict(os.environ, PIPELINE_NO_VENV="1"))
    if done.returncode:
        raise AssertionError(done.stdout[-2000:] + done.stderr[-3000:])
    return json.loads(done.stdout.strip().splitlines()[-1])


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed for the pipeline templates")
class Surfaces(unittest.TestCase):
    def test_makers_give_closed_outward_surfaces_of_the_right_size(self):
        out = library_snippet("""
            r = 5.0
            ball = mesh.surface(sdf.ellipsoid((1, 2, 3), (r, r, r)), 1.0)
            n = mesh.corner_normals(ball, 40)
            true = (ball.V[ball.Q] - (1, 2, 3)) / r
            cut = mesh.surface(sdf.intersect(sdf.ellipsoid((0, 0, 0), (r, r, r)), sdf.box((-9, -9, -9), (9, 1.3, 9))), 1.0)
            ring = [[(4 * math.cos(a), 6 - 3 * row, 4 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)] for row in range(3)]
            skirts = [mesh.sheet([line[::step] for line in ring], closed=True) for step in (1, -1)]
            outward = [float((m.V[m.Q].mean(1)[:, [0, 2]] * mesh.face_normals(m.V, m.Q)[0][:, [0, 2]]).sum(1).min()) for m in skirts]
            closed = {"ball": ball, "cut": cut,
                      "tube": mesh.tube([(0, 0, 0), (0, 4, 1), (0, 8, 0)], [2, 1.5, 0], 10, steps=3),
                      "lathe": mesh.lathe([(0, 0), (3, 0), (3, 2), (0, 5)], 12),
                      "slab": mesh.sheet([[(x, 0, z) for x in range(4)] for z in range(3)], thick=0.5),
                      "cage": mesh.surface(sdf.box((0, 0, 0), (3, 4, 5)), 1.0).subdivided(1)}
            print(json.dumps({"volume": mesh.volume(ball), "normal": float((n * true).sum(-1).min()), "cut_top": float(cut.V[:, 1].max()),
                              "bend": float(np.abs(mesh.curvature(ball.V, ball.Q, n) - 1 / r).max()), "outward": outward,
                              "open": {k: mesh.open_edges(m) for k, m in closed.items()}, "volumes": {k: mesh.volume(m) for k, m in closed.items()},
                              "mirrored": mesh.volume(closed["tube"].mirror_x()) / mesh.volume(closed["tube"])}))
        """)
        self.assertAlmostEqual(out["volume"], 523.6, delta=523.6 * 0.03)
        self.assertGreater(out["normal"], 0.999, "a corner normal of the ball is not radial")
        self.assertLess(out["bend"], 0.02)
        self.assertAlmostEqual(out["cut_top"], 1.3, delta=0.01, msg="the cut is not flat")
        self.assertEqual(set(out["open"].values()), {0}, out["open"])
        self.assertGreater(min(out["volumes"].values()), 0, "a surface is inside out")
        self.assertAlmostEqual(out["mirrored"], 1.0, places=9)
        self.assertGreater(min(out["outward"]), 0, "a closed sheet faces outward whichever way its columns run")

    def test_charts_cover_every_quad_without_sharing_a_texel(self):
        out = library_snippet("""
            m = mesh.merged(mesh.tube([(0, 0, 0), (3, 5, 1), (8, 6, 0), (9, 2, 3)], [2, 1.4, 1, 0.5], 9, steps=4),
                            mesh.surface(sdf.torus((0, 12, 0), 4, 1.5), 0.9))
            charts = mesh.unwrap(m.V, m.Q, 3)
            W, H = voxel.assign_uv([], charts)
            T, seen = np.zeros((len(m.Q), 4, 2)), np.zeros((H, W), int)
            for c in charts:
                T[c["quads"]] = c["uv"] + np.asarray(c["at"], float)
                x, y, (w, h) = *c["at"], c["size"]
                seen[y:y + h, x:x + w] += 1
            row = {"T": T.tolist(), "Q": m.Q.tolist(), "charts": [{"face": c["face"], "uv": [*c["at"], *c["size"]], "quads": c["quads"].tolist()} for c in charts]}
            painted, shown = np.full((H, W, 3), np.nan), np.zeros((H, W), bool)
            for t in mesh.texels(row):
                u, v, w, h = t["uv"]
                painted[v:v + h, u:u + w], shown[v:v + h, u:u + w] = mesh.blend(m.V[m.Q], t), t["mask"]
            # what the game does: any point of a drawn triangle samples one texel, which must be painted from (nearly) that point
            slots, quad = mesh.triangles(m.Q)
            rng = np.random.default_rng(5)
            pick = rng.integers(0, len(quad), 20000)
            share = rng.dirichlet((1, 1, 1), len(pick))[..., None]
            point = (m.V[m.Q[quad[pick][:, None], slots[pick]]] * share).sum(1)
            u, v = np.floor((T[quad[pick][:, None], slots[pick]] * share).sum(1)).astype(int).T
            worst, sample = float(np.linalg.norm(painted[v, u] - point, axis=1).max()), bool(shown[v, u].all())
            data = mesh.poly_mesh([{"V": m.V, "Q": m.Q, "N": mesh.corner_normals(m), "T": T}])
            back = mesh.from_poly(data, W, H)
            print(json.dumps({"quads": sorted(int(q) for c in charts for q in c["quads"]) == list(range(len(m.Q))), "overlap": int(seen.max()),
                              "worst": worst, "sample": sample, "flat": all(isinstance(v, float) for k in ("positions", "normals", "uvs") for v in data[k]),
                              "error": float(np.abs(back["V"][back["Q"]] - m.V[m.Q]).max()), "uv": float(np.abs(back["T"] - T).max())}))
        """)
        self.assertTrue(out["quads"])
        self.assertEqual(out["overlap"], 1, "two charts share texels")
        self.assertTrue(out["sample"], "the game samples a texel nobody painted")
        self.assertLess(out["worst"], 0.7, "a texel (1/3 px wide) is painted from a point that lies elsewhere")
        self.assertTrue(out["flat"], "GeckoLib reads flat number lists only")
        self.assertLess(max(out["error"], out["uv"]), 1e-3)

    def test_one_open_piece_leaves_the_closed_ones_with_an_inside(self):
        out = library_snippet("""
            ball = mesh.surface(sdf.ellipsoid((0, 0, 0), (4, 4, 4)), 0.8)
            other = mesh.surface(sdf.ellipsoid((3, 0, 0), (4, 4, 4)), 0.8)
            spike = mesh.lathe([(1, 0), (0, 3)], 8, (0, 9, 0))
            m = mesh.merged(ball, other, spike)
            split = mesh.Mesh(m.V[m.Q].reshape(-1, 3), np.arange(len(m.Q) * 4).reshape(-1, 4))     # no quad shares a point number
            show = [[int(mesh.open_quads(x.V, x.Q).sum()), int(mesh.pieces(x.V, x.Q).max()) + 1] for x in (m, split)]
            solid = mesh.Solid(m.V, m.Q)
            print(json.dumps({"show": show, "spike": len(spike.Q), "inside": solid([[0, 0, 0], [3, 0, 0], [1.5, 0, 0], [0, 10, 0]]).tolist(), "closed": solid.closed}))
        """)
        self.assertEqual(out["show"], [[out["spike"], 3]] * 2)
        self.assertTrue(out["closed"])
        self.assertLess(max(out["inside"][:3]), -2, "a point inside one piece and near the other's skin is inside")
        self.assertGreater(out["inside"][3], 0, "a shell with an open base has no inside")

    def test_faces_and_thickness_land_where_they_were_given(self):
        out = library_snippet("""
            tri = [[0, 1, 2], [0, 2, 3], [0, 1, 4], [1, 4, 3]]
            V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1]]
            same = [mesh.Mesh(V, q).Q.tolist() for q in (tri, np.array(tri))]
            # an open bowl faces outward at any height, listed from either end
            bowl = [(0, 0), (3, 0.5), (4, 4)]
            out = []
            for y in (-20, 0, 20):
                for rows in (bowl, bowl[::-1]):
                    m = mesh.lathe(rows, 12, (0, y, 0))
                    n = mesh.face_normals(m.V, m.Q)[0]
                    out.append(float(((m.V[m.Q].mean(1) - (0, y + 3, 0)) * n).sum(1).min()))
            # thick columns stay the thick ones whichever way the ring runs
            thick = np.full((3, 8), 0.2); thick[:, :2] = 2.0
            wide = []
            for way in (1, -1):
                a = way * np.linspace(0, 2 * math.pi, 8, endpoint=False)
                ring = np.array([[(4 * math.cos(t), 6 - 3 * r, 4 * math.sin(t)) for t in a] for r in range(3)])
                m = mesh.sheet(ring, thick, closed=True)
                wide.append([float(np.linalg.norm(m.V - ring[1, c], axis=1).min()) for c in (0, 1, 4)])
            # a mirrored quad is split by the same diagonal, so the surface is the mirror image
            twist = mesh.Mesh([[0, 0, 0], [2, 0, 0], [2, 2, 1], [0, 2, 0], [5, 0, 0]], [[0, 1, 2, 3], [1, 4, 2]])
            def middle(m):
                s, q = mesh.triangles(m.Q)
                return sorted(m.V[m.Q[q[:, None], s]].mean(1).round(6).tolist())
            normals = [mesh.corner_normals(mesh.tube([(0, 0, 0), (0, 9, 0)], 2, sides, caps=("flat", "flat"))) for sides in (8, 4)]
            print(json.dumps({"same": same, "bowl": out, "wide": wide,
                              "mirror": sorted([-x + 0.0, y, z] for x, y, z in middle(twist)) == [[a + 0.0, b, c] for a, b, c in middle(twist.mirror_x())],
                              "smooth": [bool(np.allclose(n[:8 if i == 0 else 4][:, 0], n[:8 if i == 0 else 4][:, 1])) for i, n in enumerate(normals)]}))
        """)
        self.assertEqual(out["same"][0], [[0, 1, 2, 2], [0, 2, 3, 3], [0, 1, 4, 4], [1, 4, 3, 3]])
        self.assertEqual(out["same"][0], out["same"][1])
        self.assertGreater(min(out["bowl"]), 0)
        for thin, thick in ((row[2], row[0]) for row in out["wide"]):
            self.assertAlmostEqual(thin, 0.1, places=3)
            self.assertAlmostEqual(thick, 1.0, places=3)
        self.assertTrue(out["mirror"])
        self.assertEqual(out["smooth"], [False, True], "eight sides are lit round, four stay flat")

    def test_distances_and_an_obj_file(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "local") as folder:
            path = Path(folder) / "two.obj"
            path.write_text("o base\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 \\\n3 4\no spike\nv 0 0 2\nv 1 0 2\nv 0 1 2\ng side\nf -3 -2 -1\n",
                            encoding="utf-8")
            broken = {name: Path(folder) / f"{name}.obj" for name in ("zero", "far", "word", "short")}
            for (name, file), last in zip(broken.items(), ("f 0 1 2", "f 1 2 9", "v 1 x 2", "f 1 2")):
                file.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\n" + last + "\n", encoding="utf-8")
            out = library_snippet(f"""
                ball = mesh.surface(sdf.ellipsoid((0, 0, 0), (4, 4, 4)), 0.8)
                P = np.random.default_rng(3).uniform(-5, 5, (400, 3))
                error = np.abs(mesh.Solid(ball.V, ball.Q)(P) - (np.linalg.norm(P, axis=1) - 4))
                obj = {str(path)!r}
                said = []
                for file in {[str(file) for file in broken.values()]!r}:
                    try:
                        mesh.load_obj(file)
                    except ValueError as problem:
                        said.append(str(problem))
                print(json.dumps({{"error": float(error.max()), "all": len(mesh.load_obj(obj).Q), "one": mesh.load_obj(obj + "#spike", scale=2).V.max(0).tolist(),
                                  "side": len(mesh.load_obj(obj + "#side").Q), "said": said}}))
            """)
        self.assertEqual(out["side"], 1)
        self.assertEqual([text.split(": ")[0] for text in out["said"]], [f"{name}.obj line 4" for name in broken])
        self.assertLess(out["error"], 0.25)
        self.assertEqual((out["all"], out["one"]), (2, [2, 2, 4]))


@unittest.skipUnless(HAVE_NUMPY, "numpy and Pillow are needed to run the scaffolded pipeline")
class Creature(unittest.TestCase):
    """The winged test creature: 33 meshes, two boxes and a voxel block on one rig."""

    @classmethod
    def setUpClass(cls):
        scratch = ROOT / "local" / "test-temp"
        scratch.mkdir(parents=True, exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.project = Path(cls.temp.name) / "source"
        init_project(cls.project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        cls.pipe = Path(pipeline_fixture.add_pipeline(cls.project, "drake", example="drake")["pipeline"])
        cls.env = dict(os.environ, PIPELINE_NO_VENV="1", PYTHONPATH=str(ROOT), MCFORGE_COMMAND=json.dumps([sys.executable, "-m", "mcforge"]))
        cls.assets = cls.project / "src/main/resources/assets/probe"
        cls.geo = cls.assets / "geo/entity/drake.geo.json"
        cls.log = cls.build("all", "--validate")

    @classmethod
    def build(cls, *args, code=0):
        done = subprocess.run([sys.executable, str(cls.pipe / "build_assets.py"), *args], capture_output=True, text=True, env=cls.env, timeout=900)
        if done.returncode != code:
            raise AssertionError(f"exit {done.returncode}\n" + done.stdout[-3000:] + done.stderr[-3000:])
        return done.stdout + done.stderr

    def snippet(self, code: str):
        script = self.pipe / "_probe.py"
        script.write_text("import sys, json\nsys.path.insert(0, %r)\nimport numpy as np\n" % str(self.pipe) + textwrap.dedent(code), encoding="utf-8")
        done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=self.env, timeout=600, cwd=self.pipe)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_every_step_passes_and_names_the_meshes(self):
        self.assertIn("33 mesh(es) of", self.log)
        self.assertRegex(self.log, r"model validate drake: 3 cubes, \d{4} mesh quads")
        self.assertIn("0 open by more than", self.log)
        self.assertIn("0 pair(s) over", self.log)
        self.assertIn("meshes stay invisible in game until the mod calls MeshModels.register(...) and MeshModels.render(...)", self.log)

    def test_the_toolkit_reads_the_same_model(self):
        ours = geckopose.load_geometry(self.geo)
        lib = self.snippet("""
            from lib import paths, render
            m = render.Model(str(paths.GEO / "drake.geo.json"))
            out = {}
            for name, bone in m.bones.items():
                if bone["mesh"] is not None:
                    d = bone["mesh"]
                    out[name] = [len(d["Q"]), d["V"][d["Q"][0]].tolist(), d["N"][0].tolist(), d["T"][0].tolist()]
            print(json.dumps(out))
        """)
        self.assertEqual({name for name, bone in ours["bones"].items() if bone.get("mesh")}, set(lib))
        for name, (count, points, normals, uvs) in lib.items():
            mesh = ours["bones"][name]["mesh"]
            self.assertEqual(len(mesh), count)
            for corner, p, n, t in zip(mesh[0], points, normals, uvs):
                for got, want in ((corner[0], p), (corner[1], n), (corner[2], t)):
                    for a, b in zip(got, want):
                        self.assertAlmostEqual(a, b, places=5)
        total = sum(row[0] for row in lib.values())
        report = modelcheck.check_model(self.geo)
        self.assertEqual((report["status"], report["cubes"], report["mesh_quads"]), ("clean", 3, total))
        self.assertEqual(study._geo(json.loads(self.geo.read_text(encoding="utf-8")), "drake")[0]["mesh_quads"], total)

    def test_blockbench_keeps_the_meshes(self):
        out = self.snippet("""
            from lib import bbedit, paths, rigtools, mesh
            path = next(paths.PROJECT.parent.rglob("drake.bbmodel"))
            bb = json.loads(path.read_text(encoding="utf-8"))
            faces = json.loads((paths.BUILD / "drake_faces.json").read_text(encoding="utf-8"))
            cubes, W, H, _, _, notes, errors, rows = bbedit.convert(bb, rigtools.manifest())
            source = {r["name"]: r for r in faces["meshes"]}
            worst = 0.0
            for row in rows:
                s = source[row["name"]]
                worst = max(worst, float(np.abs(np.array(s["V"])[s["Q"]] - np.array(row["V"])[row["Q"]]).max()), float(np.abs(np.array(s["T"]) - row["T"]).max()))
            # a face stored with crossed corners is untangled the way Blockbench draws it
            square = {"a": [0, 0, 0], "b": [1, 0, 0], "c": [1, 1, 0], "d": [0, 1, 0]}
            loops = [bbedit._face_loop(list(order), square) for order in ("abcd", "acbd", "abdc")]
            sides = [max(sum(abs(p - q) for p, q in zip(square[l[i]], square[l[i - 1]])) for i in range(4)) for l in loops]
            bone = rows[0]["bone"]
            bad = {"name": "line", "type": "mesh", "vertices": {"a": [0, 0, 0], "b": [1, 0, 0]}, "faces": {}}
            print(json.dumps({"errors": errors, "count": [len(cubes), len(rows), len(source)], "worst": worst, "sides": sides,
                              "refused": bbedit._mesh_element(bad, "line", bone, lambda t: None)[1]}))
        """)
        self.assertEqual((out["errors"], out["count"]), ([], [3, 33, 33]))
        self.assertLess(out["worst"], 1e-3)
        self.assertEqual(out["sides"], [1, 1, 1])
        self.assertIn("no textured face", out["refused"])

    def test_the_checks_see_a_mesh_that_opens_clips_or_pokes_through(self):
        out = self.snippet("""
            from lib import covercheck, jointcheck, mesh, modeltools, paths, posecheck, render, sdf, voxel
            path = str(paths.GEO / "drake.geo.json")
            m = render.Model(path)
            pairs = jointcheck.joints(m)
            rest = m.matrices({})
            # the tail moved off the trunk it touches at rest
            moved = {k: v.copy() for k, v in rest.items()}
            shift = np.eye(4); shift[2, 3] = 10.0
            for b in m.descendants(["tail_1"]):
                moved[b] = shift @ moved[b]
            gap = jointcheck.solid_gap(m, moved, "tail_1", "body") - pairs["tail_1"][1]
            # the head turned into the trunk
            down = {k: v.copy() for k, v in rest.items()}
            drop = np.eye(4); drop[1, 3], drop[2, 3] = -8.0, 9.0
            for b in m.descendants(["head"]):
                down[b] = drop @ down[b]
            groups = {b: ("head" if b in m.descendants(["head"]) else "body") for b in m.order if b == "body" or b in m.descendants(["head"])}
            buried = posecheck.buried_spots(m, down, (), groups)
            clear = posecheck.buried_spots(m, rest, (), groups)
            # a cover 1 px over a ball, then a ball grown through it
            identity = np.eye(4)
            def row(shape):
                s = mesh.surface(shape, 0.8)
                return {"V": s.V.tolist(), "Q": s.Q.tolist(), "bone": "body", "blob": "cover"}
            P = mesh.surface(sdf.ellipsoid((0, 12, 0), (4, 4, 4)), 0.8).V
            hinge = np.array([[0.0, 12.0, 0.0]])
            under = covercheck.beyond(row(sdf.ellipsoid((0, 12, 0), (5, 5, 5))), identity, P, hinge)
            over = covercheck.beyond(row(sdf.ellipsoid((0, 12, 0), (3, 3, 3))), identity, P, hinge)
            # a quad laid on a cube face of the same bone
            cube = voxel.Cube("c", "c", "body", (0, 0, 0), (4, 4, 4), list(modeltools.FACES), 1, "hide")
            flat = lambda y: {"V": [[1, y, 1], [1, y, 3], [3, y, 3], [3, y, 1]], "Q": [[0, 1, 2, 3]], "bone": "body"}
            print(json.dumps({"joint": pairs["tail_1"][0], "gap": gap, "buried": sum(buried.values()), "clear": sum(clear.values()),
                              "under": float(under.max()), "over": float(over.max()), "flat": [modeltools.coplanar_quads(flat(y), [cube]) for y in (4, 4.2)]}))
        """)
        self.assertEqual(out["joint"], "body")
        self.assertGreater(out["gap"], 0.5)
        self.assertEqual(out["clear"], 0)
        self.assertGreater(out["buried"], 0)
        self.assertEqual(out["under"], 0)
        self.assertAlmostEqual(out["over"], 1.0, delta=0.3)
        self.assertEqual(out["flat"], [1, 0])

    def test_a_part_that_cannot_be_built_is_named(self):
        out = self.snippet("""
            from lib import mesh, modeltools, sdf
            from lib.voxel import Cube, FACES, Frame
            ball = sdf.ellipsoid((0, 0, 0), (2, 2, 2))
            ok = mesh.surface(ball, 1.0)
            loose = mesh.Mesh(np.concatenate([ok.V, [[0, 200, 0]]]), ok.Q, ok.N)
            bad = mesh.Mesh(ok.V.copy(), ok.Q); bad.V[3] = np.nan
            said = []
            for extra in ({"mesh": [1, 2]}, {"mesh": bad}, {"mesh": ok, "tpp": 0}, {"shape": ball, "cell": 0}, {"shape": sdf.halfspace((0, 0, 0), (0, 1, 0))},
                          {"mesh": mesh.Mesh(np.zeros((3, 3)), [[0, 1, 2]])}, {}):
                try:
                    part = modeltools.Part("left_ear", "body", "mesh", "hide", **extra)
                    modeltools.check_part(part, set())
                    modeltools.mesh_row(part)
                    said.append("built")
                except ValueError as error:
                    said.append(str(error))
            rows = [modeltools.mesh_row(modeltools.Part("a", "body", "mesh", "hide", mesh=ok, crease=c))[0]["N"] for c in (None, 0, 180)]
            faces = mesh.face_normals(ok.V, ok.Q)[0]
            f = Frame((0, 12, 0), (0, 20, 0))
            cube = Cube("c", "c", "body", (0, 10, 0), (4, 14, 4), list(FACES), 1, "hide", frame=f)
            flat = {"V": f.to_world([[1, 14, 1], [1, 14, 3], [3, 14, 3], [3, 14, 1]]).tolist(), "Q": [[0, 1, 2, 3]], "bone": "body"}
            side = {"V": f.to_world([[1, 11, 0], [1, 13, 0], [3, 13, 0], [3, 11, 0]]).tolist(), "Q": [[0, 1, 2, 3]], "bone": "body"}
            print(json.dumps({"said": said, "top": modeltools.mesh_row(modeltools.Part("a", "body", "mesh", "hide", mesh=loose))[0]["hi"][1],
                              "flat": bool(np.allclose(rows[1], faces[:, None], atol=1e-3)), "soft": bool(np.allclose(rows[2], rows[1], atol=0.05)),
                              "turned": [modeltools.coplanar_quads(row, [cube]) for row in (flat, side)]}))
        """)
        for text in out["said"]:
            self.assertIn("part left_ear: ", text)
        self.assertLess(out["top"], 3, "a point no face uses counts for the bounds")
        self.assertEqual((out["flat"], out["soft"]), (True, False), "the part's crease replaces the normals a mesh brings")
        self.assertEqual(out["turned"], [1, 1])

    def test_a_texture_at_twice_the_size_keeps_its_glow_cubes(self):
        out = self.snippet("""
            from PIL import Image
            from lib import paths, texelcubes
            alpha = np.asarray(Image.open(paths.TEX / "drake_glowmask.png").convert("RGBA"))[..., 3]
            print(json.dumps([texelcubes.cube_rows("drake", alpha), texelcubes.cube_rows("drake", alpha.repeat(2, 0).repeat(2, 1))]))
        """)
        self.assertEqual(out[0], out[1])
        self.assertEqual(list(out[0]), ["head"])

    def test_an_edited_blockbench_file_becomes_the_model(self):
        done = self.snippet("""
            from lib import paths
            path = next(paths.PROJECT.parent.rglob("drake.bbmodel"))
            bb = json.loads(path.read_text(encoding="utf-8"))
            horn = next(e for e in bb["elements"] if e["name"] == "horn_l")
            for point in horn["vertices"].values():
                point[1] += 2.0
            edited = path.with_name("edited.bbmodel")
            edited.write_text(json.dumps(bb), encoding="utf-8")
            print(json.dumps(str(edited)))
        """)
        before = max(corner[0][1] for quad in geckopose.load_geometry(self.geo)["bones"]["head"]["mesh"] for corner in quad)
        try:
            self.assertIn("33 mesh(es)", self.build("bbimport", done))
            self.build("model", "--validate")
            self.build("texture", "--validate")
            after = max(corner[0][1] for quad in geckopose.load_geometry(self.geo)["bones"]["head"]["mesh"] for corner in quad)
            self.assertAlmostEqual(after - before, 2.0, places=2)
        finally:
            self.build("bbimport", "drop")
            self.build("model")
            self.build("texture")


class Toolkit(Temp):
    def geo(self, mesh) -> Path:
        path = self.root / "plate.geo.json"
        path.write_text(json.dumps({"format_version": "1.12.0", "minecraft:geometry": [{
            "description": {"identifier": "geometry.plate", "texture_width": 4, "texture_height": 4},
            "bones": [{"name": "body", "pivot": [0, 0, 0], "poly_mesh": mesh}]}]}), encoding="utf-8")
        return path

    # an upright square facing the viewer (-Z); the file has x mirrored, so the viewer's left (+X) is written as -4
    PLATE = {"normalized_uvs": False, "positions": [-4, 8, 0, -4, 0, 0, 4, 0, 0, 4, 8, 0], "normals": [0, 0, -1],
             "uvs": [0, 0, 0, 4, 4, 4, 4, 0], "polys": [[[0, 0, 0], [1, 0, 1], [2, 0, 2], [3, 0, 3]]]}

    def test_the_preview_draws_a_mesh_unmirrored_and_measures_it(self):
        texture = blank(4, 4)
        for y in range(4):
            for x in range(4):
                put(texture, x, y, ((250, 0, 0, 255), (0, 250, 0, 255), (0, 0, 250, 255), (250, 250, 0, 255))[(y >= 2) * 2 + (x >= 2)])
        done = preview.preview_geo(self.geo(self.PLATE), texture, self.root / "out.png", 64, view="front")
        self.assertEqual((done["cubes"], done["mesh_quads"], done["measure"]["size_px"], done["measure"]["boxes"]), (0, 1, [8, 8, 0], 0))
        self.assertAlmostEqual(done["measure"]["front_fill"], 1.0, delta=0.05)
        from mcforge.pixelart import read_png
        image = read_png((self.root / "out.png").read_bytes())
        colour = lambda x, y: tuple(v > 60 for v in image[y][x * 4:x * 4 + 3])
        self.assertEqual([colour(x, y) for y in (16, 48) for x in (16, 48)],
                         [(True, False, False), (False, True, False), (False, False, True), (True, True, False)])

    def test_a_layout_geckolib_cannot_read_is_an_error(self):
        nested = self.PLATE | {"positions": [[-4, 8, 0], [-4, 0, 0], [4, 0, 0], [4, 8, 0]]}
        with self.assertRaisesRegex(ValueError, "flat list"):
            modelcheck.check_model(self.geo(nested))
        with self.assertRaisesRegex(ValueError, "quads"):
            geckopose.load_geometry(self.geo(self.PLATE | {"polys": "quad_list"}))
        with self.assertRaisesRegex(ValueError, "indices"):
            geckopose.load_geometry(self.geo(self.PLATE | {"polys": [[[0, 0, 0], [1, 0, 1], [2, 0, 2], [-1, 0, 3]]]}))
        with self.assertRaisesRegex(ValueError, "indices"):
            geckopose.load_geometry(self.geo(self.PLATE | {"polys": [[[0, 0, 0], [1, 0, 1], [2, 0, 2], [9, 0, 3]]]}))

    def test_a_blockbench_project_with_meshes_says_what_is_left_out(self):
        from tests.test_v1200 import run
        project = self.root / "source"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        import base64
        cube = {"name": "box", "type": "cube", "uuid": "c", "from": [0, 0, 0], "to": [4, 4, 4], "origin": [0, 0, 0],
                "faces": {f: {"uv": [0, 0, 4, 4], "texture": 0} for f in ("north", "south", "east", "west", "up", "down")}}
        path = self.root / "both.bbmodel"
        path.write_text(json.dumps({"meta": {"format_version": "4.10", "model_format": "free"}, "resolution": {"width": 16, "height": 16},
                                    "elements": [cube, {"name": "m", "type": "mesh", "uuid": "m", "vertices": {}, "faces": {"f": {}}}],
                                    "outliner": [{"name": "body", "uuid": "b", "origin": [0, 0, 0], "children": ["c", "m"]}],
                                    "textures": [{"name": "t.png", "source": "data:image/png;base64," + base64.b64encode(png_bytes(blank(16, 16))).decode()}]}),
                        encoding="utf-8")
        code, out, error = run("preview", project, path, "--json")
        self.assertEqual(code, 0, out + error)
        self.assertEqual(json.loads(out)["skipped_meshes"], 1)
        self.assertEqual(modelcheck.check_model(path)["mesh_quads"], 1)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["elements"] = data["elements"][1:]
        path.write_text(json.dumps(data), encoding="utf-8")
        for call in (("preview", project, path), ("bbmodel", project, path, "--block", "thing"), ("bbmodel", project, path, "--entity", "thing")):
            code, out, error = run(*call, "--json")
            self.assertEqual(code, 2, call)
            self.assertIn("holds only meshes (1)", out, call)

    def test_the_kit_wires_meshes_in_and_tells_an_older_mob_what_to_add(self):
        project = self.root / "source"
        init_project(project, "probe", "dev.example.probe", "Probe Mod", target_id="neoforge-1.21.1")
        fresh = kit.add_kit(project, "geomob", "drake")
        self.assertFalse([note for note in fresh["notes"] if "MeshModels" in note], fresh["notes"])
        java = project / "src/main/java/dev/example/probe"
        renderer, client = java / "drake/client/DrakeRenderer.java", java / "drake/client/DrakeClient.java"
        self.assertIn("MeshModels.register(DrakeContent.MOD_ID)", client.read_text(encoding="utf-8"))
        for path in (renderer, client):       # as an older kit wrote them
            path.write_text(re.sub(r"\n[^\n]*MeshModels[^\n]*", "", path.read_text(encoding="utf-8")), encoding="utf-8")
        (java / "kit/MeshModels.java").unlink()
        before = renderer.read_text(encoding="utf-8")
        from tests.test_v1200 import run
        code, out, error = run("kit", project, "mesh", "--json")       # through the command line: its list of kits is part of the claim
        self.assertEqual(code, 0, out + error)
        again = json.loads(out)
        self.assertTrue((java / "kit/MeshModels.java").is_file())
        notes = "\n".join(again["notes"])
        self.assertIn("DrakeRenderer.java: make this the first line of renderCube", notes)
        self.assertIn("DrakeClient.java: call MeshModels.register(MOD_ID)", notes)
        self.assertEqual(renderer.read_text(encoding="utf-8"), before, "a renderer is the project's")


RAW = "software/bernie/geckolib/loading/json/raw/"
OBJECT = "software/bernie/geckolib/cache/object/"
GECKOLIB = {name: body for name, body in MOB.items() if name.startswith(("org/joml/", OBJECT + "GeoBone", "com/mojang/blaze3d"))} | {
    "net/minecraft/core/Direction": "public enum Direction { UP; public static Direction getNearest(float x, float y, float z) { return UP; } }",
    "net/minecraft/world/phys/Vec3": "public class Vec3 { public static final Vec3 ZERO = new Vec3(0, 0, 0); public Vec3(double x, double y, double z) {} }",
    OBJECT + "GeoVertex": "public record GeoVertex(org.joml.Vector3f position, float texU, float texV) {}",
    OBJECT + "GeoQuad": "public record GeoQuad(GeoVertex[] vertices, org.joml.Vector3f normal, net.minecraft.core.Direction direction) {}",
    OBJECT + "GeoCube": "import net.minecraft.world.phys.Vec3;\npublic record GeoCube(GeoQuad[] quads, Vec3 pivot, Vec3 rotation, Vec3 size, double inflate, boolean mirror) {}",
    OBJECT + "BakedGeoModel": "public record BakedGeoModel(java.util.List<GeoBone> topLevelBones) {}",
    RAW + "Cube": "public record Cube() {}",
    RAW + "ModelProperties": "public record ModelProperties(double textureWidth, double textureHeight) {}",
    RAW + "PolysUnion": "public record PolysUnion(double[][][] union) {}",
    RAW + "PolyMesh": "public record PolyMesh(Boolean normalizedUVs, double[] normals, PolysUnion polysUnion, double[] positions, double[] uvs) {}",
    RAW + "Bone": "public record Bone(String name, PolyMesh polyMesh) {}",
    "software/bernie/geckolib/loading/object/BoneStructure": "public record BoneStructure(software.bernie.geckolib.loading.json.raw.Bone self, java.util.Map<String, BoneStructure> children) {}",
    "software/bernie/geckolib/loading/object/GeometryTree": "public record GeometryTree(java.util.Map<String, BoneStructure> topLevelBones, software.bernie.geckolib.loading.json.raw.ModelProperties properties) {}",
    "software/bernie/geckolib/loading/object/BakedModelFactory": """import java.util.*;
import software.bernie.geckolib.cache.object.*;
import software.bernie.geckolib.loading.json.raw.*;
public interface BakedModelFactory {
    Map<String, BakedModelFactory> ALL = new HashMap<>();
    BakedGeoModel constructGeoModel(GeometryTree tree);
    GeoBone constructBone(BoneStructure bone, ModelProperties properties, GeoBone parent);
    GeoCube constructCube(Cube cube, ModelProperties properties, GeoBone bone);
    static BakedModelFactory getForNamespace(String namespace) { return ALL.get(namespace); }
    static void register(String namespace, BakedModelFactory factory) { ALL.put(namespace, factory); }
}""",
    "probe/kit/Probe": """import com.mojang.blaze3d.vertex.*;
import java.util.*;
import software.bernie.geckolib.cache.object.*;
import software.bernie.geckolib.loading.json.raw.*;
import software.bernie.geckolib.loading.object.*;
public class Probe {
    public static void main(String[] args) {
        GeoBone root = new GeoBone(null, 0, 0, 0).named("root"), arm = new GeoBone(root, 0, 0, 0).named("arm");
        BakedModelFactory plain = new BakedModelFactory() {
            public BakedGeoModel constructGeoModel(GeometryTree tree) { return new BakedGeoModel(List.of(root)); }
            public GeoBone constructBone(BoneStructure b, ModelProperties p, GeoBone parent) { return null; }
            public GeoCube constructCube(Cube c, ModelProperties p, GeoBone b) { return null; }
        };
        BakedModelFactory.register("probe", plain);
        MeshModels.register("probe");
        BakedModelFactory once = BakedModelFactory.getForNamespace("probe");
        MeshModels.register("probe");
        System.out.println("SAME " + (once == BakedModelFactory.getForNamespace("probe") && once != plain));
        double[] at = {-4, 8, 2, -4, 0, 2, 4, 0, 2, 4, 8, 2}, up = {-1, 0, 0, 0, 0, -1}, uv = {0, 0, 0, 8, 16, 8, 16, 0};
        PolyMesh mesh = new PolyMesh(false, up, new PolysUnion(new double[][][] {{{0, 0, 0}, {1, 0, 1}, {2, 1, 2}, {3, 1, 3}}}), at, uv);
        BoneStructure tree = new BoneStructure(new Bone("root", null), Map.of("arm", new BoneStructure(new Bone("arm", mesh), Map.of())));
        BakedGeoModel model = once.constructGeoModel(new GeometryTree(Map.of("root", tree), new ModelProperties(32, 16)));
        GeoCube cube = model.topLevelBones().get(0).getChildBones().get(0).getCubes().get(0);
        System.out.println("COUNTS " + root.getCubes().size() + " " + arm.getCubes().size() + " " + cube.quads().length);
        PoseStack pose = new PoseStack();
        pose.pose.translate(1, 0, 0).rotateY((float) Math.PI / 2);
        VertexConsumer out = (VertexConsumer) java.lang.reflect.Proxy.newProxyInstance(Probe.class.getClassLoader(), new Class<?>[] {VertexConsumer.class}, (p, m, a) -> {
            System.out.printf(Locale.ROOT, "V %.3f %.3f %.3f uv %.3f %.3f n %.3f %.3f %.3f%n", a[0], a[1], a[2], a[4], a[5], a[8], a[9], a[10]);
            return null;
        });
        System.out.println("DREW " + MeshModels.render(pose, cube, out, 0, 0, -1));
        GeoCube other = new GeoCube(cube.quads(), new net.minecraft.world.phys.Vec3(0, 0, 0), null, null, 0, false);
        System.out.println("CUBE " + MeshModels.render(pose, other, out, 0, 0, -1));
    }
}""",
}
GECKOLIB[OBJECT + "GeoBone"] = GECKOLIB[OBJECT + "GeoBone"].replace(
    "public GeoBone named(", "final java.util.List<GeoCube> cubes = new java.util.ArrayList<>();\n    public java.util.List<GeoCube> getCubes() { return cubes; }\n    public GeoBone named(", 1)
GECKOLIB["org/joml/Matrix4f"] = GECKOLIB["org/joml/Matrix4f"].replace("public Matrix4f() {", """public Vector3f transformPosition(float x, float y, float z, Vector3f out) {
        Vector4f v = transform(new Vector4f(x, y, z, 1));
        return out.set(v.x, v.y, v.z);
    }
    public Matrix4f() {""", 1)
GECKOLIB["org/joml/Matrix3f"] = GECKOLIB["org/joml/Matrix3f"].replace("public Vector3f transform(", "public Vector3f transform(float x, float y, float z, Vector3f out) { return transform(out.set(x, y, z)); }\n    public Vector3f transform(", 1)
GECKOLIB["com/mojang/blaze3d/vertex/PoseStack"] = """public class PoseStack {
    public record Pose(org.joml.Matrix4f pose, org.joml.Matrix3f normal) {}
    public final org.joml.Matrix4f pose = new org.joml.Matrix4f();
    public Pose last() { return new Pose(pose, pose.get3x3(new org.joml.Matrix3f())); }
}"""


@unittest.skipUnless(JDK, "no JDK 16 or newer to compile the kit with")
class Baker(Temp):
    def test_a_mesh_is_baked_unmirrored_and_drawn_with_its_own_normals(self):
        classes = compile_templates(self, GECKOLIB, {"probe/kit/MeshModels": "kit/common/MeshModels.java"})
        out = run_java(self, classes, "probe.kit.Probe")
        self.assertIn("SAME true", out, "a second mob of the mod registers nothing twice")
        self.assertIn("COUNTS 0 1 1", out)
        # file x -4 is model x 4; a quarter turn about y takes (x, y, z) to (z, y, -x), then 1 block along x; 16 px a block
        rows = re.findall(r"^V (\S+) (\S+) (\S+) uv (\S+) (\S+) n (\S+) (\S+) (\S+)$", out, re.M)
        self.assertEqual([[float(v) + 0.0 for v in row] for row in rows], [
            [1.125, 0.5, -0.25, 0, 0, 0, 0, -1], [1.125, 0, -0.25, 0, 0.5, 0, 0, -1],
            [1.125, 0, 0.25, 0.5, 0.5, -1, 0, 0], [1.125, 0.5, 0.25, 0.5, 0, -1, 0, 0]])
        self.assertIn("DREW true", out)
        self.assertIn("CUBE false", out, "an ordinary cube is left to the renderer")


if __name__ == "__main__":
    unittest.main()
