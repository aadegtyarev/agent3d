"""A path with a turning step, against answers known by geometry."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent3d import Body, Instance, Operation, Scene, State, Step
from agent3d.answer import Refusal
from agent3d.checks.engine import evaluate
from agent3d.checks.runner import run
from agent3d.project import read

import build123d as bd
from agent3d import cad
from agent3d.checks import challenge, memo, turning
import numpy as np

PETG = Body(material="petg", made="printed", hole=False, measured=True)
TIP = math.hypot(50, 2.5)
"""how far the corner of the bar gets from its axis"""


def turn(deg, around="+Z", about=(0, 0, 0), **shift):
    return Step(angle_deg=deg, about=about, turn_axis=around, **shift)


def answer(moving, fixed, *steps, body=None):
    parts = tuple(cad.solid(name, shape, body) for name, shape in
                  (("m", moving), ("f", fixed)))
    return evaluate(Scene("m", parts), State("s", ("m", "f")), ("m",),
                    Operation("o", steps), limit=0.0)


def bar():
    return cad.box(0, 50, -2.5, 2.5, 0, 5)


def post(radius):
    """A round post at 90 degrees from the bar."""
    return bd.Pos(0, radius, 2.5) * bd.Cylinder(2, 5)


class Gaps(unittest.TestCase):
    def gap(self, out, true):
        row, = out["gaps"]
        self.assertEqual((out["result"], out["witnesses"]), ("clear", []), row)
        self.assertLessEqual(row["gap_mm"], true + 1e-6)
        self.assertGreater(row["gap_mm"], true - 0.05)
        return row

    def test_a_bar_swings_past_a_post(self):
        row = self.gap(answer(bar(), post(53), turn(180)), 53 - 2 - TIP)
        self.assertAlmostEqual(row["angle_deg"], 90 - math.degrees(math.atan2(2.5, 50)), delta=1)

    def test_a_door_in_its_frame_and_an_axis_far_away(self):
        jamb = cad.box(40.5, 45, -10, 10, 0, 60)
        self.gap(answer(cad.box(0, 40, 0, 4, 0, 60), jamb, turn(-90)), 40.5 - math.hypot(40, 4))
        stop = cad.box(-.5, .5, math.hypot(1001, 1) + .3, 1004, 0, 2)
        self.gap(answer(cad.box(999, 1001, -1, 1, 0, 2), stop, turn(180)), 0.3)

    def test_a_leg_passes_a_slot_with_play(self):
        floor = cad.box(-40, 40, -20, 20, -31, -29) - cad.box(-30, 30, -4.3, 4.3, -32, -28)
        self.gap(answer(cad.box(-2, 2, -4, 4, -40, 0), floor, turn(30, "+Y")), 0.3)


class Overlaps(unittest.TestCase):
    def onset(self, out, degrees):
        row, = out["witnesses"]
        self.assertEqual(out["result"], "blocked")
        self.assertAlmostEqual(row["angle_deg"], degrees, delta=0.11)
        self.assertGreater(row["overlap_mm3"], 0)

    def test_a_hundredth_of_a_millimetre_in_the_middle_of_an_arc(self):
        radius, far = TIP - 0.01 + 2, math.degrees(math.atan2(2.5, 50))
        # the corner is inside the post within this angle of it
        cosine = (radius ** 2 + TIP ** 2 - 4) / (2 * radius * TIP)
        self.onset(answer(bar(), post(radius), turn(180)),
                   90 - far - math.degrees(math.acos(cosine)))

    def test_a_thin_needle_does_not_step_over_a_thin_pin(self):
        pin = cad.box(70, 70.04, -.02, .02, -1, 1).rotate(bd.Axis.Z, 37.3)
        self.onset(answer(cad.box(0, 80, -.02, .02, 0, .04), pin, turn(170)),
                   37.3 - math.degrees(math.asin(.04 / 70)))

    def test_a_straight_step_goes_on_from_where_the_turn_ended(self):
        wall = cad.box(-20, -18, 0, 60, 0, 5)
        out = answer(bar(), wall, turn(90), Step("-X", 30))
        row, = out["witnesses"]
        self.assertEqual((out["result"], row["step"]), ("blocked", 2))


class Contact(unittest.TestCase):
    def touches(self, out):
        row, = out["gaps"]
        self.assertEqual((out["result"], row["gap_mm"]), ("clear", 0.0), out)
        self.assertIn("no overlap seen", row["note"])

    def test_a_box_tilted_about_its_edge_and_a_wheel_on_the_floor(self):
        floor = cad.box(-100, 200, -50, 50, -5, 0)
        box = cad.box(0, 60, -10, 10, 0, 20)
        self.touches(answer(box, floor, turn(-90, "+Y")))
        wheel = bd.Pos(0, 0, 10) * bd.Rot(90, 0, 0) * bd.Cylinder(10, 5)
        self.touches(answer(wheel, floor, turn(360, "+Y", (0, 0, 10))))

    def test_touching_bodies_that_need_a_margin_are_at_risk(self):
        floor = cad.box(-100, 100, -100, 100, -5, 0)
        out = answer(cad.box(-50, 50, -50, 50, 0, 4), floor, turn(180), body=PETG)
        self.assertEqual((out["result"], out["risks"][0]["gap_mm"]), ("at_risk", 0.0))

    def test_a_contact_that_moves_over_a_long_way_is_unknown_not_clear(self):
        wheel = bd.Pos(0, 0, 10) * bd.Rot(90, 0, 0) * bd.Cylinder(10, 5)  # it rolls
        out = answer(wheel, cad.box(-20, 400, -20, 20, -5, 0),
                     turn(360, "+Y", (0, 0, 10), axis="+X", stroke=300))
        self.assertEqual(out["result"], "unknown")
        self.assertIn("poses", out["unresolved"][0]["reason"])


def hinged_lid(play):
    """A 100 mm lid on two 3 mm pins, and its box with a rim the lid rests on."""
    y = lambda shape: bd.Rot(90, 0, 0) * shape
    pin = lambda at: bd.Pos(0, at, 0) * y(bd.Cylinder(1.5, 6))
    lid = (cad.box(4, 104, -29, 29, 0, 3) + cad.box(-1.4, 5, -29, 29, -1.4, 1.4)
           + pin(-30) + pin(30))
    base = (cad.box(-4, 106, -33, 33, -40, -2) - cad.box(5, 100, -29, 29, -38, 0)
            - cad.box(-5, 5, -29.3, 29.3, -8, 0) + cad.box(-4, 4, -33, -29.3, -3, 4)
            + cad.box(-4, 4, 29.3, 33, -3, 4) + cad.box(96, 106, -33, 33, -3, 0))
    for at in (-30, 30):
        base -= bd.Pos(0, at, 0) * y(bd.Cylinder(1.5 + play, 6.6))
    return lid, base


class Hinges(unittest.TestCase):
    def test_a_lid_on_pins_is_answered_with_any_play(self):
        for play in (0, 0.05, 0.1, 0.2):
            with self.subTest(play):
                lid, base = hinged_lid(play)
                out = answer(lid, base, turn(-120, "+Y"))
                self.assertEqual((out["result"], out["unresolved"]), ("clear", []))

    def test_a_lever_on_a_pin_meets_its_stop(self):
        lever = bd.Pos(0, 0, 1) * bd.Cylinder(3, 8) + cad.box(0, 25, -1, 1, 3, 5)
        stop = (cad.box(15, 18, 0, 2, 2.4, 6) + cad.box(6, 18, 0, 2, 2.0, 2.4)).rotate(bd.Axis.Z, 100)
        seat = cad.box(-15, 15, -15, 15, -2.4, 2.4) - bd.Cylinder(3.03, 20)
        out = answer(lever, seat + stop, turn(170))
        row, = out["witnesses"]
        self.assertAlmostEqual(row["angle_deg"], 100 - math.degrees(math.asin(1 / 15)), delta=0.2)


class Honest(unittest.TestCase):
    def test_solids_that_miss_what_the_triangles_share_are_unknown(self):
        ball = bd.Pos(10, 0, 0) * bd.Sphere(3)
        with patch.object(cad, "volume", lambda shape: 0.0):  # a boolean that fails
            out = answer(ball, cad.box(-3, 3, 8, 20, -3, 3), turn(90))
        self.assertEqual(out["result"], "unknown")
        self.assertIn("the solids do not", out["unresolved"][0]["reason"])

    def test_an_overlap_within_the_limit_is_said(self):
        parts = tuple(cad.solid(name, shape) for name, shape in (
            ("m", cad.box(0, 10, 0, 10, -0.02, 4)), ("f", cad.box(-20, 20, -20, 20, -3, 0))))
        out = evaluate(Scene("m", parts), State("s", ("m", "f")), ("m",),
                       Operation("o", (turn(10),)), limit=5.0)
        self.assertIn("2 mm3, within the limit", out["gaps"][0]["note"])

    def test_a_search_that_stops_says_that_the_gap_is_coarse(self):
        shaft = bd.Cylinder(3, 20) + cad.box(0, 40, -1, 1, 8, 10)
        with patch.object(turning, "EXACT_MAX", 3):
            out = answer(shaft, bd.Cylinder(6, 8) - bd.Cylinder(3.2, 8), turn(90))
        self.assertIn("too low", out["gaps"][0]["note"])
        self.assertLessEqual(out["gaps"][0]["gap_mm"], 0.2)


class Reports(unittest.TestCase):
    def scene(self, x):
        return Scene("box", (Instance("a", (0, 1, 0, 1, 0, 1)), Instance("b", (x, x + 1, 5, 6, 0, 1))))

    def test_a_straight_step_reads_as_before(self):
        self.assertEqual(repr(Step("+X", 2.0)), "Step(axis='+X', stroke=2.0, mode='sweep')")
        self.assertIn("angle_deg=90", repr(turn(90)))

    def test_a_listed_body_that_left_is_recalculated(self):
        states = {"s": State("s", ("a", "b"))}
        request = dict(state="s", group=("a",), limit_mm3=0.0,
                       paths=[Operation("o", (turn(90),))])
        first = run("p", self.scene(3.0), states, {"r": request})
        self.assertEqual([row["obstacle"] for row in first["results"]["r"]["gaps"]], ["b"])
        same = run("p", self.scene(3.0), states, {"r": request}, base=first)
        self.assertEqual(same["carried_over"], ["r"])
        gone = run("p", self.scene(100.0), states, {"r": request}, base=first)
        self.assertEqual((gone["carried_over"], gone["results"]["r"]["gaps"]), ([], []))

    def test_the_picture_poses_the_body_at_the_found_place(self):
        from agent3d.visual import picture
        parts = (cad.solid("m", bar()), cad.solid("f", post(51)))
        operation = Operation("o", (turn(180),))
        row = dict(step=1, angle_deg=90.0, bodies=["m", "f"])
        posed = picture.posed(parts, row, ("m",), operation)
        self.assertAlmostEqual(posed[0].shape.bounding_box().max.Y, 50, places=4)
        del row["angle_deg"]
        nearest = picture.posed(parts, row, ("m",), operation)
        self.assertAlmostEqual(nearest[0].shape.distance_to(parts[1].shape), 0, places=4)


    def test_challenge_says_that_it_does_not_doubt_a_turn(self):
        parts = (cad.solid("m", bar()), cad.solid("f", post(53)))
        request = dict(state="s", group=("m",), limit_mm3=0.0,
                       paths=[Operation("swing", (turn(180),))])
        out = challenge.challenge(Scene("m", parts), {"s": State("s", ("m", "f"))},
                                  {"r": request})
        self.assertIn("turning step", out["not_challenged"]["r"])


class Kept(unittest.TestCase):
    """The answer of a pair in a turning step is kept between runs of `check`."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "meets.sqlite"

    def ask(self, radius=53, deg=180, store=True):
        """(the answer, how many pairs were computed)"""
        with patch.object(turning, "Pair", wraps=turning.Pair) as pair, \
                memo.store(self.file if store else None):
            return answer(bar(), post(radius), turn(deg)), pair.call_count

    def test_a_repeat_run_computes_no_pair_and_says_the_same(self):
        first, computed = self.ask()
        again, recomputed = self.ask()
        self.assertEqual((computed, recomputed), (1, 0))
        self.assertEqual(json.dumps(first), json.dumps(again))

    def test_a_body_moved_half_a_millimetre_or_another_angle_is_computed(self):
        first, _ = self.ask()
        for options in ({"radius": 53.5}, {"deg": 86}):
            with self.subTest(options):
                out, computed = self.ask(**options)
                self.assertEqual(computed, 1)
                self.assertNotEqual(out["gaps"][0]["gap_mm"], first["gaps"][0]["gap_mm"])

    def test_without_a_store_as_in_challenge_everything_is_computed(self):
        self.ask()
        self.assertEqual([self.ask(store=False)[1], self.ask(store=False)[1]], [1, 1])


