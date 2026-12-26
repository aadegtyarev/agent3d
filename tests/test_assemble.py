"""Another build of the model: the project assembles it, the core asks."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from pathlib import Path

from model_assembly_checker.assembly.incremental import versions
from model_assembly_checker.project import open_project

cassette = open_project(Path(__file__).resolve().parents[1] / "examples/cassette")


class AssembleTest(unittest.TestCase):
    def test_the_base_build_is_the_default(self):
        scene, _, _ = cassette.assemble()
        tab = next(i for i in scene.instances if i.id == "tab")
        self.assertEqual(tab.bounds, (0, 1, 4, 6, 0, 4))

    def test_a_parameter_changes_the_model(self):
        scene, _, _ = cassette.assemble({"tab_mm": 8})
        tab = next(i for i in scene.instances if i.id == "tab")
        self.assertEqual(tab.bounds, (0, 1, 4, 12, 0, 4))

    def test_the_version_of_the_geometry_follows_the_parameter(self):
        one, _, _ = cassette.assemble({"tab_mm": 2})
        two, _, _ = cassette.assemble({"tab_mm": 8})
        self.assertNotEqual(versions(one)["tab"], versions(two)["tab"])

    def test_an_unknown_parameter_is_refused(self):
        with self.assertRaises(ValueError):
            cassette.assemble({"nope": 1})

    def test_the_requests_are_the_same(self):
        _, _, first = cassette.assemble()
        _, _, second = cassette.assemble({"tab_mm": 8})
        self.assertEqual(sorted(first), sorted(second))

    def test_the_parameters_are_declared(self):
        self.assertIn("tab_mm", cassette.PARAMETERS)


if __name__ == "__main__":
    unittest.main()
