"""One build of --params for every command, and projects of several models."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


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
        code, run = self.run_command(*self.params, "--report", report)
        _, one = self.run_command(*self.params, "--request", "assembled:assembled")
        self.assertEqual(code, 0)
        for out in (run, one, self.read(report)):
            self.assertEqual((out["model"], out["params"]),
                             ("pet-kroha4", {"concept": "kroha4"}))
        self.assertNotIn("assembly", run)
        self.assertEqual(self.run_command(*self.params, command="list")[1]["model"], "pet-kroha4")

    def test_an_earlier_report_of_other_params(self):
        report = str(self.folder / "r.json")
        self.run_command("--report", report)
        code, out = self.run_command(*self.params, "--since", report)
        self.assertEqual(code, 2)
        self.assertIn("is of the model", out["reason"])
        # The same name: the changed body is computed again, not carried over.
        code, out = self.run_command("--params", '{"gap": 5}', "--since", report)
        self.assertEqual((out["checked"], out["results"], out["compared_with_params"]),
                         (2, {"apart:assembled": "unknown", "assembled:assembled": "blocked"},
                          "default build"))

    def test_a_variant_is_applied_to_the_build(self):
        _, out = self.run_command("--params", '{"gap": 16}', "--variant", "closer")
        self.assertEqual((out["variant"], out["results"]),
                         ("closer", {"apart:assembled": "clear", "assembled:assembled": "clear"}))
        _, out = self.run_command("--variant", "closer")
        self.assertEqual(out["results"], {"apart:assembled": "unknown",
                                          "assembled:assembled": "blocked"})

    def test_every_command_takes_the_variant_and_answers_of_it(self):
        for command in ("list", "disassemble"):
            _, out = self.run_command("--variant", "closer", command=command)
            self.assertEqual(out["variant"], "closer")
        _, out = self.run_command("--variant", "closer", command="disassemble")
        self.assertEqual(len(out["stuck"]), 2)  # moved into each other
        _, out = self.run_command(*self.params, command="list")
        self.assertEqual(out["model"], "pet-kroha4")


class LostShape(_Project):
    """Issue 17: the CAD kernel loses a boolean operation now and then."""
    source = """
from agent3d import *
LOST = [None]

def load():
    if LOST:
        LOST.pop()
        raise ValueError("Null TopoDS_Shape object")
    return Scene("lost", (Instance("a", (0, 1, 0, 1, 0, 1)),)), {"s": State("s", ("a",))}, {}
"""

    def test_the_model_is_built_once_more(self):
        self.assertEqual(self.run_command(command="list")[1]["model"], "lost")

    def test_but_not_for_ever_and_not_after_another_error(self):
        for lost, why in (("[None] * 2", "Null TopoDS_Shape object"), ("[None]", "too wide")):
            (self.folder / "model3d.py").write_text(
                self.source.replace("[None]", lost).replace("Null TopoDS_Shape object", why))
            code, out = self.run_command(command="list")
            self.assertEqual((code, why in out["reason"]), (2, True))


class Newcomer(_Project):
    """What a first model gets wrong is said, and said shortly."""
    source = """
from agent3d import *

def load():
    parts = (Instance("a", (0, 1, 0, 1, 0, 1)), Instance("lid", (0, 1, 0, 1, 5, 6)))
    return Scene("first", parts), {"s": State("s", ("a",))}, {}
"""

    def said(self, source):
        (self.folder / "model3d.py").write_text(source)
        done = subprocess.run([sys.executable, "-B", "-m", "agent3d.cli", "check", "--project",
                               str(self.folder)], capture_output=True, text=True, cwd=ROOT)
        return json.loads(done.stdout), done.stderr

    def test_a_body_in_no_state_is_named(self):
        self.assertEqual(self.said(self.source)[0]["never_installed"], ["lid"])
        self.assertNotIn("never_installed", self.said(self.source.replace('("a",)', '("a", "lid")'))[0])

    def test_a_model_drawn_long_without_build_is_told_of_it(self):
        slow = self.source.replace("    parts =", "    import time; time.sleep(3.1)\n    parts =")
        for source, told in ((slow, True), (self.source, False),
                             ("from agent3d.build import build\n" + slow, False)):
            with self.subTest(told=told):
                self.assertEqual("agent3d.build keep its parts" in self.said(source)[1], told)

    def test_stderr_shows_the_line_of_the_project_and_nothing_of_the_tool(self):
        out, noise = self.said(self.source.replace("    parts =", "    1 / 0\n    parts ="))
        self.assertIn("ZeroDivisionError", out["reason"])
        self.assertIn("1 / 0", noise)
        self.assertNotIn("commands/check.py", noise)
        for wrong, seen in (("raise RuntimeError('outer') from ValueError('inner')", ("inner", "outer")),
                            ("raise RuntimeError('a') from KeyError('b')", ("'b'", "from KeyError")),
                            ("1 +", ("model3d.py", "1 +")), ("import nonesuch", ("nonesuch",))):
            out, noise = self.said(self.source.replace("    parts =", f"    {wrong}\n    parts ="))
            self.assertIn("reason", out)
            for text in seen:
                self.assertIn(text, noise)
            self.assertNotIn("commands/check.py", noise)
        out, _ = self.said(self.source.replace("5, 6)", '5, 6), body=Body(process="resin")'))
        self.assertIn("allowed: ['filament']", out["reason"])
        self.assertIn("tol_mm", out["reason"])
        out, noise = self.said(self.source.replace("5, 6)", '5, 6), body=Body(made="print")'))
        self.assertIn("'print'", out["reason"])
        self.assertEqual(noise, "")


class OwnScene(_Project):
    """A claim of the project is in the answer, whichever scene makes it."""
    source = """
