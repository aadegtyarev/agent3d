"""The whole project at once, and after an edit only the pairs that changed."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from agent3d.scene import Body, Instance, Joint, Load, Scene, State

from agent3d import cli
from agent3d.answer import Refusal
from agent3d.strength import core, fields, runner

REPOSITORY = Path(__file__).resolve().parents[1]
PETG = Body(material="petg")
SPOT = ((10.0, 5.0, 5.0), 4.0)
ALL = ["one/a", "one/b", "one/gate", "two/a"]


def scene(**edits):
    """Body a with a stop against the block, in two cases; body b in one; the
    gate, a solid, in the first."""
    a = Instance("a", (0, 10, 0, 10, 0, 10), body=PETG)
    b = Instance("b", (20, 30, 0, 10, 0, 10), body=PETG)
    block = Instance("block", (12, 14, 0, 10, 0, 10), body=PETG)
    gate = Instance("gate", (40, 50, 0, 10, 0, 10), shape=object(), geometry="v1",
                    body=PETG)
    load = Load(case="one", on="a", at=SPOT, force_n=(1.0, 0.0, 0.0))
    base = Scene(
        model="m", instances=(a, b, block, gate),
        joints=(Joint(a="a", b="block", at=SPOT),
                Joint(a="a", b="block", kind="stop", at=SPOT, gap_mm=2.0),
                Joint(a="b", kind="support", at=SPOT),
                Joint(a="gate", kind="support", at=SPOT)),
        loads=(load, replace(load, case="two"), replace(load, on="b"),
               replace(load, on="gate")),
        limits={"one": (12.0, ("a", "b", "gate")), "two": (12.0, ("a",))})
    return replace(base, **edits)


def changed_body(key, **edits):
    return scene(instances=tuple(replace(one, **edits) if one.id == key else one
                                 for one in scene().instances))


def changed_load(**edits):
    first, *others = scene().loads
    return scene(loads=(replace(first, **edits), *others))


def changed_joint(index, **edits):
    joints = list(scene().joints)
    joints[index] = replace(joints[index], **edits)
    return scene(joints=tuple(joints))


def no_computing():
    """The calculation process replaced: only what gets computed matters."""
    return mock.patch.object(core, "compute", side_effect=found)


def found(job):
    """What the calculation answers, with nothing computed."""
    nothing = [0.0, 0.0, 0.0]
    return dict(free=[], turns={}, setting=0, straight=False, by_chance=False, results={body: dict(
        max_principal_mpa=1.0, at=nothing, nominal_mpa=1.0, nominal_margin_mm=1.0, beside_mpa=None,
        smooth_share=1.0, joints={index: (nothing, nothing, True, (1.0, 0.0, 0.0), None)
                for index, joint in enumerate(job["joints"]) if body in (joint.a, joint.b)})
        for body, part in job["bodies"].items() if not part["fixed"]})


class ChangedQuestionTest(unittest.TestCase):

    def computed(self, edited, **options):
        """The pairs computed again for an edited scene."""
        with no_computing():
            base = runner.run(scene())
            report = runner.run(edited, base=base, **options)
        return sorted(set(report["results"]) - set(report["carried_over"]))

    def test_a_full_run_reports_every_pair(self):
        unloaded = scene(limits={"one": (12.0, ("a", "b", "gate")),
                                 "two": (12.0, ("a", "b"))})
        with no_computing():
            report = runner.run(unloaded)
        self.assertEqual(sorted(report["results"]), sorted([*ALL, "two/b"]))
        self.assertEqual(report["summary"], {"within_limit": 4, "unknown": 1})
        self.assertIn("no load", report["results"]["two/b"]["reason"])

    def test_the_gap_of_a_stop_is_measured_from_either_of_its_bodies(self):
        turned = changed_joint(1, a="block", b="a")
        with no_computing():
            gaps = [runner.run(one)["results"]["one/a"]["joints"][1]["gap"]
                    for one in (scene(), turned)]
        self.assertEqual((gaps[0]["measured_gap_mm"], gaps[0]["status"]), (2.0, "match"))
        self.assertEqual(gaps[1], gaps[0])

    def test_a_second_run_computes_nothing(self):
        with no_computing() as stress:
            base = json.loads(json.dumps(runner.run(scene())))
            stress.reset_mock()
            report = runner.run(scene(), base=base)
        stress.assert_not_called()
        self.assertEqual(report["carried_over"], ALL)
        self.assertEqual(report["results"], base["results"])

    def test_each_part_of_the_question_computes_exactly_its_pairs(self):
        of_a = ["one/a", "two/a"]
        table = {
            "the box of the body": (changed_body("a", bounds=(0, 10, 0, 10, 0, 9)), of_a),
            "the version of a solid": (changed_body("gate", geometry="v2"), ["one/gate"]),
            "the bounds of a solid": (changed_body("gate", bounds=(40, 51, 0, 10, 0, 10)),
                                      ["one/gate"]),
            "a solid without a version": (changed_body("gate", geometry=None), ["one/gate"]),
            "the body of the stop": (changed_body("block", bounds=(13, 14, 0, 10, 0, 10)), of_a),
            "the force": (changed_load(force_n=(2.0, 0.0, 0.0)), ["one/a"]),
            "the spot": (changed_load(at=((10.0, 5.0, 5.0), 3.0)), ["one/a"]),
            "the moment": (changed_load(moment_n_mm=(0.0, 1.0, 0.0)), ["one/a"]),
            "the window": (changed_load(window={"r_mm": (0, 1)}), ["one/a"]),
            "the source": (changed_load(source="run 2"), ["one/a"]),
            "a joint": (changed_joint(2, at=((20.0, 5.0, 5.0), 4.0)), ["one/b"]),
            "the declared gap": (changed_joint(1, gap_mm=1.0), of_a),
            "the limit": (scene(limits={**scene().limits, "two": (11.0, ("a",))}), ["two/a"]),
            "the elasticity": (changed_body("b", body=Body(material_data={
                "force": {"youngs_mpa": 1000, "poisson": 0.3}})), ["one/b"]),
            "nothing of a pair": (changed_body("block", body=Body(material="pla")), []),
        }
        for what, (edited, expected) in table.items():
            with self.subTest(what):
                self.assertEqual(self.computed(edited), expected)

    def test_the_mesh_the_tool_and_the_libraries_compute_everything(self):
        self.assertEqual(self.computed(scene(), size_mm=3.0), ALL)
        with no_computing():
            base = runner.run(scene())
            with mock.patch.object(runner, "tool_hash", return_value="other"):
                self.assertEqual(runner.run(scene(), base=base)["carried_over"], [])
            for package in runner.SOLVING:
                with self.subTest(package), mock.patch.object(
                        runner.metadata, "version",
                        lambda name, changed=package: "0" if name == changed else "1"):
                    self.assertEqual(runner.run(scene(), base=base)["carried_over"], [])
            del base["fingerprints"]
            self.assertEqual(runner.run(scene(), base=base)["carried_over"], [])

    def test_a_report_of_another_model_is_refused(self):
        with no_computing():
            base = runner.run(scene())
            with self.assertRaisesRegex(ValueError, "is of the model"):
                runner.run(scene(model="other"), base=base)

    def test_a_wrong_pair_does_not_lose_the_others(self):
        first = scene().loads[0]
        twice = scene(loads=(first, *scene().loads))
        nowhere = scene(joints=(*scene().joints[:2],
                                Joint(a="b", kind="support", at=((99.0, 0.0, 0.0), 1.0)),
                                scene().joints[3]))

        def solve(job):
            if job["joints"][0].at[0][0] == 99.0:
                raise ValueError("the support holds no face")
            return found(job)

        for edited, name, reason in ((twice, "one/a", "2 loads"),
                                     (nowhere, "one/b", "holds no face")):
            with self.subTest(reason), no_computing() as solver, \
                    contextlib.redirect_stderr(io.StringIO()):
                solver.side_effect = solve
                report = runner.run(edited)
                again = runner.run(edited, base=report)
            self.assertEqual(report["summary"], {"within_limit": 3, "unknown": 1})
            self.assertIn(reason, report["results"][name]["reason"])
            # the failed pair is asked again, the others are carried over
            self.assertEqual(again["carried_over"], [one for one in ALL if one != name])


class NotJudgedTest(unittest.TestCase):
    def test_a_joined_body_that_no_limit_names_is_named(self):
        parts = tuple(Instance(key, (x, x + 10, 0, 10, 0, 10), body=PETG)
                      for x, key in ((0, "a"), (10, "b")))
        base = Scene(model="m", instances=parts,
                     joints=(Joint(a="a", kind="support", at=SPOT), Joint(a="a", b="b", at=SPOT)),
                     loads=(Load(case="one", on="a", at=SPOT, force_n=(1.0, 0.0, 0.0)),),
                     limits={"one": (12.0, ("a",))})
        self.assertEqual(core.unjudged(base), {"one": ["b"]})
        named = replace(base, limits={"one": (12.0, ("a", "b"))})
        self.assertEqual(core.unjudged(named), {})
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "model3d.py").write_text(
                "from agent3d import *\n"
                f"def load():\n    return {base!r}, {{}}, {{}}\n")
            out = io.StringIO()
            with no_computing(), contextlib.redirect_stdout(out):
                code = cli.main(["strength", "--project", temp,
                                 "--report", str(Path(temp) / "r.json")])
            report = json.loads((Path(temp) / "r.json").read_text())
        answer = json.loads(out.getvalue())
        listed = [{"case": "one", "bodies": ["b"]}]
        self.assertEqual((code, answer["not_judged"], report["not_judged"]), (0, listed, listed))


class WholeProjectCommandTest(unittest.TestCase):
    """The command on examples/beam, computed for real."""

    def run_all(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["strength", "--project", str(REPOSITORY / "examples/beam"), "--mesh-mm", "6", *args])
        return code, json.loads(out.getvalue())

    def test_the_beam_is_checked_whole_and_then_carried_over(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "strength.json")
            code, first = self.run_all("--report", path)
            report = json.loads(Path(path).read_text(encoding="utf-8"))
            with mock.patch.object(core, "compute") as stress:
                again, second = self.run_all("--since", path)
        stress.assert_not_called()
        self.assertEqual((code, again), (0, 0))
        self.assertEqual(first["results"],
                         {"pull/beam": "within_limit", "steady/beam": "exceeded"})
        self.assertEqual([row["pair"] for row in first["problems"]], ["steady/beam"])
        self.assertNotIn("details", first)
        self.assertEqual(sorted(report["results"]), ["pull/beam", "steady/beam"])
        self.assertEqual((second["checked"], second["carried_over"],
                          second["changes"]["count"]), (0, 2, 0))
        code, one = self.run_all("--case", "pull", "--body", "beam")
        self.assertEqual((code, list(one["details"]), one["problems"]),
                         (0, ["pull/beam"], []))
        code, some = self.run_all("--case", "st*")
        self.assertEqual((list(some["results"]), list(some["details"])),
                         (["steady/beam"], ["steady/beam"]))
        self.assertEqual(self.run_all("--body", "ghost")[0], 1)
        self.assertEqual(second["results"], first["results"])


class TheStateOfACase(unittest.TestCase):
    """Only the bodies installed in the state of the case are computed."""

    def stand_in(self):
        """The beam, held by a support and loaded, and a pad stopped by it that
        nothing loads or holds."""
        beam = Instance("beam", (0, 100, 0, 10, 0, 10), body=PETG)
        pad = Instance("pad", (0, 100, 10, 12, 0, 10), body=PETG)
        load = Load(case="push", on="beam", at=SPOT, force_n=(0, 0, -1.0), state="s")
        return Scene(model="m", instances=(beam, pad), loads=(load,),
                     limits={"push": (12.0, ("beam",))},
                     joints=(Joint(a="beam", kind="support", at=SPOT),
                             Joint(a="pad", b="beam", kind="stop")))

    def test_a_body_that_is_not_installed_is_left_out_with_its_joints(self):
        scene = self.stand_in()
        there = core.in_case(scene, {"s": State("s", installed=("beam",))}, "push")
        self.assertEqual([one.id for one in there.instances], ["beam"])
        self.assertEqual([joint.a for joint in there.joints], ["beam"])
        self.assertEqual(core.together(there, "beam"), ["beam"])
        self.assertIs(core.in_case(scene, {}, "push"), scene)
        self.assertIs(core.in_case(scene, {"s": State("s")}, "other"), scene)

    def test_the_pairs_and_the_judged_are_those_of_the_state(self):
        scene, states = self.stand_in(), {"s": State("s", installed=("beam",))}
        self.assertEqual(list(runner.pairs(scene, states)), ["push/beam"])
        self.assertEqual(core.unjudged(scene, states), {})
        self.assertEqual(core.unjudged(scene), {"push": ["pad"]})
        named = replace(scene, limits={"push": (12.0, ("beam", "pad"))})
        with self.assertRaisesRegex(Refusal, "not installed in the state"):
            core.check(core.in_case(named, states, "push"), "push", "pad")
        both = {"s": State("s", installed=("beam", "pad"))}
        self.assertEqual(core.unjudged(scene, both), {"push": ["pad"]})

    def test_the_fingerprint_of_a_field_is_what_the_readers_ask_again(self):
        scene, states = self.stand_in(), {"s": State("s", installed=("beam",))}
        asked = runner.fingerprint(scene, states, "push", "beam", runner.computed_with(4.0))
        record = dict(case="push", body="beam", mesh_mm=4.0)
        self.assertEqual(fields.asked_now(scene, states, record), asked)
        self.assertTrue(fields.answers(scene, states, record, asked))
        self.assertNotEqual(runner.fingerprint(scene, {}, "push", "beam",
                                               runner.computed_with(4.0)), asked)

    def test_a_body_nothing_presses_is_named_not_left_to_fail_to_converge(self):
        scene = self.stand_in()
        answer = core.check(scene, "push", "beam")
        self.assertEqual(answer["status"], core.UNKNOWN)
        self.assertIn("'pad' is neither fixed nor loaded", answer["reason"])
        loads = scene.loads
        self.assertTrue(core._floating(scene, "pad", loads))
        self.assertFalse(core._floating(scene, "pad", (replace(loads[0], on="pad"),)))
        self.assertFalse(core._floating(scene, "beam", loads))
        both = replace(scene, joints=(*scene.joints, Joint(a="pad", kind="stop")))
        self.assertFalse(core._floating(both, "pad", loads))


if __name__ == "__main__":
    unittest.main()
