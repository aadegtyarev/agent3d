"""One build of --params for every command, and projects of several models."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from agent3d import cad
    from agent3d.strength import runner
except ImportError:
    cad = runner = None

ROOT = Path(__file__).resolve().parents[1]

CONCEPTS = """
from agent3d import *
PARAMETERS = {"concept": "which pet", "gap": "where b starts"}
VARIANTS = {"closer": [dict(instance="b", axis="-X", move_mm=5.0)]}

def assemble(params):
    concept, x = params.get("concept", "polushar"), params.get("gap", 12)
    parts = (Instance("a", (0, 10, 0, 1, 0, 1)), Instance("b", (x, x + 1, 0, 1, 0, 1)))
    return Scene(f"pet-{concept}", parts), {"assembled": State("assembled", ("a", "b"))}, {}

def load():
    return assemble({})
"""

MODELS = """
from agent3d import *

def pet(name, x):
    parts = (Instance("a", (0, 10, 0, 1, 0, 1)), Instance("b", (x, x + 1, 0, 1, 0, 1)))
    return lambda: (Scene(f"pet-{name}", parts), {"s": State("s", ("a", "b"))}, {})

def broken():
    raise KeyError("no drawing")

MODELS = {"good": pet("good", 12), "bad": pet("bad", 5), "broken": broken}
"""

# Two beams: one of a box, one of a CAD solid that the parent builds.
BEAMS = """
from agent3d import *
from agent3d import cad

def beam(length):
    petg = Body(material="petg", made="printed", hole=False)
    parts = (Instance("box", (0, length, 0, 10, 0, 10), body=petg),
             cad.solid("solid", cad.box(0, length, 20, 30, 0, 10), petg))
    joints = tuple(Joint(a=one, kind="support", at=((0, y, 5), 8.0))
                   for one, y in (("box", 5), ("solid", 25)))
    loads = tuple(Load("down", one, ((length, y, 5), 8.0), (0, 0, -20.0))
                  for one, y in (("box", 5), ("solid", 25)))
    scene = Scene("beams", parts, joints=joints, loads=loads,
                  limits={"down": (12.0, ("box", "solid"))})
    return scene, {"s": State("s", ("box", "solid"))}, {}

