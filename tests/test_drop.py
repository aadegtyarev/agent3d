"""Soft travel and g of a fall with answers worked out by hand (R-DROP)."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import numpy as np

from agent3d import Body, Drop, Instance, Soft, cad, rest
from agent3d.cli import main
from agent3d.drop import GRAVITY, Fall, Stops, answer, estimate, judge, peak_force

DOWN = (0.0, 0.0, -1.0)


def box(name, x, y, z, mass=1.0):
    return Instance(name, (*x, *y, *z), body=Body(mass_g=mass))


def fall(parts, drop, *directions):
    clouds, errors = rest._clouds(parts)
    units = np.array(directions, float)
    return Fall(Stops(clouds, errors, drop), units / np.linalg.norm(units, axis=1, keepdims=True))


def drop(*soft, **kwargs):
    kwargs.setdefault("height_mm", 500)
    kwargs.setdefault("travel_mm", 5)
    return Drop(soft=soft, **kwargs)


def padded():
    """A 20 mm cube with a soft plate of 8 mm on each face, not on the edges."""
    half, out = (-10, 10), {"-": (-18, -10), "+": (10, 18)}
    plates = [box(f"{sign}{axis}", *(out[sign] if a == axis else half for a in "xyz"))
              for axis in "xyz" for sign in "-+"]
    names = tuple(p.id for p in plates)
    return [box("cube", half, half, half), *plates], Soft(names)


class Travel(unittest.TestCase):
    def test_the_least_is_at_a_bare_corner_between_the_plates(self):
        parts, soft = padded()
        found = answer(parts, drop(soft, travel_mm=5))
        self.assertEqual(found["least_travel_mm"], round(8 / math.sqrt(3), 2))  # not a grid direction
        self.assertEqual(found["result"], "short")
        self.assertEqual(found["shallow"], {"cube": 4.62})
        worst = found["worst"][0]
        self.assertEqual((worst["travel_mm"], worst["ends_on"]), (4.62, "cube"))
        self.assertEqual(sorted(map(abs, worst["down"])), [0.577] * 3)
        self.assertEqual(answer(parts, drop(soft, travel_mm=4.6))["result"], "enough")
        flat = fall(parts, drop(soft), DOWN)
        self.assertAlmostEqual(flat.travel[0], 8)

    def test_a_side_without_a_plate_is_bare(self):
        parts = [box("cube", (-10, 10), (-10, 10), (-10, 10)),
                 box("pad", (-10, 10), (-10, 10), (-15, -10))]
        found = answer(parts, drop(Soft(("pad",)), limit_g=150))
        self.assertEqual((found["least_travel_mm"], found["result"]), (0, "short"))
        self.assertEqual(found["worst"][0]["g_from"], "bare hard contact")
        self.assertIsNone(found["worst"][0]["first_soft"])
        below = fall(parts, drop(Soft(("pad",))), DOWN)
        self.assertAlmostEqual(below.travel[0], 5)
        self.assertEqual(below.end(0)[0], "cube")
        limited = fall(parts, drop(Soft(("pad",), travel_mm=3)), DOWN)
        self.assertAlmostEqual(limited.travel[0], 3)
        self.assertEqual(limited.end(0)[0], "pad")

    def test_a_wall_of_a_soft_body_does_not_squeeze_away(self):
        parts = [box("board", (-1, 1), (-1, 1), (0, 5)), box("shell", (-10, 10), (-10, 10), (-10, -7))]
        below = fall(parts, drop(Soft(("shell",), wall_mm=3)), DOWN)
        self.assertAlmostEqual(below.travel[0], 7)  # 10 from the outside to the board
        flush = [box("board", (-1, 1), (-1, 1), (-10, -5)), parts[1]]
        self.assertAlmostEqual(fall(flush, drop(Soft(("shell",), wall_mm=3)), DOWN).travel[0], 0)

    def test_walls_add_up_and_count_for_what_stands_apart_from_them(self):
        def cube(name, half):
            return box(name, *[(-half, half)] * 3)

        nested = [cube("core", 20), cube("in", 27), cube("out", 34)]
        walls = drop(Soft(("in", "out"), wall_mm=3))
        told = answer(nested, walls)
        self.assertEqual(told["least_travel_mm"], 8)  # 14 less two walls
        self.assertEqual(told["worst"][0]["walls_mm"], {"in": 3, "out": 3})
        parts = [cube("core", 10), cube("tyre", 20), cube("out", 30)]
        behind = drop(Soft(("out",), wall_mm=3), Soft(("tyre",), travel_mm=3))
        self.assertEqual(answer(parts, behind)["least_travel_mm"], 10)  # 3 of the tyre, 10 - 3

    def test_a_wall_counts_only_where_it_can_come_before_the_thing(self):
        shell = box("shell", (-10, 10), (-10, 10), (10, 13))  # above, with an air gap
        walls = drop(Soft(("shell",), wall_mm=3))
        board = box("board", (-1, 1), (-1, 1), (0, 5))
        self.assertAlmostEqual(fall([board, shell], walls, (0, 0, 1)).travel[0], 8 - 3)
        # a ski under the shell, on a pad: the wall is not between the floor and the ski
        ski, pad = box("ski", (8, 12), (-1, 1), (5, 10)), box("pad", (8, 12), (-1, 1), (-5, 5))
        walls = drop(Soft(("shell",), wall_mm=3), Soft(("pad",)))
        self.assertAlmostEqual(fall([ski, pad, shell], walls, DOWN).travel[0], 10)

    def test_a_sprung_foot_gives_along_its_axis_up_to_45_degrees(self):
        thin = (-0.001, 0.001)
        parts = [box("block", thin, thin, (0, 1)), box("foot", thin, thin, (-10, -9))]
        sprung = drop(Soft(("foot",), axis="+Z", travel_mm=7))
        at = [(math.sin(math.radians(a)), 0, -math.cos(math.radians(a))) for a in (0, 30, 44.9, 45.1)]
        travel = fall(parts, sprung, *at).travel
        for found, expected in zip(travel, (7, 7 * math.cos(math.radians(30)),
                                            7 * math.cos(math.radians(44.9)), 0)):
            self.assertAlmostEqual(found, expected, delta=0.01)
        # the worst of the whole cone is on its edge, outside it
        self.assertLess(answer(parts, sprung)["least_travel_mm"], 0.01)

    def test_a_radial_group_gives_across_its_axis_up_to_45_degrees_from_the_plane(self):
        thin = (-0.001, 0.001)
        parts = [box("block", thin, thin, (0, 1)), box("wheel", thin, thin, (-10, -9))]
        sprung = drop(Soft(("wheel",), radial="+Y", travel_mm=7))
        # the floor's push turned out of the plane, about X: a = 0, 30, 44.9 and 45.1 degrees
        at = [(0, -math.sin(math.radians(a)), -math.cos(math.radians(a))) for a in (0, 30, 44.9, 45.1)]
        at += [(math.sin(math.radians(30)), 0, -math.cos(math.radians(30)))]  # about Y: still in the plane
        travel = fall(parts, sprung, *at).travel
        for found, expected in zip(travel, (7, 7 * math.cos(math.radians(30)),
                                            7 * math.cos(math.radians(44.9)), 0, 7)):
            self.assertAlmostEqual(found, expected, delta=0.01)
        # along the axis it is hard
        self.assertAlmostEqual(fall(parts, sprung, (0, -1, 0)).travel[0], 0)
        self.assertLess(answer(parts, sprung)["least_travel_mm"], 0.01)  # the edge of the cone

    def test_a_virtual_axis_of_two_bodies_gives_as_one(self):
        parts = [box("block", (-5, 5), (-5, 5), (0, 5)), box("cup", (-2, 2), (-2, 2), (-6, -2)),
                 box("ball", (-1, 1), (-1, 1), (-9, -6))]
        found = fall(parts, drop(Soft(("cup", "ball"), axis=(0, 0, 2), travel_mm=4)), DOWN)
        self.assertAlmostEqual(found.travel[0], 4)
        self.assertEqual(found.end(0)[0], "ball")


class Sampled(unittest.TestCase):
    def test_no_direction_is_worse_than_the_least_said(self):
        random = np.random.default_rng(1)
        for case in range(5):
            parts = []
            for name in ("a", "b", "cup", "pad", "tyre", "wheel"):
                low = random.uniform(-20, 10, 3)
                high = low + random.uniform(2, 15, 3)
                parts.append(box(name, *zip(low, high)))
            soft = (Soft(("pad",), wall_mm=2), Soft(("tyre",), travel_mm=3, wall_mm=1),
                    Soft(("cup",), axis=random.uniform(-1, 1, 3).tolist(), travel_mm=6),
                    Soft(("wheel",), radial=random.uniform(-1, 1, 3).tolist(), travel_mm=4))
            said = answer(parts, drop(*soft))["least_travel_mm"]
            sampled = fall(parts, drop(*soft), *random.normal(size=(200000, 3))).travel.min()
            self.assertLessEqual(said, sampled + 0.006, case)
            self.assertAlmostEqual(said, sampled, delta=0.3, msg=case)


    def test_a_wall_that_rides_on_a_spring_comes_under_the_thing(self):
        parts = [box("board", (-5, 5), (-5, 5), (0, 10)), box("foot", (6, 8), (-1, 1), (-38, -36)),
                 box("cap", (2, 12), (-5, 5), (-44, -40))]
        soft = drop(Soft(("cap",), wall_mm=3), Soft(("foot",), axis="+Z", travel_mm=50))
        self.assertEqual(fall(parts, soft, (0.423, 0, -0.906)).end(0)[2], {"cap": 3})

    def test_the_row_names_the_body_of_a_group_that_has_the_wall_before_it(self):
        parts = [box("ball", (-20, -10), (0, 10), (-30, 0)), box("cup", (10, 20), (0, 10), (-29, 0)),
                 box("shell", (10, 20), (0, 10), (-40, -36))]
        soft = drop(Soft(("ball", "cup"), axis="+Z", travel_mm=5), Soft(("shell",), wall_mm=3))
        found = fall(parts, soft, DOWN)
        self.assertEqual((round(float(found.travel[0]), 2), found.end(0)[0]), (13, "cup"))
        self.assertEqual(found.end(0)[2], {"shell": 3})

    def test_nothing_is_below_the_least_where_walls_begin_to_count(self):
        random = np.random.default_rng(3)
        for case in range(6):
            parts = []
            for name in ("a", "b", "cup", "pad", "tyre", "wheel"):
                low = random.uniform(-40, 20, 3)
                parts.append(box(name, *zip(low, low + random.uniform(2, 30, 3))))
            parts.append(box("frame", *[(-45, 45)] * 3))
            soft = (Soft(("pad",), wall_mm=4), Soft(("tyre",), wall_mm=3, travel_mm=9),
                    Soft(("cup",), axis=random.uniform(-1, 1, 3).tolist(), travel_mm=6),
                    Soft(("frame",)))
            said = answer(parts, drop(*soft))["least_travel_mm"]
            sampled = fall(parts, drop(*soft), *random.normal(size=(200000, 3))).travel.min()
            self.assertLessEqual(said, sampled + 0.08, case)


class Energy(unittest.TestCase):
    """A mass of 1 kg falls 500 mm."""

    def plate(self, **kwargs):
        parts = [box("mass", (-10, 10), (-10, 10), (0, 10), 990),
                 box("pad", (-10, 10), (-10, 10), (-40, 0), 10)]
        return parts, drop(Soft(("pad",), **kwargs), limit_g=150)

    def estimate(self, **kwargs):
        parts, d = self.plate(**kwargs)
        found = fall(parts, d, DOWN)
        return estimate(found, 0, d, 1000.0), found, d

    def test_a_linear_spring_is_a_quadratic_equation(self):
        k, m = 100.0, GRAVITY  # N/mm, N
        known, _, _ = self.estimate(force=((0, 0), (40, 4000)))
        self.assertAlmostEqual(known["g"], 1 + math.sqrt(1 + 2 * k * 500 / m), places=6)

    def test_a_constant_force(self):
        known, found, d = self.estimate(force=((0, 500), (40, 500)))
        self.assertAlmostEqual(known["g"], 500 / GRAVITY)
        self.assertEqual(judge(float(found.travel[0]), known, d)[0], "enough")

    def test_the_travel_is_used_up_before_the_energy(self):
        known, found, d = self.estimate(force=((0, 0), (40, 4000)), travel_mm=2)
        self.assertEqual(known, dict(bottoms_out=True, g_from="force curves"))
        self.assertEqual(judge(float(found.travel[0]), known, d)[0], "short")

    def test_two_springs_one_later_than_the_other(self):
        curve = np.array([(0, 0), (20, 2000)], float)
        force = peak_force(1000, 500, 20, [(0.0, 1.0, curve), (4.0, 1.0, curve)])
        # 50 d² + 50 (d - 4)² = m (500 + d)
        a, b, c = 100.0, -400 - GRAVITY, 800 - 500 * GRAVITY
        d = (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a)
        self.assertAlmostEqual(force, 100 * d + 100 * (d - 4))

    def test_at_an_angle_the_floor_takes_more_force(self):
        curve = np.array([(0, 300), (20, 300)], float)
        force = peak_force(1000, 500, 20, [(0.0, 0.8, curve)])
        self.assertAlmostEqual(force, 300 / 0.8)

    def test_without_curves_or_masses_only_the_bound_is_said(self):
        parts, d = self.plate()
        below = fall(parts, d, DOWN)
        self.assertEqual(estimate(below, 0, d, 1000.0),
                         dict(g_at_least=540 / 40, g_from="travel alone"))
        self.assertEqual(judge(40.0, estimate(below, 0, d, 1000.0), d)[0], "unknown")
        guess = drop(Soft(("pad",)), limit_g=150, efficiency=0.5)
        self.assertAlmostEqual(estimate(below, 0, guess, None)["g"], 27)  # 540 / (0.5 * 40)
        self.assertEqual(judge(40.0, estimate(below, 0, guess, None), guess)[0], "enough")
        self.assertEqual(judge(5.0, dict(g_at_least=200), d)[0], "short")
        parts, d = self.plate(force=((0, 500), (40, 500)))
        parts[0] = Instance("mass", parts[0].bounds)
        found = answer(parts, d)
        self.assertIn("mass", found["not_known"])
        self.assertFalse(any("position" in one for one in found["worst"]))
        self.assertNotIn("mass_g", found)


class Said(unittest.TestCase):
    def test_what_the_answer_is_silent_on_is_named(self):
        parts = [box("cube", (-5, 5), (-5, 5), (-5, 5), 0), box("pad", (-5, 5), (-5, 5), (-12, -5), 0)]
        found = answer(parts, drop(Soft(("pad", "gone"), travel_mm=3)))
        self.assertEqual(found["soft_absent"], ["gone"])
        self.assertEqual(found["not_known"], "the bodies weigh nothing")

    def test_a_row_short_only_by_the_curve_says_so(self):
        ball = cad.solid("ball", cad.cad.Sphere(20), Body(mass_g=10))
        shell = box("shell", (-30, 30), (-30, 30), (-30, 30))
        found = answer([ball, shell], drop(Soft(("shell",), travel_mm=20), travel_mm=10))
        self.assertEqual(found["worst"][0]["note"], "short by no more than curved_mm")

    def test_the_stable_positions_are_rows_of_worst(self):
        parts, soft = padded()
        found = answer(parts, drop(soft))
        positions = sorted(one["position"] for one in found["worst"] if "position" in one)
        self.assertEqual(positions, list(range(len(rest.rest(parts)["positions"]))))


class Command(unittest.TestCase):
    model = """
