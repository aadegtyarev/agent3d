"""Tests for the command line: selection, exit codes, report and variant."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args, command="ready"):
    """A command of agent3d on the example project."""
    return subprocess.run([sys.executable, "-m", "agent3d.cli", command, "--project",
                           "examples/cassette", *args], capture_output=True, text=True, cwd=ROOT)


def rows(done):
    """The rows of the requests that `ready --json` gives as (result, bodies)."""
    return [(row["result"], row["bodies"]) for row in json.loads(done.stdout)["requests"]]


class CommandLine(unittest.TestCase):
    def test_a_run_says_the_bad_pairs_of_the_requests_with_their_numbers(self):
        done = run("--json")
        self.assertEqual(done.returncode, 3, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual([(row["result"], row["bodies"], row["what"]) for row in out["requests"]],
                         [("blocked", ["tab", "stop"], {"overlap_mm3": 4.0, "at": [4.5, 5.5, 2.0]})])
        self.assertEqual([(row["bodies"], row["gap_mm"]) for row in out["waiting"]],
                         [(["body", "stop"], 1.0)])
        self.assertEqual((out["summary"]["waiting"], [row["body"] for row in out["measure_first"]]), (1, ["stop"]))

    def test_without_a_terminal_each_stage_is_said_once(self):
        lines = run().stderr.splitlines()
        stages = [line.split(":")[1] for line in lines if line.startswith("agent3d: ")]
        self.assertIn(" requests", stages)
        self.assertEqual(len(stages), len(set(stages)), lines)

    def test_the_former_command_says_what_to_write(self):
        done = run(command="check")
        self.assertEqual(done.returncode, 2)
        self.assertIn("check is gone", json.loads(done.stdout)["reason"])

    def test_a_state_is_taken_apart_and_an_unknown_one_is_reported(self):
        out = json.loads(run("--state", "with_stop", command="disassemble").stdout)
        self.assertEqual([step["bodies"] for step in out["steps"]], [["tab"], ["stop"]])
        unknown = run("--state", "NOPE", command="disassemble")
        self.assertEqual((unknown.returncode, json.loads(unknown.stdout)["status"]),
                         (1, "not_found"))

    def test_a_run_writes_a_report_with_the_version_of_every_body(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "new" / "deeper" / "run.json"
            self.assertEqual(run("--report", str(report)).returncode, 3)
            data = json.loads(report.read_text())
            self.assertEqual(sorted(data["geometry"]), ["body", "stop", "tab"])
            self.assertEqual(run("--report", str(Path(temp) / "new")).returncode, 2)  # a folder

    def test_the_answer_of_a_variant_is_of_the_edited_build(self):
        done = run("--variant", "longer_tab", "--json")
        self.assertEqual(rows(done), [("blocked", ["tab", "stop"]), ("at_risk", ["stop", "tab"])])
        self.assertEqual(run("--variant", "NOPE").returncode, 1)

    def test_an_unknown_project_is_an_invalid_request(self):
        error = subprocess.run([sys.executable, "-m", "agent3d.cli", "ready", "--project", "NOPE"],
                               capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(error.returncode, 2)
        self.assertEqual(json.loads(error.stdout)["status"], "invalid_request")

    def test_the_list_shows_the_requests_and_the_variants(self):
        error = run(command="list")
        self.assertEqual(error.returncode, 0, error.stderr)
        out = json.loads(error.stdout)
        self.assertEqual(out["requests"], ["apart:with_stop", "assembled:empty", "assembled:with_stop", "drawer+X",
                                           "drawer+X_stop", "drawer-X", "drawer_any_side"])
        self.assertEqual(out["variants"], ["longer_tab", "stop_moved"])
        self.assertIn("tab_mm", out["parameters"])

    def test_the_current_folder_is_the_default_project(self):
        done = subprocess.run([sys.executable, "-m", "agent3d.cli", "ready", "--json"],
                              capture_output=True, text=True,
                              cwd=ROOT / "examples/cassette",
                              env=dict(os.environ, PYTHONPATH=str(ROOT)))
        self.assertEqual(done.returncode, 3, done.stderr + done.stdout)
        self.assertEqual(len(json.loads(done.stdout)["requests"]), 1)

    def test_a_parameter_changes_the_answer(self):
        short = run("--params", '{"tab_mm": 0.5}', "--json")
        self.assertEqual([result for result, _ in rows(short)], ["at_risk"])
        long = run("--params", '{"tab_mm": 8}', "--json")
        self.assertEqual(rows(long)[0][0], "blocked")

    def test_unknown_and_broken_parameters_are_an_invalid_request(self):
        for params in ('{"nope": 1}', "not json"):
            error = run("--params", params)
            self.assertEqual(error.returncode, 2)
            self.assertEqual(json.loads(error.stdout)["status"], "invalid_request")


CHECKS = """
from drawing import BOXES
from agent3d import Instance, Operation, Scene, State, Step

