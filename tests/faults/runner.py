"""Deliberately broken products: each must be named, and its sound twin passed.

A new command or a changed rule comes with its pair (AGENTS.md). The cases are
in fault_*.py, their form in fault_base.py; `agent3d` is run as a project runs
it, on tests/faults/model3d.py.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FOLDER = Path(__file__).parent
sys.path.insert(0, str(FOLDER))
from fault_base import NO_APART  # noqa: E402


ASKED = {
    "overlaps": lambda rows: {("off_centre" if "centres)" in (r["clears"] or "") else "overlap",
                               r["a"], r["b"]) for r in rows if not r["declared"]},
    "sweep": lambda rows: {("meets", r["meets"]) for r in rows if r["mm"] > 0},  # not a rub
    "fit": lambda rows: {("meets", r["meets"]) for r in rows},
    "near": lambda rows: {("near", r["a"], r["b"]) for r in rows},
    "section": lambda rows: {("too_tight",)} if any(
        r["loop"] == "hole" and r["d_mm"] < o["d_mm"] for r in rows for o in rows
        if o["loop"] == "outer" and o["d_mm"]) else set(),
    "holes": lambda rows: {("off",)} if rows and rows[0]["dist_mm"] > 0.5 else set(),
    "screws": lambda rows: {("tip_in_solid", r["screw"]) for r in rows
                            if r["tip_mm"] is not None and r["tip_mm"] < 0}
    | {("splits", r["screw"]) for r in rows if any("splits" in f for f in r["faults"])},
    "thin": lambda rows: {("thin", r["body"]) for r in rows},
    "ready": lambda found: {(r["source"],) for r in found},
    "run": lambda found: {("found",)} if found else set(),
}
"""command -> what the rows of a question command hold against the product"""


def findings(command, answer):
    """What the answer holds against the product."""
    problems = answer.get("problems", [])
    if command == "requests":
        if "requests" not in answer:  # the project is refused as it is read
            return {("refused", answer["reason"])}
        return ({(r["request"], r["result"], frozenset(r.get("bodies", ()))) for r in answer["requests"]}
                | {("never_installed", body) for body in answer["never_installed"]}
                | {("no_source", body) for body in answer["no_source"]}
                | {("not_held", body) for row in answer["not_held"] for body in row["bodies"]})
    if command == "picture":
        return set() if "file" in answer else {("refused", answer["reason"])}
    if command == "stack":
        return {(r["chain"], r["result"]) for r in problems}
    if command == "sight":
        late = {(s["sight"], "late") for s in answer["sights"]
                for edge in s.get("edge", ()) if edge["first_mm"] < 0}
        inside = {(s["sight"], body) for s in answer["sights"] for body in s.get("inside", ())}
        return late | inside | {(r["sight"], body) for r in problems for body in r["bodies"]}
    if command == "rest":
        assert answer["result"] == "found", answer
        if answer.get("push", {}).get("first") == "tips":
            return {("push", "tips")}
        down = answer["positions"][answer["from"]["-Z"]]["down"]
        return set() if down[2] < -0.999 else {("tips",)}
    if command == "drop":
        return {("short",)} if answer["result"] == "short" else set()
    if command == "disassemble":
        found = {("stuck", body) for body in answer["stuck"]}
        for step in answer["steps"]:
            if step["at_risk"]:  # the pair, whichever of the two is moved
                found |= {("at_risk", body) for body in [*step["bodies"], *step["at_risk"]]}
            if not step["after"]:
                found |= {("loose", body) for body in step["bodies"] }
        return found
    if command == "heat":
        return {(r["body"], r["status"]) for r in problems}
    if command == "strength":
        return ({(r["pair"], r["status"]) for r in problems}
                | {(r["pair"], "floating") for r in problems if "neither fixed" in (r["reason"] or "")}
                | {(r["case"], "no_joint") for r in answer.get("no_joint", [])})
    if command == "origin":  # unknown, or not the line of the tool that cut the wall
        if answer["unknown"]:
            return {("unknown",)}
        cut, *tool = answer["chain"]
        right = (cut["op"], cut["function"], [one["op"] for one in tool]) == ("cut", "drilled", ["Cylinder"]) \
            and cut["line"] == tool[0]["line"]
        return set() if right else {("wrong_line",)}
    if command == "printing":
        return {(r["body"], r["kind"]) for r in problems if r["kind"] != "small_overhangs"}
    if command == "ready_check":  # the line and the command that checks its fix
        return {(r["source"], r.get("check", "- none").split()[1]) for r in answer["findings"]}
    if command == "ready_blocked":  # what the design must fix: a part nothing holds, an overlap not declared
        return {(r["source"], r["severity"]) for r in answer["findings"] if r["severity"] == "blocked"}
    if command == "ready_ways_blocked":  # a knot, a wire shorter than bought, a blocked way
        return {(r["source"], r["severity"]) for r in answer["findings"]
                if r["source"] == "ways" and r["severity"] == "blocked"}
    if command == "quick":  # what it finds after a change since a finished `ready`, by source
        return {(r["source"],) for r in answer["findings"]}
    if command in ("ready", "run"):
        return ASKED[command](answer["findings"])
    if command in ASKED:
        return ASKED[command](answer["rows"])
    raise ValueError(command)


ROUTED = """import runpy
import sys
sys.path.insert(0, {folder!r})
from dataclasses import replace
from agent3d import cad
FAULTS = runpy.run_path({folder!r} + "/model3d.py")