class Refused(unittest.TestCase):
    def test_a_project_is_told_the_request_path_step_and_what_to_write(self):
        parts = (Instance("a", (0, 1, 0, 1, 0, 1)),)
        for step, words in ((Step("+X", 5, about=(0, 0, 0)), "add angle_deg"),
                            (Step(turn_axis="+Z"), "add angle_deg"),
                            (Step("Z", 5), "write one of +Z"),
                            (Step((0, 0, 0), 5), "invalid axis")):
            request = dict(state="s", group=("a",), limit_mm3=0.0,
                           paths=[Operation("swing", (Step("+X", 1), step))])
            module = SimpleNamespace(load=lambda: (
                Scene("m", parts), {"s": State("s", ("a",))}, {"r": request}))
            with self.subTest(step), self.assertRaises(Refusal) as refused:
                read(module)
            reason = refused.exception.record["reason"]
            self.assertIn("request 'r', path 'swing', step 2: ", reason)
            self.assertIn(words, reason)

    def test_numpy_arrays_are_taken(self):
        step = Step(np.array((1.0, 0, 0)), np.float64(1), angle_deg=np.int64(90),
                    about=np.array((0, 0, 0)), turn_axis=np.array((0, 0, 1)))
        out = answer(bar(), post(80), step)
        self.assertEqual(out["result"], "clear")
        self.assertIn('"about": [0', json.dumps(out))

    def test_a_turn_needs_its_axis_and_point(self):
        for step in (Step(angle_deg=90, turn_axis="+Z"), Step(angle_deg=90, about=(0, 0, 0)),
                     turn(90, (0, 0, 0))):
            with self.subTest(step), self.assertRaises(ValueError):
                answer(bar(), post(60), step)


if __name__ == "__main__":
    unittest.main()
