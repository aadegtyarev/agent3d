"""Which checks a change of the geometry touches."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from model_assembly_checker.assembly.incremental import changed, dependencies, select, versions
from model_assembly_checker.operation import Operation, Step
from model_assembly_checker.scene import Body, Instance, Scene, State


def _record(group=(), witnesses=(), risks=(), unresolved=(), threaded=(), **more):
    return dict(group=list(group), witnesses=list(witnesses), risks=list(risks),
                unresolved=list(unresolved), threaded=list(threaded), **more)


class DependenciesTest(unittest.TestCase):
    def test_the_group_always_counts(self):
        self.assertEqual(dependencies(_record(group=("X2",))), {"X2"})

    def test_the_evidence_names_the_bodies(self):
        record = _record(witnesses=[dict(moving="X2", obstacle="box")],
                         risks=[dict(moving="X2", obstacle="deck")],
                         unresolved=[dict(moving="B1", obstacle="shelf")],
                         threaded=[dict(moving="X1", obstacle="box")])
        self.assertEqual(dependencies(record), {"B1", "X1", "X2", "box", "deck", "shelf"})

    def test_the_evidence_of_every_path_counts(self):
        record = _record(group=("X2",), paths=[
            _record(witnesses=[dict(moving="X2", obstacle="box")]),
            _record(risks=[dict(moving="X2", obstacle="deck")])])
        self.assertEqual(dependencies(record), {"X2", "box", "deck"})

    def test_a_record_without_evidence_depends_on_nothing(self):
        self.assertEqual(dependencies({}), set())


def _body(key, bounds, **body):
    return Instance(key, bounds, body=Body(**body) if body else None)


class VersionsTest(unittest.TestCase):
    def version(self, part):
        return versions(Scene(model="m", instances=(part,)))[part.id]

    def test_the_bounds_and_the_making_of_a_body_are_its_version(self):
        base = _body("a", (0, 1, 0, 1, 0, 1), material="petg")
        for other in (_body("a", (0, 2, 0, 1, 0, 1), material="petg"),
                      _body("a", (0, 1, 0, 1, 0, 1), material="tpu"),
                      _body("a", (0, 1, 0, 1, 0, 1), material="petg", tol_mm=0.5)):
            self.assertNotEqual(self.version(base), self.version(other))

    def test_a_solid_without_a_version_always_counts_as_changed(self):
        solid = Instance("a", (0, 1, 0, 1, 0, 1), object())
        self.assertIsNone(self.version(solid))
        self.assertEqual(changed({"a": None}, {"a": None}), {"a"})

    def test_a_changed_body_is_named(self):
        previous = {"box": "aaa", "deck": "bbb"}
        current = {"box": "aaa", "deck": "ccc"}
        self.assertEqual(changed(previous, current), {"deck"})

    def test_a_new_body_counts_as_changed(self):
        self.assertEqual(changed({"box": "aaa"}, {"box": "aaa", "deck": "bbb"}), {"deck"})

    def test_a_missing_body_counts_as_changed(self):
        self.assertEqual(changed({"box": "aaa", "deck": "bbb"}, {"box": "aaa"}), {"deck"})


class SelectTest(unittest.TestCase):
    STATES = {"s": State("s", installed=("mover", "other", "far"))}
    REQUESTS = {"move": dict(state="s", group=("mover",), limit_mm3=0,
                             paths=[Operation("right", (Step("+X", 10),))])}

    def select(self, touched, far=(50, 51, 0, 1, 0, 1), results=None):
        scene = Scene(model="m", instances=(
            _body("mover", (0, 1, 0, 1, 0, 1)), _body("other", (5, 6, 0, 1, 0, 1)),
            _body("far", far)))
        if results is None:
            results = {"move": _record(group=("mover",), witnesses=[
                dict(moving="mover", obstacle="other")])}
        return select(results, touched, scene, self.STATES, self.REQUESTS)

    def test_a_check_that_depends_on_a_changed_body_is_run(self):
        self.assertEqual(self.select({"other"}), ["move"])

    def test_a_check_that_does_not_depend_on_it_is_left_alone(self):
        self.assertEqual(self.select({"far"}), [])

    def test_a_changed_body_that_came_close_is_seen(self):
        # The old answer never named it: it was free then, and it is not now.
        self.assertEqual(self.select({"far"}, far=(8, 9, 0, 1, 0, 1)), ["move"])

    def test_a_new_check_is_always_run(self):
        self.assertEqual(self.select(set(), results={}), ["move"])


if __name__ == "__main__":
    unittest.main()
