"""`agent3d challenge` must notice a main method that is wrong, and nothing else."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent3d import Operation, Scene, State, Step

try:
    from agent3d import cad
    from agent3d import cli
    from agent3d.checks import challenge, engine, probe
except ImportError:
    cad = None


def setUpModule():
    if cad is None:
        raise unittest.SkipTest("the cad extra (build123d) is not installed")


def project(rib_from_y):
    """A round pin leaves along +X past a rib; the pin reaches y = 5."""
    pin = cad.cylinder(10, 0, 10)
    rib = cad.box(20, 22, rib_from_y, 12, 0, 10)
    scene = Scene("pin", (cad.solid("pin", pin), cad.solid("rib", rib)))
    states = {"open": State("open", ("pin", "rib"))}
    out = Operation("out", (Step("+X", 40.0),))
    return scene, states, {"pin": dict(state="open", group=("pin",), limit_mm3=0.0, paths=[out])}


def nothing(*_):
    """A triangle probe that never finds anything."""
    return dict(reason="no_overlap", gap_mm=100.0)


class Challenge(unittest.TestCase):
    def test_a_correct_answer_is_confirmed(self):
        out = challenge.challenge(*project(rib_from_y=5.5))
        self.assertEqual((out["disagreements"], out["missed_faults"], out["not_verified"]),
                         ([], [], []))
        self.assertEqual(out["challenged"]["pin"]["faults"], 1)

    def test_an_overlap_the_main_method_misses_is_a_disagreement(self):
        with patch.object(probe, "probe", nothing):
            out = challenge.challenge(*project(rib_from_y=4))
        self.assertEqual(out["challenged"]["pin"]["result"], "clear")
        found, = out["disagreements"]
        self.assertEqual((found["moving"], found["obstacle"]), ("pin", "rib"))

    def test_a_planted_fault_the_main_method_misses_is_listed(self):
        with patch.object(probe, "probe", nothing):
            out = challenge.challenge(*project(rib_from_y=5.5))
        missed, = out["missed_faults"]
        self.assertEqual((missed["obstacle"], missed["answered"]), ("rib", "clear"))
        self.assertAlmostEqual(missed["move_mm"][1], -1.0, places=2)

    def test_a_mistake_of_the_check_in_its_own_obstacles_or_steps_is_seen(self):
        scene, states, requests = project(rib_from_y=4)
        with patch.object(engine, "_bodies", lambda *a: ([scene.instances[0]], [])):
            out = challenge.challenge(scene, states, requests)
        self.assertEqual(len(out["disagreements"]), 1)
        rib = cad.solid("rib", cad.box(20, 22, 4, 12, 30, 40))
        scene = Scene("pin", (scene.instances[0], rib))
        way = Operation("up, then out", (Step("+Z", 30.0), Step("+X", 40.0)))
        requests["pin"]["paths"] = [way]
        first = engine._sweeps
        with patch.object(engine, "_sweeps", lambda operation: [next(first(operation))]):
            out = challenge.challenge(scene, states, requests)
        self.assertEqual([found["step"] for found in out["disagreements"]], [2])

    def test_a_pair_missed_beside_a_seen_one_is_a_missed_fault(self):
        scene, states, requests = project(rib_from_y=5.5)
        second = cad.cylinder(10, 0, 10).moved(cad.cad.Location((-11, -0.1, 0)))
        scene = Scene("pin", (*scene.instances, cad.solid("second", second)))
        states["open"] = State("open", ("pin", "rib", "second"))
        requests["pin"]["group"] = ("pin", "second")
        real = probe.probe

        def blind(moving, *rest):
            return nothing() if moving.id == "pin" else real(moving, *rest)

        with patch.object(probe, "probe", blind):
            out = challenge.challenge(scene, states, requests)
        missed, = out["missed_faults"]
        self.assertEqual((missed["moving"], missed["answered"]), ("pin", "blocked"))

    def test_an_empty_challenge_is_not_a_success(self):
        checks = (
            "from agent3d import *\n"
            "def load():\n"
            "    ins = (Instance('a', (0, 5, 0, 5, 0, 5)), Instance('b', (0, 5, 0, 5, 50, 55)))\n"
            "    way = Operation('out', (Step('+X', 9),))\n"
            "    return Scene('m', ins), {'s': State('s', ('a', 'b'))}, {\n"
            "        'a': dict(state='s', group=('a',), limit_mm3=0, paths=[way])}\n")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(checks, encoding="utf-8")
            with redirect_stdout(io.StringIO()) as answer:
                self.assertEqual(cli.main(["challenge", "--project", folder]), 3)
        out = json.loads(answer.getvalue())
        self.assertEqual((out["summary"]["challenged"], sorted(out["not_challenged"])),
                         (0, ["a", "assembled:s"]))

    def test_an_overlap_at_rest_is_found_by_the_solids_alone(self):
        scene, states, _ = project(rib_from_y=4)
        scene = Scene("pin", (scene.instances[0], cad.solid("rib", cad.box(3, 9, 0, 9, 0, 9))))
        with patch("agent3d.checks.engine._overlap", return_value=None):
            out = challenge.challenge(scene, states, {"assembled:open": {"state": "open"}})
        self.assertEqual(len(out["disagreements"]), 1)

    def test_what_no_answer_covers_is_named(self):
        scene, states, requests = project(rib_from_y=5.5)
        states["open"] = State("open", ("pin", "rib"), mated={("pin", "rib"): "pressed in"})
        states["bare"] = State("bare", ("pin",), absent={"rib": "off"},
                               excluded={"pin": "a wire"})
        out = challenge.not_checked(scene, states, requests)
        self.assertEqual(out["never_moved"], ["rib"])
        self.assertEqual(out["mated"], [dict(bodies=["pin", "rib"], why="pressed in",
                                             states=["open"])])
        self.assertEqual(out["excluded"], [dict(body="pin", why="a wire", states=["bare"])])

    def test_a_failure_of_the_kernel_is_not_agreement(self):
        checks = (
            "from agent3d import *\n"
            "from agent3d import cad\n"
            "def load():\n"
            "    ins = (cad.solid('a', cad.box(0, 5, 0, 5, 0, 5)),\n"
            "           cad.solid('b', cad.box(0, 5, 0, 5, 5.5, 9)))\n"
            "    up = Operation('up', (Step('-Z', 9),))\n"
            "    return Scene('m', ins), {'s': State('s', ('a', 'b'))}, {\n"
            "        'a': dict(state='s', group=('a',), limit_mm3=0, paths=[up])}\n")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(checks, encoding="utf-8")
            args = ["challenge", "--project", folder, "--request", "a"]
            with redirect_stdout(io.StringIO()) as plain:
                self.assertEqual(cli.main(args), 0, plain.getvalue())
            with patch.object(challenge, "_common", side_effect=RuntimeError("broken")), \
                    redirect_stdout(io.StringIO()) as broken:
                self.assertEqual(cli.main(args), 3, broken.getvalue())
        out = json.loads(broken.getvalue())
        self.assertEqual(out["details"]["not_verified"][0]["detail"], "broken")
        self.assertEqual(out["details"]["disagreements"], [])
        self.assertEqual({row["result"] for row in out["problems"]}, {"not_verified"})
