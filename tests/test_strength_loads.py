"""Limits per body, joints and loads per case, several loads on a body, bought
bodies, the free body; the pairs and the questions, computed with nothing."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import unittest

import numpy as np
from dataclasses import replace

from agent3d.scene import Body, Instance, Joint, Load, Scene
from agent3d.strength import core, runner

from tests.test_strength import bar, computed, end_load, face, scene as bar_scene
from tests.test_strength_run import ALL, found, no_computing, scene


class LimitPerBodyTest(unittest.TestCase):
    def test_a_limit_of_each_body_and_a_reason_that_says_what_to_write(self):
        each = scene(limits={"one": {"a": 12.0, "b": 5.0}, "two": (12.0, ("a",))})
        self.assertEqual([core._limit(each, "one", one) for one in ("a", "b", "gate")],
                         [12.0, 5.0, None])
        with no_computing():
            report = runner.run(each)
        self.assertEqual(sorted(report["results"]), ["one/a", "one/b", "one/gate", "two/a"])
        self.assertEqual(report["results"]["one/b"]["limit_mpa"], 5.0)
        reason = report["results"]["one/gate"]["reason"]
        self.assertIn("no limit of the case 'one' names the body 'gate'", reason)
        self.assertIn("{'gate': limit_mpa", reason)


class JointPerCaseTest(unittest.TestCase):
    def test_a_joint_exists_only_in_its_cases_and_the_question_sees_it(self):
        base = scene()
        only_one = replace(base.joints[2], cases=("one",))
        edited = replace(base, joints=(*base.joints[:2], only_one, base.joints[3]))
        self.assertIs(core.in_case(base, {}, "one"), base)
        for case, kept in (("one", 4), ("two", 3)):
            self.assertEqual(len(core.in_case(edited, {}, case).joints), kept)
        asked = [runner.fingerprint(one, {}, "one", "b", [0]) for one in (base, edited)]
        self.assertNotEqual(*asked)
        # in the case that has no joint of b to the ground, b is alone, and so not that of "one"
        self.assertEqual(core.together(core.in_case(edited, {}, "two"), "b"), ["b"])


class LoadsAddUpTest(unittest.TestCase):
    def test_two_loads_of_a_body_are_their_sum(self):
        def one(*forces):
            loads = [end_load("bar", (100.0, 5.0, 5.0), (0.0, 0.0, -force)) for force in forces]
            return computed(bar_scene([bar("bar", 0.0, 100.0)], [face("bar", 0, (0.0, 5.0, 5.0))],
                                      loads, limit=12.0), "bar", 5.0)
        (whole, found), (split, parts) = one(20.0), one(5.0, 15.0)
        self.assertNotIn("loads", whole)
        self.assertEqual([load["force_n"][2] for load in split["loads"]], [-5.0, -15.0])
        self.assertAlmostEqual(parts["bar"]["displacement_mm"], found["bar"]["displacement_mm"],
                               delta=1e-4)
        self.assertAlmostEqual(split["nominal_mpa"], whole["nominal_mpa"], delta=0.01)


class LackOfMemoryTest(unittest.TestCase):
    """A pair that lacked memory among parallel workers is computed again alone."""

    @staticmethod
    def solver(job):
        if job["workers"] > 1:
            return dict(unknown="the calculation of 9 tetrahedra did not fit in the free memory",
                        by_chance=True)
        return found(job)

    def test_such_a_group_is_asked_again_alone_and_others_are_not(self):
        with no_computing() as solver, contextlib.redirect_stderr(io.StringIO()) as said:
            solver.side_effect = self.solver
            report = runner.run(scene(), workers=2)
            self.assertEqual(sorted(report["results"]), ALL)
            self.assertEqual(report["summary"], {"within_limit": 4})
            self.assertNotIn(None, report["fingerprints"].values())  # an answer, not a chance
            self.assertIn("again alone", said.getvalue())
            solver.side_effect = lambda job: dict(unknown="memory", by_chance=True)
            report = runner.run(scene(), workers=2)
        self.assertEqual(report["summary"], {"unknown": 4})  # still short alone: say so
        self.assertEqual(set(report["fingerprints"].values()), {None})

    def test_an_error_is_not_asked_again(self):
        asked = []

        def broken(job):
            asked.append(job["workers"])
            raise ValueError("the support holds no face")

        with no_computing() as solver, contextlib.redirect_stderr(io.StringIO()):
            solver.side_effect = broken
            answers, again = runner._answers({"one": scene()}, 2.0, [("one/b", "one", "b")], 1, 2,
                                             False)
        self.assertEqual((answers["one/b"][0]["status"], again, asked), ("unknown", False, [2]))


class BoughtBlockTest(unittest.TestCase):
    """A battery of 20 g (no elastic data) on the tip of a bar, in a field of 100 g."""

    BAR = Instance("bar", (0, 100, 0, 10, 0, 10), body=Body(
        material_data={"force": {"youngs_mpa": 2000.0, "poisson": 0.35}}, mass_g=0.001))
    BATTERY = Instance("battery", (100, 120, 0, 10, 0, 10), body=Body(
        material="bought_generic", made="bought", mass_g=20.0))

    def scene(self, load, battery=True):
        joints = [Joint("bar", kind="support", at=((0, 5, 5), 8))]
        if battery:
            joints.append(Joint("bar", "battery", at=((100, 5, 5), 6)))
        return Scene("t", (self.BAR, self.BATTERY), tuple(joints), (load,),
                     {"c": (30.0, ("bar",))})

    def test_without_an_inertial_load_the_battery_has_no_material(self):
        load = Load(case="c", on="bar", at=((100, 5, 5), 6), force_n=(0, 0, -1.0))
        answer = core.check(self.scene(load), "c", "bar")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("'battery' is not known", answer["reason"])

    def test_the_battery_carries_its_mass_into_the_joint_and_is_not_judged(self):
        load = Load(case="c", accel_g=(0, 0, -100.0))
        scene = self.scene(load)
        answer = core.check(scene, "c", "bar", 5.0)
        weight = 0.02 * 100 * 9.80665
        ground = next(joint for joint in answer["joints"] if joint["with"] == "ground")
        self.assertAlmostEqual(ground["force_n"][2], weight, delta=0.01 * weight)
        self.assertAlmostEqual(ground["moment_n_mm"][1], -110 * weight, delta=0.01 * 110 * weight)
        self.assertEqual(answer["inertia"]["blocks"], ["battery"])
        self.assertEqual(list(runner.pairs(scene)), ["c/bar"])
        self.assertEqual(core.unjudged(scene), {})
        self.assertIn("stiff block", core.check(scene, "c", "battery")["reason"])

    def test_its_own_force_data_makes_it_a_body_like_the_others(self):
        steel = replace(self.BATTERY, body=replace(self.BATTERY.body, material_data={
            "force": {"youngs_mpa": 200000.0, "poisson": 0.3}}))
        scene = replace(self.scene(Load(case="c", accel_g=(0, 0, -100.0))),
                        instances=(self.BAR, steel))
        self.assertFalse(core._block(scene, "c", "battery"))
        self.assertEqual(core.unjudged(scene), {"c": ["battery"]})

    def test_a_body_with_a_mass_that_nothing_holds_is_named(self):
        scene = self.scene(Load(case="c", accel_g=(0, 0, -100.0)), battery=False)
        self.assertEqual(core._unreached(scene), ["battery"])
        with no_computing():
            answer = core.check(scene, "c", "bar", 5.0)
        self.assertEqual(answer["inertia"]["no_joint"], ["battery"])


class FreeBodyTest(unittest.TestCase):
    """A bar 100 x 10 x 10 of 100 g, held on the middle of its end face, struck there:
    the field is 10 g down (the floor pushes up, a_robot = 10 g)."""

    def test_a_bar_struck_at_one_end_turns_about_its_centre_of_percussion(self):
        bar = Instance("bar", (0, 100, 0, 10, 0, 10), body=Body(
            material_data={"force": {"youngs_mpa": 2000.0, "poisson": 0.35}}, mass_g=100.0))
        scene = Scene("t", (bar,), (Joint("bar", kind="support", at=((0, 5, 5), 4.9)),),
                      (Load(case="c", accel_g=(0, 0, -10.0), free=True),), {"c": (30.0, ("bar",))})
        answer = core.check(scene, "c", "bar", 4.0)
        inertia = answer["inertia"]
        a0 = np.array([0, 0, -10 * 9806.65])
        field = lambda x: (a0 + np.cross(inertia["angular_rad_s2"],
                                         [x, 5, 5] - np.array(inertia["about"])))[2] / a0[2]
        self.assertEqual(inertia["about"], [50.0, 5.0, 5.0])
        # a slender bar: 4, 1 and -2; its 10 mm section lowers the turn by 100 / (100 + 10000)
        self.assertAlmostEqual(inertia["angular_rad_s2"][1], -6 * 100 / (100 ** 2 + 10 ** 2)
                               * 10 * 9806.65, delta=1e-3 * 5826)
        self.assertEqual(round(field(50), 6), 1.0)
        for x, slender in ((0, 4.0), (100, -2.0)):
            self.assertAlmostEqual(field(x), slender, delta=0.03 * abs(slender))
        support = answer["joints"][0]
        self.assertAlmostEqual(support["force_n"][2], 0.1 * 10 * 9.80665, delta=0.001)
        self.assertLess(abs(support["moment_n_mm"][1]), 0.01 * 0.1 * 10 * 9.80665 * 50)

    def test_a_free_body_is_a_field_with_no_turn_given(self):
        from agent3d.project import _load_problem
        self.assertIsNone(_load_problem(Load(case="c", accel_g=(0, 0, -1), free=True)))
        for wrong in (Load(case="c", free=True),
                      Load(case="c", accel_g=(0, 0, -1), free=True, angular_rad_s2=(0, 1, 0),
                           about=(0, 0, 0)),
                      Load(case="c", on="a", at=((0, 0, 0), 1), force_n=(0, 0, 1), free=True)):
            self.assertIsNotNone(_load_problem(wrong))


if __name__ == "__main__":
    unittest.main()
