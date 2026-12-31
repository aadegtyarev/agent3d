"""Limits per body, joints and loads per case, several loads on a body, bought
bodies, the free body; the pairs and the questions, computed with nothing."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace

from agent3d.strength import core, runner

from tests.test_strength_run import no_computing, scene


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


if __name__ == "__main__":
    unittest.main()
