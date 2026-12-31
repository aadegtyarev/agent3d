"""Faults: what `ready` says was run. A model edited after a passed run is not
shown as passed, a run of a part is not shown as a full one."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agent3d.cli import main

MODEL = """
from agent3d import Body, Instance, Scene, State

BOX = Body(material="petg", made="printed", hole=False, mass_g=5)


def load():
    bodies = (Instance("a", (0, 10, 0, 10, 0, 10), body=BOX),
              Instance("b", (0, 10, 0, 10, 20, 30), body=BOX))
    return Scene("m", bodies), {"closed": State("closed", installed=("a", "b"))}, {}
"""


class Project(unittest.TestCase):
    """A project of its own folder, asked as a program asks it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "model3d.py"
        self.file.write_text(MODEL)

    def ask(self, *command):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([*command, "--project", str(self.folder), "--json"])
        self.assertIn(code, (0, 3), out.getvalue())
        return json.loads(out.getvalue())

    def checks(self):
        return self.ask("ready", "--workers", "1")["checks"]


class Faults(Project):
    def test_a_model_edited_after_a_passed_run(self):
        # The version written by hand stays the same: the solid itself decides.
        model = MODEL.replace("20, 30), body", "20, 30), cad.box(0, 10, 0, 10, 20, 30), "
                              'geometry="v1", body').replace("import Body", "import cad, Body")
        self.file.write_text(model)
        self.ask("printing")
        self.assertEqual(self.checks()["passed"], "printing")
        self.file.write_text(model.replace("cad.box(0, 10", "cad.box(1, 10"))
        found = self.checks()
        self.assertNotIn("passed", found)
        self.assertIn("printing (outdated)", found["run"])

    def test_a_run_of_a_part(self):
        self.ask("printing", "--body", "a")
        found = self.checks()
        self.assertIn("printing (only --body a)", found["run"])
        self.assertNotIn("passed", found)

    def test_an_answer_that_is_not_decided(self):
        self.file.write_text(MODEL.replace(", mass_g=5", ""))
        self.ask("rest")
        self.assertEqual(self.checks()["look_at"], "rest unknown")

    def test_one_of_two_states(self):
        self.file.write_text(MODEL.replace('("a", "b"))}', '("a", "b")), "open": State('
                                           '"open", installed=("a",), absent={"b": "off"})}'))
        self.ask("rest", "--state", "closed")
        self.assertIn("rest (not run for open)", self.checks()["run"])
        self.ask("rest", "--state", "open")
        self.assertEqual(self.checks()["passed"], "rest (read it)")
