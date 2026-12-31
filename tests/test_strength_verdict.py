"""What the answer is worth: at_risk, the refusals instead of a wrong verdict,
and how far the numbers move with the mesh and the drawing."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import pickle
import unittest
from unittest import mock

from agent3d import cad
from agent3d.scene import Joint, Load
from agent3d.strength import core, runner
from tests.test_strength import FailureTest, bar, end_load, face, in_worker, scene


def result(peak, nominal, beside=None, share=1.0):
    return dict(max_principal_mpa=peak, nominal_mpa=nominal, beside_mpa=beside,
                smooth_share=share, nominal_margin_mm=1.0)


class VerdictTest(unittest.TestCase):

    def check(self, found, status, *words):
        answer = core._verdict(found, 10.0)
        self.assertEqual(answer["status"], status)
        for word in words:
            self.assertIn(word, answer["risk"])

    def test_a_peak_near_the_limit_is_at_risk_anywhere(self):
        self.check(result(9.1, 9.1), "at_risk", "0.9 of the limit", "--mesh-mm")

    def test_beside_a_singular_place_a_third_of_the_limit_is_enough(self):
        self.check(result(3.1, 2.0, beside=3.1), "at_risk", "0.3 of the limit")

    def test_above_the_limit_only_at_an_edge_is_at_risk_with_both_numbers(self):
        self.check(result(14.0, 6.0, beside=14.0), "at_risk", "14.00", "6.00",
                   "does not decide by itself")

    def test_above_the_limit_in_a_smooth_place_is_exceeded(self):
        self.check(result(10.1, 10.1), "exceeded")
        self.check(result(30.0, 10.1, beside=30.0), "exceeded")

    def test_above_the_limit_with_no_smooth_place_is_exceeded(self):
        self.check(result(10.1, None, beside=10.1), "exceeded")

    def test_a_small_body_is_at_risk_from_half_the_limit(self):
        self.check(result(6.0, 6.0, share=0.8), "at_risk", "80%", "too low")
        self.check(result(6.0, 6.0, share=0.9), "within_limit")
        self.check(result(4.0, 4.0, share=0.5), "within_limit")


class RefusalTest(unittest.TestCase):

    def test_what_memory_would_not_hold_is_unknown(self):
        out = in_worker("worker.available = lambda: 1e6\n" + FailureTest.JOB)
        self.assertIn("did not fit in the free memory", out)
        self.assertIn("--mesh-mm", out)

    def test_a_death_in_the_solve_is_unknown_with_the_size_of_the_mesh(self):
        said = pickle.dumps("99 tetrahedra at 2 mm")
        sce = scene([bar("beam", 0.0, 80.0)], [face("beam", 0, (0.0, 5.0, 5.0))],
                    [end_load("beam", (80.0, 5.0, 5.0), (0.0, 0.0, -5.0))])
        with mock.patch.object(core.subprocess, "run",
                               return_value=mock.Mock(returncode=-9, stdout=said)):
            answer = core.check(sce, "c", "beam", 2.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("signal 9", answer["reason"])
        self.assertIn("99 tetrahedra", answer["reason"])

    def test_straight_edges_are_said(self):
        found = dict(results={"beam": dict(result(1.0, 1.0), at=[0, 0, 0], joints={},
                                           displacement_mm=0.0)},
                     free=[], free_motion=None, turns={}, setting=0, straight=True, by_chance=False)
        sce = scene([bar("beam", 0.0, 80.0)], [face("beam", 0, (0.0, 5.0, 5.0))],
                    [end_load("beam", (80.0, 5.0, 5.0), (0.0, 0.0, -5.0))])
        with mock.patch.object(core, "compute", return_value=found):
            self.assertIn("polygon", core.check(sce, "c", "beam", 2.0)["meshing"])

    def stopped(self, post, foot, force):
        sce = scene([bar("beam", 0.0, 80.0, z1=6.0), post],
                    [face("beam", 0, (0.0, 5.0, 3.0)), face("post", 2, foot),
                     Joint("beam", "post", "stop")],
                    [end_load("beam", (80.0, 5.0, 3.0), (0.0, 0.0, -force))])
        return core.check(sce, "c", "beam", 2.0)

    def test_a_tip_that_enters_the_beam_is_a_missed_contact(self):
        tip = cad.cad.Pos(70, 5, -5.05) * cad.cad.Cone(4, 0.01, 10)
        answer = self.stopped(cad.solid("post", tip, bar("b", 0, 1).body),
                              (70.0, 5.0, -10.05), 5.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("a contact was missed", answer["reason"])

    def test_a_beam_that_goes_past_the_reach_of_a_contact_is_unknown(self):
        answer = self.stopped(bar("post", 72.0, 80.0, z0=-10.0, z1=-8.0),
                              (76.0, 5.0, -10.0), 60.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("farther than a contact is looked for", answer["reason"])

    def test_an_edge_on_a_steep_slope_is_found(self):
        b = cad.cad
        # a half space under a face at 75 degrees past the end edge of the beam
        half = (b.Pos(80.05, 5, 0) * b.Rot(0, -75, 0) * b.Pos(0, 0, -20)
                * b.Box(80, 30, 40))
        beam, post = cad.box(0, 80, 0, 10, 0, 12), cad.box(70, 96, 0, 10, -10, 24) & half
        sce = scene([cad.solid("beam", beam, bar("b", 0, 1).body),
                     cad.solid("post", post, bar("b", 0, 1).body)],
                    [face("beam", 0, (0.0, 5.0, 6.0)), face("post", 2, (85.0, 5.0, -10.0)),
                     Joint("beam", "post", "stop")],
                    [Load("c", "beam", ((70.0, 5.0, 12.0), 1.0), (0.0, 0.0, -20.0),
                          window={"axis": (0, 0, 1), "centre": (70.0, 5.0, 12.0),
                                  "r_mm": (0.0, 8.0), "along_mm": (-0.01, 0.01)})])
        stop = core.check(sce, "c", "beam", 2.0)["joints"][1]
        self.assertTrue(stop["bears"])
        # the slope pushes along its normal
        self.assertAlmostEqual(stop["force_n"][2] / -stop["force_n"][0],
                               1 / math.tan(math.radians(75)), delta=0.02)

    def test_bodies_that_pass_through_each_other_without_a_stop_are_noticed(self):
        fork = cad.box(0, 80, 0, 10, -8, -2) + cad.box(0, 10, 0, 10, -2, 0)
        beam = bar("beam", 0.0, 80.0, z1=6.0)
        sce = scene([beam, cad.solid("fork", fork, beam.body)],
                    [face("fork", 0, (0.0, 5.0, -5.0)),
                     Joint("beam", "fork", at=((5.0, 5.0, 0.0), 4.0))],
                    [end_load("beam", (80.0, 5.0, 3.0), (0.0, 0.0, -20.0))])
        answer = core.check(sce, "c", "beam", 4.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("no stop between them", answer["reason"])

    def test_an_answer_that_depends_on_the_machine_is_not_carried_over(self):
        sce = scene([bar("beam", 0.0, 80.0)], [face("beam", 0, (0.0, 5.0, 5.0))],
                    [end_load("beam", (80.0, 5.0, 5.0), (0.0, 0.0, -5.0))])
        out = dict(unknown="no mesh of beam in time", by_chance=True)
        with mock.patch.object(core, "compute", return_value=out):
            base = runner.run(sce)
            self.assertEqual(runner.run(sce, base=base)["carried_over"], [])


class MeshTest(unittest.TestCase):

    def test_a_thin_wall_reads_the_same_on_a_fine_mesh(self):
        wall = bar("wall", 0.0, 60.0, z1=1.5, width=20.0)
        sce = scene([wall], [face("wall", 0, (0.0, 10.0, 0.75))],
                    [end_load("wall", (60.0, 10.0, 0.75), (0.0, 0.0, -2.0))])
        beam = 6 * 2.0 * 57 / (20 * 1.5 ** 2)  # the stress 3 mm from the grip
        # at the surface the wide wall holds its sides near the grip, which the
        # beam formula does not know: 6% above it on either mesh
        with mock.patch.object(core, "NOMINAL_MM", 3.0):
            for size in (2.0, 1.0):
                nominal = core.check(sce, "c", "wall", size)["nominal_mpa"]
                self.assertAlmostEqual(nominal, beam, delta=0.07 * beam)

    def test_a_shift_of_a_hundredth_moves_the_peak_little(self):
        def peak(gap):
            post = bar("post", 70.0, 90.0, z0=-10.0, z1=-gap)
            sce = scene([bar("beam", 0.0, 80.0, z1=6.0), post],
                        [face("beam", 0, (0.0, 5.0, 3.0)), face("post", 2, (80.0, 5.0, -10.0)),
                         Joint("beam", "post", "stop")],
                        [end_load("beam", (80.0, 5.0, 3.0), (0.0, 0.0, -15.0))])
            return core.check(sce, "c", "beam", 2.0)["max_principal_mpa"]
        self.assertAlmostEqual(peak(0.01), peak(0.0), delta=0.15 * peak(0.0))


if __name__ == "__main__":
    unittest.main()
