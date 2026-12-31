"""The keys of what is kept: they change only with the code that computes the answer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent3d import cad, part_key


class ChecksHash(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.copy = self.folder / "agent3d"
        shutil.copytree(part_key._TOOL, self.copy, ignore=shutil.ignore_patterns("__pycache__"))
        self.addCleanup(part_key.checks_hash.cache_clear)

    def hash(self):
        part_key.checks_hash.cache_clear()
        with mock.patch.object(part_key, "_TOOL", self.copy):
            return part_key.checks_hash()

    def touch(self, name):
        with (self.copy / name).open("a") as file:
            file.write("\n# changed\n")

    def test_what_the_checks_do_not_import_is_not_in_it(self):
        before = self.hash()
        for name in ("commands/ready.py", "cli.py", "visual/findings.py", "guide/ready.md"):
            self.touch(name)
        self.assertEqual(self.hash(), before)

    def test_what_the_checks_import_is_in_it(self):
        before = self.hash()
        for name in ("checks/engine.py", "scene.py", "cad.py", "checks/memo.py"):
            self.touch(name)
            self.assertNotEqual(self.hash(), before, name)
            before = self.hash()


class PartKey(unittest.TestCase):
    def test_a_part_that_calls_the_tool_has_a_key_that_ignores_the_rest_of_it(self):
        def part():
            return cad.solid("a", cad.box(0, 1, 0, 1, 0, 1))
        self.assertEqual(part_key.part_key(part), part_key.part_key(part))
        with mock.patch.object(part_key, "tool_hash", return_value="another tool"):
            self.assertEqual(part_key.part_key(part), part_key.part_key(part))

    def test_a_changed_function_of_the_tool_changes_the_key(self):
        def part():
            return cad.solid("a", cad.box(0, 1, 0, 1, 0, 1))
        before = part_key.part_key(part)
        with mock.patch.object(cad, "solid", lambda id, shape, body=None: (id, shape, 1)):
            self.assertNotEqual(part_key.part_key(part), before)