def load():
    scene, states, requests = FAULTS["MODELS"][{model!r}]()
    parts = list(scene.instances)
    for body, cut in {cuts!r}:
        number = [part.id for part in parts].index(body)
        shape = parts[number].shape or cad.box(*parts[number].bounds)
        parts[number] = cad.reshaped(parts[number], shape - eval(cut))
    wire = eval({wire!r})
    closed = states["closed"]
    states = {{"closed": replace(closed, installed=(*closed.installed, wire.id))}}
    return replace(scene, instances=(*parts, wire)), states, requests
"""


def confirmed(case, side, answer):
    """What `route` answers: no way, or what `ready` then holds against the
    model with the proposed wire and holes in it."""
    if answer["result"] == "none":
        return {("no_way",)}
    with tempfile.TemporaryDirectory() as folder:
        cuts = [(hole["body"], hole["cut"]) for hole in answer["holes"]]
        Path(folder, "model3d.py").write_text(ROUTED.format(
            folder=str(FOLDER), model=f"{case.name}.{side}", cuts=cuts, wire=answer["wire"]))
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", "ready", "--project", folder,
                              "--json", "--workers", "1"], capture_output=True, text=True,
                             timeout=300)
    found = json.loads(run.stdout)
    assert [row["result"] for row in found["wires"]] == ["clear"], found["wires"]
    return {("confirmed", row["request"]) for row in found.get("requests", [])
            if "lead" in row.get("bodies", ())}


def call(case, side, verb, *more):
    """The answer of a command on one side of a case, as JSON."""
    args = [one for one in case.args if one != NO_APART]
    command = [sys.executable, "-c", "from agent3d.cli import main; raise SystemExit(main())", verb,
               "--project", str(FOLDER), "--model", f"{case.name}.{side}", "--json", *args, *more]
    if verb in ("ready", "disassemble", "picture", "strength"):
        command += ["--workers", "1"]
    if verb == "quick":  # the sound twin is what `ready` last saw, in a folder of its own
        return quicker(case, side, command)
    with tempfile.TemporaryDirectory() as drawn:  # where picture writes
        if verb == "picture":  # it asks what the last full ready said
            subprocess.run([*command[:3], "ready", "--project", str(FOLDER), "--model",
                            f"{case.name}.{side}", "--workers", "1"], capture_output=True,
                           timeout=300, env={**os.environ, "OMP_NUM_THREADS": "1"})
            command += ["--out", os.path.join(drawn, "a.pdf")]
        run = subprocess.run(command, capture_output=True, text=True, timeout=300,
                             env={**os.environ, "OMP_NUM_THREADS": "1"})
    if run.returncode and (verb, run.returncode) not in (
            ("picture", 2), ("ready", 2), ("ready", 3), ("run", 3)):
        raise AssertionError(f"exit {run.returncode}: {run.stdout[-2000:]}{run.stderr[-2000:]}")
    return json.loads(run.stdout)


def quicker(case, side, command):
    """The answer of `quick` on a side of a case after a `ready` of the sound side, in a copy of the
    folder: no report is shared with another case."""
    env = {**os.environ, "OMP_NUM_THREADS": "1"}
    with tempfile.TemporaryDirectory() as copy:
        shutil.copytree(FOLDER, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".cache", "__pycache__"))
        command = [copy if one == str(FOLDER) else one for one in command]
        subprocess.run([*command[:3], "ready", "--project", copy, "--model", f"{case.name}.good",
                        "--workers", "1"], capture_output=True, timeout=300, env=env)
        run = subprocess.run(command, capture_output=True, text=True, timeout=300, env=env)
    if run.returncode not in (0, 3):
        raise AssertionError(f"exit {run.returncode}: {run.stdout[-2000:]}{run.stderr[-2000:]}")
    return json.loads(run.stdout)


def ask(case, side):
    """What the command holds against the product; of `requests`, what `ready` says of the
    requests and `overlaps` of the bodies where they stand (the request `assembled:closed`)."""
    if case.command == "route":
        return confirmed(case, side, call(case, side, "route"))
    if case.command != "requests":
        return findings(case.command, call(case, side, "ready" if case.command.startswith("ready_") else case.command))
    answer = call(case, side, "ready")
    found = findings("requests", answer)
    if NO_APART in case.args:  # the sound ones touch what they slide along when taken apart
        found = {one for one in found if not str(one[0]).startswith("apart:")}
    for row in answer.get("findings", ()):
        pair = re.match(r"(?:[\w.]+: )?(\S+) / (\S+): [\d.]+ mm3", row["what"])
        if row["source"] == "overlaps" and pair:  # the request `assembled:`, as it was
            found |= {("assembled:" + state, "blocked", frozenset(pair.groups()))
                      for state in row["states"] or ["closed"]}
    return found

class Pairs(unittest.TestCase):
    """One test per pair; all the answers are asked at once, a few at a time."""
    cases = ()

    @classmethod
    def setUpClass(cls):
        cls.pool = ThreadPoolExecutor(8)
        cls.folder = tempfile.TemporaryDirectory()
        cls.answers = {}
        for case in cls.cases:
            for side in ("good", "bad"):
                cls.answers[case.name, side] = cls.pool.submit(ask, case, side)

    @classmethod
    def tearDownClass(cls):
        cls.pool.shutdown(cancel_futures=True)
        cls.folder.cleanup()

    def judge(self, case):
        good = self.answers[case.name, "good"].result()
        bad = self.answers[case.name, "bad"].result()
        # Something comes off first in any product, and most cases leave a body out
        # on purpose: only the body the case names counts.
        loose = ("loose", "never_installed", "no_source", "not_held")
        good, bad = ({f for f in found if f[0] not in loose or f == case.fault}
                     for found in (good, bad))
        self.assertEqual(good - set(case.soft), set(), "a false alarm on the sound twin")
        if case.fault is None:
            self.assertEqual(bad, set(), "a documented limit has changed: see the guide")
        else:
            self.assertIn(case.fault, bad, f"the fault is not named; answered {bad or 'nothing'}")


def suite(cases):
    """The test class of these cases; a test_*.py of this folder names it Faults."""
    made = type("Faults", (Pairs,), {"cases": cases, "__module__": "tests.faults"})
    for case in cases:
        def test(self, case=case):
            self.judge(case)
        test.__doc__ = case.wrong or None
        setattr(made, f"test_{case.name}", unittest.expectedFailure(test) if case.wrong else test)
    return made
