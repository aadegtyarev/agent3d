"""The plugins of agent3d, each on a model with a known answer (R-ASK-010), and `run` with
their origin (R-ASK-006)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import re
import unittest

from tests.test_ask import project, say

PEG = """parts = (cad.solid("peg", cad.cylinder(10, 0, 40)),
             cad.solid("arm", cad.box(0, 20, 0, 50, 20, 26)),
             cad.solid("strip", cad.box(0, 30, 0, 10, 40, 44) - Pos(15, 5, 0) * cad.cylinder(4, 39, 45)))"""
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
        self.assertAlmostEqual(number(text, "W"), w, delta=0.01 * w)
        self.assertAlmostEqual(number(text, "sigma"), 600 / w, delta=0.05)
        self.assertEqual(code, 3)  # 6.1 MPa over 5
        self.assertIn("over the allowed 5", text)

    def test_a_rectangular_arm_is_b_h3_over_12_about_the_axis_normal_to_the_force(self):
        text = stress(self, "arm", "--at", "Y=10", "--force", "10", "--arm", "40", "--dir", "+Z",
                      "--allowed", "9")
        self.assertEqual(text[0], 0)
        self.assertAlmostEqual(number(text[1], "I"), 20 * 6 ** 3 / 12, delta=0.1)
        self.assertAlmostEqual(number(text[1], "W"), 20 * 6 ** 2 / 6, delta=0.1)
        self.assertAlmostEqual(number(text[1], "sigma"), 400 / 120, delta=0.01)
        wide = stress(self, "arm", "--at", "Y=10", "--force", "10", "--arm", "40", "--dir", "X")[1]
        self.assertAlmostEqual(number(wide, "W"), 6 * 20 ** 2 / 6, delta=0.1)

    def test_a_strip_with_a_hole_in_tension_is_F_over_the_net_area(self):
        code, text = stress(self, "strip", "--at", "Y=5", "--pull", "208", "--allowed", "1.9")
        self.assertAlmostEqual(number(text, "A"), 26 * 4, delta=1.5)  # the circle is a polygon
        self.assertAlmostEqual(number(text, "sigma"), 2.0, delta=0.05)
        self.assertEqual(code, 3)

    def test_a_wrong_call_is_one_line(self):
        code, text = stress(self, "peg", "--at", "Z=10", "--force", "1", "--arm", "1", "--dir", "Z")
        self.assertEqual(code, 3)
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


class Origin(unittest.TestCase):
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
