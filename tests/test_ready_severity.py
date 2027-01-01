"""R-READY-SEVERITY: what the design must fix is `blocked` and comes first, a finding stays open
across runs until it is gone, what passes is counted and what was fixed is listed (D-20270101-09, -11)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import shutil
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from agent3d import journal
from agent3d.commands import printing, ready
from tests.test_ask import APART_LOOSE, model_file, say

DECLARED = 'PAIRS = (Pair("b", "a", "held", "a latch"), Pair("c", "a", "held", "a latch"))'


def declare(folder):
    file = folder / "model3d.py"
    file.write_text(file.read_text().replace("PAIRS = ()", DECLARED))


class Severity(unittest.TestCase):
    def test_a_part_nothing_holds_is_blocked_and_first_and_exit_3_until_it_is_declared(self):
        folder = model_file(self, APART_LOOSE)
        code, text = say("ready", "--project", str(folder))
        lines = text.splitlines()
        self.assertEqual(code, 3, text)
        self.assertRegex(lines[0], r"^ready: 2 blocked \(2 parts nothing holds\)")
        self.assertEqual(lines[1], "fix in the design:")
        self.assertIn("held: b: leaves by", lines[2])
        out = json.loads(say("ready", "--project", str(folder), "--json")[1])
        self.assertEqual([row["severity"] for row in out["findings"] if row["source"] == "held"], ["blocked"] * 2)
        self.assertEqual(out["summary"]["blocked"], 2)
        declare(folder)
        code, text = say("ready", "--project", str(folder))
        self.assertNotIn("fix in the design", text)
        self.assertEqual(text.splitlines()[0], "ready: 1 at risk")
        self.assertEqual(say("ready", "--project", str(folder), "--json")[0], 3)  # the rest is at risk, still exit 3

    def test_a_finding_open_in_two_runs_says_since_when_and_a_fixed_one_is_listed(self):
        folder = model_file(self, APART_LOOSE)
        say("ready", "--project", str(folder))
        text = say("ready", "--project", str(folder))[1]
        self.assertRegex(text, r"held: b: leaves by .*\| open since \d\d\.\d\d, 2 runs")
        declare(folder)
        text = say("ready", "--project", str(folder))[1]
        self.assertRegex(text, r"fixed since the last run \(\d\d:\d\d\):\nheld: (b|c)\nheld: (b|c)\n")

    def test_the_order_of_the_text(self):
        row = lambda severity, what: dict(source="x", states=[], what=what, severity=severity, kind="k")
        record = dict(summary=dict(blocked=1, blocked_by={"k": 1}, at_risk=1, waiting=2, accepted=2),
                      findings=[row("at_risk", "risky"), row("blocked", "broken")],
                      waiting=[1, 2, 3], measure_first=[dict(body="m1"), dict(body="m2")],
                      fixed=dict(since="10:00", findings=["old"]), not_checked=["wires"])
        self.assertEqual(ready._text(record).splitlines(), [
            "ready: 1 blocked (1 k), 1 at risk, 2 wait for measurements, 2 accepted",
            "fix in the design:", "x: broken", "at risk:", "x: risky",
            "wait for measurements: 2 bodies to measure, gaps beside their guessed sizes wait (m1, m2)",
            "fixed since the last run (10:00):", "old", "not checked: wires"])


class Printing(unittest.TestCase):
    def test_a_clear_body_is_one_line_with_its_side_and_a_problem_stays_whole(self):
        record = dict(bodies=[dict(bodies=["rib"], result="clear", orientations=[dict(down="-Z")]),
                              dict(bodies=["arm"], result="at_risk", orientations=[dict(down="+Y")])])
        shown = printing._brief(record)
        self.assertEqual(shown["clear"], ["rib: clear, down -Z"])
        self.assertEqual([one["bodies"] for one in shown["bodies"]], [["arm"]])


class Fixed(unittest.TestCase):
    def follow(self, folder, findings, ran):
        out = dict(findings=findings, ran=ran)
        journal._follow(folder / "m", Namespace(command="ready"), "", out)
        return out

    def test_a_source_that_did_not_run_fixes_nothing_and_keeps_its_date(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        held = dict(source="held", keys=["held|b|"])
        self.follow(folder, [held], ["held|"])
        out = self.follow(folder, [], [])  # refused: not looked at
        self.assertNotIn("fixed", out)
        out = self.follow(folder, [held], ["held|"])
        self.assertEqual(out["findings"][0]["runs"], 2)
        out = self.follow(folder, [], ["held|"])  # looked at and gone
        self.assertEqual(out["fixed"]["findings"], ["held: b"])

    def test_a_line_of_several_faults_keeps_the_others_when_one_changes(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        self.follow(folder, [dict(source="ways", keys=["ways|a / b|", "ways|c / d|"])], ["ways|"])
        out = self.follow(folder, [dict(source="ways", keys=["ways|a / b|"])], ["ways|"])
        self.assertEqual(out["fixed"]["findings"], ["ways: c / d"])
        self.assertEqual(out["findings"][0]["runs"], 2)

    def test_a_wrong_shape_of_the_file_is_read_as_empty(self):
        folder = model_file(self, APART_LOOSE)
        say("ready", "--project", str(folder))
        file = next(folder.glob(".cache/journal/*.open.json"))
        file.write_text("[1, 2]")
        self.assertEqual(say("ready", "--project", str(folder))[0], 3)


if __name__ == "__main__":
    unittest.main()
