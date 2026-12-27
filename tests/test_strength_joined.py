"""Several bodies computed together: joints against statics."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace
from unittest import mock

from agent3d.scene import Instance, Joint, Load, Scene, Screw, State
from tests.test_strength import (NEEDS_FEM, PLASTIC, bar, cad, core, end_load,
                                 face, scene)

if core:
    from agent3d.screws import expand


def down(on, at, force, radius=4.0):
    return Load("c", on, (at, radius), force)


def forces(answer, kind):
    return [joint["force_n"] for joint in answer["joints"] if joint["kind"] == kind]


def halves(ground=True):
    """A cantilever of two bars joined end to end, a force down on its end."""
    joints = [Joint("left", "right", at=((100.0, 5.0, 5.0), 8.0))]
    if ground:
        joints.append(Joint("left", kind="support", at=((0.0, 5.0, 5.0), 5.0)))
    return scene([bar("left", 0.0, 100.0), bar("right", 100.0, 200.0)], joints,
                 [end_load("right", (200.0, 5.0, 5.0), (0.0, 0.0, -10.0))])


@NEEDS_FEM
class JointsTest(unittest.TestCase):

    def test_the_joint_of_two_halves_carries_what_statics_says(self):
        solved = {}
        answers = {body: core.check(halves(), "c", body, size_mm=5.0, solved=solved)
                   for body in ("left", "right")}
        self.assertEqual(len(solved), 1)
        for body, index, force, moment in (("right", 0, 10.0, -1000.0),
                                           ("left", 0, -10.0, 1000.0),
                                           ("left", 1, 10.0, -2000.0)):
            joint = answers[body]["joints"][index]
            for got, want in zip(joint["force_n"] + joint["moment_n_mm"],
                                 [0.0, 0.0, force, 0.0, moment, 0.0]):
                self.assertAlmostEqual(got, want, delta=1.0 if abs(want) > 100 else 0.02)
        self.assertEqual([answers["left"]["joint"], answers["left"]["together"]],
                         ["rigid+support", ["left", "right"]])
        self.assertEqual([joint["with"] for joint in answers["left"]["joints"]],
                         ["right", "ground"])

    def test_a_group_without_ground_is_computed_one_body_at_a_time(self):
        answer = core.check(halves(ground=False), "c", "right", size_mm=5.0)
        self.assertEqual((answer["joints"][0]["with"], answer["joint"]), ("left", "rigid"))
        self.assertIn("ground", answer["alone"])
        self.assertNotIn("together", answer)
        self.assertEqual(forces(answer, "rigid"), [[0.0, 0.0, 10.0]])

    def test_two_joints_share_the_load(self):
        arm = scene([bar("base", 0.0, 50.0, width=12.0),
                     bar("arm", 35.0, 90.0, 10.0, width=12.0)],
                    [face("base", 0, (0.0, 6.0, 5.0)),
                     Joint("arm", "base", at=((38.0, 6.0, 10.0), 3.5)),
                     Joint("arm", "base", at=((48.0, 6.0, 10.0), 3.5))],
                    [end_load("arm", (90.0, 6.0, 15.0), (0.0, 0.0, -10.0))])
        first, second = forces(core.check(arm, "c", "arm", size_mm=4.0), "rigid")
        self.assertAlmostEqual(first[2] + second[2], 10.0, delta=0.01)
        self.assertLess(first[2], 0.0)

    def test_joints_that_hold_the_same_area_are_refused(self):
        twice = halves()
        again = replace(twice.joints[0], at=((100.0, 5.0, 5.0), 6.0))
        reaching = Joint("left", kind="support", at=((100.0, 5.0, 5.0), 6.0))
        for what, extra in (("two joints", again), ("a support on a joint", reaching)):
            with self.subTest(what):
                answer = core.check(replace(twice, joints=(*twice.joints, extra)), "c",
                                    "left", size_mm=5.0)
                self.assertEqual(answer["status"], "unknown")
                self.assertIn("the same area of the body 'left'", answer["reason"])

    @unittest.skipUnless(cad, "the cad extra (build123d) is not installed")
    def test_screws_through_two_thin_layers_are_answered(self):
        layers = [Instance(key, (0.0, 30.0, 0.0, 20.0, z0, z1), body=PLASTIC)
                  for key, z0, z1 in (("box", 4.0, 8.0), ("lid2", 8.0, 10.0),
                                      ("lid1", 10.0, 12.0))]
        screws = tuple(Screw(f"s{n}", 3.0, 10.0, (6.0, 2.0), (x, y, 12.0), "-Z",
                             {"lid1": 2.0, "lid2": 2.0}, "box", (5.0, 30.0), "closed")
                       for n, (x, y) in enumerate(((5.0, 5.0), (25.0, 15.0))))
        lid = Scene(model="lid", instances=tuple(layers), screws=screws,
                    joints=(Joint("box", kind="support", at=((15.0, 10.0, 4.0), 4.0)),
                            Joint("lid2", "box", "stop")),
                    loads=(down("lid1", (15.0, 10.0, 12.0), (0.0, 0.0, 40.0)),),
                    limits={"c": (30.0, ())})
        state = State("closed", installed=("box", "lid2", "lid1"))
        answer = core.check(expand(lid, {"closed": state}, {})[0], "c", "lid2", size_mm=3.0)
        self.assertNotIn("reason", answer)
        for other, total in (("lid1", 40.0), ("box", -40.0)):
            self.assertAlmostEqual(sum(joint["force_n"][2] for joint in answer["joints"]
                                       if joint["with"] == other), total, delta=0.1)


@NEEDS_FEM
class JoinedRunTest(unittest.TestCase):

    def test_a_neighbour_changes_the_question_of_a_body(self):
        from agent3d.strength import runner
        found = dict(max_principal_mpa=1.0, at=[0.0, 0.0, 0.0], nominal_mpa=1.0,
                     nominal_margin_mm=1.0, beside_mpa=None, joints={})
        edited = halves()
        edited = replace(edited, instances=(edited.instances[0], bar("right", 100.0, 190.0)))
        with mock.patch.object(core, "compute", return_value=dict(
                results={"left": found, "right": found}, free=[], setting=0, by_chance=False)) as compute:
            base = runner.run(halves())
            self.assertEqual(compute.call_count, 1)
            self.assertEqual(sorted(base["results"]), ["c/left", "c/right"])
            self.assertEqual(runner.run(halves(), base=base)["carried_over"],
                             ["c/left", "c/right"])
            self.assertEqual(runner.run(edited, base=base)["carried_over"], [])


if __name__ == "__main__":
    unittest.main()
