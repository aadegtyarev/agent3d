"""One-sided stops: contact from the geometry alone, against the numbers of
CalculiX (tools/strength_reference), and every way to an `unknown`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import unittest
from dataclasses import replace

from agent3d.scene import Joint
from tests.test_strength import PLASTIC, bar, cad, core, end_load, face, scene
from tests.test_strength_joined import down


def over_posts(*posts, load=-5.0, joints=(), height=6.0):
    """A cantilever 80 x 10 x height over posts that stand on the ground; a
    post is (x0, x1, top), its stop has nothing but the two bodies."""
    bodies = [bar("beam", 0.0, 80.0, 0.0, height)]
    holds = [face("beam", 0, (0.0, 5.0, height / 2))]
    for n, (x0, x1, top) in enumerate(posts):
        bodies.append(bar(f"p{n}", x0, x1, -10.0, top))
        holds += [face(f"p{n}", 2, ((x0 + x1) / 2, 5.0, -10.0)), Joint("beam", f"p{n}", "stop")]
    return scene(bodies, [*holds, *joints],
                 [end_load("beam", (80.0, 5.0, height / 2), (0.0, 0.0, load))])


def stops(answer):
    return [joint for joint in answer["joints"] if joint["kind"] == "stop"]


class FlatStopTest(unittest.TestCase):
    """A stop without a point: the numbers of CalculiX, within 3 percent."""

    def test_a_wide_and_a_narrow_post(self):
        for x0, x1, want in ((55.0, 80.0, 4.574), (72.0, 76.0, 4.892)):
            with self.subTest(x0=x0):
                stop, = stops(core.check(over_posts((x0, x1, -0.2)), "c", "beam", 4.0))
                self.assertEqual((stop["with"], stop["bears"], stop["direction"],
                                  stop["gap"]), ("p0", True, "-z", {
                                      "status": "measured", "measured_gap_mm": 0.2}))
                self.assertAlmostEqual(stop["force_n"][2], want, delta=0.03 * want)
                self.assertTrue(x0 <= stop["at"][0] <= x1, stop["at"])

    def test_two_posts_of_different_gaps_share_the_load(self):
        answer = core.check(over_posts((36.0, 44.0, -0.05), (72.0, 80.0, -0.6), load=-20.0),
                            "c", "beam", 4.0)
        for stop, want in zip(stops(answer), (11.98, 14.29)):
            self.assertAlmostEqual(stop["force_n"][2], want, delta=0.03 * want)

    def test_a_post_that_the_beam_leaves_does_not_bear(self):
        answer = core.check(over_posts((55.0, 80.0, -0.2), load=5.0), "c", "beam", 5.0)
        stop, = stops(answer)
        self.assertEqual((stop["bears"], stop["force_n"], "direction" in stop),
                         (False, [0.0, 0.0, 0.0], False))
        self.assertEqual(answer["status"], "within_limit")

    def test_a_stop_against_the_ground_waits_for_its_gap(self):
        ground = Joint("beam", kind="stop", at=((67.5, 5.0, 0.0), 14.0), gap_mm=0.2)
        answer = core.check(over_posts(joints=(ground,)), "c", "beam", 4.0)
        stop, = stops(answer)
        self.assertEqual((stop["with"], stop["at"], stop["direction"]),
                         ("ground", [67.5, 5.0, 0.0], "-z"))
        self.assertAlmostEqual(stop["force_n"][2], 4.58, delta=0.12)
        edge = replace(ground, at=((80.0, 5.0, 0.0), 4.0))
        answer = core.check(over_posts(joints=(edge,)), "c", "beam", 5.0)
        self.assertIn("edge", answer["reason"])

    def test_a_record_with_a_point_is_taken_if_its_gap_is_the_drawn_one(self):
        sce = over_posts((55.0, 80.0, -0.2))
        old = replace(sce.joints[-1], at=((67.5, 5.0, -0.1), 14.0), gap_mm=0.24)
        answer = core.check(replace(sce, joints=(*sce.joints[:-1], old, old)), "c", "beam", 5.0)
        stop, = stops(answer)
        self.assertEqual((stop["gap"]["status"], stop["gap"]["declared_gap_mm"]),
                         ("match", 0.24))
        self.assertIn("not used", stop["note"])
        self.assertAlmostEqual(stop["force_n"][2], 4.58, delta=0.12)
        for wrong in (replace(old, gap_mm=0.3), replace(old, gap_mm=None)):
            with self.subTest(wrong.gap_mm):
                answer = core.check(replace(sce, joints=(*sce.joints[:-1], wrong)), "c",
                                    "beam", 5.0)
                self.assertEqual(answer["status"], "unknown")
                self.assertIn("0.2 mm", answer["reason"])


class ShapedStopTest(unittest.TestCase):

    def check(self, post, foot, load=-5.0, height=6.0, beam=None, swap=False):
        under = cad.solid("post", post, PLASTIC)
        over = (bar("beam", 0.0, 80.0, 0.0, height) if beam is None
                else cad.solid("beam", beam, PLASTIC))
        ends = ("post", "beam") if swap else ("beam", "post")
        sce = scene([over, under],
                    [face("beam", 0, (0.0, 5.0, height / 2)), face("post", 2, foot),
                     Joint(*ends, "stop")],
                    [end_load("beam", (80.0, 5.0, height / 2), (0.0, 0.0, load))])
        stop, = stops(core.check(sce, "c", "beam", 3.0))
        return stop

    def test_a_round_top(self):
        bd = cad.cad
        crown = bd.Pos(70, 5, -8.2) * bd.Rot(90, 0, 0) * bd.Cylinder(8, 10)
        post = cad.box(64, 76, 0, 10, -12, -0.2) & (crown + cad.box(64, 76, 0, 10, -12, -8.2))
        stop = self.check(post, (70.0, 5.0, -12.0))
        self.assertAlmostEqual(stop["force_n"][2], 5.421, delta=0.03 * 5.4)
        self.assertAlmostEqual(stop["at"][0], 70.0, delta=0.5)

    def test_a_tilted_face_from_either_body(self):
        bd = cad.cad
        turned = bd.Pos(80, 5, 0) * bd.Rot(0, -30, 0) * bd.Pos(0, 0, -20)
        beam = cad.box(0, 80, 0, 10, 0, 12) - turned * bd.Box(60, 30, 40)
        gap = bd.Pos(0.2 * math.sin(math.radians(30)), 0, -0.2 * math.cos(math.radians(30)))
        post = cad.box(62, 86, 0, 10, -10, 14) & (gap * (turned * bd.Box(20, 30, 40)))
        found = [self.check(post, (74.0, 5.0, -10.0), -20.0, 12.0, beam, swap)
                 for swap in (False, True)]
        for got, want in zip(found[0]["force_n"], (-9.604, 0.0, 16.64)):
            self.assertAlmostEqual(got, want, delta=0.5)
        # the second record is written the other way round: the same contact
        self.assertEqual(found[1]["force_n"], found[0]["force_n"])


class FreeBodyTest(unittest.TestCase):

    def lid(self, force, x=30.0):
        """A clamped base and a lid that lies on it."""
        return scene([bar("base", 0.0, 60.0), bar("lid", 15.0, 45.0, 10.0)],
                     [face("base", 0, (0.0, 5.0, 5.0)), Joint("lid", "base", "stop")],
                     [down("lid", (x, 5.0, 20.0), force)])

    def test_a_lid_that_lies_on_its_base_is_held_and_named_free(self):
        answer = core.check(self.lid((0.0, 0.0, -10.0)), "c", "lid", 4.0)
        self.assertEqual(answer["free"], ["lid"])
        self.assertAlmostEqual(stops(answer)[0]["force_n"][2], 10.0, delta=0.01)

    def test_a_load_the_stop_cannot_balance_names_the_body(self):
        for what, sce in (("pulled off", self.lid((0.0, 0.0, 10.0))),
                          ("pushed sideways", self.lid((5.0, 0.0, -1.0)))):
            with self.subTest(what):
                answer = core.check(sce, "c", "base", 5.0)
                self.assertEqual(answer["status"], "unknown")
                self.assertRegex(answer["reason"], "not held|pass through|converge")
                if what == "pulled off":
                    self.assertIn("'lid' is not held", answer["reason"])


class MissedContactTest(unittest.TestCase):

    def test_bodies_that_overlap_as_drawn_are_unknown(self):
        for top, unknown in ((0.02, False), (0.2, True)):
            with self.subTest(top=top):
                answer = core.check(over_posts((55.0, 80.0, top)), "c", "beam", 5.0)
                self.assertEqual("overlap by 0.19 mm" in answer.get("reason", ""), unknown,
                                 answer.get("reason"))

    def test_a_gap_beyond_the_reach_shows_after_the_solve(self):
        answer = core.check(over_posts((55.0, 80.0, -6.0), load=-15.0), "c", "beam", 5.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("pass through each other", answer["reason"])

    def test_the_place_of_a_missed_contact_is_named(self):
        answer = core.check(over_posts((55.0, 80.0, -6.0), load=-15.0), "c", "beam", 5.0)
        x, y, z = answer["at"]
        self.assertTrue(55.0 <= x <= 80.0 and abs(y - 5.0) < 0.1 and abs(z + 3.0) < 0.1, answer["at"])
        self.assertIn(f"at {x} {y} {z} as drawn (the faces there are 6.00 mm apart", answer["reason"])


if __name__ == "__main__":
    unittest.main()
