"""The text of check: one line per fault, the most harmful first."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d.checks.apart import NOT_SEARCHED
from agent3d.commands.brief import brief


def row(request, bodies, result="blocked", **what):
    return dict(request=request, result=result, bodies=bodies, at=None, what=what)


def lines(*problems, **more):
    return brief(dict(problems=list(problems), **more))


class Brief(unittest.TestCase):
    def test_one_fault_of_several_requests_is_one_line(self):
        said = lines(row("assembled:a", ["tray", "switch"], overlap_mm3=10.0, at=[1, 2, 3]),
                     row("assembled:b", ["tray", "switch"], overlap_mm3=10.0, at=[1, 2, 3]),
                     row("on:switch", ["switch", "tray"], overlap_mm3=10.0),
                     row("apart:a", ["switch", "tray"], "unknown", overlap_mm3=10.0,
                         knot=f"tray and switch hold each other; {NOT_SEARCHED}"))["problems"]
        self.assertEqual(len(said), 3, said)
        self.assertIn("at rest 10 mm3 at 1 2 3 [assembled:a +2]", said[0])
        self.assertIn("1 more knots", said[1])
        self.assertIn(NOT_SEARCHED, said[2])

    def test_the_worst_first_and_the_thin_gaps_counted(self):
        gaps = [row("pull", ["a", f"b{n}"], "at_risk", gap_mm=n / 10, required_mm=1) for n in range(9)]
        screw = row("screw:s1", ["tool:s1", "lid"], overlap_mm3=2.0)
        way = row("pull", ["a", "rib"], overlap_mm3=1.0)
        said = lines(*gaps, screw, way)["problems"]
        self.assertEqual([line.split()[1] for line in said], ["pull", "screw", "9"], said)
        self.assertIn("a / b0 0 of 1", said[-1])
        self.assertIn("5 more", said[-1])

    def test_screws_with_one_trouble_are_one_line(self):
        said = lines(*(row(f"screw:s{n}", [f"s{n}", "tray"], reason="no hole") for n in (1, 2)))
        self.assertEqual(said["problems"], ["blocked screw s1, s2 / tray: no hole [screw:s1 +1]"])

    def test_a_declared_overlap_comes_before_the_faults_as_a_question(self):
        said = lines(row("assembled:a", ["s", "t"], overlap_mm3=1.0), summary={}, declared_overlaps=[
            dict(bodies=["s", "t"], declared="snaps", why="rocker", depth_mm=0.8, overlap_mm3=1.0,
                 ask="is it meant? measure or confirm")])
        self.assertEqual(list(said), ["summary", "declared_overlaps", "problems"])
        self.assertIn("0.8 mm deep", said["declared_overlaps"][0])
        self.assertIn("measure or confirm", said["declared_overlaps"][0])


if __name__ == "__main__":
    unittest.main()
