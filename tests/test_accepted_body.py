"""R-RUN-014: a finding of one body is accepted in writing on its Body, as a number and a why; it
stays accepted while no worse, and is shown again, with the value named, when worse."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import unittest
from types import SimpleNamespace

from agent3d import Body, project
from agent3d.commands import ready
from tests.test_ask import model_file, say

WALL = """
T = 0.55
def load():
    body = Body(material="petg", made="printed", accepted={"thin": (0.55, "a hook, computed")})
    parts = (cad.solid("hook", cad.box(0, 30, 0, 30, 0, T), body),)
    return Scene("t", parts), {"s": State("s", ("hook",))}, {}
"""

TWO_STATES = """
def load():
    made = Body(material="petg", made="printed")
    parts = (cad.solid("base", cad.box(0, 20, 0, 20, 0, 5), made), cad.solid("lid", cad.box(0, 400, 0, 20, 5, 7), made))
    return Scene("t", parts), {"a": State("a", ("base",)), "b": State("b", ("base", "lid"))}, {}
"""


class Refused(unittest.TestCase):
    def test_a_kind_that_is_no_finding_of_one_body_names_the_nearest(self):
        with self.assertRaisesRegex(ValueError, "did you mean 'thin'"):
            project._check_accepted("a", {"thinn": (0.5, "why")})

    def test_a_number_and_a_why_that_is_not_empty_are_required(self):
        for bad in ((0.5, ""), (0.5, "  "), ("thin", "why"), 0.5, (0.5,)):
            with self.assertRaisesRegex(ValueError, "why not empty"):
                project._check_accepted("a", {"thin": bad})
        project._check_accepted("a", {"thin": (0.5, "why"), "overhang": [12, "a printed bridge"]})


class Acceptance(unittest.TestCase):
    def test_an_accepted_wall_is_counted_only_and_a_thinner_one_is_open_with_the_value_named(self):
        folder = model_file(self, WALL)
        code, text = say("ready", "--project", str(folder), "--workers", "1")
        self.assertEqual(text.splitlines()[0], "ready: nothing found, 1 accepted", text)
        row = json.loads(say("ready", "--project", str(folder), "--json")[1])["accepted"]
        self.assertEqual([(r["body"], r["kind"], r["measure"], r["accepted"], r["why"]) for r in row],
                         [("hook", "thin", 0.55, 0.55, "a hook, computed")])
        source = (folder / "model3d.py").read_text()
        (folder / "model3d.py").write_text(source.replace("T = 0.55", "T = 0.45"))
        code, text = say("quick", "--project", str(folder))
        self.assertEqual(code, 3, text)
        self.assertRegex(text, r"hook: wall 0\.45 mm \(accepted 0\.55\)")
        code, text = say("ready", "--project", str(folder), "--workers", "1")
        self.assertRegex(text, r"thin: hook: wall 0\.45 mm \(accepted 0\.55\)")
        self.assertNotIn("fixed since", text)

    def test_the_acceptance_is_closed_not_fixed_in_the_journal(self):
        folder = model_file(self, WALL.replace("T = 0.55", "T = 0.45"))
        self.assertIn("thin: hook: wall 0.45 mm (accepted 0.55)", say("ready", "--project", str(folder))[1])
        (folder / "model3d.py").write_text((folder / "model3d.py").read_text().replace("T = 0.45", "T = 0.55"))
        text = say("ready", "--project", str(folder))[1]
        self.assertNotIn("fixed since", text)
        self.assertIn("1 accepted", text)
        opened = json.loads(next(folder.glob(".cache/journal/*.open.json")).read_text())
        self.assertEqual(opened["ready"]["rows"], {})

    def test_a_kind_of_printing_is_judged_by_its_direction(self):
        part = SimpleNamespace(id="a", body=Body(accepted={"overhang": (12, "bridged")}))
        model = SimpleNamespace(scene=SimpleNamespace(instances=(part,)))
        for value, taken in ((12, True), (11.99, True), (12.5, False)):
            line = ready._taken(model, "a", "overhang", value, f"overhang {value} mm{{}}", ["a overhang"])
            self.assertEqual(hasattr(line, "accepted"), taken, (value, str(line)))
        self.assertEqual(str(line), "a: overhang 12.5 mm (accepted 12)")

    def test_a_printed_body_missing_from_the_first_state_is_judged(self):
        folder = model_file(self, TWO_STATES)
        code, text = say("ready", "--project", str(folder), "--workers", "1")
        self.assertNotEqual(code, 2, text)
        self.assertIn("lid: too_big", text)

    def test_a_change_of_the_acceptance_is_a_change_of_the_body(self):
        from agent3d.checks import incremental
        part = lambda accepted: SimpleNamespace(id="a", geometry="g", bounds=(0, 1, 0, 1, 0, 1), shape=None,
                                                body=Body(accepted=accepted))
        scene = lambda accepted: SimpleNamespace(instances=(part(accepted),), pairs=(), screws=())
        self.assertNotEqual(incremental.versions(scene({"thin": (0.5, "x")})),
                            incremental.versions(scene({"thin": (0.4, "x")})))


if __name__ == "__main__":
    unittest.main()
