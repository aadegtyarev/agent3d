"""R-SKETCH: a body with sketch=True is the planned envelope: the checks of the envelope run, those of
the detail skip it and say so, `ready` blocks until it is designed (D-20270102-04)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import unittest

from agent3d import Body, Instance, Scene
from agent3d.scene import sketches
from tests.test_ask import model_file, say

TWO = """
def load():
    body = lambda sketch: Body(material="petg", made="printed", sketch=sketch)
    parts = (cad.solid("arm", cad.box(0, 20, 0, 20, 0, 20), body(True)),
             cad.solid("base", cad.box(40, 60, 0, 20, 0, 20), body(False)))
    return Scene("t", parts), {"s": State("s", ("arm", "base"))}, {}
"""


class Sketch(unittest.TestCase):
    def test_the_predicate_names_the_sketch_bodies(self):
        part = lambda name, **body: Instance(name, (0, 1, 0, 1, 0, 1), body=Body(**body))
        scene = Scene("t", (part("a", sketch=True), part("b"), Instance("c", (0, 1, 0, 1, 0, 1)), part("d", sketch=True)))
        self.assertEqual(sketches(scene), ["a", "d"])

    def test_ready_blocks_and_says_printing_of_a_sketch_is_not_checked(self):
        folder = model_file(self, TWO)
        code, text = say("ready", "--project", str(folder), "--json")
        rows = [r for r in json.loads(text)["findings"] if r["source"] == "sketch"]
        self.assertEqual([(r["severity"], r["kind"]) for r in rows], [("blocked", "sketch")])
        code, text = say("ready", "--project", str(folder))
        self.assertEqual(code, 3, text)
        self.assertIn("sketch: 1 bodies are still sketches: design them before printing (arm)", text)
        self.assertIn("printing of arm (sketch)", text)

    def test_printing_leaves_a_sketch_out_even_when_named(self):
        folder = model_file(self, TWO)
        out = json.loads(say("printing", "--project", str(folder), "--body", "arm,base", "--json")[1])
        self.assertEqual([one["bodies"] for one in out["bodies"]], [["base"]])

    def test_quick_notes_the_sketches_and_is_not_blocked_by_them(self):
        folder = model_file(self, TWO)
        code, text = say("quick", "--project", str(folder))
        self.assertIn("sketch: 1 bodies are still sketches (arm)", text)
        self.assertNotIn("sketch: 1 bodies are still sketches: design", text)

    def test_picture_draws_a_sketch_see_through(self):
        folder = model_file(self, TWO)
        code, text = say("picture", "--project", str(folder), "--from", "top", "--from", "front", "--out", str(folder / "p.png"), "--json")
        self.assertEqual(code, 0, text)
        self.assertIn('"see_through": [\n', text.replace("\n  ", "\n")) if False else self.assertRegex(
            text, r'"see_through":\s*\[\s*"arm"\s*\]')