VARIANTS = {"wall_closer": [dict(instance="wall", axis="-X", move_mm=20.0)]}


def load():
    scene = Scene(model="own", instances=tuple(
        Instance(key, box) for key, box in BOXES.items()))
    states = {"s": State("s", installed=tuple(BOXES))}
    requests = {"out": dict(state="s", group=("part",), limit_mm3=0, scene=scene,
                            paths=[Operation("right", (Step("+X", 10),))])}
    return scene, states, requests
"""

DRAWING = 'BOXES = {"part": (0, 1, 0, 1, 0, 1), "wall": (30, 31, 0, 1, 0, 1)}\n'


class ProjectOfItsOwn(unittest.TestCase):
    """A project keeps its model3d.py in its own repository, next to its model."""

    def run_checks(self, checks, *args, command="ready"):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "drawing.py").write_text(DRAWING)
            (Path(temp) / "model3d.py").write_text(checks)
            done = subprocess.run(
                [sys.executable, "-m", "agent3d.cli", command, "--project", temp, *args],
                capture_output=True, text=True, cwd=ROOT)
        return done.returncode, json.loads(done.stdout or "null")

    def test_a_project_with_the_former_file_name_is_told_to_rename_it(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "checks.py").write_text(CHECKS)
            done = subprocess.run(
                [sys.executable, "-m", "agent3d.cli", "list", "--project", temp],
                capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 2)
        self.assertRegex(json.loads(done.stdout)["reason"], r"git mv \S+checks\.py \S+model3d\.py")

    def test_the_checks_import_the_model_beside_them(self):
        code, out = self.run_checks(CHECKS, "--variant", "wall_closer", "--json")
        # The variant reaches the request that carries a scene of its own.
        self.assertEqual(code, 3)
        self.assertEqual([(row["request"], row["result"], row["bodies"]) for row in out["requests"]],
                         [("out", "blocked", ["part", "wall"])])

    def test_a_state_that_forgets_a_body_is_unknown(self):
        one = """
from agent3d import Instance, Scene, State

def load():
    parts = (Instance("a", (0, 1, 0, 1, 0, 1)), Instance("b", (3, 4, 0, 1, 0, 1)))
    return Scene("m", parts), {"s": State("s", installed=("a",))}, {}
"""
        code, out = self.run_checks(one, "--json")
        self.assertEqual(code, 3)
        self.assertIn("neither installs", out["findings"][0]["what"])

    def test_an_empty_variant_is_clear(self):
        code, out = self.run_checks(CHECKS.replace('[dict(instance="wall", axis="-X", move_mm=20.0)]', "[]"),
                                    "--variant", "wall_closer", "--json")
        self.assertEqual(out["requests"], [])

    def test_what_the_checks_print_does_not_break_the_answer(self):
        noisy = "print('hello')\n" + CHECKS.replace("def load():", "def load():\n    print('loading')")
        code, out = self.run_checks(noisy, "--json")
        self.assertEqual(out["requests"], [])

    def test_any_failure_of_the_checks_is_an_answer(self):
        code, out = self.run_checks(
            CHECKS.replace("def load():", "def load():\n    {}['nope']"), command="list")
        self.assertEqual((code, out["status"], out["reason"]),
                         (2, "invalid_request", "KeyError: 'nope'"))

    def test_a_mistake_in_the_checks_is_an_invalid_request_with_a_reason(self):
        for reason, checks in (
                ("has no load()", ""),
                ("failed to load", "import no_such_model"),
                ("unknown keys ['every_side']",
                 CHECKS.replace("limit_mm3=0,", "limit_mm3=0, every_side=True,")),
                ("missing keys ['limit_mm3']", CHECKS.replace("limit_mm3=0, ", "")),
                ("no state 'x'", CHECKS.replace('state="s"', 'state="x"')),
                ("no paths", CHECKS.replace("paths=[", "paths=[] and [")),
                ("not installed", CHECKS.replace('group=("part",)', 'group=("lid",)')),
                ("unknown made of 'part': 'Bought'", CHECKS.replace(
                    "Instance(key, box)", 'Instance(key, box, body=Body(made="Bought"))')),
                ("unknown kind of a joint of 'part': 'Stop'", CHECKS.replace(
                    'Scene(model="own",', 'Scene(model="own", joints=(Joint("part", kind="Stop"),),')),
                ("unknown state of a load of the case 'c': 'open'", CHECKS.replace(
                    'Scene(model="own",',
                    'Scene(model="own", loads=(Load("c", "part", (), (), state="open"),),'))):
            with self.subTest(reason=reason):
                checks = "from agent3d import Body, Joint, Load\n" + checks
                code, out = self.run_checks(checks, command="list")
                self.assertEqual((code, out["status"]), (2, "invalid_request"))
                self.assertIn(reason, out["reason"])


class DeveloperRemarks(unittest.TestCase):
    """A project whose model is named by its parameters; a and b overlap."""
    PROJECT = """
