"""Deliberately broken products: each must be named, and its sound twin passed.

A new command or a changed rule comes with its pair (AGENTS.md). The cases are
in fault_*.py, their form in fault_base.py; `agent3d` is run as a project runs
it, on tests/faults/model3d.py.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FOLDER = Path(__file__).parent
sys.path.insert(0, str(FOLDER))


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
    if command == "check":
        if "results" not in answer:  # the project is refused as it is read
            return {("refused", answer["reason"])}
        return ({(r["request"], r["result"], frozenset(r.get("bodies", ()))) for r in problems}
                | {("never_installed", body) for body in answer.get("never_installed", ())}
                | {("no_source", body) for body in answer.get("no_source", ())}
                | {("not_held", body) for row in answer.get("not_held", ())
                   for body in row["bodies"]}
                | {("declared", body) for row in answer.get("declared_overlaps", ())
                   if "ask" in row for body in row["bodies"]})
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
                | {(r["pair"], "floating") for r in problems if "neither fixed" in (r["reason"] or "")})
    if command == "printing":
        return {(r["body"], r["kind"]) for r in problems if r["kind"] != "small_overhangs"}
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
    """What `route` answers: no way, or what `check` then holds against the
    model with the proposed wire and holes in it."""
    if answer["result"] == "none":
        return {("no_way",)}
    with tempfile.TemporaryDirectory() as folder:
        cuts = [(hole["body"], hole["cut"]) for hole in answer["holes"]]
        Path(folder, "model3d.py").write_text(ROUTED.format(
            folder=str(FOLDER), model=f"{case.name}.{side}", cuts=cuts, wire=answer["wire"]))
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", "check", "--project", folder,
                              "--json", "--workers", "1"], capture_output=True, text=True,
                             timeout=300)
    found = json.loads(run.stdout)
    assert [row["result"] for row in found["wires"]] == ["clear"], found["wires"]
    return {("check", row["request"]) for row in found.get("problems", [])
            if "lead" in row.get("bodies", ())}


def ask(case, side, *more):
    command = [sys.executable, "-c", "from agent3d.cli import main; raise SystemExit(main())", case.command,
               "--project", str(FOLDER), "--model", f"{case.name}.{side}", "--json", *case.args,
               *more]
    if case.command in ("check", "disassemble", "picture", "strength"):
        command += ["--workers", "1"]
    with tempfile.TemporaryDirectory() as drawn:  # where picture writes
        if case.command == "picture":  # it asks what the last full check said
            subprocess.run([*command[:3], "check", "--project", str(FOLDER), "--model",
                            f"{case.name}.{side}", "--workers", "1"], capture_output=True,
                           timeout=300, env={**os.environ, "OMP_NUM_THREADS": "1"})
            command += ["--out", os.path.join(drawn, "a.pdf")]
        run = subprocess.run(command, capture_output=True, text=True, timeout=300,
                             env={**os.environ, "OMP_NUM_THREADS": "1"})
    if run.returncode and (case.command, run.returncode) not in (
            ("picture", 2), ("check", 2), ("ready", 3), ("run", 3)):
        raise AssertionError(f"exit {run.returncode}: {run.stdout[-2000:]}{run.stderr[-2000:]}")
    if case.command == "route":
        return confirmed(case, side, json.loads(run.stdout))
    return findings(case.command, json.loads(run.stdout))


class Pairs(unittest.TestCase):
    """One test per pair; all the answers are asked at once, a few at a time."""
    cases = ()

    @classmethod
    def setUpClass(cls):
        cls.pool = ThreadPoolExecutor(8)
        cls.folder = tempfile.TemporaryDirectory()
        cls.answers, cls.since = {}, {}
        for case in cls.cases:
            report = str(Path(cls.folder.name) / f"{case.name}.json")
            keep = ("--report", report) if case.command == "check" else ()
            cls.answers[case.name, "good"] = cls.pool.submit(ask, case, "good", *keep)
            cls.answers[case.name, "bad"] = cls.pool.submit(ask, case, "bad")
            if case.command == "check":
                cls.since[case.name] = cls.pool.submit(cls.ask_since, case, report)

    @classmethod
    def ask_since(cls, case, report):
        """The broken one by `--since` the sound one: nothing stale may stay."""
        cls.answers[case.name, "good"].result()  # submitted earlier: no deadlock
        return ask(case, "bad", "--since", report)

    @classmethod
    def tearDownClass(cls):
        cls.pool.shutdown(cancel_futures=True)
        cls.folder.cleanup()

    def judge(self, case):
        if case.command == "check":
            self.assertEqual(self.since[case.name].result(), self.answers[case.name, "bad"].result(),
                             "--since answers otherwise than a full run")
        good = self.answers[case.name, "good"].result()
        bad = self.answers[case.name, "bad"].result()
        # Something comes off first in any product, and most cases leave a body out
        # on purpose: only the body the case names counts.
        loose = ("loose", "never_installed", "no_source", "not_held")
        good, bad = ({f for f in found if f[0] not in loose or f == case.fault}
                     for found in (good, bad))
        self.assertEqual(good, set(), "a false alarm on the sound twin")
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
