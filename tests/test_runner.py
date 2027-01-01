"""Tests for the runner, the variants and a second project."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
import shutil
import tempfile
import time
import unittest
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from pathlib import Path
from unittest import mock

from agent3d import Instance, Operation, Scene, Screw, State, Step
from agent3d.checks import engine, runner

from agent3d.project import open_project

cassette = open_project(Path(__file__).resolve().parents[1] / "examples/cassette")
from agent3d.checks.runner import run, run_requests
from agent3d.report import diff
from agent3d.checks.variants import apply, apply_to_requests, change


class Runner(unittest.TestCase):
    def setUp(self):
        self.scene, self.states, self.requests = cassette.load()

    def answers(self, workers=1):
        return run_requests(self.scene, self.states, self.requests, workers=workers)

    def report(self):
        return run("cassette", self.scene, self.states, self.requests)

    def test_parallel_gives_the_same_answers(self):
        one = self.answers(1)
        many = self.answers(4)
        self.assertEqual(one, many)
        self.assertEqual(one["drawer+X_stop"]["result"], "blocked")
        self.assertEqual(one["drawer+X"]["result"], "clear")

    def test_one_answer_names_every_free_way_of_a_connector(self):
        record = self.answers()["drawer_any_side"]
        self.assertEqual(record["result"], "clear")
        self.assertEqual(record["free_paths"], ["draw out -X"])
        self.assertEqual([p["result"] for p in record["paths"]], ["blocked", "clear"])

    def test_the_search_stops_at_the_first_free_path(self):
        request = dict(self.requests["drawer_any_side"], every_path=False,
                       paths=self.requests["drawer_any_side"]["paths"][::-1])
        out = run_requests(self.scene, self.states, {"r": request})["r"]
        self.assertEqual([p["operation"] for p in out["paths"]], ["draw out -X"])

    def test_the_answer_repeats_the_conditions(self):
        for record in self.answers(2).values():
            with self.subTest(record=record):
                self.assertEqual(record["model"], "cassette")
                self.assertEqual(record["group"], ["body", "tab"])
                self.assertIn("operation", record)
                self.assertEqual(record["steps"], [dict(step=1, axis=record["steps"][0]["axis"],
                                                       stroke=12.0, mode="sweep")])
                self.assertEqual(record["limit_mm3"], 0.0)
                self.assertIn(record["state"], ("empty", "with_stop"))

    def test_only_the_selected_requests_are_answered(self):
        chosen = {name: self.requests[name] for name in ("drawer+X",)}
        out = run_requests(self.scene, self.states, chosen, workers=2)
        self.assertEqual(set(out), {"drawer+X"})

    def test_report_counts_the_results(self):
        self.assertEqual(self.report()["summary"], {"clear": 3, "blocked": 1})

    def test_diff_sees_a_changed_answer(self):
        before, after = self.report(), self.report()
        self.assertEqual(diff(before, after)["count"], 0)
        after["results"]["drawer+X"]["result"] = "blocked"
        changes = diff(before, after)
        self.assertEqual(changes["count"], 1)
        self.assertEqual(changes["changed"][0]["request"], "drawer+X")


class Workers(unittest.TestCase):
    """A worker that dies or hangs is reported, not waited for."""

    def run_with(self, probe, **options):
        scene = Scene(model="m", instances=(Instance("a", (0, 1, 0, 1, 0, 1), object()),
                                            Instance("b", (3, 4, 0, 1, 0, 1))))
        states = {"s": State("s", ("a", "b"))}
        request = dict(state="s", group=("a",), limit_mm3=0,
                       paths=[Operation("x", (Step("+X", 5),))])
        with mock.patch.object(engine, "_cad_probe", lambda: probe):
            return run_requests(scene, states, {"r": request}, **options)

    def test_a_killed_worker_is_reported_at_once(self):
        with self.assertRaises(BrokenProcessPool):
            self.run_with(lambda *args: os.kill(os.getpid(), 9))

    def test_the_timeout_stops_the_workers(self):
        start = time.monotonic()
        with self.assertRaisesRegex(TimeoutError, "did not finish"):
            self.run_with(lambda *args: time.sleep(60), timeout=0.5)
        self.assertLess(time.monotonic() - start, 30)


class Variants(unittest.TestCase):
    def setUp(self):
        self.scene, self.states, self.requests = cassette.load()

    def test_a_body_can_grow(self):
        changed = apply(self.scene, [dict(instance="tab", axis="+X", grow_mm=3.0)])
        tab = next(i for i in changed.instances if i.id == "tab")
        self.assertEqual(tab.bounds, (0, 4, 4, 6, 0, 4))
        self.assertEqual(len(changed.instances), len(self.scene.instances))

    def test_the_sign_of_the_growth_matters(self):
        plus = apply(self.scene, [dict(instance="tab", axis="+X", grow_mm=3.0)])
        minus = apply(self.scene, [dict(instance="tab", axis="-X", grow_mm=3.0)])
        bounds = lambda scene: next(i for i in scene.instances if i.id == "tab").bounds
        self.assertEqual(bounds(plus), (0, 4, 4, 6, 0, 4))
        self.assertEqual(bounds(minus), (-3, 1, 4, 6, 0, 4))

    def test_two_edits_of_one_body_are_rejected(self):
        with self.assertRaises(ValueError):
            apply(self.scene, [dict(instance="tab", axis="+X", grow_mm=1.0),
                               dict(instance="tab", axis="-X", grow_mm=1.0)])

    def test_an_invalid_edit_is_rejected(self):
        for edit in (dict(instance="tab", axis="Z", grow_mm=1.0),
                     dict(instance="tab", axis="+X", grow_mm="3"),
                     dict(instance="tab", axis="+Q", grow_mm=1.0)):
            with self.assertRaises(ValueError):
                apply(self.scene, [edit])

    def test_an_unknown_body_is_rejected(self):
        with self.assertRaises(ValueError):
            apply(self.scene, [dict(instance="ghost", axis="+Z", grow_mm=3.0)])

    def test_the_variant_changes_the_answer(self):
        changed = apply(self.scene, cassette.VARIANTS["longer_tab"])
        before = run("cassette", self.scene, self.states, self.requests)
        after = run("cassette", changed, self.states, self.requests)
        rows = diff(before, after)["changed"]
        self.assertIn("drawer+X_stop", [row["request"] for row in rows])

    def test_an_edit_reaches_the_scene_of_a_request(self):
        own = dict(self.requests["drawer+X"], scene=self.scene)
        edited = apply_to_requests({"r": own}, cassette.VARIANTS["longer_tab"])["r"]
        tab = next(i for i in edited["scene"].instances if i.id == "tab")
        self.assertEqual(tab.bounds, (0, 4, 4, 6, 0, 4))

    def test_an_edit_of_a_body_the_scene_of_a_request_lacks_is_skipped(self):
        part = replace(self.scene, instances=self.scene.instances[:1])
        own = dict(self.requests["drawer+X"], scene=part)
        edited = apply_to_requests({"r": own}, cassette.VARIANTS["longer_tab"])["r"]
        self.assertEqual(edited["scene"].instances, part.instances)

    def test_an_edit_either_grows_or_moves(self):
        with self.assertRaises(ValueError):
            change(self.scene.instances[1], dict(axis="+X"))


class SecondProject(unittest.TestCase):
    """The core must work for a project it has never heard of."""

    def test_the_cassette_answers_without_a_cad_kernel(self):
        scene, states, requests = cassette.load()
        out = run_requests(scene, states, requests)
        self.assertEqual(set(out), set(requests))
        witness = out["drawer+X_stop"]["witnesses"][0]
        self.assertEqual((witness["moving"], witness["obstacle"], witness["method"],
                          witness["offset_mm"], witness["overlap_mm3"], witness["step"],
                          witness["axis"], witness["path_mm"]),
                         ("tab", "stop", "box_peak", 4.0, 4.0, 1, "+X", 4.0))


class Reuse(unittest.TestCase):
    """`last`: the answers that no change touches are taken from the last report, and
    the report is the one of a full run."""

    def setUp(self):
        self.scene, self.states, self.requests = cassette.load()
        self.last = Path(tempfile.mkdtemp()) / "last.json"
        self.addCleanup(shutil.rmtree, self.last.parent, ignore_errors=True)

    def run_(self, scene, last=True):
        with mock.patch.object(runner, "run_requests", wraps=runner.run_requests) as asked:
            report = run("cassette", scene, self.states, self.requests, workers=1,
                         last=self.last if last else self.last.with_name("other.json"))
        return report, set(asked.call_args.args[2]) if asked.called else set()

    def test_nothing_changed_runs_no_request(self):
        first, _ = self.run_(self.scene)
        again, asked = self.run_(self.scene)
        self.assertEqual(asked, set())
        self.assertEqual(again, first)

    def test_a_changed_body_runs_what_it_touches_and_the_report_is_the_full_one(self):
        first, _ = self.run_(self.scene)
        body = next(part for part in self.scene.instances if part.id == "stop")
        moved = replace(self.scene, instances=tuple(
            replace(part, bounds=(*part.bounds[:5], part.bounds[5] + 1)) if part is body else part
            for part in self.scene.instances))
        reused, asked = self.run_(moved)
        full, everything = self.run_(moved, last=False)
        self.assertEqual(asked, {"drawer+X_stop", "drawer_any_side"})  # the states that install it
        self.assertEqual(everything, set(self.requests))
        self.assertEqual(reused, full)
        self.assertNotEqual(reused["geometry"], first["geometry"])

    def test_another_tool_runs_everything(self):
        self.run_(self.scene)
        with mock.patch.object(runner, "checks_hash", return_value="other"):
            _, asked = self.run_(self.scene)
        self.assertEqual(asked, set(self.requests))

    def test_a_change_that_is_no_body_asks_every_request_again(self):
        self.run_(self.scene)
        screw = Screw("s1", 3, 10, (6, 3), (0, 0, 8), "-Z", {}, "body", (6, 40), "empty")
        self.run_(replace(self.scene, screws=(screw,)))
        _, asked = self.run_(replace(self.scene, screws=(replace(screw, through={"tab": 3}),)))
        self.assertEqual(asked, set(self.requests))

    def test_a_changed_request_or_state_runs_only_its_own(self):
        self.run_(self.scene)
        self.requests = dict(self.requests, **{"drawer+X": dict(self.requests["drawer+X"], limit_mm3=1.0)})
        _, asked = self.run_(self.scene)
        self.assertEqual(asked, {"drawer+X"})
        self.states = dict(self.states, empty=replace(self.states["empty"], installed=("tab", "body")))
        _, asked = self.run_(self.scene)
        self.assertEqual(asked, {"drawer+X", "drawer-X"})

    def test_a_kept_file_that_is_no_report_is_ignored(self):
        for text in ("[1]", "{}", "not json"):
            self.last.write_text(text)
            _, asked = self.run_(self.scene)
            self.assertEqual(asked, set(self.requests), text)


if __name__ == "__main__":
    unittest.main()