from agent3d import Body, Drop, Instance, Scene, Soft, State
def load():
    parts = (Instance("cube", (-5, 5, -5, 5, -5, 5), body=Body(mass_g=10)),
             Instance("pad", (-5, 5, -5, 5, -12, -5), body=Body(mass_g=1)),
             Instance("keep_out", (-50, 50, -50, 50, -50, 50), body=Body(made="virtual")))
    state = State("built", installed=("cube", "pad", "keep_out"))
    return Scene("m", parts%s), {"built": state}, {}
"""

    def run_drop(self, declared):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(self.model % declared)
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["drop", "--project", folder])
            return code, json.loads(out.getvalue() or "{}")

    def test_it_answers(self):
        code, found = self.run_drop(', drop=Drop(700, 7, soft=(Soft(("pad",), travel_mm=3),))')
        self.assertEqual((code, found["result"], found["state"]), (0, "short", "built"))
        self.assertEqual(found["mass_g"], 11)
        self.assertTrue(any("position" in one for one in found["worst"]))
        self.assertIn("table edge", found["limitation"])

    def test_what_is_wrong_is_refused(self):
        for declared, said in (
                ("", "declares no fall"),
                (', drop=Drop(700, 7, soft=Soft(("pad",)))', "comma"),
                (', drop=Drop(700, 7, soft=(Soft(("no",)),))', "IDs of the scene"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",), axis="+Z"),))', "travel_mm or force"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",), force=((2, 1), (1, 5))),))', "grow"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",), force=((5, 1),), travel_mm=6),))',
                 "short of travel_mm"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",)),))', "say how far it gives"),
                (', drop=Drop(700, 7, soft=(("pad",),))', "Soft(…) records"),
                (', drop=dict(height_mm=700)', "write drop=Drop"),
                (', drop=Drop(700, 0)', "travel_mm"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",), axis="+Z", radial="+Y", travel_mm=3),))',
                 "exclude each other"),
                (', drop=Drop(700, 7, soft=(Soft(("pad",), radial="+Y", wall_mm=2),))', "wall_mm"),
                (', drop=Drop(700, 7, tilt_deg=120)', "from 0 to 90"),
                (', drop=Drop(700, 7, spin_rad_s=5)', "give tilt_deg")):
            code, found = self.run_drop(declared)
            self.assertEqual(code, 2, declared)
            self.assertIn(said, found["reason"])


if __name__ == "__main__":
    unittest.main()
