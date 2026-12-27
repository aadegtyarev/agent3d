"""The interface itself: one meaning has one name in every command, text shows
what the JSON holds, and every command the tool or the guide suggests runs."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from agent3d import cli, render
from agent3d.answer import extra
from agent3d.checks.engine import bad_pairs
from agent3d.options import OPTIONS, OUTPUT, RUNNING, WHICH_BUILD

ROOT = Path(__file__).resolve().parents[1]
HEAVY = all(find_spec(name) for name in ("build123d", "gmsh", "pyvista"))


def agent3d(folder, words):
    """A run of the command line in a project folder, as typed."""
    return subprocess.run([sys.executable, "-m", "agent3d.cli", *words], capture_output=True,
                          text=True, cwd=folder, timeout=600,
                          env=dict(os.environ, PYTHONPATH=str(ROOT), COLUMNS="80"))


def run(folder, words):
    """The same run inside this process: the libraries are imported once, not
    by every command."""
    out, err = io.StringIO(), io.StringIO()
    with (chdir(folder), redirect_stdout(out), redirect_stderr(err),
          patch.dict(os.environ, COLUMNS="80")):
        try:
            code = cli.main(list(words))
        except SystemExit as error:  # a wrong command line
            code = error.code
    return subprocess.CompletedProcess(words, code, out.getvalue(), err.getvalue())


def copy_of(case, example):
    """A copy of an example, so that no file appears in the repository."""
    temp = tempfile.TemporaryDirectory()
    case.addCleanup(temp.cleanup)
    return shutil.copytree(ROOT / "examples" / example, Path(temp.name) / example,
                           ignore=shutil.ignore_patterns(".cache", "__pycache__"))


def subcommands():
    action, = (one for one in cli.parser()._actions if one.dest == "command")
    return action.choices


def missing_in(record, text):
    """The scalars of the JSON that the text does not show."""
    flat = " ".join(text.split())
    if isinstance(record, dict):
        if render._verdicts(record):  # counted, not listed
            return []
        record = [part for key, value in list(record.items())[:render.LIMIT]
                  if not render._empty(value) for part in (key, value)]
    elif isinstance(record, list):
        record = record[:render.LIMIT]
    else:  # a number has four digits, more when another would look the same
        # the words of a wrapped table cell are not next to each other
        words = set(flat.split())
        shown = record is None or any(
            render.scalar(record, digits) in flat
            or set(render.scalar(record, digits).split()) <= words
            for digits in range(render.DIGITS, 18))
        return [] if shown else [record]
    return [one for part in record for one in missing_in(part, text)]


class Options(unittest.TestCase):
    def test_every_command_has_the_common_options(self):
        for name, parser in subcommands().items():
            with self.subTest(name):
                have = {flag for one in parser._actions for flag in one.option_strings}
                self.assertLessEqual({*WHICH_BUILD, *RUNNING, *OUTPUT}, have)
                self.assertEqual([one for one in parser._actions if not one.option_strings], [])

    def test_a_name_means_the_same_everywhere(self):
        seen = {}
        for name, parser in subcommands().items():
            for one in parser._actions:
                for flag in one.option_strings:
                    meaning = one.dest, one.help, one.type, type(one).__name__, one.metavar
                    with self.subTest(command=name, flag=flag):
                        self.assertEqual(seen.setdefault(flag, meaning), meaning)
        self.assertLessEqual(set(OPTIONS), set(seen))

    def test_a_former_name_says_what_to_type(self):
        folder = ROOT / "examples/cassette"
        for line, expected in (("check --run-all", "leave it out"),
                               ("check --pattern 'd*'", "--request PATTERN"),
                               ("picture --only body", "--body PATTERN"),
                               ("check --list", "agent3d list"),
                               ("strength --list", "agent3d list"),
                               ("rest empty", "--state empty"),
                               ("disassemble with_stop", "--state with_stop"),
                               ("drawings out", "--out out"),
                               ("view box.html", "--out box.html")):
            with self.subTest(line):
                done = agent3d(folder, shlex.split(line))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn(expected, json.loads(done.stdout)["reason"])


class Start(unittest.TestCase):
    def test_a_check_in_a_fresh_process_answers(self):
        done = agent3d(copy_of(self, "cassette"), ["check"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("summary", json.loads(done.stdout))

    def test_alone_and_help_print_the_start(self):
        for words in ([], ["--help"]):
            done = agent3d(ROOT, words)
            self.assertEqual(done.returncode, 0, done.stderr)
            for name in cli.COMMANDS:
                self.assertRegex(done.stdout, rf"(?m)^  {name} ")
        self.assertEqual(set(cli.COMMANDS), {one for group in cli.GROUPS.values() for one in group})


@unittest.skipUnless(HEAVY, "the extras are not installed")
class Examples(unittest.TestCase):
    def test_the_examples_of_every_help_work(self):
        for name, (_, _, _, example, lines) in cli.COMMANDS.items():
            folder = copy_of(self, example)
            for line in lines:
                with self.subTest(command=name, line=line):
                    # a coarse mesh: the line is the subject, not the stresses
                    coarse = ["--mesh-mm", "6"] if name == "strength" else []
                    done = run(folder, [name, *shlex.split(line), *coarse])
                    self.assertIn(done.returncode, (0, 3), done.stdout + done.stderr)

    def test_the_text_shows_every_scalar_of_the_json(self):
        for example, line in (("cassette", "list"), ("cassette", "check"),
                              ("cassette", "check --request 'drawer*' --variant longer_tab"),
                              ("cassette", "disassemble --state with_stop"),
                              ("cassette", "check --run-all"),
                              ("rounded", "rest"), ("rounded", "challenge"), ("rounded", "drawings"),
                              ("rounded", "picture"), ("rounded", "view"),
                              # carried over: two solutions differ a little
                              ("beam", "strength --since s.json")):
            folder = copy_of(self, example)
            with self.subTest(line):
                if "--since" in line:
                    run(folder, ["strength", "--mesh-mm", "6", "--report", "s.json"])
                    line += " --mesh-mm 6"
                run(folder, shlex.split(line))  # so that both runs meet the same files
                plain = run(folder, shlex.split(line))
                text = run(folder, [*shlex.split(line), "--text"])
                self.assertEqual(text.returncode, plain.returncode, text.stderr)
                shown = text.stdout or text.stderr[text.stderr.index("status:"):]
                record = json.loads(plain.stdout)
                self.assertEqual(missing_in(record, shown), [])
                self.assertNotIn("\x1b", shown)

    def test_the_answer_of_the_cassette_fits_a_screen(self):
        done = run(copy_of(self, "cassette"), ["check", "--text"])
        self.assertLessEqual(len(done.stdout.splitlines()), 24)

    def test_what_next_suggests_runs(self):
        folder = copy_of(self, "cassette")
        tried = []
        for line in ("check", "check --params '{\"tab_mm\": 8}'", "rest"):
            record = json.loads(run(folder, shlex.split(line)).stdout)
            self.assertLessEqual(len(record["next"]), 3)
            for command in record["next"]:
                words = shlex.split(command)
                self.assertEqual(words[0], "agent3d")
                done = run(folder, words[1:])
                self.assertIn(done.returncode, (0, 3), command + done.stdout + done.stderr)
                tried.append(words[1])
        self.assertEqual(sorted(set(tried)), ["check", "picture", "rest"])


# A tray slides 50 mm past a post, 0.1 mm away from it.
SLIDE = '''
from agent3d import Body, Instance, Operation, Scene, State, Step
BODY = Body(material="petg", made="printed", hole=False, measured=True)
VARIANTS = {"near": [dict(instance="post", axis="-Y", move_mm=3.0)]}


def load():
    parts = (Instance("tray", (0, 5, 0, 5, 0, 5), body=BODY),
             Instance("post", (30, 32, 5.1, 8, 0, 5), body=BODY))
    states = {"all": State("all", installed=("tray", "post"))}
    out = [Operation("out", (Step("+X", 50.0),))]
    requests = {"-slide": dict(state="all", group=("tray",), limit_mm3=0.0, paths=out)}
    return Scene("slide", parts), states, requests
'''


def project(case, text=SLIDE):
    temp = tempfile.TemporaryDirectory()
    case.addCleanup(temp.cleanup)
    (Path(temp.name) / "model3d.py").write_text(text, encoding="utf-8")
    return Path(temp.name)


def answer(folder, line):
    done = run(folder, shlex.split(line))
    return done.returncode, json.loads(done.stdout)


@unittest.skipUnless(HEAVY, "the extras are not installed")
class Answers(unittest.TestCase):
    def test_a_problem_without_an_overlap_is_drawn_where_the_pair_is_nearest(self):
        folder = project(self)
        code, out = answer(folder, "picture --problem=-slide")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["problem"]["bodies"], ["tray", "post"])
        self.assertAlmostEqual(out["problem"]["what"]["gap_mm"], 0.1)
        self.assertEqual(out["file"], "slide-slide.png")
        code, out = answer(folder, "picture --problem=-slide --out shown")
        self.assertTrue((folder / out["file"]).is_file(), out)

        from agent3d import project as opened
        from agent3d.visual import picture
        scene, states, requests = opened.read(opened.open_project(folder), {})
        row = dict(bodies=["tray", "post"], step=1)
        posed = picture.posed(scene.instances, row, ("tray",), requests["-slide"]["paths"][0])
        x0, x1 = posed[0].shape.bounding_box().min.X, posed[0].shape.bounding_box().max.X
        self.assertTrue(x0 < 32 and x1 > 30, (x0, x1))  # beside the post, not at the start

    def test_the_worst_pair_has_the_smallest_gap_and_a_thread_is_none(self):
        row = lambda name, **more: dict(moving="a", obstacle=name, **more)
        record = dict(threaded=[row("screw", overlap_mm3=9)],
                      risks=[row("far", gap_mm=0.3), row("tight", gap_mm=0.1)])
        self.assertEqual([bodies[1] for _, bodies, _ in bad_pairs(record)], ["tight", "far"])

    def test_a_drawing_that_dies_is_refused_by_name(self):
        from agent3d.visual import picture
        out = io.StringIO()
        die = lambda *_, **__: os.kill(os.getpid(), signal.SIGKILL)
        with patch.object(picture, "write", die), redirect_stdout(out):
            code = cli.main(["picture", "--project", str(project(self))])
        self.assertEqual(code, 2)
        self.assertIn("libEGL", json.loads(out.getvalue())["reason"])

    def test_challenge_says_how_much_of_it_was_challenged(self):
        code, out = answer(project(self), "challenge")
        self.assertEqual((code, out["verdict"]), (0, "no_disagreement"), out)
        self.assertEqual(out["summary"], {"requests": 2, "challenged": 1})
        self.assertEqual(out["without_faults"], ["-slide"])
        self.assertIn("assembled:all", out["not_challenged"])

    def test_no_challenge_without_something_to_compare(self):
        far = SLIDE.replace("5.1, 8", "25, 28")
        self.assertNotIn("next", answer(project(self, far), "check")[1])

    def test_the_next_commands_of_a_blocked_variant_are_about_it(self):
        folder = project(self)
        ready = answer(folder, "check --variant near")[1]["next"]
        self.assertTrue(ready and all("--variant near" in one for one in ready), ready)
        self.assertIn("--problem=-slide", ready[0])
        for one in ready:
            self.assertEqual(run(folder, shlex.split(one)[1:]).returncode, 0, one)

    def test_no_declared_case_is_said_and_every_load_is_listed(self):
        self.assertIn("no case", answer(project(self), "strength")[1]["note"])
        folder = copy_of(self, "beam")
        with open(folder / "model3d.py", "a", encoding="utf-8") as file:
            file.write('''
_load = load


def load():
    from dataclasses import replace
    scene, states, requests = _load()
    pull = replace(scene.loads[0], case="push")
    return replace(scene, loads=(*scene.loads, pull)), states, requests
''')
        cases = {row["case"]: row for row in answer(folder, "list")[1]["cases"]}
        self.assertEqual((cases["push"]["limit_mpa"], cases["push"]["loaded"]), (None, ["beam"]))

    def test_disassemble_says_how_it_ends(self):
        folder = project(self)
        self.assertEqual(answer(folder, "disassemble")[1]["verdict"], "everything comes apart")
        one = SLIDE.replace('"post"))}', '), absent={"post": "not there"})}')
        self.assertEqual(answer(project(self, one), "disassemble")[1]["verdict"],
                         "one body: nothing to take apart")


class Platform(unittest.TestCase):
    def test_an_extra_is_not_advised_on_another_platform(self):
        with patch("platform.system", lambda: "Linux"), patch("platform.machine", lambda: "x86_64"):
            self.assertIn("uv add", extra("view", "cad", "gone").record["next"][0])
        with patch("platform.system", lambda: "Linux"), patch("platform.machine", lambda: "aarch64"):
            record = extra("view", "cad", "gone").record
        self.assertIn("not supported", record["reason"])
        self.assertNotIn("next", record)
        self.assertIn("ARM is not supported", cli.start())


class Text(unittest.TestCase):
    def test_numbers_are_short_but_a_gap_never_reaches_what_it_lacks(self):
        def shown(gap, need):
            return render.text({"rows": [{"what": {"gap_mm": gap, "required_mm": need}}]})
        self.assertIn("gap_mm: 0.1666, required_mm: 0.1668", shown(0.16661, 0.16676))
        self.assertIn("gap_mm: 0.1666, required_mm: 0.16664", shown(0.1666, 0.16664))
        self.assertIn("gap_mm: 0.99999, required_mm: 1", shown(0.99999, 1.0))
        columns = render.text({"rows": [{"peak_mpa": 12.000001, "limit_mpa": 12.0}]})
        self.assertIn("12.000001  12", columns)
        self.assertEqual(render.text({"mm": 0.16599999999999998}), "mm: 0.166")

    def test_a_wide_table_wraps_and_drops_empty_columns(self):
        rows = [{"request": "r", "result": "unknown", "at": None, "what": "word " * 40}]
        text = render.text({"problems": rows})
        self.assertLessEqual(max(map(len, text.splitlines())), 80)
        self.assertEqual(text.splitlines()[1].split(), ["request", "result", "what"])

    def test_bad_records_are_never_cut(self):
        rows = [{"request": f"r{n}", "result": "at_risk"} for n in range(30)]
        self.assertIn("r29", render.text({"problems": rows}))

    def test_a_long_list_is_counted_and_an_unknown_key_is_shown(self):
        text = render.text({"new_key": [f"b{n}" for n in range(30)], "empty": []})
        self.assertIn("new_key: b0, b1", text)
        self.assertIn("10 more, --json", text)
        self.assertNotIn("empty", text)
        self.assertLessEqual(max(map(len, text.splitlines())), 80)

    def test_records_are_a_table_and_verdicts_are_coloured(self):
        record = {"rows": [{"name": "a", "result": "clear"}, {"name": "bb", "result": "blocked"}],
                  "summary": {"blocked": 1}, "note": "it is not clear why"}
        self.assertEqual(render.text(record).splitlines()[1:4],
                         ["  name  result", "  a     clear", "  bb    blocked"])
        coloured = render.text(record, colour=True)
        self.assertIn("\n  blocked: 1", coloured)  # a key is not a verdict
        self.assertIn("\x1b[32mclear\x1b[0m", coloured)
        self.assertIn("it is not clear why", coloured)


def documented():
    """(file, command line) of every `agent3d …` of the guide and the README."""
    for path in (ROOT / "agent3d/project-guide.md", ROOT / "README.md"):
        fenced = former = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("```"):
                fenced = not fenced
                continue
            former = (former or line.startswith("## После обновления")) and "## Блок" not in line
            if former and line.startswith("|"):
                line = line.split("|")[-2]  # the column of the current names
            found = ([line.strip().removeprefix("uv run ")] if fenced
                     else re.findall(r"`(?:uv run )?(agent3d [^`]*)`", line))
            for one in found:
                if one.startswith("agent3d ") and "…" not in one:
                    yield path.name, one


class Documents(unittest.TestCase):
    def test_every_command_of_the_guide_and_the_readme_parses(self):
        lines = list(documented())
        self.assertGreater(len(lines), 40)
        for file, line in lines:
            words = shlex.split(line, comments=True)[1:]
            with self.subTest(file=file, line=line):
                if not words:  # `agent3d` alone prints the start
                    continue
                if words[0] in subcommands() and words[1:] not in ([], ["--help"]):
                    args, unknown = cli.parser().parse_known_args(words)
                    self.assertEqual(unknown, [])
                    if args.params and args.params != "JSON":
                        self.assertIsInstance(json.loads(args.params.replace("…", "")), dict)
                else:
                    self.assertIn(words[0], subcommands())


if __name__ == "__main__":
    unittest.main()
