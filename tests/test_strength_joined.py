"""Several joined bodies computed together, against statics and beam theory."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace
from unittest import mock

from model_assembly_checker.scene import Body, Instance, Joint, Load, Scene
from tests.test_strength import CAD, clamped

try:
    from model_assembly_checker.strength import core, fem, group, runner
except ImportError:
    core = None

NEEDS_FEM = unittest.skipUnless(core, "the strength extra is not installed")

PLASTIC = Body(material_data={"force": {"youngs_mpa": 2000, "poisson": 0.35}})


def bar(key, x0, x1, z0=0.0, width=10.0, body=PLASTIC):
    return Instance(key, (x0, x1, 0.0, width, z0, z0 + 10.0), body=body)


def scene(bodies, joints, loads, limited=()):
    return Scene(model="joined", instances=tuple(bodies), joints=tuple(joints),
                 loads=tuple(Load("c", on, (at, 8.0), force) for on, at, force in loads),
                 limits={"c": (30.0, tuple(limited))})


def halves(body=PLASTIC, ground=True):
    """A cantilever of two bars joined end to end, a force down on its end."""
    joints = [Joint("left", "right", at=((100.0, 5.0, 5.0), 8.0))]
    if ground:
        joints.append(Joint("left", kind="support", at=((0.0, 5.0, 5.0), 8.0)))
    return scene([bar("left", 0.0, 100.0), bar("right", 100.0, 200.0, body=body)],
                 joints, [("right", (200.0, 5.0, 5.0), (0.0, 0.0, -10.0))])


@NEEDS_FEM
class TwoHalvesTest(unittest.TestCase):

    def assert_statics(self, answers):
        """Force and moment about the joint point, by statics."""
        for body, index, force, moment in (("right", 0, 10.0, -1000.0),
                                           ("left", 0, -10.0, 1000.0),
                                           ("left", 1, 10.0, -2000.0)):
            joint = answers[body]["joints"][index]
            for got, want in zip(joint["force_n"] + joint["moment_n_mm"],
                                 [0.0, 0.0, force, 0.0, moment, 0.0]):
                self.assertAlmostEqual(got, want, delta=0.5 if abs(want) > 100 else 0.01)

    def test_the_joint_of_the_halves_carries_what_statics_says(self):
        solved = {}
        answers = {body: core.check(halves(), "c", body, size_mm=5.0, solved=solved)
                   for body in ("left", "right")}
        self.assertEqual(len(solved), 1)
        self.assert_statics(answers)
        self.assertEqual([answers["left"]["joint"], answers["left"]["together"]],
                         ["rigid+support", ["left", "right"]])
        self.assertEqual([joint["with"] for joint in answers["left"]["joints"]],
                         ["right", "ground"])

    def test_the_stress_away_from_the_grip_is_that_of_the_one_piece_beam(self):
        with mock.patch.object(group, "NOMINAL_MM", 16.0):
            halved = core.check(halves(), "c", "left", size_mm=5.0)
        points, tets = core._mesh(bar("beam", 0.0, 200.0), 5.0)
        load = Load("c", "beam", ((200.0, 5.0, 5.0), 8.0), (0.0, 0.0, -10.0))
        whole = clamped(points, tets, load, [((0.0, 5.0, 5.0), 8.0)], margin_mm=16.0)[0]
        self.assertAlmostEqual(halved["nominal_mpa"], whole["nominal_mpa"],
                               delta=0.03 * whole["nominal_mpa"])

    def test_the_iterative_solver_gives_the_same_joints(self):
        with mock.patch.object(fem, "SOLVER_DOF_LIMIT", 0):
            answers = {body: core.check(halves(), "c", body, size_mm=5.0)
                       for body in ("left", "right")}
        self.assertEqual(answers["right"]["solver"], "cg+amg")
        self.assert_statics(answers)

    def test_a_missing_material_names_its_body(self):
        answer = core.check(halves(body=Body(material="unobtainium")), "c", "left")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("'right'", answer["reason"])

    def test_a_group_without_ground_is_computed_one_body_at_a_time(self):
        answer = core.check(halves(ground=False), "c", "right", size_mm=5.0)
        self.assertEqual(answer["joints"][0]["with"], "left")
        self.assertEqual((answer["status"], answer["joint"]), ("within_limit", "rigid"))
        self.assertIn("ground", answer["alone"])
        self.assertNotIn("together", answer)


def cantilevers(gap=0.1, x=92.0, declared=None, force=2.0):
    """Two cantilevers, one above the other, a stop near the ends."""
    return scene(
        [bar("up", 0.0, 100.0, 20.0), bar("low", 0.0, 100.0, 10.0 - gap)],
        [Joint("up", kind="support", at=((0.0, 5.0, 25.0), 7.1)),
         Joint("low", kind="support", at=((0.0, 5.0, 15.0 - gap), 7.1)),
         Joint("up", "low", "stop", ((x, 5.0, 20.0), 5.0),
               gap if declared is None else declared)],
        [("up", (100.0, 5.0, 25.0), (0.0, 0.0, -force))])


def lid_on_base(*loads, lid=(20.0, 40.0), stop=(30.0, 10.0, 10.0)):
    """A clamped base and a lid that lies on it, held by one stop."""
    return scene([bar("base", 0.0, 60.0), bar("lid", *lid, 10.0)],
                 [Joint("base", at=((0.0, 5.0, 5.0), 8.0), kind="support"),
                  Joint("lid", "base", "stop", (stop, 6.0))], loads)


@NEEDS_FEM
class StopsTest(unittest.TestCase):

    def test_a_stop_carries_what_beam_theory_says_once_its_gap_closes(self):
        span, flexure = 92.0 - 5.0, 2000.0 * 10.0 * 10.0 ** 3 / 12
        compliance = span ** 3 / 3 / flexure
        free = 2.0 * span ** 2 * (3 * 95.0 - span) / 6 / flexure
        for gap in (0.1, 1.5):
            with self.subTest(gap=gap):
                stop = core.check(cantilevers(gap), "c", "low", size_mm=5.0)["joints"][1]
                force = max(0.0, (free - gap) / (2 * compliance))
                self.assertEqual((stop["with"], stop["bears"], stop["direction"],
                                  stop["gap"]["status"]),
                                 ("up", force > 0, "+z", "match"))
                self.assertAlmostEqual(-stop["force_n"][2], force, delta=0.04 * force)

    def test_a_stop_at_the_very_tip_faces_the_other_body(self):
        stop = core.check(cantilevers(x=100.0, force=20.0), "c", "low",
                          size_mm=5.0)["joints"][1]
        self.assertEqual(stop["direction"], "+z")
        self.assertAlmostEqual(-stop["force_n"][2], 9.75, delta=0.3)

    def test_a_declared_gap_the_geometry_does_not_have_is_unknown(self):
        answer = core.check(cantilevers(0.1, declared=5.0), "c", "low")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("5.0 mm", answer["reason"])
        self.assertIn("0.1 mm", answer["reason"])

    def test_a_point_on_an_edge_names_no_direction(self):
        edge = scene([bar("beam", 0.0, 100.0)],
                     [Joint("beam", kind="stop", at=((100.0, 5.0, 0.0), 5.0))],
                     [("beam", (100.0, 5.0, 5.0), (10.0, 0.0, 0.0))])
        answer = core.check(edge, "c", "beam", size_mm=5.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("edge", answer["reason"])

    @unittest.skipUnless(CAD, "the cad extra (build123d) is not installed")
    def test_an_arm_with_a_lip_faces_the_same_from_either_body(self):
        from build123d import Box, Pos
        arm = Pos(50, 5, 25) * Box(100, 10, 10) + Pos(95, 5, 0) * Box(10, 10, 40)
        up = Instance("up", (0, 100, 0, 10, -20, 30), shape=arm, geometry="g", body=PLASTIC)
        forces = []
        for first, second in (("up", "low"), ("low", "up")):
            hook = scene([up, bar("low", 0.0, 80.0, 10.0)],
                         [Joint("up", kind="support", at=((0.0, 5.0, 25.0), 7.1)),
                          Joint("low", kind="support", at=((0.0, 5.0, 15.0), 7.1)),
                          Joint(first, second, "stop", ((60.0, 5.0, 20.0), 5.0))],
                         [("up", (60.0, 5.0, 30.0), (0.0, 0.0, -60.0))])
            stop = core.check(hook, "c", "low", size_mm=5.0)["joints"][1]
            self.assertEqual((stop["direction"], stop["bears"]), ("+z", True))
            forces.append(stop["force_n"][2])
        self.assertAlmostEqual(*forces, delta=0.01 * abs(forces[0]))

    def test_a_lid_in_a_nest_is_held_by_the_stops_that_bear(self):
        sides = [(0, 15), (0, 45), (60, 15), (60, 45), (15, 0), (45, 0), (15, 60), (45, 60)]
        joints = [Joint("base", kind="support", at=((0.0, 30.0, -5.0), 8.0))]
        joints += [Joint("lid", "base", "stop", ((x, y, 0.0), 4.0))
                   for x in (10.0, 50.0) for y in (10.0, 50.0)]
        joints += [Joint("lid", kind="stop", at=((x, y, 5.0), 4.0), gap_mm=0.1)
                   for x, y in sides]
        bodies = [bar("base", 0.0, 60.0, -10.0, width=60.0), bar("lid", 0.0, 60.0, width=60.0)]
        for at, force in (((30.0, 20.0, 10.0), (0.0, 0.0, -20.0)),
                          ((20.0, 40.0, 10.0), (8.0, -6.0, -10.0)),
                          ((40.0, 25.0, 10.0), (-9.0, 9.0, -5.0))):
            with self.subTest(force=force):
                answer = core.check(scene(bodies, joints, [("lid", at, force)]),
                                    "c", "lid", size_mm=8.0)
                self.assertNotEqual(answer["status"], "unknown", answer.get("reason"))
                total = [sum(joint["force_n"][axis] for joint in answer["joints"])
                         for axis in range(3)]
                for got, want in zip(total, force):
                    self.assertAlmostEqual(got, -want, delta=0.01)

    def test_a_free_lid_without_a_load_is_answered_and_named(self):
        for force in (-10.0, 10.0):  # the base goes away from the lid, or into it
            answer = core.check(lid_on_base(("base", (60.0, 5.0, 5.0), (0.0, 0.0, force))),
                                "c", "lid", size_mm=5.0)
            self.assertEqual((answer["free"], answer["max_principal_mpa"]), (["lid"], 0.0))
            self.assertFalse(answer["joints"][0]["bears"])

    def test_a_load_the_stops_cannot_balance_names_the_body(self):
        tipped = lid_on_base(("lid", (40.0, 5.0, 20.0), (0.0, 0.0, -10.0)))
        answer = core.check(tipped, "c", "base", size_mm=5.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("'lid' is not held", answer["reason"])
        self.assertNotIn("max_principal_mpa", answer)


@NEEDS_FEM
class JointsTest(unittest.TestCase):

    def test_two_joints_share_the_load(self):
        plate = scene(
            [bar("base", 0.0, 100.0, width=20.0), bar("top", 0.0, 100.0, 10.0, width=20.0)],
            [Joint("base", kind="support", at=((0.0, 10.0, 5.0), 12.0)),
             Joint("base", kind="support", at=((100.0, 10.0, 5.0), 12.0)),
             Joint("top", "base", at=((20.0, 10.0, 10.0), 4.0)),
             Joint("top", "base", at=((80.0, 10.0, 10.0), 4.0))],
            [("top", (40.0, 10.0, 20.0), (0.0, 0.0, -100.0))])
        first, second = core.check(plate, "c", "top", size_mm=5.0)["joints"]
        self.assertAlmostEqual(first["force_n"][2] + second["force_n"][2], 100.0, delta=0.1)
        self.assertGreater(first["force_n"][2], second["force_n"][2])

    def test_a_post_on_a_plate_is_not_softer_than_a_clamped_one(self):
        post = Instance("post", (45.0, 55.0, 10.0, 20.0, 4.0, 44.0), body=PLASTIC)
        plate = Instance("plate", (0.0, 100.0, 0.0, 30.0, 0.0, 4.0), body=PLASTIC)
        glued = Joint("post", "plate", at=((50.0, 15.0, 4.0), 7.2))
        ends = [Joint("plate", kind="support", at=((x, 15.0, 2.0), 16.0)) for x in (0.0, 100.0)]
        load = [("post", (50.0, 15.0, 44.0), (20.0, 0.0, 0.0))]
        meshes = {body.id: core._mesh(body, 3.0) for body in (post, plate)}
        with mock.patch.object(core, "_mesh", lambda body, size: meshes[body.id]):
            joined, alone = (core.check(scene([post, plate], joints, load), "c", "post")
                             for joints in ([glued, *ends], [glued]))
        self.assertIn("alone", alone)
        for key in ("max_principal_mpa", "nominal_mpa"):
            self.assertGreaterEqual(joined[key], 0.99 * alone[key])

    def test_two_joints_between_the_same_patches_do_not_split_the_load(self):
        twice = halves()
        twice = replace(twice, joints=(*twice.joints, replace(twice.joints[0],
                                                              at=((100.0, 5.0, 5.0), 6.0))))
        one, two = (core.check(s, "c", "left", size_mm=5.0) for s in (halves(), twice))
        self.assertAlmostEqual(two["nominal_mpa"], one["nominal_mpa"], delta=0.05)
        first, ground, second = two["joints"]
        for joint in (first, second):
            self.assertIn("not determined", joint["undetermined"])
            self.assertNotIn("force_n", joint)
        self.assertEqual(ground["force_n"], [0.0, 0.0, 10.0])

    def test_a_thin_plate_in_a_stack_of_two_joints_is_one_patch(self):
        stack = scene(
            [Instance("base", (0.0, 40.0, 0.0, 20.0, 0.0, 5.0), body=PLASTIC),
             Instance("middle", (0.0, 40.0, 0.0, 20.0, 5.0, 7.0), body=PLASTIC),
             Instance("top", (0.0, 40.0, 0.0, 20.0, 7.0, 9.0), body=PLASTIC)],
            [Joint("base", kind="support", at=((0.0, 10.0, 2.5), 8.0)),
             Joint("middle", "base", at=((30.0, 10.0, 5.0), 2.75)),
             Joint("top", "middle", at=((30.0, 10.0, 7.0), 2.75))],
            [("top", (40.0, 10.0, 9.0), (0.0, 0.0, -5.0))])
        answer = core.check(stack, "c", "middle", size_mm=1.5)
        self.assertNotIn("reason", answer)
        lower, upper = answer["joints"]
        # statics: both screws carry the 5 N, the lower one with the longer arm
        self.assertEqual((lower["force_n"], upper["force_n"]),
                         ([0.0, 0.0, 5.0], [0.0, 0.0, -5.0]))
        self.assertAlmostEqual(lower["moment_n_mm"][1], -50.0, delta=0.1)
        self.assertAlmostEqual(upper["moment_n_mm"][1], 50.0, delta=0.1)

    def test_a_patch_on_a_clamp_is_clamped(self):
        clamp = Joint("left", kind="support", at=((100.0, 5.0, 5.0), 8.0))
        short = halves(ground=False)
        short = replace(short, joints=(*short.joints, clamp))
        joint, ground = core.check(short, "c", "left", size_mm=5.0)["joints"]
        # the ground takes what the joint brings, and gives no more
        self.assertEqual((joint["force_n"], ground["force_n"]),
                         ([0.0, 0.0, -10.0], [0.0, 0.0, 10.0]))
        self.assertEqual((joint["moment_n_mm"][1], ground["moment_n_mm"][1]),
                         (1000.0, -1000.0))

    def test_a_spot_that_misses_a_body_names_it_once_for_the_group(self):
        apart = replace(halves(), instances=(bar("left", 0.0, 100.0),
                                             bar("right", 150.0, 200.0)))
        solved = {}
        with mock.patch.object(group, "solve", wraps=group.solve) as solve:
            for body in ("left", "right"):
                with self.assertRaisesRegex(ValueError, "of the body 'right' .*holds no face"):
                    core.check(apart, "c", body, size_mm=5.0, solved=solved)
        self.assertEqual(solve.call_count, 1)


@NEEDS_FEM
class JoinedRunTest(unittest.TestCase):

    def test_a_neighbour_of_the_group_changes_the_answer_of_a_body(self):
        found = dict(max_principal_mpa=1.0, at=[0.0, 0.0, 0.0], nominal_mpa=1.0,
                     nominal_margin_mm=1.0, solver="direct", joints={})
        edited = halves()
        edited = replace(edited, instances=(edited.instances[0], bar("right", 100.0, 190.0)))
        with mock.patch.object(fem, "mesh", return_value=(None, None)), \
                mock.patch.object(group, "solve",
                                  return_value=({"left": found, "right": found}, [])) as solve:
            base = runner.run(halves())
            self.assertEqual(solve.call_count, 1)
            self.assertEqual(sorted(base["results"]), ["c/left", "c/right"])
            self.assertEqual(runner.run(halves(), base=base)["carried_over"],
                             ["c/left", "c/right"])
            self.assertEqual(runner.run(edited, base=base)["carried_over"], [])


if __name__ == "__main__":
    unittest.main()
