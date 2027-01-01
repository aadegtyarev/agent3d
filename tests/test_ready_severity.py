"""R-READY-SEVERITY: what the design must fix is `blocked` and comes first, a finding stays open
across runs until it is gone, what passes is counted and what was fixed is listed (D-20270101-09, -11)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import unittest

from agent3d import render
from agent3d.commands import ready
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
        self.assertIn("2 accepted", text.splitlines()[0])  # counted, not listed
        self.assertEqual(say("ready", "--project", str(folder), "--json")[0], 3)  # the rest is at risk, still exit 3

    def test_a_finding_open_in_two_runs_says_since_when_and_a_fixed_one_is_listed(self):
        folder = model_file(self, APART_LOOSE)
        say("ready", "--project", str(folder))
        text = say("ready", "--project", str(folder))[1]
        self.assertRegex(text, r"held: b: leaves by .*\| open since \d\d\.\d\d, 2 runs")
        declare(folder)
        text = say("ready", "--project", str(folder))[1]
        self.assertRegex(text, r"fixed since the last run \(\d\d:\d\d\):\nheld: b: leaves by")

    def test_the_order_of_the_text(self):
        row = lambda severity, what: dict(source="x", states=[], what=what, severity=severity, kind="k")
        record = dict(summary=dict(blocked=1, blocked_by={"k": 1}, at_risk=1, waiting=3, accepted=2),
                      findings=[row("at_risk", "risky"), row("blocked", "broken")],
                      waiting=[1, 2, 3], measure_first=[dict(body="m1"), dict(body="m2")],
                      fixed=["old"], fixed_since="10:00", not_checked=["wires"])
        self.assertEqual(ready._text(record).splitlines(), [
            "ready: 1 blocked (1 k), 1 at risk, 3 wait for measurements, 2 accepted",
            "fix in the design:", "x: broken", "at risk:", "x: risky",
            "wait for measurements: 3 gaps beside the guessed sizes of 2 bodies (m1, m2): measure them",
            "fixed since the last run (10:00):", "old", "not checked: wires"])


class Quiet(unittest.TestCase):
    def test_what_passes_is_counted_and_a_problem_stays(self):
        shown = render.quiet(dict(bodies=[dict(result="clear"), dict(result="clear"), dict(result="blocked", body="x")],
                                  fixed=["old"], fixed_since="09:30"))
        self.assertEqual(shown, {"bodies passing": "2 clear (--json lists them)",
                                 "bodies": [dict(result="blocked", body="x")], "fixed since 09:30": ["old"]})


if __name__ == "__main__":
    unittest.main()
