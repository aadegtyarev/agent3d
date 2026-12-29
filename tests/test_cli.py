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


def only(done):
    """The record of the only request that was answered."""
    out = json.loads(done.stdout)
    record, = out["details"].values()
    return record


def run(*args, command="check"):
    """A command of agent3d on the example project."""
    return subprocess.run([sys.executable, "-m", "agent3d.cli", command, "--project",
                           "examples/cassette", *args], capture_output=True, text=True, cwd=ROOT)


class CommandLine(unittest.TestCase):
    def test_a_request_is_answered_with_its_conditions(self):
        error = run("--request", "drawer+X_stop")
        self.assertEqual(error.returncode, 0, error.stderr)
        answer = only(error)
        self.assertEqual(answer["result"], "blocked")
        self.assertEqual(answer["group"], ["body", "tab"])
        self.assertEqual(answer["limit_mm3"], 0.0)
        self.assertEqual(answer["witnesses"][0]["obstacle"], "stop")

    def test_without_a_terminal_each_stage_is_said_once(self):
        lines = run().stderr.splitlines()
        stages = [line.split(":")[1] for line in lines if line.startswith("agent3d: ")]
        self.assertIn(" requests", stages)
        self.assertEqual(len(stages), len(set(stages)), lines)

    def test_a_request_that_the_stage_leaves_out_says_so(self):
        done = run("--stage", "look", "--request", "drawer+X")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("--stage look leaves this request out", json.loads(done.stdout)["reason"])

    def test_several_requests_are_answered_in_one_object(self):
        out = json.loads(run("--request", "drawer+X*").stdout)
        self.assertEqual((out["model"], sorted(out["results"]), sorted(out["details"])),
                         ("cassette", ["drawer+X", "drawer+X_stop"],
                          ["drawer+X", "drawer+X_stop"]))

    def test_without_a_selection_the_answer_is_short(self):
        out = json.loads(run().stdout)
        self.assertNotIn("details", out)
        self.assertNotIn("params", out)
        self.assertEqual([(row["result"], row["bodies"], row["what"]) for row in out["problems"]],
                         [("blocked", ["tab", "stop"], {"overlap_mm3": 4.0, "at": [4.5, 5.5, 2.0]}),
                          ("at_risk", ["body", "stop"],
                           {"gap_mm": 1.0, "required_mm": 1.666, "at": [4.5, 4.5, 2.0]})])
        self.assertEqual(list(out)[-4:], ["results", "limitation", "next", "checks"])
        self.assertIn("agent3d check --project examples/cassette --request drawer+X_stop --json",
                      out["next"])
        self.assertIn("limitation", out)

    def test_a_state_is_taken_apart_and_an_unknown_one_is_reported(self):
        out = json.loads(run("--state", "with_stop", command="disassemble").stdout)
        self.assertEqual([step["bodies"] for step in out["steps"]], [["tab"], ["stop"]])
        unknown = run("--state", "NOPE", command="disassemble")
        self.assertEqual((unknown.returncode, json.loads(unknown.stdout)["status"]),
                         (1, "not_found"))

    def test_a_run_says_what_to_measure_first(self):
        out = json.loads(run().stdout)
        self.assertEqual([row["body"] for row in out["measure_first"]], ["stop"])

    def test_an_unknown_request_is_reported(self):
        error = run("--request", "NOPE")
        self.assertEqual(error.returncode, 1)
        self.assertEqual(json.loads(error.stdout)["status"], "not_found")

    def test_an_unknown_request_is_reported_in_a_run(self):
        error = run("--request", "drawer+X", "--request", "NOPE")
        self.assertEqual(error.returncode, 1)
        self.assertEqual(json.loads(error.stdout)["status"], "not_found")

    def test_a_pattern_selects_the_requests(self):
        error = run("--request", "drawer*_stop")
        self.assertEqual(error.returncode, 0, error.stderr)
        self.assertEqual(json.loads(error.stdout)["checked"], 1)

    def test_a_run_writes_a_report_and_shows_the_change(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            first = run("--report", str(report))
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(report.exists())
            self.assertNotIn("changes", json.loads(first.stdout))  # nothing to compare with
            second = run("--report", str(report))
            self.assertEqual(json.loads(second.stdout)["changes"]["count"], 0)

    def test_the_folder_of_a_report_is_made(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "new" / "deeper" / "run.json"
            done = run("--request", "drawer+X", "--report", str(report))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(report.exists())
            for wrong in (temp, str(report / "under_a_file.json")):
                done = run("--report", wrong)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertNotIn("Traceback", done.stderr)
                self.assertNotIn("agent3d: requests", done.stderr)  # before the computing

    def test_the_answer_of_a_variant_is_of_the_edited_build(self):
        error = run("--variant", "longer_tab")
        self.assertEqual(error.returncode, 0, error.stderr)
        out = json.loads(error.stdout)
        self.assertEqual((out["variant"], out["compared_with_variant"]),
                         ("longer_tab", "default build"))
        self.assertEqual(out["results"]["drawer_any_side"], "clear")
        self.assertEqual(out["summary"], {"at_risk": 1, "clear": 5, "blocked": 1})
        self.assertEqual([row["request"] for row in out["changes"]["changed"]],
                         ["apart:with_stop", "drawer+X_stop", "drawer_any_side"])

    def test_nothing_of_the_report_of_a_variant_is_carried_over(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "variant.json"
            run("--variant", "longer_tab", "--report", str(report))
            self.assertEqual(json.loads(report.read_text())["variant"], "longer_tab")
            out = json.loads(run("--since", str(report)).stdout)
        self.assertEqual((out["checked"], out["carried_over"]), (7, 0))
        self.assertEqual(out["compared_with_variant"], "longer_tab")
        self.assertEqual(out["results"]["drawer_any_side"], "clear")

    def test_an_unknown_variant_is_reported(self):
        error = run("--variant", "NOPE")
        self.assertEqual(error.returncode, 1)
        self.assertEqual(json.loads(error.stdout)["status"], "not_found")

    def test_an_unknown_project_is_an_invalid_request(self):
        error = subprocess.run([sys.executable, "-m", "agent3d.cli", "check", "--project", "NOPE",
                                "--request", "drawer+X"], capture_output=True, text=True,
                               cwd=ROOT)
        self.assertEqual(error.returncode, 2)
        self.assertEqual(json.loads(error.stdout)["status"], "invalid_request")

    def test_the_list_shows_the_requests_and_the_variants(self):
        error = run(command="list")
        self.assertEqual(error.returncode, 0, error.stderr)
        out = json.loads(error.stdout)
        self.assertEqual(out["requests"], ["apart:with_stop", "assembled:empty", "assembled:with_stop", "drawer+X",
                                           "drawer+X_stop", "drawer-X", "drawer_any_side"])
        self.assertEqual(out["variants"], ["longer_tab", "stop_moved"])

    def test_a_report_carries_the_version_of_every_body(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            data = json.loads(report.read_text())
            self.assertEqual(sorted(data["geometry"]), ["body", "stop", "tab"])

    def test_nothing_is_run_again_when_nothing_changed(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            second = run("--since", str(report))
            self.assertEqual(second.returncode, 0, second.stderr)
            out = json.loads(second.stdout)
            self.assertEqual(out["checked"], 0)
            self.assertEqual(out["carried_over"], 7)
            self.assertEqual(out["summary"], {"blocked": 1, "clear": 6})

    def test_only_the_checks_of_the_changed_body_are_run_again(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            data = json.loads(report.read_text())
            data["geometry"]["stop"] = "another-version"
            report.write_text(json.dumps(data))
            second = run("--since", str(report))
            out = json.loads(second.stdout)
            self.assertEqual(out["checked"], 4)
            self.assertEqual(out["carried_over"], 3)

    def test_a_variant_and_the_parameters_keep_the_selection(self):
        out = json.loads(run("--request", "drawer+X_stop", "--variant",
                             "longer_tab", "--params", '{"tab_mm": 8}').stdout)
        self.assertEqual(list(out["results"]), ["drawer+X_stop"])

    def test_a_variant_keeps_the_count_of_the_run_it_is_compared_with(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            out = json.loads(run("--since", str(report),
                                 "--variant", "longer_tab").stdout)
        # The counts are of the variant, computed from the ordinary run.
        self.assertGreater(out["checked"], 0)
        self.assertEqual(out["checked"] + out["carried_over"], 7)

    def test_the_current_folder_is_the_default_project(self):
        done = subprocess.run([sys.executable, "-m", "agent3d.cli", "check"],
                              capture_output=True, text=True,
                              cwd=ROOT / "examples/cassette",
                              env=dict(os.environ, PYTHONPATH=str(ROOT)))
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(json.loads(done.stdout)["checked"], 7)

    def test_a_report_of_another_model_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            data = json.loads(report.read_text())
            data["model"] = "another"
            report.write_text(json.dumps(data))
            second = run("--since", str(report))
            self.assertEqual(second.returncode, 2)
            self.assertEqual(json.loads(second.stdout)["status"], "invalid_request")

    def test_an_explicit_request_is_run_even_with_since(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "run.json"
            run("--report", str(report))
            second = run("--since", str(report), "--request", "drawer+X")
            out = json.loads(second.stdout)
            self.assertEqual(out["checked"], 1)

    def test_the_list_shows_the_parameters(self):
        error = run(command="list")
        out = json.loads(error.stdout)
        self.assertIn("tab_mm", out["parameters"])

    def test_a_parameter_changes_the_answer(self):
        short = run("--request", "drawer+X_stop", "--params", '{"tab_mm": 0.5}')
        self.assertEqual(short.returncode, 0, short.stderr)
        self.assertEqual(only(short)["result"], "at_risk")
        long = run("--request", "drawer+X_stop", "--params", '{"tab_mm": 8}')
        self.assertEqual(only(long)["result"], "blocked")

    def test_the_answer_says_the_parameters_it_was_given(self):
        error = run("--request", "drawer+X", "--params", '{"tab_mm": 3}')
        self.assertEqual(json.loads(error.stdout)["params"], {"tab_mm": 3.0})

    def test_an_unknown_parameter_is_an_invalid_request(self):
        error = run("--request", "drawer+X", "--params", '{"nope": 1}')
        self.assertEqual(error.returncode, 2)
        self.assertEqual(json.loads(error.stdout)["status"], "invalid_request")

    def test_broken_parameters_are_an_invalid_request(self):
        error = run("--request", "drawer+X", "--params", "not json")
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

    def run_checks(self, checks, *args, command="check"):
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
        code, out = self.run_checks(CHECKS, "--variant", "wall_closer")
        # The variant reaches the request that carries a scene of its own.
        self.assertEqual((code, out["results"]), (0, {"out": "blocked"}))
        self.assertEqual(out["problems"][0]["bodies"], ["part", "wall"])

    def since(self, checks, edited, *args):
        """A run of the checks, then --since it with the edited ones."""
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "drawing.py").write_text(DRAWING)
            report = Path(temp) / "run.json"
            # -B: an edit of the same size within a second would meet the old .pyc.
            command = [sys.executable, "-B", "-m", "agent3d.cli",
                       "check", "--project", temp]
            (Path(temp) / "model3d.py").write_text(checks)
            subprocess.run(command + ["--report", str(report)], capture_output=True, cwd=ROOT)
            if callable(edited):
                data = json.loads(report.read_text())
                edited(data)
                report.write_text(json.dumps(data))
                edited = checks
            (Path(temp) / "model3d.py").write_text(edited)
            done = subprocess.run(command + ["--since", str(report), *args],
                                  capture_output=True, text=True, cwd=ROOT)
        return json.loads(done.stdout)

    def test_a_request_asked_otherwise_is_run_again(self):
        self.assertEqual(self.since(CHECKS, CHECKS)["checked"], 0)
        # The wall of the request's own scene comes closer; the model's does not.
        own = CHECKS.replace("limit_mm3=0, scene=scene,", """limit_mm3=0, scene=Scene(
        model="own", instances=(scene.instances[0], Instance("wall", (5, 6, 0, 1, 0, 1)))),""")
        for what, edited, result in (
                ("own scene", own, "blocked"),
                ("limit", CHECKS.replace("limit_mm3=0", "limit_mm3=1"), "clear"),
                ("path", CHECKS.replace('Step("+X", 10)', 'Step("+X", 50)'), "blocked"),
                ("state", CHECKS.replace("installed=tuple(BOXES))",
                                         'installed=tuple(BOXES), excluded={"wall": "x"})'),
                 "clear"),
                ("every path", CHECKS.replace("limit_mm3=0,", "limit_mm3=0, every_path=True,"),
                 "clear")):
            with self.subTest(what):
                out = self.since(CHECKS, edited)
                self.assertEqual((out["checked"], out["results"]["out"]), (1, result))

    def test_another_tool_or_a_report_that_does_not_say_runs_everything(self):
        for what, edit in (("tool", lambda data: data.update(tool="other")),
                           ("no tool", lambda data: data.pop("tool")),
                           ("no fingerprints", lambda data: data.pop("fingerprints"))):
            with self.subTest(what):
                out = self.since(CHECKS, edit)
                self.assertEqual(out["checked"], 1)
                self.assertIn("another version", out["recalculated_all"])

    def test_a_state_that_forgets_a_body_is_unknown_also_after_since(self):
        one = """
from agent3d import Instance, Scene, State

def load():
    parts = (Instance("a", (0, 1, 0, 1, 0, 1)),)
    return Scene("m", parts), {"s": State("s", installed=("a",))}, {}
"""
        two = one.replace("(0, 1, 0, 1, 0, 1)),)",
                          '(0, 1, 0, 1, 0, 1)), Instance("b", (3, 4, 0, 1, 0, 1)))')
        # No request uses the state, and it does not name the new body.
        out = self.since(one, two)
        self.assertEqual(out["results"], {"assembled:s": "unknown"})
        self.assertIn("neither installs", out["problems"][0]["what"]["reason"])

    def test_an_empty_variant_is_reported(self):
        code, out = self.run_checks(CHECKS.replace('[dict(instance="wall", axis="-X", move_mm=20.0)]', "[]"),
                                    "--variant", "wall_closer")
        self.assertEqual((code, out["results"]), (0, {"out": "clear"}))

    def test_what_the_checks_print_does_not_break_the_answer(self):
        noisy = "print('hello')\n" + CHECKS.replace("def load():", "def load():\n    print('loading')")
        code, out = self.run_checks(noisy)
        self.assertEqual((code, out["results"]), (0, {"out": "clear"}))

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
                [sys.executable, "-m", "agent3d.cli", "check", "--project",
                 folder, *args], capture_output=True, text=True, cwd=ROOT))

    def test_a_run_checks_every_state_and_prints_what_is_not_clear(self):
        out = self.run_all()
        self.assertEqual(out["results"], {"apart:whole": "unknown", "assembled:whole": "blocked",
                                          "b": "blocked"})
        self.assertEqual([(row["request"], row["bodies"]) for row in out["problems"]],
                         [("assembled:whole", ["a", "b"]), ("b", ["b", "a"]),
                          ("apart:whole", ["a", "b"])])

    def test_a_found_overlap_is_carried_over_and_checked_again_after_an_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp, "r.json"))
            first = self.run_all("--report", path)
            again = self.run_all("--since", path)
        self.assertEqual((again["checked"], again["problems"]), (0, first["problems"]))

    def test_the_state_can_be_asked_alone(self):
        out = self.run_all("--request", "assembled:whole")
        self.assertEqual(out["details"]["assembled:whole"]["result"], "blocked")

    def test_parameters_may_name_another_model(self):
        out = self.run_all("--params", '{"x": 12}')
        self.assertEqual((out["model"], out["summary"]), ("thing-12", {"clear": 3}))


def only_json(process):
    return json.loads(process.stdout)


class Help(unittest.TestCase):
    def test_the_help_of_every_command_names_the_guide(self):
        for command in ("check", "disassemble", "challenge", "rest", "drawings", "strength",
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


if __name__ == "__main__":
    unittest.main()