from agent3d import *
PARAMETERS = {"x": "where b starts"}
def assemble(params):
    x = params.get("x", 9)
    scene = Scene(f"thing-{x}", (Instance("a", (0, 10, 0, 1, 0, 1)), Instance("b", (x, 20, 0, 1, 0, 1))))
    up = dict(state="whole", group=("b",), limit_mm3=0, paths=[Operation("up", (Step("+Z", 5),))])
    return scene, {"whole": State("whole", ("a", "b"))}, {"b": up}
def load():
    return assemble({})
"""

    def run_all(self, *args):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(self.PROJECT)
            return only_json(subprocess.run(
                [sys.executable, "-m", "agent3d.cli", "ready", "--project",
                 folder, "--json", *args], capture_output=True, text=True, cwd=ROOT))

    def test_a_run_says_the_overlap_and_the_requests_that_are_not_clear(self):
        out = self.run_all()
        self.assertEqual([(row["request"], row["bodies"]) for row in out["requests"]],
                         [("b", ["b", "a"]), ("apart:whole", ["a", "b"])])
        self.assertIn("overlaps", [row["source"] for row in out["findings"]])

    def test_parameters_may_name_another_model(self):
        out = self.run_all("--params", '{"x": 12}')
        self.assertEqual(out["requests"], [])


def only_json(process):
    return json.loads(process.stdout)


class Help(unittest.TestCase):
    def test_the_help_of_every_command_names_the_guide(self):
        for command in ("ready", "disassemble", "challenge", "rest", "drawings", "strength",
                        "list", "picture", "view"):
            out = subprocess.run([sys.executable, "-m", "agent3d.cli", command, "--help"],
                                 capture_output=True, text=True, cwd=ROOT,
                                 env={**os.environ, "COLUMNS": "400"})
            with self.subTest(command):
                self.assertTrue(Path(out.stdout.split("answers: ")[1].strip()).is_file())
                page = out.stdout.split("Page of this command: ")[1].splitlines()[0]
                self.assertTrue(Path(page).is_file())


class Exits(unittest.TestCase):
    def test_a_project_that_exits_is_a_bad_request(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "model3d.py")
            file.write_text("import sys\ndef load(): sys.exit(0)\n")
            out = subprocess.run([sys.executable, "-m", "agent3d.cli", "list",
                                  "--project", str(file)],
                                 capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(out.returncode, 2)
        self.assertEqual(json.loads(out.stdout)["status"], "invalid_request")


class Selection(unittest.TestCase):
    def test_a_comma_list_is_matched_item_by_item(self):
        from agent3d.common import select
        names = ["a", "b1", "b2", "c", "d"]
        self.assertEqual(select(names, ["a,b*,c"], "body", commas=True), ["a", "b1", "b2", "c"])
        self.assertEqual(select(names, ["d", "b*"], "body", commas=True), ["b1", "b2", "d"])
        self.assertEqual(select(names, ["[ab]1,d"], "body", commas=True), ["b1", "d"])
        self.assertEqual(select(["a,b"], ["a,b"], "body"), ["a,b"])  # whole name wins
        with self.assertRaises(Exception):
            select(names, ["a,zz*"], "body", commas=True)
        with self.assertRaises(Exception):
            select(names, ["a,b1"], "body")


if __name__ == "__main__":
    unittest.main()
