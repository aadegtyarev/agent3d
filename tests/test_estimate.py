"""`--estimate`: how long a heavy command takes now, said at once and from what the last run recorded."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agent3d import forking
from agent3d.cli import main
from agent3d.pace import _stages, about, recorded

MODEL = """
from agent3d import Body, Instance, Scene, State

BOX = Body(material="petg", made="printed", hole=False, mass_g=5)


def load():
    bodies = (Instance("a", (0, 10, 0, 10, 0, 10), body=BOX),
              Instance("b", (0, 10, 0, 10, 20, 30), body=BOX),
              Instance("c", (20, 30, 0, 10, 0, 10), body=BOX))
    return Scene("m", bodies), {"closed": State("closed", installed=("a", "b", "c"))}, {}
"""


class Estimate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "model3d.py").write_text(MODEL)

    def ask(self, *command, code=(0, 3)):
        out = io.StringIO()
        with redirect_stdout(out):
            found = main([*command, "--project", str(self.folder), "--json"])
        self.assertIn(found, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_no_record_says_so_with_the_jobs(self):
        said = self.ask("disassemble", "--estimate", "--workers", "1")
        self.assertIsNone(said["seconds"])
        self.assertGreater(said["jobs"], 0)
        self.assertIn("no earlier run", said["basis"])
        self.assertIsNone(said["last_run"])

    def test_a_record_gives_seconds_and_a_run_estimated_writes_nothing(self):
        self.ask("disassemble", "--workers", "1")
        (file,) = (self.folder / ".cache" / "journal").glob("*.open.json")
        record = json.loads(file.read_text())
        self.assertIn("disassemble", record["pace"])
        self.assertGreater(record["pace"]["disassemble"]["computed"], 0)
        # another body: its pairs are not kept
        (self.folder / "model3d.py").write_text(MODEL.replace("(20, 30, 0, 10, 0, 10)", "(20, 30, 0, 10, 2, 10)"))
        said = self.ask("disassemble", "--estimate", "--workers", "1")
        self.assertIsInstance(said["seconds"], int)
        self.assertIn("last run", said["basis"])
        self.assertIn("not kept", said["basis"])
        self.assertEqual(json.loads(file.read_text()), record)

    def test_all_kept_is_zero_jobs(self):
        self.ask("disassemble", "--workers", "1")
        said = self.ask("disassemble", "--estimate", "--workers", "1")
        self.assertEqual(said["jobs"], 0)
        self.assertIn("everything is kept", said["basis"])

    def cache(self):
        return {str(f): (f.stat().st_mtime_ns, f.stat().st_size)
                for f in (self.folder / ".cache").rglob("*") if f.is_file()}

    def test_estimate_writes_nothing(self):
        for kept in (False, True):
            if kept:
                self.ask("disassemble", "--workers", "1")
            before = self.cache()
            self.ask("disassemble", "--estimate", "--workers", "1")
            self.ask("ready", "--estimate", "--workers", "1")
            self.assertEqual(self.cache(), before)

    def test_strength_and_challenge_have_no_state(self):
        for command in ("strength", "challenge"):
            self.assertNotIn("likely a bug", json.dumps(self.ask(command, "--estimate", code=(0, 1, 3))))
        self.ask("strength")
        (file,) = (self.folder / ".cache" / "journal").glob("*.open.json")
        record = json.loads(file.read_text())
        self.assertIn("strength", record["took"])
        self.assertIn("strength", record["pace"])
        self.assertEqual(self.ask("strength", "--estimate")["command"], "strength")

    def test_the_estimate_follows_the_stages(self):
        args = type("Args", (), {"command": "ready"})
        forking.STAGES[:] = [dict(what="pairs", jobs=100, seconds=1.0), dict(what="paths", jobs=2, seconds=40.0),
                             dict(what="pairs", jobs=100, seconds=1.0)]
        last = recorded({}, args, 50.0)["ready"]
        forking.STAGES.clear()
        self.assertEqual([(s["what"], s["jobs"]) for s in last["stages"]], [("pairs", 200), ("paths", 2)])
        self.assertEqual(last["outside"], 8.0)
        # truth: pairs kept -> 2 paths and the rest; pairs not kept -> all
        self.assertAlmostEqual(_stages(last, "paths", 2), 48.0)
        self.assertAlmostEqual(_stages(last, "pairs", 200), 50.0)
        self.assertAlmostEqual(_stages(last, "pairs", 100), 49.0)
        self.assertIsNone(_stages(last, "parts built", 5))

    def test_a_partial_run_keeps_the_pace(self):
        self.ask("disassemble", "--workers", "1")
        (file,) = (self.folder / ".cache" / "journal").glob("*.open.json")
        before = json.loads(file.read_text())["pace"]
        self.ask("disassemble", "--body", "a", "--workers", "1")
        self.assertEqual(json.loads(file.read_text())["pace"], before)

    def test_a_quick_command_has_none(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            main(["overlaps", "--estimate", "--project", str(self.folder)])
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            main(["picture", "--estimate", "--project", str(self.folder)])

    def test_the_time_of_a_run_that_computed_nothing_is_not_kept(self):
        forking.STAGES.clear()
        old = {"ready": {"seconds": 5}}
        args = type("Args", (), {"command": "ready", "state": None})
        self.assertEqual(recorded(old, args, 1.0), old)

    def test_about_for_a_button(self):
        self.assertEqual([about(None), about(4), about(40), about(190)],
                         ["time not known", "a few seconds", "about 40 s", "about 3 min"])


if __name__ == "__main__":
    unittest.main()
