"""Hinges, the force in a screw and the inertial load, against hand calculations."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace

import numpy as np

from agent3d.project import _load_problem
from agent3d.scene import Body, Instance, Joint, Load, Scene
from agent3d.strength import runner
from tests.test_strength import E, NU, bar, computed, core, face, scene

ROUND = 1.27e-3
"""the density of the bar below, g/mm3"""
HEAVY = Body(fill=1.0, material_data={"force": {"youngs_mpa": E, "poisson": NU,
                                                "density_g_cm3": 1.27}})
I = 10.0 ** 4 / 12  # a 10 x 10 section
MID = Load("c", "bar", ((50.0, 5.0, 10.0), 3.0), (0.0, 0.0, -20.0))


def hinge(x):
    """Holds the end face at x across the bar and along its axis y: it only
    does not hold the turn of the end about y."""
    return Joint("bar", kind="hinge", at=((x, 5.0, 5.0), 5.2), axis=(0.0, 1.0, 0.0) if x else "+Y")


def clamp(x):
    return Joint("bar", kind="support", at=((x, 5.0, 5.0), 5.2))


def beam(ends):
    return scene([bar("bar", 0.0, 100.0)], [ends(0.0), ends(100.0)], [MID], limit=50.0)


class HingeTest(unittest.TestCase):

    def test_a_hinge_carries_no_moment_and_the_span_bends_as_the_beam_does(self):
        for ends, support in ((hinge, 0.0), (clamp, 20 * 100 / 8)):
            with self.subTest(ends.__name__):
                answer, _ = computed(beam(ends), "bar", 3.0)
                joint = answer["joints"][0]
                self.assertAlmostEqual(joint["force_n"][2], 10.0, delta=0.1)
                self.assertAlmostEqual(abs(joint["moment_n_mm"][1]), support, delta=15)
                if ends is hinge:  # the nominal reads the span, away from the load
                    stress = 20 * 100 / 4 * 5.0 / I
                    self.assertAlmostEqual(answer["nominal_mpa"], stress, delta=0.1 * stress)

    def test_a_body_held_only_by_hinges_on_one_line_is_a_mechanism(self):
        along = [replace(hinge(x), axis=(1.0, 0.0, 0.0)) for x in (0.0, 100.0)]
        for moment, word in ((None, "turns"), ((0.5, 0.0, 0.0), "turns about it"),
                             ((500.0, 0.0, 0.0), "turns about it")):
            with self.subTest(moment):
                sce = scene([bar("bar", 0.0, 100.0)], along,
                            [replace(MID, force_n=(0.0, 0.0, -1.0), moment_n_mm=moment)],
                            limit=50.0)
                answer = core.check(sce, "c", "bar", 5.0)
                if moment is None:  # answered, and said that it may turn
                    self.assertEqual(answer["status"], "within_limit")
                    self.assertIn("hinges on one line", answer["turns"])
                else:  # a moment about the axis has nothing to balance it
                    self.assertEqual(answer["status"], "unknown")
                    self.assertIn(word, answer["reason"])

    def test_a_group_of_joined_bodies_on_hinges_turns_unless_something_else_holds_it(self):
        def group(second, *more):
            cap = bar("cap", 100.0, 120.0)
            first = Joint("bar", kind="hinge", at=((0.0, 5.0, 5.0), 5.2), axis=(1.0, 0.0, 0.0))
            second = replace(first, at=((50.0, 5.0 + second, 5.0), 5.2))
            sce = scene([bar("bar", 0.0, 100.0), cap],
                        [first, second, Joint("cap", "bar", at=((100.0, 5.0, 5.0), 8.0)), *more],
                        [Load("c", "cap", ((110.0, 5.0, 10.0), 3.0), (0.0, 0.0, -1.0))], limit=50.0)
            return core.check(sce, "c", "cap", 5.0)

        for what, answer, turns in (("one line", group(0.0), True),
                                    ("0.3 mm off the line", group(0.3), True),
                                    ("0.8 mm off the line", group(0.8), False),
                                    ("and a stop to the ground",
                                     group(0.0, Joint("cap", kind="stop", at=((110.0, 5.0, 0.0), 3.0))),
                                     False)):
            with self.subTest(what):
                self.assertEqual("turns" in answer, turns, answer.get("reason"))

    def test_a_hinge_needs_an_axis_and_no_second_body(self):
        for what, joint in (("axis", replace(hinge(0.0), axis=None)),
                            ("body", replace(hinge(0.0), b="other"))):
            with self.subTest(what):
                answer = core.check(replace(beam(hinge), joints=(joint,)), "c", "bar", 5.0)
                self.assertEqual(answer["status"], "unknown")
                self.assertIn("needs an axis", answer["reason"])


class InertiaTest(unittest.TestCase):

    def cantilever(self, **declared):
        sce = scene([bar("bar", 0.0, 100.0, body=HEAVY)], [face("bar", 0, (0.0, 5.0, 5.0))],
                    [Load("c", **declared)], limit=50.0)
        return computed(sce, "bar", 4.0)

    def test_a_cantilever_under_its_own_weight_at_50_g(self):
        answer, _ = self.cantilever(accel_g=(0.0, 0.0, -50.0))
        weight = ROUND * 100.0 * 9806.65e-6 * 50  # N/mm
        self.assertAlmostEqual(answer["joints"][0]["force_n"][2], weight * 100, delta=0.01)
        stress = weight * 100.0 ** 2 / 2 * 5.0 / I
        self.assertAlmostEqual(answer["nominal_mpa"], stress, delta=0.1 * stress)
        self.assertEqual(answer["inertia"]["accel_g"], [0.0, 0.0, -50.0])

    def test_an_angular_acceleration_adds_a_field_that_grows_with_the_arm(self):
        # a = alpha x (x - about): at the free end 100 mm from the root, 300 rad/s2
        # about y is 30000 mm/s2 along -z, i.e. 3.06 g; the same as a0 of 3.06 g/2
        # on average: the force is the mass times the acceleration of its centre
        answer, _ = self.cantilever(angular_rad_s2=(0.0, 300.0, 0.0), about=(0.0, 5.0, 5.0))
        mass_t = ROUND * 1e4 * 1e-6
        self.assertAlmostEqual(answer["joints"][0]["force_n"][2], mass_t * 300.0 * 50.0,
                               delta=1e-3 * mass_t * 300 * 50 + 1e-6)

    def test_a_body_without_a_mass_is_refused(self):
        sce = scene([bar("bar", 0.0, 100.0)], [face("bar", 0, (0.0, 5.0, 5.0))],
                    [Load("c", accel_g=(0.0, 0.0, -1.0))], limit=50.0)
        answer = core.check(sce, "c", "bar", 5.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("mass", answer["reason"])


class ScrewForceTest(unittest.TestCase):

    def plate(self, axis):
        joints = [face("base", 0, (0.0, 6.0, 5.0)),
                  Joint("arm", "base", at=((38.0, 6.0, 10.0), 3.5), axis=axis),
                  Joint("arm", "base", at=((48.0, 6.0, 10.0), 3.5), axis=axis)]
        from tests.test_strength import end_load
        return scene([bar("base", 0.0, 50.0, width=12.0), bar("arm", 35.0, 90.0, 10.0, width=12.0)],
                     joints, [end_load("arm", (90.0, 6.0, 15.0), (0.0, 0.0, -10.0))])

    def test_the_forces_of_the_screws_sum_to_the_load(self):
        answer = core.check(self.plate((0.0, 0.0, 1.0)), "c", "arm", 4.0)
        screws = [joint for joint in answer["joints"] if joint["kind"] == "rigid"]
        self.assertAlmostEqual(sum(j["along_n"] for j in screws), 10.0, delta=0.01)
        # the arm is a lever on its screws: the far one pulls, the near one pushes
        # statics of the arm about the origin: the screws, with the moments of their
        # pads, balance the load of 10 N down at x = 90
        total = sum(np.array(j["moment_n_mm"]) + np.cross(j["at"], j["force_n"])
                    for j in screws)
        self.assertAlmostEqual(total[1], -900.0, delta=9.0)
        # the shear is a couple that balances the bending: it is the same in both
        self.assertAlmostEqual(screws[0]["across_n"], screws[1]["across_n"], delta=0.05)
        self.assertAlmostEqual(sum(j["force_n"][0] for j in screws), 0.0, delta=0.05)

    def test_a_smaller_spot_brings_the_axial_force_to_the_lever_rule(self):
        # the pads carry moments, so a wide spot takes part of the lever's tension as a moment
        small = self.plate((0.0, 0.0, 1.0))
        small = replace(small, joints=tuple(replace(j, at=(j.at[0], 1.2)) if j.kind == "rigid" else j
                                            for j in small.joints))
        screws = [j for j in core.check(small, "c", "arm", 1.5)["joints"] if j["kind"] == "rigid"]
        self.assertAlmostEqual(screws[0]["along_n"], -42.0, delta=3.0)
        self.assertAlmostEqual(screws[1]["along_n"], 52.0, delta=3.0)

    def test_without_an_axis_the_force_and_its_magnitude_are_given(self):
        answer = core.check(self.plate(None), "c", "arm", 4.0)
        screws = [joint for joint in answer["joints"] if joint["kind"] == "rigid"]
        for joint in screws:
            self.assertNotIn("along_n", joint)
            self.assertAlmostEqual(joint["magnitude_n"], np.linalg.norm(joint["force_n"]), delta=0.05)


if __name__ == "__main__":
    unittest.main()


class DeclaredLoadTest(unittest.TestCase):

    def test_a_load_is_a_force_or_a_field_and_nothing_between(self):
        force = Load("c", "bar", ((0.0, 0.0, 0.0), 1.0), (0.0, 0.0, -1.0))
        field = Load("c", accel_g=(0.0, 0.0, -1.0))
        for what, load, ok in (
                ("force", force, True), ("field", field, True),
                ("angular with about", Load("c", angular_rad_s2=(0, 1, 0), about=(0, 0, 0)), True),
                ("force without on", replace(force, on=None), False),
                ("force with a field", replace(force, accel_g=(0, 0, -1)), False),
                ("field on a body", Load("c", "bar", accel_g=(0, 0, -1)), False),
                ("field with a force", replace(field, force_n=(0, 0, 1)), False),
                ("nothing", Load("c"), False),
                ("angular without about", Load("c", angular_rad_s2=(0, 1, 0)), False)):
            with self.subTest(what):
                self.assertEqual(_load_problem(load) is None, ok, _load_problem(load))

    def scene(self, limits):
        one, two = bar("one", 0.0, 50.0), bar("two", 50.0, 100.0)
        return Scene(model="m", instances=(one, two),
                     joints=(Joint("one", kind="support", at=((0.0, 5.0, 5.0), 5.2)),
                             Joint("one", "two", at=((50.0, 5.0, 5.0), 5.0))),
                     loads=(Load("c", accel_g=(0.0, 0.0, -1.0)),), limits=limits)

    def test_the_bodies_a_field_loads_without_a_limit_are_not_judged(self):
        sce = self.scene({"c": (30.0, ("one",))})
        self.assertEqual(core.unjudged(sce), {"c": ["two"]})
        self.assertEqual(sorted(runner.pairs(sce)), ["c/one"])

    def test_a_field_without_a_limit_gives_a_pair_of_each_body_that_says_so(self):
        sce = self.scene({})
        self.assertEqual(core.unjudged(sce), {})
        self.assertEqual(sorted(runner.pairs(sce)), ["c/one", "c/two"])
