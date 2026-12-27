"""What the answer is worth: at_risk, the refusals instead of a wrong verdict,
and how far the numbers move with the mesh and the drawing."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import unittest
from unittest import mock

from agent3d import cad
from agent3d.scene import Joint, Load
from agent3d.strength import core, runner
from tests.test_strength import FailureTest, bar, end_load, face, in_worker, scene


def result(peak, beside):
    return dict(max_principal_mpa=peak, beside_mpa=beside, nominal_margin_mm=1.0)


class VerdictTest(unittest.TestCase):

    def test_a_peak_near_the_limit_is_at_risk_anywhere(self):
        answer = core._verdict(result(9.1, None), 10.0)
        self.assertEqual(answer["status"], "at_risk")
        self.assertIn("0.9 of the limit", answer["risk"])

    def test_beside_a_singular_place_half_the_limit_is_enough(self):
        answer = core._verdict(result(6.0, 5.1), 10.0)
        self.assertEqual(answer["status"], "at_risk")
        self.assertIn("0.5 of the limit", answer["risk"])
        self.assertIn("--mesh-mm", answer["risk"])

    def test_away_from_the_limit_and_above_it(self):
        self.assertEqual(core._verdict(result(8.0, 4.0), 10.0), {"status": "within_limit"})
        self.assertEqual(core._verdict(result(10.1, None), 10.0), {"status": "exceeded"})


class RefusalTest(unittest.TestCase):

    def test_what_memory_would_not_hold_is_not_started(self):
        out = in_worker("worker.available = lambda: 1e6\n" + FailureTest.JOB)
        self.assertIn("GB of memory", out)
        self.assertIn("--mesh-mm", out)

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
        with mock.patch.object(core, "NOMINAL_MM", 3.0):
            for size in (2.0, 1.0):
                nominal = core.check(sce, "c", "wall", size)["nominal_mpa"]
                self.assertAlmostEqual(nominal, beam, delta=0.05 * beam)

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
