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
    return Scene(f"demo-{concept}", parts), {"assembled": State("assembled", ("a", "b"))}, {}

def load():
    return assemble({})
"""

MODELS = """
from agent3d import *

def pet(name, x):
    parts = (Instance("a", (0, 10, 0, 1, 0, 1)), Instance("b", (x, x + 1, 0, 1, 0, 1)))
    return lambda: (Scene(f"demo-{name}", parts), {"s": State("s", ("a", "b"))}, {})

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

# A body from a part function given to build(), from a dict of one, made in load(), and a screw.
PIECES = """
from agent3d import *
from agent3d import cad
from agent3d.build import build
from build123d import Pos

def cap():
    return cad.box(0, 1, 0, 1, 0, 1)

def pair():
    return {"a": cad.box(5, 6, 0, 1, 0, 1), "b": cad.box(7, 8, 0, 1, 0, 1)}

def load():
    made, two = build({"cap": cap, "pair": pair}).values()
    plate = cad.box(20, 40, 0, 20, 0, 3) - Pos(30, 10, 0) * cad.cylinder(3.4, -1, 4)
    block = cad.box(20, 40, 0, 20, -12, 0) - Pos(30, 10, 0) * cad.cylinder(2.5, -6, 1)
    parts = (cad.solid("cap", made), cad.solid("plate", plate), cad.solid("block", block),
             cad.solid("a", two["a"]), cad.solid("b", two["b"]))
    screws = (Screw("s1", thread_mm=3, length_mm=8, head_mm=(5.5, 2), at=(30, 10, 3), axis="-Z",
                    through={"plate": 3}, into="block", tool_mm=(6, 60), state="s"),)
    return (Scene("pieces", parts, screws=screws),
            {"s": State("s", tuple(part.id for part in parts))}, {})
"""


class _Project(unittest.TestCase):
    source = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "model3d.py").write_text(self.source)

    def run_command(self, *args, command="ready"):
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
    params = ("--params", '{"concept": "robot4"}')

    def test_the_report_is_of_the_build_of_params(self):
        report = str(self.folder / "r.json")
        self.run_command(*self.params, "--report", report, "--json")
        out = self.read(report)
        self.assertEqual((out["model"], out["params"]), ("demo-robot4", {"concept": "robot4"}))
        self.assertEqual(self.run_command(*self.params, command="list")[1]["model"], "demo-robot4")

    def test_a_variant_is_applied_to_the_build(self):
        _, out = self.run_command("--params", '{"gap": 16}', "--variant", "closer", "--json")
        self.assertEqual(out["requests"], [])
        _, out = self.run_command("--variant", "closer", "--json")
        self.assertEqual([(row["request"], row["result"]) for row in out["requests"]],
                         [("apart:assembled", "unknown")])

    def test_every_command_takes_the_variant_and_answers_of_it(self):
        for command in ("list", "disassemble"):
            _, out = self.run_command("--variant", "closer", command=command)
            self.assertEqual(out["variant"], "closer")
        _, out = self.run_command("--variant", "closer", command="disassemble")
        self.assertEqual(len(out["stuck"]), 2)  # moved into each other
        _, out = self.run_command(*self.params, command="list")
        self.assertEqual(out["model"], "demo-robot4")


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
        done = subprocess.run([sys.executable, "-B", "-m", "agent3d.cli", "ready", "--json",
                               "--project", str(self.folder)], capture_output=True, text=True, cwd=ROOT)
        return json.loads(done.stdout), done.stderr

    def test_a_body_in_no_state_is_named(self):
        self.assertEqual(self.said(self.source)[0]["never_installed"], ["lid"])
        self.assertEqual(self.said(self.source.replace('("a",)', '("a", "lid")'))[0]["never_installed"], [])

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
        self.assertNotIn("commands/ready.py", noise)
        for wrong, seen in (("raise RuntimeError('outer') from ValueError('inner')", ("inner", "outer")),
                            ("raise RuntimeError('a') from KeyError('b')", ("'b'", "from KeyError")),
                            ("1 +", ("model3d.py", "1 +")), ("import nonesuch", ("nonesuch",))):
            out, noise = self.said(self.source.replace("    parts =", f"    {wrong}\n    parts ="))
            self.assertIn("reason", out)
            for text in seen:
                self.assertIn(text, noise)
            self.assertNotIn("commands/ready.py", noise)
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
        report = str(self.folder / "r.json")
        self.run_command("--report", report)
        self.assertEqual([row["why"] for row in self.read(report)["declared_bases"]],
                         ["the rib holds them"])

    def test_a_cut_says_what_is_seen(self):
        _, out = self.run_command("--cut", "Y=5", "--from", "front", "--out",
                                  str(self.folder / "p.png"), command="picture")
        self.assertEqual(out["cut_seen"], "seen from -Y, kept y > 5")


