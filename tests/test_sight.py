"""Fields of view with cuts, spots and margins worked out by hand (R-SIGHT)."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import numpy as np

from agent3d import Instance, Sight, cad
from agent3d.cli import main
from agent3d.sight import answer, edge_margins


def tan(degrees):
    return math.tan(math.radians(degrees))


def box(name, x, y, z):
    return Instance(name, (*x, *y, *z))


def run(sight, *bodies):
    return answer({part.id: part for part in bodies}, sight)


def ahead(**kwargs):
    """From the origin along +X, 60 wide and 40 high; left is +Y."""
    kwargs.setdefault("fov_deg", (60, 40))
    return Sight("eye", (0, 0, 0), "+X", kwargs.pop("reach_mm", 300), **kwargs)


def down(at, **kwargs):
    kwargs.setdefault("floor_mm", 0.0)
    kwargs.setdefault("up", "+X")
    return Sight("cliff", at, "-Z", 500, **kwargs)


# a thin wall 100 ahead that reaches 5 degrees into the field from the left
WALL = box("wall", (100, 100.1), (100 * tan(25) - 1e-6, 300), (-100, 100))


class Field(unittest.TestCase):
    def test_a_wall_cuts_a_known_number_of_degrees_from_one_side(self):
        record = run(ahead(), WALL)
        self.assertEqual(record["result"], "blocked")
        row, = record["bodies"]
        self.assertEqual((row["body"], row["nearest_mm"] >= 100), ("wall", True))
        # left: move that edge 5; the others cannot clear it before the whole field
        self.assertAlmostEqual(row["cut_deg"]["left"], 5, delta=0.01)
        self.assertEqual([row["cut_deg"][side] for side in ("right", "up", "down")],
                         [60, 40, 40])
        # 5 of 60 degrees across, more of it by solid angle at the edge
        self.assertTrue(5 < row["share_pct"] < 10, row)

    def test_a_cone_names_the_depth_and_the_direction(self):
        record = run(ahead(fov_deg=None, cone_deg=60), WALL)
        row, = record["bodies"]
        self.assertAlmostEqual(row["cut_deg"], 5, delta=0.01)
        self.assertEqual(row["toward_deg"], 270)

    def test_a_free_field_and_a_body_beyond_reach_and_behind(self):
        for sight, body in ((ahead(), box("side", (100, 101), (70, 90), (0, 10))),
                            (ahead(reach_mm=90), WALL),
                            (ahead(), box("behind", (-20, -10), (-5, 5), (-5, 5)))):
            with self.subTest(body.id):
                record = run(sight, body)
                self.assertEqual((record["result"], record["bodies"]), ("clear", []))
                self.assertLessEqual(record["step_deg"], 0.5)

    def test_ignore_and_the_eye_inside_a_body(self):
        window = box("window", (-1, 1), (-1, 1), (-1, 1))
        blocked = run(ahead(), window)
        self.assertEqual((blocked["result"], blocked["inside"]), ("blocked", ["window"]))
        self.assertEqual(run(ahead(ignore=("window",)), window)["result"], "clear")
        solid = cad.solid("shell", cad.box(-5, 5, -5, 5, -5, 5), None)
        self.assertEqual(run(ahead(), solid)["inside"], ["shell"])
        idle = run(ahead(ignore=("behind",)), box("behind", (-20, -10), (-5, 5), (-5, 5)))
        self.assertEqual(idle["ignored_for_nothing"], ["behind"])


class Fisheye(unittest.TestCase):
    def test_the_corners_of_an_equidistant_frame(self):
        # straight down from 100, 90 by 60: the corner lies hypot(45, 30) off the axis
        spot = run(down((0, 0, 100), fov_deg=(90, 60), lens="fisheye"))["spot"]
        off = math.hypot(45, 30)
        for key, expected in (("x_mm", 100 * tan(off) * 30 / off), ("y_mm", 100 * tan(off) * 45 / off)):
            self.assertAlmostEqual(spot[key][1], expected, delta=0.01)
        # a flat lens of the same angles ends at 100 tan 45 = 100, not 114.9
        self.assertAlmostEqual(run(down((0, 0, 100), fov_deg=(90, 60)))["spot"]["y_mm"][1], 100,
                               delta=0.01)

    def test_a_cut_from_one_side_and_an_eye_wider_than_180(self):
        low = box("wall", (100, 100.1), (100 * tan(25) - 1e-6, 300), (-1, 1))
        row, = run(ahead(lens="fisheye"), low)["bodies"]
        self.assertAlmostEqual(row["cut_deg"]["left"], 5, delta=0.01)
        behind = box("behind", (-101, -100), (400, 600), (-5, 5))  # about 101 off the axis
        self.assertEqual(run(ahead(lens="fisheye", fov_deg=(220, 60), reach_mm=900), behind)["result"],
                         "blocked")

    def test_a_cone_along_up_needs_no_up(self):
        record = run(Sight("c", (0, 0, 40), "-Z", 100, cone_deg=30, floor_mm=0.0),
                     box("plate", (5, 20), (-1, 1), (20, 21)))  # towards +X, the top of the cone
        self.assertEqual(record["bodies"][0]["toward_deg"], 0)
        self.assertEqual(run(down((0, 0, 40), up="+Z", fov_deg=(20, 20)))["result"], "unknown")


class Defects(unittest.TestCase):
    def test_an_eye_on_a_face_sees_out_and_not_in(self):
        for body in (box("b", (-10, 0), (-5, 5), (-5, 5)),
                     cad.solid("b", cad.box(-10, 0, -5, 5, -5, 5))):
            with self.subTest(shape=body.shape is not None):
                self.assertEqual(run(ahead(), body)["result"], "clear")
        for body in (box("b", (0, 10), (-5, 5), (-5, 5)),
                     cad.solid("b", cad.box(0, 10, -5, 5, -5, 5))):
            with self.subTest(shape=body.shape is not None):
                for reach in (300, 2):  # thicker than the reach, too
                    record = run(ahead(reach_mm=reach), body)
                    self.assertEqual((record["result"], record["bodies"][0]["share_pct"]),
                                     ("blocked", 100))
        inside = run(ahead(), box("b", (-1, 10), (-5, 5), (-5, 5)))
        self.assertEqual(inside["inside"], ["b"])

    def test_a_cell_diagonal_and_the_curved_bodies_looked_at(self):
        ball = cad.solid("k", cad.cad.Pos(0, 100, 0) * cad.cad.Sphere(10))
        record = run(ahead(), ball)
        self.assertEqual((record["result"], record["missed_below_mm"]), ("clear", 3.7))
        self.assertGreater(record["curved_mm"], 0)

    def test_behind_a_fisheye_is_not_in_it(self):
        spot = run(Sight("u", (0, 0, 50), "+Z", 400, fov_deg=(200, 40), up="+X",
                         lens="fisheye", floor_mm=0.0))["spot"]
        self.assertGreater(spot["nearest_ground_mm"], 200)

    def test_a_cone_body_that_reaches_the_axis_has_a_direction(self):
        half = box("h", (100, 101), (-300, 0.1), (-300, 300))  # -Y is right
        row, = run(Sight("c", (0, 0, 0), "+X", 300, cone_deg=40), half)["bodies"]
        self.assertEqual((row["cut_deg"], row["toward_deg"]), (20, 90))

    def test_a_table_at_the_floor_casts_no_shadow(self):
        table = box("table", (-300, 300), (-300, 300), (-10, 0))
        spot = run(Sight("s", (3.3, 1.7, 41.3), (1, 0.2, -1.3), 200, cone_deg=30,
                         floor_mm=0.0), table)["spot"]
        self.assertEqual(spot["shadowed_pct"], 0)


class Spot(unittest.TestCase):
    def test_a_tilted_cone(self):
        axis = (math.sin(math.radians(30)), 0, -math.cos(math.radians(30)))
        spot = run(Sight("c", (0, 0, 100), axis, 500, cone_deg=20, floor_mm=0.0))["spot"]
        for found, expected in zip(spot["x_mm"], (100 * tan(20), 100 * tan(40))):
            self.assertAlmostEqual(found, expected, delta=0.01)
        # the widest point of the ellipse (a·v)² = cos²10 |v|² over x
        s, k, c, h = 0.5, math.cos(math.radians(30)), math.cos(math.radians(10)), 100
        x = s * k * h / (c * c - s * s)
        widest = math.sqrt((x * s + h * k) ** 2 / c ** 2 - x * x - h * h)
        self.assertAlmostEqual(spot["y_mm"][1], widest, delta=0.01)
        self.assertAlmostEqual(spot["centre_mm"][0], 100 * tan(30), delta=0.01)
        self.assertAlmostEqual(spot["axis_mm"], 100 / k, delta=0.01)
        self.assertFalse(spot["open"])

    def test_a_tilted_pyramid(self):
        s, k = math.sin(math.radians(30)), math.cos(math.radians(30))
        spot = run(Sight("p", (0, 0, 100), (s, 0, -k), 500, fov_deg=(40, 20), up="+X",
                         floor_mm=0.0))["spot"]
        for found, expected in zip(spot["x_mm"], (100 * tan(20), 100 * tan(40))):
            self.assertAlmostEqual(found, expected, delta=0.01)
        far = 100 * tan(20) / (k - s * tan(10))  # the upper corners
        for found, expected in zip(spot["y_mm"], (-far, far)):
            self.assertAlmostEqual(found, expected, delta=0.01)

    def test_an_open_spot_is_cut_at_reach(self):
        record = run(Sight("o", (0, 0, 50), "+X", 200, cone_deg=40, floor_mm=0.0))
        spot = record["spot"]
        self.assertEqual((spot["open"], spot["cut_at_mm"]), (True, 200))
        self.assertAlmostEqual(spot["farthest_ground_mm"], math.sqrt(200 ** 2 - 50 ** 2), delta=0.01)
        self.assertNotIn("centre_mm", spot)
        high = run(Sight("o", (0, 0, 50), "+Z", 200, cone_deg=40, up="+X", floor_mm=0.0))
        self.assertIn("reach_mm", high["no_spot"])

    def test_a_body_on_the_way_to_the_floor_shadows_it(self):
        half = box("plate", (0, 50), (-50, 50), (20, 21))  # over the +X half of the spot
        record = run(down((0, 0, 40), cone_deg=30), half)
        self.assertEqual(record["result"], "blocked")
        self.assertAlmostEqual(record["spot"]["shadowed_by"]["plate"], 50, delta=1)


class Edge(unittest.TestCase):
    def test_the_margins_of_a_square_spot(self):
        # spot x 30..70, y -10..10; wheels at (0, ±50); travel along +X
        spot = [(x, y) for x in (30, 70) for y in (-10, 10)]
        rows = edge_margins(np.array(spot, float),
                            np.array([(0, 50), (0, -50)], float),
                            (1, 0, 0), (0, 45, 60))
        root = math.sqrt(3)
        self.assertEqual([row["edge_deg"] for row in rows], [0, 45, -45, 60, -60])
        for row, (first, whole) in zip(rows, ((70, 30), (30, -30), (30, -30),
                                              (70 - 40 * root, 30 - 60 * root),
                                              (70 - 40 * root, 30 - 60 * root))):
            self.assertAlmostEqual(row["first_mm"], first, delta=0.01)
            self.assertAlmostEqual(row["all_mm"], whole, delta=0.01)

    def test_the_wheels_of_a_scene(self):
        wheels = [Instance(name, (-30, 30, y - 5, y + 5, 0, 60),
                           shape=cad.cad.Pos(0, y, 30) * cad.cad.Rot(90, 0, 0)
                           * cad.cad.Cylinder(30, 10))
                  for name, y in (("left", 50), ("right", -50))]
        # up="+X": the picture is high along X (±20) and wide along Y (±10)
        sight = down((50, 0, 40), fov_deg=(2 * math.degrees(math.atan(0.25)),
                                                    2 * math.degrees(math.atan(0.5))),
                     wheels=("left", "right"), forward="+X", edge_deg=(0, 45))
        record = run(sight, *wheels)
        self.assertEqual(record["result"], "clear")
        # under the axles, y from 45 to 55: at 45° the outer corner gets there first
        for row, (first, whole) in zip(record["edge"], ((70, 30), (25, -35), (25, -35))):
            self.assertAlmostEqual(row["first_mm"], first, delta=0.3)
            self.assertAlmostEqual(row["all_mm"], whole, delta=0.3)
        raised = run(down((50, 0, 40), cone_deg=20, floor_mm=-5.0, wheels=("left",),
                          forward="+X"), *wheels)
        self.assertIn("does not stand on the floor", raised["no_edge"])


MODEL = '''from agent3d import Instance, Scene, Sight, State

def load():
    parts = (Instance("wall", (100, 101, -50, 50, -50, 50)),)
    sights = tuple(Sight(name, (0, 0, 0), axis, 200, cone_deg=20, state="built")
                   for name, axis in (("front", "+X"), ("back", "-X")))
    return Scene("m", parts, sights=sights%s), {"built": State("built", installed=("wall",))}, {}
'''


class Command(unittest.TestCase):
    def run_sight(self, *args, model=MODEL % ""):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(model, encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                code = main(["sight", "--project", folder, "--json", *args])
        return code, json.loads(out.getvalue())

    def test_a_body_is_seen_in_the_shape_of_the_state(self):
        moved = MODEL.replace(
            'State("built", ', 'State("built", shapes={"wall": cad.box(0, 1, 190, 191, 0, 1)}, ')
        moved = moved.replace("import Instance", "import cad, Instance")
        self.assertNotEqual(moved, MODEL)
        code, answered = self.run_sight(model=moved % "")
        self.assertEqual((code, answered["summary"]), (0, {"clear": 2}), answered)

    def test_answers_filters_and_refuses(self):
        code, answered = self.run_sight()
        self.assertEqual((code, answered["summary"]), (0, {"blocked": 1, "clear": 1}))
        self.assertEqual(answered["problems"],
                         [{"sight": "front", "result": "blocked", "bodies": ["wall"]}])
        self.assertEqual(self.run_sight("--sight", "b*")[1]["summary"], {"clear": 1})
        self.assertEqual(self.run_sight("--sight", "none")[0], 1)
        wrong = MODEL.replace("cone_deg=20", 'cone_deg=20, ignore=("lid",)') % ""
        code, refused = self.run_sight(model=wrong)
        self.assertEqual((code, "lid" in refused["reason"]), (2, True))
        for old, new, said in (
                ("cone_deg=20", "cone_deg=20, edge_deg=45", "edge_deg is a tuple"),
                ("cone_deg=20", 'cone_deg=20, floor_mm=0, wheels=("wall",), forward=(0, 0, 1)',
                 "horizontal"),
                ("sights=sights%s", 'sights=Sight("s", (0, 0, 0), "+X", 9, cone_deg=9)%s',
                 "with the comma"),
                ('installed=("wall",))', "installed=())", "neither installs")):
            with self.subTest(new):
                code, refused = self.run_sight(model=MODEL.replace(old, new) % "")
                self.assertEqual(code, 2)
                self.assertIn(said, refused["reason"])
        two = MODEL.replace('installed=("wall",))}', 'installed=("wall",)), "o": State("o", '
                            'installed=("wall",))}') % ""
        self.assertIn("names the state", self.run_sight("--state", "o", model=two)[1]["reason"])
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(
                MODEL.replace("cone_deg=20", 'fov_deg=(20, 20), up="+X"') % "", encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()) as noise:
                code = main(["picture", "--project", folder, "--sight", "f*", "--out",
                             f"{folder}/p.png", "--json"])
            self.assertEqual((code, "Traceback" in noise.getvalue()), (2, False))
            self.assertIn("lies along the axis", json.loads(out.getvalue())["reason"])
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(MODEL % "", encoding="utf-8")
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                drawn = main(["picture", "--project", folder, "--sight", "f*", "--out",
                              f"{folder}/p.png", "--json"])
            self.assertEqual((drawn, Path(folder, "p.png").is_file()), (0, True))
        flat = MODEL.replace("cone_deg=20", "fov_deg=(180, 20)") % ""
        self.assertIn("below 180", self.run_sight(model=flat)[1]["reason"])


if __name__ == "__main__":
    unittest.main()
