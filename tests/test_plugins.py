"""The plugins of agent3d, each on a model with a known answer (R-ASK-010), and `run` with
their origin (R-ASK-006)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import re
import tempfile
import unittest

import numpy as np
from build123d import Align, Box

from agent3d.plugins import fem
from tests.test_ask import project, say

PEG = """parts = (cad.solid("peg", cad.cylinder(10, 0, 40)),
             cad.solid("arm", cad.box(0, 20, 0, 50, 20, 26)),
             cad.solid("strip", cad.box(0, 30, 0, 10, 40, 44) - Pos(15, 5, 0) * cad.cylinder(4, 39, 45)))"""
ANGLE = """parts = (cad.solid("angle", cad.box(0, 20, 0, 60, 0, 3) + cad.box(0, 3, 0, 60, 0, 20)),)"""
TEE = """parts = (cad.solid("tee", cad.box(0, 30, 0, 60, 26, 30) + cad.box(13, 17, 0, 60, 0, 26)),)"""
# a case with a lid, a board in it and a USB opening 10 x 4 in its front wall
OPEN = """parts = (cad.solid("box", cad.box(0, 40, 0, 40, 0, 30) - cad.box(2, 38, 2, 38, 2, 30)),
             cad.solid("holed", cad.box(100, 140, 0, 40, 0, 30) - cad.box(102, 138, 2, 38, 2, 30)
                       - cad.box(115, 125, -1, 3, 10, 14)),
             cad.solid("board", cad.box(10, 30, 10, 30, 2, 5)),
             cad.solid("board2", cad.box(110, 130, 10, 30, 2, 5)),
             cad.solid("lid", cad.box(0, 40, 0, 40, 30, 40)),
             cad.solid("lid2", cad.box(100, 140, 0, 40, 30, 40)))"""
BEAM = """parts = (cad.solid("beam", cad.box(0, 20, 0, 6, 0, 100)),)"""
SNAP_ARM = """parts = (cad.solid("arm", cad.box(0, 3, 0, 1, 0, 30)),)"""
# an arm 20 x 6 x 60 stands on a plate; its root edges across the arm are filleted
def arm_on_plate(radius):
    return f"""arm = cad.box(0, 20, 0, 6, 5, 65) + cad.box(-20, 40, -20, 26, 0, 5)
    root = arm.edges().filter_by(cad.cad.Axis.X).filter_by_position(cad.cad.Axis.Y, -0.01, 6.01)
    parts = (cad.solid("arm", cad.cad.fillet(root.filter_by_position(cad.cad.Axis.Z, 4.99, 5.01), {radius})),)"""
CASE = """parts = (cad.solid("box", cad.box(0, 40, 0, 40, 0, 30) - cad.box(2, 38, 2, 38, 2, 30)),
             cad.solid("board", cad.box(10, 20, 10, 20, 2, 5)),
             cad.solid("lid", cad.box(0, 40, 0, 40, 30, 40)),
             cad.solid("plate", cad.box(-10, 50, -10, 0, 0, 40)),
             cad.solid("far", cad.box(100, 110, 0, 10, 0, 10)))"""


def number(text, label):
    """The number after a label in the printed text."""
    return float(re.search(rf"{label} (-?[\d.]+)", text).group(1))


def stress(test, *words, parts=PEG):
    code, text = say("run", "--project", str(project(test, parts)), "stress", *words)
    return code, text


class Stress(unittest.TestCase):
    def test_a_round_peg_in_bending_is_M_over_W(self):
        code, text = stress(self, "peg", "--at", "Z=10", "--force", "20", "--arm", "30",
                            "--dir", "-X", "--allowed", "5")
        w = math.pi * 10 ** 3 / 32
        self.assertAlmostEqual(number(text, "sigma"), 600 / w, delta=0.05)
        self.assertEqual(code, 3)  # 6.1 MPa over 5
        self.assertIn("over the allowed 5", text)

    def test_a_rectangular_arm_is_b_h3_over_12_about_the_axis_normal_to_the_force(self):
        text = stress(self, "arm", "--at", "Y=10", "--force", "10", "--arm", "40", "--dir", "+Z",
                      "--allowed", "9")
        self.assertEqual(text[0], 0)
        self.assertAlmostEqual(number(text[1], "\u222bz\u00b2"), 20 * 6 ** 3 / 12, delta=0.1)
        self.assertAlmostEqual(number(text[1], "sigma"), 400 / 120, delta=0.01)
        wide = stress(self, "arm", "--at", "Y=10", "--force", "10", "--arm", "40", "--dir", "X")[1]
        self.assertAlmostEqual(number(wide, "sigma"), 400 / (6 * 20 ** 2 / 6), delta=0.01)

    def test_a_strip_with_a_hole_in_tension_is_F_over_the_net_area(self):
        code, text = stress(self, "strip", "--at", "Y=5", "--pull", "208", "--allowed", "1.9")
        self.assertAlmostEqual(number(text, "A"), 26 * 4, delta=1.5)  # the circle is a polygon
        self.assertAlmostEqual(number(text, "sigma"), 2.0, delta=0.05)
        self.assertEqual(code, 3)

    def test_an_unsymmetric_section_has_the_product_of_inertia_in_its_stress(self):
        # an equal angle 20 x 20 x 3, M = 2000 N*mm: the integrals of x2 and z2 4030.0, of xz -2343.2 about the
        # centroid; the largest fibre of the general formula is 9.08, M / W of Ixx alone 6.90
        for way in ("X", "Z"):
            text = stress(self, "angle", "--at", "Y=30", "--force", "100", "--arm", "20",
                          "--dir", way, parts=ANGLE)[1]
            self.assertAlmostEqual(number(text, "\u222bxz"), -2343.2, delta=0.5)
            self.assertAlmostEqual(number(text, "sigma"), 9.077, delta=0.01)

    def test_a_t_section_is_M_c_over_I_about_each_axis(self):
        # flange 30 x 4, web 4 x 26: A 224, the centroid 21.036 above the foot, the integral of z2 18554.4
        # (c 21.036), of x2 9138.7 (c 15): sigma 2000 * 21.036 / 18554.4 and 2000 * 15 / 9138.7
        text = stress(self, "tee", "--at", "Y=30", "--force", "100", "--arm", "20", "--dir", "Z",
                      parts=TEE)[1]
        self.assertAlmostEqual(number(text, "A"), 224, delta=0.1)
        self.assertAlmostEqual(number(text, "sigma"), 2.267, delta=0.005)
        text = stress(self, "tee", "--at", "Y=30", "--force", "100", "--arm", "20", "--dir", "X",
                      parts=TEE)[1]
        self.assertAlmostEqual(number(text, "sigma"), 3.283, delta=0.005)

    def test_the_loops_of_the_cut_are_counted_and_the_force_acts_on_all(self):
        parts = 'parts = (cad.solid("two", cad.box(0, 10, 0, 10, 0, 10) + cad.box(30, 40, 0, 10, 0, 10)),)'
        text = stress(self, "two", "--at", "Y=5", "--pull", "200", parts=parts)[1]
        self.assertIn("A 200.0 mm2 of 2 loop(s); the force acts on the whole cut", text)

    def test_a_wrong_call_is_one_line(self):
        code, text = stress(self, "peg", "--at", "Z=10", "--force", "1", "--arm", "1", "--dir", "Z")
        self.assertEqual(code, 4)  # the plugin failed
        self.assertIn("one in the plane", text.splitlines()[-1])
        self.assertIn("one in the plane", stress(self, "peg", "--at", "Z=10", "--force", "1", "--arm", "1")[1])
        self.assertIn("does not cut", stress(self, "peg", "--at", "Z=99", "--pull", "1")[1])


class SkinHeat(unittest.TestCase):
    def heat(self, *words):
        return say("run", "--project", str(project(self, CASE)), "skin_heat", *words)

    def test_a_closed_box_is_P_over_h_A_of_its_outside_only(self):
        code, text = self.heat("box,lid", "--power", "5", "--ambient", "30", "--h", "5..10",
                               "--except", "Y=0", "--limit", "55")
        area = 5 * 1600
        self.assertAlmostEqual(number(text, "outer area"), area, delta=1)
        self.assertAlmostEqual(number(text, "h 5: wall"), 30 + 5 / (5 * area / 1e6), delta=0.1)
        self.assertAlmostEqual(number(text, "h 10: wall"), 30 + 5 / (10 * area / 1e6), delta=0.1)
        self.assertEqual(code, 3)  # 30 + 125 = 155 C at h 5
        self.assertIn("over the limit 55", text)

    def test_faces_against_other_bodies_and_a_single_h_do_not_count(self):
        code, text = self.heat("box,lid", "--power", "5", "--ambient", "30", "--h", "10")
        self.assertAlmostEqual(number(text, "outer area"), 5 * 1600, delta=1)  # the plate holds one
        self.assertEqual(code, 0)


    def test_the_inner_walls_and_an_opening_add_no_area_a_board_inside_takes_none(self):
        # the convex hull of the case: 2 * 1600 + 4 * 40 * 40 = 9600 mm2, closed or with a port
        for case in ("box,lid", "holed,lid2"):
            text = say("run", "--project", str(project(self, OPEN)), "skin_heat", case,
                       "--power", "5", "--ambient", "30", "--h", "10")[1]
            self.assertAlmostEqual(number(text, "outer area"), 9600, delta=1, msg=text)
        self.assertIn("convex hull", say("run", "--project", str(project(self, OPEN)),
                                         "skin_heat", "--help")[1])


def solved(test, parts, *words):
    return say("run", "--project", str(project(test, parts)), "fem", *words)[1]


class Fem(unittest.TestCase):
    def test_a_cantilever_is_M_over_W_at_mid_length_and_P_L3_over_3EI_at_the_tip(self):
        # 20 x 6 x 100, 10 N across the 6 mm at the tip: sigma 500 / 120 = 4.17 MPa at z = 50,
        # the deflection 10 * 100**3 / (3 * 2000 * 360) = 4.63 mm
        text = solved(self, BEAM, "beam", "--fix", "Z=0", "--load", "Z=100", "--force", "0,10,0")
        self.assertAlmostEqual(number(text, "largest displacement, mm: peak"), 4.63, delta=0.23, msg=text)
        pins = [("Z=0", dict.fromkeys(range(3), 0.0), None), ("Z=100", {}, (0, 10, 0))]
        points, sigma, *_ = fem._fields(Box(20, 6, 100, align=Align.MIN), 2, 4, pins, 2000, 0.38, 1)
        near = (abs(points[:, 2] - 50) < 1.5) & (points[:, 1] < 1e-6)
        self.assertAlmostEqual(sigma[near, 2, 2].mean(), 4.17, delta=0.21)

    def test_a_root_fillet_of_r_0_4_peaks_near_32_and_of_r_3_does_not(self):
        # 24.76 N across the 6 mm at the tip of an arm 20 x 6 x 60: nominal 12.4 MPa; the independent
        # solver (gmsh + scikit-fem P2) gave 32.0 and 31.3 MPa at r 0.4
        words = ("arm", "--fix", "Z=0", "--load", "Z=65", "--force", "0,24.76,0", "--allowed", "20")
        text = solved(self, arm_on_plate(0.4), *words)
        self.assertAlmostEqual(number(text, "first principal stress, MPa: peak"), 31.5, delta=3.2, msg=text)
        self.assertIn("is over 20", text)
        self.assertNotIn("not settled", text)
        self.assertNotIn("is over", solved(self, arm_on_plate(3), *words))

    def test_a_snap_arm_pushed_at_its_tip_has_the_strain_1_5_t_delta_over_L2(self):
        # t 1, L 30, delta 1: 0.167 %, read from 0.5 mm off the clamp (the strain there is 3 % lower)
        text = solved(self, SNAP_ARM, "arm", "--fix", "Z=0", "--move", "Z=30", "--to", "Y=1",
                      "--mm", "0.7", "--away", "0.5")
        self.assertAlmostEqual(number(text.split("first principal strain")[1], "0.5 mm away"), 0.1667, delta=0.0167, msg=text)

    def test_the_stress_along_the_beam_away_from_the_clamp_is_M_over_W_and_the_compression_is_printed(self):
        text = solved(self, BEAM, "beam", "--fix", "Z=0", "--load", "Z=100", "--force", "0,10,0",
                      "--across", "Z", "--away", "40")
        line = text.split("stress along Z")[1]
        z = float(re.search(r"mm away [\d.]+ at \[[\d.]+, [\d.]+, ([\d.]+)\]", line).group(1))
        self.assertAlmostEqual(number(line, "mm away"), 10 * (100 - z) / 120, delta=0.05 * 10 * (100 - z) / 120)
        tension = number(text.split("first principal stress")[1], "40 mm away")
        self.assertAlmostEqual(number(text.split("largest compression")[1], "40 mm away"), tension, delta=0.5)

    def test_a_snap_arm_pushed_by_a_strip_on_a_sloped_face_reads_between_the_free_and_the_guided_end(self):
        # t 2, L 30 with a 45 degree chamfer 1 mm at the tip, a strip of it moved 0.5 mm in y: the free
        # end gives 1.5 t delta / L2 = 0.17 %, an end that cannot turn twice that
        arm = """edge = cad.box(0, 3, 0, 2, 0, 30)
    root = edge.edges().filter_by(cad.cad.Axis.X).filter_by_position(cad.cad.Axis.Z, 29.9, 30.1)
    parts = (cad.solid("arm", cad.cad.chamfer(root.filter_by_position(cad.cad.Axis.Y, 1.9, 2.1), 1)),)"""
        text = solved(self, arm, "arm", "--fix", "Z=0", "--move", "Z>29.3,Y>1.2", "--to", "Y=0.5",
                      "--mm", "1", "--away", "0.5")
        self.assertAlmostEqual(number(text, "largest displacement, mm: peak"), 0.5, delta=0.02, msg=text)
        self.assertTrue(0.16 < number(text.split("first principal strain")[1], "0.5 mm away") < 0.35, text)

    def test_the_area_of_a_region_that_cuts_triangles_is_that_of_its_triangles(self):
        shape = Box(20, 6, 100, align=Align.MIN)
        pins = [("Z=0", dict.fromkeys(range(3), 0.0), None), ("Z>99.2,X<1.1", {}, (0, 10, 0))]
        mesh = fem._mesh(shape, 3, 4)
        _, _, areas, masks = fem._surface(mesh, pins, 3)
        on = fem.ng.GridFunction(fem.ng.SurfaceL2(mesh, order=0))
        on.vec.FV().NumPy()[:] = masks[1]
        self.assertAlmostEqual(fem.ng.Integrate(on, mesh, fem.ng.BND), areas[masks[1]].sum(), delta=1e-6)
        self.assertGreater(areas[masks[1]].sum(), 0)

    def test_a_plane_through_a_thin_flange_holds_no_surface(self):
        flange = 'parts = (cad.solid("peg", cad.box(0, 20, 0, 3, 0, 20) + cad.box(8, 12, 3, 40, 8, 12)),)'
        text = solved(self, flange, "peg", "--fix", "Y=1.5", "--load", "Y=40", "--force", "0,0,-1")
        self.assertIn("holds 0 mm2", text)

    def test_regions_that_hold_nothing_a_line_a_load_in_a_fixed_one_and_an_unheld_body_are_refused(self):
        load = ("--load", "Z=100", "--force", "0,10,0")
        for words, said in [(("--fix", "Z=7", *load), "holds 0 mm2"),
                            (("--fix", "Z=0", "--move", "X=0,Y=0", "--to", "Y=1"), "a line or a point"),
                            (("--fix", "Z=100", *load), "a load lies inside"),
                            (load, "not held"),
                            (("--fix", "Z>=0", *load), "condition"),
                            (("--fix", "Z=0", "--move", "Z=100", "--to", "Y:1"), "--to"),
                            (("--fix", "Z=0", *load, "--across", "W"), "axis"),
                            (("--fix", "Z=0", "--move", "Z=100"), "give a --to"),
                            (("--fix", "Z>-1"), "cover the whole body")]:
            with self.subTest(words=words):
                self.assertIn(said, solved(self, BEAM, "beam", *words))


# A snap: the arm of the hook stands at x 0..1.5 and its tooth (x to 2.5, z 15..18) is under the ledge of the pocket;
# the hook comes off along +Z, the tooth gives along -X by 1.0 to clear the ledge. "back" is what the arm meets if it steps back whole.
SNAP = {"pull": "Z", "inward": "-X", "tip": "-9,-9,8,9,9,30", "arm": (15, 1.5, 10), "load": 2}


def snap_project(test, tooth, back, params=SNAP):
    parts = f"""parts = (cad.solid("hook", cad.box(-5, 1.5, -5, 5, -5, 0) + cad.box(0, 1.5, -5, 5, 0, 18) + cad.box(1.5, {1.5 + tooth}, -5, 5, 15, 18)),
             cad.solid("pocket", cad.box(1.5, 6, -5, 5, 18, 22)),
             cad.solid("back", cad.box({back}, {back + 1}, -5, 5, 5, 30)))"""
    return project(test, parts, f'Pair("hook", "pocket", "snaps", "a clip", params={params!r}),')


class Snapfit(unittest.TestCase):
    def judged(self, *args, **more):
        folder = snap_project(self, *args, **more)
        return say("run", "--project", str(folder), "snapfit")

    def test_a_snap_that_holds_prints_its_numbers_and_finds_nothing(self):
        code, text = self.judged(1.0, -1.5)
        self.assertEqual(code, 0, text)
        self.assertIn("engagement e: 1.00 mm", text)
        self.assertIn("free retreat r: 0.50 mm", text)

    def test_a_hook_that_steps_back_whole_holds_nothing(self):
        code, text = self.judged(1.0, -4)
        self.assertEqual(code, 3)
        self.assertIn("hook / pocket: the hook steps back whole", text)

    def test_an_engagement_under_the_print_accuracy_is_a_problem(self):
        code, text = self.judged(0.15, -1.1)
        self.assertEqual(code, 3)
        self.assertNotIn("steps back", text)
        self.assertIn("less than twice the print accuracy", text)

    def test_a_hook_with_nothing_behind_it_is_unknown_not_clear(self):
        code, text = self.judged(1.0, 30)
        self.assertEqual(code, 3)
        self.assertIn("hook / pocket: unknown: the free retreat has no stop within 5 mm", text)

    def test_a_zone_that_cuts_nothing_of_the_hook_is_said(self):
        code, text = self.judged(1.0, -1.5, params={**SNAP, "zone": "100,100,100,110,110,110"})
        self.assertEqual(code, 3)
        self.assertIn("the zone cuts nothing of hook", text)

    def test_a_param_given_after_the_names_replaces_that_of_the_pair(self):
        folder = snap_project(self, 1.0, -1.5)
        code, text = say("run", "--project", str(folder), "snapfit", "hook", "pocket", "--load=50")
        self.assertEqual(code, 3)
        self.assertIn("is under the load 50 N", text)

    def test_a_param_that_is_no_option_of_a_snap_is_named(self):
        code, text = self.judged(1.0, -1.5, params={**SNAP, "lenght": 3})
        self.assertEqual(code, 3)
        self.assertIn("no such params of a snap: lenght", text)

    def test_params_none_of_which_a_snap_has_are_one_unknown_line_and_no_params_are_silent(self):
        code, text = self.judged(1.0, -1.5, params={"least_mm": 2})
        self.assertIn("unknown: no such params of a snap: least_mm", text)
        self.assertEqual(self.judged(1.0, -1.5, params={})[0], 0)

    def test_without_pull_the_way_the_tool_knows_is_used(self):
        params = {key: value for key, value in SNAP.items() if key != "pull"}
        code, text = self.judged(1.0, -1.5, params=params)
        self.assertEqual(code, 3)
        self.assertIn("no way off known", text)


class Origin(unittest.TestCase):
    def test_run_lists_the_plugins_and_shows_their_help_in_a_folder_without_a_model(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        code, text = say("run", "--project", folder)
        self.assertEqual(code, 0)
        self.assertRegex(text, r"fem\s+agent3d, tested")
        self.assertIn("does not prove", say("run", "--project", folder, "fem", "--help")[1])


    def test_run_lists_the_origin_and_a_project_plugin_shadows_a_shipped_one(self):
        folder = project(self, PEG)
        code, text = say("run", "--project", str(folder))
        self.assertRegex(text, r"skin_heat\s+agent3d, tested")
        self.assertRegex(text, r"stress\s+agent3d, tested")
        (folder / "plugins").mkdir()
        (folder / "plugins" / "stress.py").write_text('"""Mine."""\ndef check(model):\n    return []\n')
        (folder / "plugins" / "mine.py").write_text('"""Another."""\ndef check(model):\n    return ["x"]\n')
        text = say("run", "--project", str(folder))[1]
        self.assertRegex(text, r"stress\s+project, not tested, shadows agent3d's\s+Mine")
        self.assertRegex(text, r"mine\s+project, not tested\s+Another")
        self.assertEqual(say("run", "--project", str(folder), "stress")[0], 0)
        self.assertIn("does not prove", say("run", "--project", str(folder), "skin_heat", "--help")[1])


if __name__ == "__main__":
    unittest.main()