MODELS = {"short": lambda: beam(40), "long": lambda: beam(80)}
"""


class _Project(unittest.TestCase):
    source = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "model3d.py").write_text(self.source)

    def run_command(self, *args, command="check"):
        done = subprocess.run(
            [sys.executable, "-B", "-m", "agent3d.cli", command, "--project",
             str(self.folder / "model3d.py"), *args],
            capture_output=True, text=True, cwd=ROOT, timeout=300)
        return done.returncode, json.loads(done.stdout)

    def read(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))


class OneBuild(_Project):
    """Issue 6: the answers of --run-all are of the build of --params."""
    source = CONCEPTS
    params = ("--params", '{"concept": "kroha4"}')

    def test_run_all_and_a_request_answer_about_the_same_build(self):
        report = str(self.folder / "r.json")
        code, run = self.run_command(*self.params, "--run-all", "--report", report)
        _, one = self.run_command(*self.params, "--request", "assembled:assembled")
        self.assertEqual(code, 0)
        for out in (run, one, self.read(report)):
            self.assertEqual((out["model"], out["params"]),
                             ("pet-kroha4", {"concept": "kroha4"}))
        self.assertNotIn("assembly", run)
        self.assertEqual(self.run_command(*self.params, "--list")[1]["model"], "pet-kroha4")

    def test_an_earlier_report_of_other_params(self):
        report = str(self.folder / "r.json")
        self.run_command("--run-all", "--report", report)
        code, out = self.run_command(*self.params, "--run-all", "--since", report)
        self.assertEqual(code, 2)
        self.assertIn("is of the model", out["reason"])
        # The same name: the changed body is computed again, not carried over.
        code, out = self.run_command("--params", '{"gap": 5}', "--run-all", "--since", report)
        self.assertEqual((out["checked"], out["results"], out["compared_with_params"]),
                         (1, {"assembled:assembled": "blocked"}, {}))

    def test_a_variant_is_applied_to_the_build(self):
        _, out = self.run_command("--params", '{"gap": 16}', "--run-all", "--variant", "closer")
        self.assertEqual(out["variant"]["results"], {"assembled:assembled": "clear"})
        _, out = self.run_command("--run-all", "--variant", "closer")
        self.assertEqual(out["variant"]["results"], {"assembled:assembled": "blocked"})

    def test_nothing_is_silently_ignored(self):
        for args, command in ((("--list", "--run-all"), "check"),
                              (("--list", "--request", "x"), "check"),
                              (("--model", "kroha4", "--run-all"), "check"),
                              (("--list", "--case", "c"), "strength"),
                              (("--case", "c", "--body", "a", "--workers", "2"), "strength")):
            with self.subTest(args):
                self.assertEqual(self.run_command(*args, command=command)[0], 2)
        _, out = self.run_command(*self.params, "--list", command="strength")
        self.assertEqual(out["model"], "pet-kroha4")


class SeveralModels(_Project):
    """Issue 5: MODELS in place of load()."""
    source = MODELS

    def test_all_models_one_after_another_with_a_folder_of_reports(self):
        folder = self.folder / "reports"
        code, out = self.run_command("--run-all", "--report", str(folder))
        self.assertEqual((code, out["failed"], out["not_clear"]), (2, ["broken"], ["bad"]))
        models = out["models"]
        self.assertEqual(models["good"]["summary"], {"clear": 1})
        self.assertEqual(models["bad"]["not_clear"], {"assembled:s": "blocked"})
        self.assertIn("no drawing", models["broken"]["reason"])
        self.assertNotIn("changes", models["good"])  # nothing to compare with
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["bad.json", "good.json"])
        (folder / "good.json").rename(self.folder / "kept.json")
        code, out = self.run_command("--run-all", "--since", str(folder))
        bad = out["models"]["bad"]
        self.assertEqual((bad["checked"], bad["changes"]["count"], bad["model_name"]),
                         (0, 0, "bad"))
        self.assertTrue(out["models"]["good"]["no_earlier_report"])
        self.assertEqual(self.read(folder / "bad.json")["model_name"], "bad")

    def test_the_old_report_of_a_model_that_fails_is_set_aside(self):
        folder = self.folder / "reports"
        folder.mkdir()
        (folder / "broken.json").write_text("{}")
        _, out = self.run_command("--run-all", "--report", str(folder))
        self.assertEqual(out["models"]["broken"]["old_report"], str(folder / "broken.json.old"))
        self.assertFalse((folder / "broken.json").exists())

    def test_what_is_refused_before_any_model_runs(self):
        (self.folder / "file").write_text("x")
        for args, reason in ((("--report", str(self.folder / "file")), "is a file"),
                             (("--variant", "v"), "--variant is of one model")):
            with self.subTest(reason):
                code, out = self.run_command("--run-all", *args)
                self.assertEqual(code, 2)
                self.assertIn(reason, out["reason"])

    def test_models_that_would_be_one_are_refused(self):
        for models, reason in (
                ('{n: lambda: pet(n, 12)() for n in "ab"}', "partial("),
                ('{"a": pet("a", 12), "A": pet("A", 12)}', "differ only by case")):
            with self.subTest(reason):
                (self.folder / "model3d.py").write_text(MODELS + f"MODELS = {models}\n")
                code, out = self.run_command("--run-all")
                self.assertEqual(code, 2)
                self.assertIn(reason, out["reason"])
        for models in ('{n: partial(lambda m: pet(m, 12)(), n) for n in "ab"}',
                       '{n: lambda n=n: pet(n, 12)() for n in "ab"}',
                       '{n: pet(n, 12) for n in "ab"}'):
            with self.subTest(models):
                (self.folder / "model3d.py").write_text(
                    MODELS + f"from functools import partial\nMODELS = {models}\n")
                self.assertEqual(self.run_command("--run-all")[0], 0)

    def test_the_exit_code_of_models_that_build(self):
        (self.folder / "model3d.py").write_text(MODELS.replace(', "broken": broken', ""))
        code, out = self.run_command("--run-all")
        self.assertEqual((code, out["failed"]), (0, []))

    def test_one_model_by_name(self):
        code, out = self.run_command("--model", "bad", "--run-all")
        self.assertEqual((code, out["model"], out["results"]),
                         (0, "pet-bad", {"assembled:s": "blocked"}))
        self.assertEqual(self.run_command("s", "--model", "good", command="disassemble")[0], 0)
        for command, file in (("picture", "p.png"), ("view", "v.html")):
            with self.subTest(command):
                code, out = self.run_command(str(self.folder / file), "--model", "bad",
                                             command=command)
                if "extra" not in out.get("reason", ""):  # drawn, or not installed
                    self.assertEqual((code, out["model"], out["model_name"]),
                                     (0, "pet-bad", "bad"))

    def test_what_needs_a_model_says_their_names(self):
        for args, command, expected in (
                (("--list",), "check", 2),
                (("--request", "assembled:s"), "check", 2),
                (("--run-all", "--request", "assembled:s"), "check", 2),
                (("s",), "rest", 2),
                (("x.png",), "picture", 2),
                (("--list",), "strength", 2),
                (("--model", "nope", "--list"), "check", 1),
                (("--model", "nope", "--run-all"), "strength", 1)):
            with self.subTest(args=args, command=command):
                code, out = self.run_command(*args, command=command)
                self.assertEqual((code, out["models"]), (expected, ["bad", "broken", "good"]))
        code, out = self.run_command("--run-all", "--params", '{"x": 1}')
        self.assertEqual(code, 2)
        self.assertIn("MODELS", out["reason"])
        self.assertEqual(self.run_command("--run-all", "--since", "no-such")[0], 2)

    def test_load_and_models_together_are_refused(self):
        (self.folder / "model3d.py").write_text(MODELS + "\ndef load():\n    pass\n")
        code, out = self.run_command("--run-all")
        self.assertEqual(code, 2)
        self.assertIn("both load() and MODELS", out["reason"])


@unittest.skipUnless(runner, "the strength and cad extras are not installed")
class Strength(_Project):
    """Issue 4, and the strength of several models."""
    source = BEAMS

    def run_all(self, *args):
        return self.run_command("--run-all", "--mesh-mm", "5", *args, command="strength")

    def test_workers_give_the_same_answers(self):
        (_, one), (code, two) = (self.run_all("--model", "long", "--workers", n) for n in "12")
        self.assertEqual(code, 0)
        self.assertEqual(list(one["results"].items()), list(two["results"].items()))
        self.assertEqual(sorted(one["results"]), ["down/box", "down/solid"])
        for name, record in one["not_within_limit"].items():
            other = two["not_within_limit"][name]
            self.assertAlmostEqual(record["max_principal_mpa"], other["max_principal_mpa"],
                                   delta=0.05 * record["max_principal_mpa"])

    def test_a_model_of_one_group_before_one_of_two_does_not_hang(self):
        # The single group of "one" is solved by a worker too, not by the parent.
        (self.folder / "model3d.py").write_text(BEAMS + """
def one():
    scene, states, requests = beam(40)
    box = scene.instances[:1]
    return (Scene("one", box, joints=scene.joints[:1], loads=scene.loads[:1],
                  limits={"down": (12.0, ("box",))}), {"s": State("s", ("box",))}, {})

MODELS = {"one": one, "two": lambda: beam(80)}
""")
        code, out = self.run_all("--workers", "2")
        self.assertEqual((code, out["failed"]), (0, []))

    def test_all_models_with_a_folder_of_reports(self):
        folder = str(self.folder / "reports")
        code, first = self.run_all("--report", folder, "--workers", "2")
        _, second = self.run_all("--since", folder)
        self.assertEqual((code, first["failed"], first["not_within_limit"]), (0, [], ["long"]))
        self.assertEqual(sorted(first["models"]["long"]["not_within_limit"]),
                         ["down/box", "down/solid"])
        self.assertEqual([m["carried_over"] for m in second["models"].values()], [2, 2])


if __name__ == "__main__":
    unittest.main()
