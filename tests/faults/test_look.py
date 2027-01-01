"""Faults: a look never computes the order of taking apart. The twin whose order is kept is drawn;
the one whose order is not kept says the command that checks it and its time, and draws none."""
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
              Instance("b", (0, 10, 0, 10, 20, 30), body=BOX),
              Instance("c", (20, 30, 0, 10, 0, 10), body=BOX))
    return Scene("m", bodies), {"closed": State("closed", installed=("a", "b", "c"))}, {}
"""


LESS = MODEL.replace('{"closed": State("closed", installed=("a", "b", "c"))}',
                     '{"closed": State("closed", installed=("a", "b", "c")), "open": State("open", installed=("a", "b"), absent={"c": "off"})}')


class Look(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "model3d.py").write_text(MODEL)

    def ask(self, *command, code=(0, 3)):
        out = io.StringIO()
        with redirect_stdout(out):
            found = main([*command, "--project", str(self.folder), "--workers", "1", "--json"])
        self.assertIn(found, code, out.getvalue())
        return json.loads(out.getvalue())

    def page(self):
        return (self.folder / "m.html").read_text(encoding="utf-8")

    def view(self):
        return self.ask("view", "--out", str(self.folder / "m.html"))

    def test_the_order_is_not_kept_the_page_says_the_command(self):
        said = self.view()
        self.assertNotIn("paths", said)
        self.assertIn("agent3d disassemble", said["order_not_checked"][0])
        self.assertIn("--state closed", said["order_not_checked"][0])
        self.assertIn("jobs, time not known", said["order_not_checked"][0])
        self.assertIn('"unchecked":[{', self.page())

    def test_the_order_is_kept_the_page_draws_it(self):
        self.ask("disassemble")
        said = self.view()
        self.assertNotIn("order_not_checked", said)
        self.assertTrue(said["paths"][0].startswith("order, closed"))
        self.assertIn('"unchecked":[]', self.page())

    def test_the_time_is_said_after_a_run(self):
        self.ask("disassemble")
        (self.folder / "model3d.py").write_text(MODEL.replace("(20, 30, 0, 10, 0, 10)", "(20, 30, 0, 10, 2, 10)"))
        said = self.view()
        self.assertNotIn("time not known", said["order_not_checked"][0])

    def test_assembly_of_an_order_not_kept_refuses(self):
        said = self.ask("picture", "--assembly", "--draft", "--out", str(self.folder / "m.pdf"), code=(2,))
        self.assertIn("not checked", said["reason"])
        self.assertIn("agent3d disassemble", said["next"][0])
        self.assertIn("jobs", said["estimate"])
        self.assertFalse((self.folder / "m.pdf").exists())

    def test_assembly_of_an_order_kept_is_drawn(self):
        self.ask("disassemble")
        self.ask("picture", "--assembly", "--draft", "--out", str(self.folder / "m.pdf"))
        self.assertTrue((self.folder / "m.pdf").exists())

    def test_a_state_that_holds_less_keeps_its_order(self):
        (self.folder / "model3d.py").write_text(LESS)
        said = self.ask("view", "--state", "open", "--out", str(self.folder / "m.html"))
        self.assertIn("--state open", said["order_not_checked"][0])
        self.ask("disassemble", "--state", "open")
        said = self.ask("view", "--state", "open", "--out", str(self.folder / "m.html"))
        self.assertNotIn("order_not_checked", said)
        self.ask("picture", "--assembly", "--state", "open", "--draft", "--out", str(self.folder / "m.pdf"))
        self.assertTrue((self.folder / "m.pdf").exists())


if __name__ == "__main__":
    unittest.main()