class SeveralModels(_Project):
    """Issue 5: MODELS in place of load()."""
    source = MODELS

    def test_all_models_one_after_another_and_one_that_fails_is_a_finding(self):
        code, out = self.run_command("--json")
        self.assertEqual(code, 3)
        self.assertEqual([(row["model"], row["request"], row["result"]) for row in out["requests"]],
                         [("bad", "apart:s", "unknown")])
        self.assertIn("broken: not built: KeyError: 'no drawing'",
                      [row["what"] for row in out["findings"] if row["source"] == "model"][0])
        self.assertTrue(any(row["what"].startswith("bad: overlaps: ") or row["what"].startswith("bad: a / b")
                            for row in out["findings"]), out["findings"])

    def test_what_is_refused_before_any_model_runs(self):
        for args, reason in ((("--report", str(self.folder / "r.json")), "--report is of one model"),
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
                self.assertEqual(self.run_command()[0], 3)  # nothing holds a and b

    def test_the_exit_code_of_models_that_build(self):
        (self.folder / "model3d.py").write_text(MODELS.replace(', "broken": broken', ""))
        code, out = self.run_command("--json")
        self.assertEqual(code, 3)  # `bad` overlaps
        self.assertNotIn("model", [row["source"] for row in out["findings"]])

    def test_one_model_by_name(self):
        code, out = self.run_command("--model", "bad", "--json")
        self.assertEqual((code, [row["request"] for row in out["requests"]]), (3, ["apart:s"]))
        self.assertEqual(self.run_command("--model", "good", command="disassemble")[0], 0)
        for command, file in (("picture", "p.png"), ("view", "v.html")):
            with self.subTest(command):
                code, out = self.run_command("--out", str(self.folder / file), "--model", "bad",
                                             command=command)
                self.assertEqual((code, out["model"], out["model_name"]),
                                 (0, "demo-bad", "bad"))

    def test_one_model_writes_its_report(self):
        report = self.folder / "good.json"
        self.assertEqual(self.run_command("--model", "good", "--report", str(report))[0], 3)
        self.assertEqual(self.read(report)["model_name"], "good")

    def test_what_needs_a_model_says_their_names(self):
        for args, command, expected in (
                ((), "rest", 2),
                ((), "picture", 2),
                (("--case", "c"), "strength", 2),
                (("--model", "nope"), "list", 1),
                (("--model", "nope"), "ready", 1),
                (("--model", "nope"), "strength", 1)):
            with self.subTest(args=args, command=command):
                code, out = self.run_command(*args, command=command)
                self.assertEqual((code, out["models"]), (expected, ["bad", "broken", "good"]))
        code, out = self.run_command("--params", '{"x": 1}')
        self.assertEqual(code, 2)
        self.assertIn("--params is of one model", out["reason"])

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


APART_IN = """
from agent3d import *

def pet(name):
    parts = (Instance("a", (0, 10, 0, 1, 0, 1)), Instance("b", (12, 13, 0, 1, 0, 1)))
    ask = dict(state="s", group=("a",), limit_mm3=0, paths=[Operation("up", (Step("+Z", 20),))],
               apart_in="WHERE")
    return lambda: (Scene(name, parts), {"s": State("s", ("a", "b"))}, {"lift": ask})

MODELS = {"robot": pet("robot"), "dock": pet("dock")}
"""


class ApartIn(_Project):
    source = APART_IN
    """Issue 42: `apart_in` names another model of the project."""

    def refused(self, where):
        (self.folder / "model3d.py").write_text(APART_IN.replace("WHERE", where))
        done = subprocess.run(
            [sys.executable, "-B", "-m", "agent3d.cli", "ready", "--project", str(self.folder),
             "--model", "dock"], capture_output=True, text=True, cwd=ROOT, timeout=300)
        return done.stderr + done.stdout

    def test_a_name_that_is_not_a_model_is_refused_with_the_nearest(self):
        self.assertIn("nearest is 'robot'", self.refused("robt"))

    def test_a_model_cannot_name_itself(self):
        self.assertIn("this model itself", self.refused("dock"))

    def test_the_other_model_is_named_in_not_checked(self):
        self.assertIn("lift: in robot", self.refused("robot"))


class WhereBuilt(_Project):
    source = PIECES

    def test_list_says_which_function_built_each_body(self):
        code, out = self.run_command("--json", command="list")
        self.assertRegex(out["built_in"]["cap"], r"^model3d\.py:cap:\d+$")
        self.assertRegex(out["built_in"]["plate"], r"^model3d\.py:load:\d+$")
        self.assertRegex(out["built_in"]["a"], r"^model3d\.py:pair:\d+$")
        self.assertNotIn("s1", out["built_in"])  # a screw is the tool's

    def test_the_text_names_only_the_bodies_asked_for(self):
        done = subprocess.run(
            [sys.executable, "-B", "-m", "agent3d.cli", "list", "--text", "--project", str(self.folder),
             "--body", "cap"], capture_output=True, text=True, cwd=ROOT, timeout=300)
        self.assertRegex(done.stdout, r"cap: model3d\.py:cap:\d+")
        self.assertNotIn("plate: model3d", done.stdout)
        plain = subprocess.run([sys.executable, "-B", "-m", "agent3d.cli", "list", "--text", "--project",
                                str(self.folder)], capture_output=True, text=True, cwd=ROOT, timeout=300)
        self.assertNotIn("built_in", plain.stdout)



if __name__ == "__main__":
    unittest.main()