from agent3d import *

def scene(**more):
    long = Body("petg", "printed", hole=False, **more)
    return Scene("own", (Instance("a", (0, 100, 0, 10, 0, 5), body=long),
                         Instance("b", (40, 60, 10.6, 20, 0, 5), body=Body("petg", "printed", hole=False))))

def load():
    states = {"s": State("s", ("a", "b"))}
    off = dict(state="s", group=("b",), limit_mm3=0, paths=[Operation("up", (Step("+Z", 20),))],
               scene=scene(base_mm={"b": (10, "the rib holds them")}))
    return scene(), states, {"off": off}
"""

    def test_a_base_in_a_scene_of_a_request_is_listed(self):
        _, out = self.run_command()
        self.assertEqual(out["results"]["off"], "clear")
        self.assertEqual([row["why"] for row in out["declared_bases"]], ["the rib holds them"])

    def test_a_cut_says_what_is_seen(self):
        _, out = self.run_command("--cut", "Y=5", "--from", "front", "--out",
                                  str(self.folder / "p.png"), command="picture")
        self.assertEqual(out["cut_seen"], "seen from -Y, kept y > 5")


class SeveralModels(_Project):
    """Issue 5: MODELS in place of load()."""
    source = MODELS

    def test_all_models_one_after_another_with_a_folder_of_reports(self):
        folder = self.folder / "reports"
        code, out = self.run_command("--report", str(folder))
        self.assertEqual((code, out["failed"], [(row["model"], row["result"]) for row in out["problems"]]),
                         (2, ["broken"], [("broken", "failed"), ("bad", "blocked"), ("bad", "unknown")]))
        models = {row["model"]: row for row in out["models"]}
        self.assertEqual((models["good"]["clear"], models["good"]["bodies"]), (2, 2))
        self.assertEqual((models["bad"]["blocked"], models["bad"]["unknown"]), (1, 1))
        self.assertIn("no drawing", out["problems"][0]["what"]["reason"])
        self.assertEqual(out["changes"], [])  # nothing to compare with
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["bad.json", "good.json"])
        (folder / "good.json").rename(self.folder / "kept.json")
        code, out = self.run_command("--since", str(folder))
        self.assertEqual((out["changes"], out["notes"]["good"]["no_earlier_report"]), ([], True))
        self.assertEqual(self.read(folder / "bad.json")["model_name"], "bad")

    def test_the_old_report_of_a_model_that_fails_is_set_aside(self):
        folder = self.folder / "reports"
        folder.mkdir()
        (folder / "broken.json").write_text("{}")
        _, out = self.run_command("--report", str(folder))
        self.assertEqual(out["notes"]["broken"]["old_report"], str(folder / "broken.json.old"))
        self.assertFalse((folder / "broken.json").exists())

    def test_what_is_refused_before_any_model_runs(self):
        (self.folder / "file").write_text("x")
        for args, reason in ((("--report", str(self.folder / "file")), "is a file"),
                             (("--request", "x"), "--request is of one model"),
                             (("--variant", "v"), "--variant is of one model")):
            with self.subTest(reason):
                code, out = self.run_command(*args)
                self.assertEqual(code, 2)
                self.assertIn(reason, out["reason"])

    def test_models_that_would_be_one_are_refused(self):
        for models, reason in (
                ('{n: lambda: pet(n, 12)() for n in "ab"}', "partial("),
                ('{"a": pet("a", 12), "A": pet("A", 12)}', "differ only by case")):
            with self.subTest(reason):
                (self.folder / "model3d.py").write_text(MODELS + f"MODELS = {models}\n")
                code, out = self.run_command()
                self.assertEqual(code, 2)
                self.assertIn(reason, out["reason"])
        for models in ('{n: partial(lambda m: pet(m, 12)(), n) for n in "ab"}',
                       '{n: lambda n=n: pet(n, 12)() for n in "ab"}',
                       '{n: pet(n, 12) for n in "ab"}'):
            with self.subTest(models):
                (self.folder / "model3d.py").write_text(
                    MODELS + f"from functools import partial\nMODELS = {models}\n")
                self.assertEqual(self.run_command()[0], 0)

    def test_the_exit_code_of_models_that_build(self):
        (self.folder / "model3d.py").write_text(MODELS.replace(', "broken": broken', ""))
        code, out = self.run_command()
        self.assertEqual((code, out["failed"]), (0, []))

    def test_one_model_by_name(self):
        code, out = self.run_command("--model", "bad")
        self.assertEqual((code, out["model"], out["results"]),
                         (0, "pet-bad", {"apart:s": "unknown", "assembled:s": "blocked"}))
        self.assertEqual(self.run_command("--model", "good", command="disassemble")[0], 0)
        for command, file in (("picture", "p.png"), ("view", "v.html")):
            with self.subTest(command):
                code, out = self.run_command("--out", str(self.folder / file), "--model", "bad",
                                             command=command)
                self.assertEqual((code, out["model"], out["model_name"]),
                                 (0, "pet-bad", "bad"))

    def test_one_model_reads_and_writes_its_file_in_a_folder_of_reports(self):
        folder = self.folder / "reports"  # not made yet: a path without .json is a folder
        self.assertEqual(self.run_command("--report", str(folder))[0], 2)  # all, one does not build
        self.assertTrue((folder / "good.json").exists())
        code, out = self.run_command("--model", "good", "--since", str(folder),
                                     "--report", str(folder))
        self.assertEqual((code, out["model_name"], out["carried_over"] > 0), (0, "good", True))
        fresh = self.folder / "other"
        code, out = self.run_command("--model", "bad", "--since", str(fresh), "--report", str(fresh))
        self.assertEqual((code, out["carried_over"]), (0, 0))  # no file there yet: computed whole
        self.assertTrue((fresh / "bad.json").exists())

    def test_what_needs_a_model_says_their_names(self):
        for args, command, expected in (
                (("--request", "assembled:s"), "check", 2),
                ((), "rest", 2),
                ((), "picture", 2),
                (("--case", "c"), "strength", 2),
                (("--model", "nope"), "list", 1),
                (("--model", "nope"), "check", 1),
                (("--model", "nope"), "strength", 1)):
            with self.subTest(args=args, command=command):
                code, out = self.run_command(*args, command=command)
                self.assertEqual((code, out["models"]), (expected, ["bad", "broken", "good"]))
        code, out = self.run_command("--params", '{"x": 1}')
        self.assertEqual(code, 2)
        self.assertIn("MODELS", out["reason"])
        self.assertEqual(self.run_command("--since", "no-such")[0], 2)

    def test_load_and_models_together_are_refused(self):
        (self.folder / "model3d.py").write_text(MODELS + "\ndef load():\n    pass\n")
        code, out = self.run_command()
        self.assertEqual(code, 2)
        self.assertIn("both load() and MODELS", out["reason"])


class Strength(_Project):
    """Issue 4, and the strength of several models."""
    source = BEAMS

    def run_all(self, *args):
        return self.run_command("--mesh-mm", "5", *args, command="strength")

    def test_workers_give_the_same_answers(self):
        (_, one), (code, two) = (self.run_all("--model", "long", "--workers", n) for n in "12")
        self.assertEqual(code, 0)
        self.assertEqual(list(one["results"].items()), list(two["results"].items()))
        self.assertEqual(sorted(one["results"]), ["down/box", "down/solid"])
        other = {row["pair"]: row["peak_mpa"] for row in two["problems"]}
        for row in one["problems"]:
            self.assertAlmostEqual(row["peak_mpa"], other[row["pair"]],
                                   delta=0.05 * row["peak_mpa"])

    def test_one_model_takes_a_folder_of_reports_too(self):
        folder = self.folder / "reports"
        for _ in range(2):
            code, out = self.run_all("--model", "long", "--report", str(folder), "--since", str(folder))
            self.assertEqual(code, 0)
        self.assertTrue((folder / "long.json").exists())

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
        self.assertEqual((code, first["failed"]), (0, []))
        # the short beam stays under the limit, but not by enough at its grip
        self.assertEqual(sorted((row["model"], row["pair"], row["status"])
                                for row in first["problems"]),
                         [(model, f"down/{body}", status)
                          for model, status in (("long", "exceeded"), ("short", "at_risk"))
                          for body in ("box", "solid")])
        self.assertEqual(sorted(second["changes"]), [])
        self.assertEqual(second["problems"], first["problems"])


if __name__ == "__main__":
    unittest.main()
