"""The keys of what is kept: they change only with the code that computes the answer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
import shutil
import sys
import types
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent3d import cad
from agent3d import part_key


class CodeHash(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.copy = self.folder / "agent3d"
        shutil.copytree(part_key._TOOL, self.copy, ignore=shutil.ignore_patterns("__pycache__"))
        self.addCleanup(self.forget)

    def forget(self):
        part_key._module.cache_clear()
        part_key._code_hash.cache_clear()

    def hash(self, *roots):
        self.forget()
        with mock.patch.object(part_key, "_TOOL", self.copy):
            return part_key._code_hash(roots or ("agent3d.checks",)), part_key.checks_hash()

    def touch(self, name):
        with (self.copy / name).open("a") as file:
            file.write("\n# changed\n")

    def test_what_the_code_does_not_import_is_not_in_it(self):
        before = self.hash("agent3d.build", "agent3d.cad")
        for name in ("commands/ready.py", "cli.py", "visual/findings.py", "guide/ready.md"):
            self.touch(name)
        self.assertEqual(self.hash("agent3d.build", "agent3d.cad"), before)

    def test_what_the_checks_import_is_in_their_hash(self):
        before = self.hash()
        for name in ("checks/engine.py", "scene.py", "cad.py", "checks/memo.py"):
            self.touch(name)
            self.assertNotEqual(self.hash(), before, name)
            before = self.hash()

    def test_a_part_reaches_the_cad_module_and_build(self):
        before = self.hash("agent3d.build", "agent3d.cad")
        for name in ("cad.py", "build.py"):
            self.touch(name)
            self.assertNotEqual(self.hash("agent3d.build", "agent3d.cad"), before, name)
            before = self.hash("agent3d.build", "agent3d.cad")


class PartKey(unittest.TestCase):
    def roots_of(self, part):
        with mock.patch.object(part_key, "_code_hash", wraps=part_key._code_hash) as hashed:
            part_key.part_key(part)
        return hashed.call_args.args[0]

    def test_a_plain_part_has_the_cad_module_in_its_key(self):
        def part():
            return cad.box(0, 1, 0, 1, 0, 1)
        self.assertLessEqual({"agent3d.build", "agent3d.cad"}, set(self.roots_of(part)))

    def test_a_part_that_calls_the_tool_keeps_its_key_after_shapes_are_measured(self):
        def part():
            return cad.solid("a", cad.box(0, 1, 0, 1, 0, 1))
        before = part_key.part_key(part)
        cad.version_of(cad.box(0, 2, 0, 2, 0, 2))
        cad.bounds_of(part().shape)
        self.assertEqual(part_key.part_key(part), before)

    def test_a_function_that_reads_a_file_is_refused(self):
        from agent3d import kicad
        import functools
        part = functools.partial(kicad.read_board, "main", "board.kicad_pcb")
        with self.assertRaises(part_key.Unfollowable):
            part_key.part_key(part)


def _asks_for_load(pair):
    return pair.params.get("load")


def _looks_up(thing):
    return getattr(thing, "x")


class Plugin(unittest.TestCase):
    def test_a_word_in_a_text_is_no_use_of_it_and_a_use_is(self):
        self.assertTrue(part_key.part_key(_asks_for_load, modules=False))
        self.assertTrue(part_key.part_key(_asks_for_load))
        with self.assertRaises(part_key.Unfollowable):
            part_key.part_key(_looks_up, modules=False)

    def test_a_name_of_another_module_of_the_project_means_nothing_to_a_plugin(self):
        ours = types.ModuleType("a_project_module")
        ours.__file__ = str(Path(tempfile.gettempdir()) / "a_project_module.py")
        ours.params = lambda: os.environ  # a global that only happens to be called like an attribute of the plugin
        with mock.patch.dict(sys.modules, {"a_project_module": ours}):
            self.assertTrue(part_key.part_key(_asks_for_load, modules=False))
            with self.assertRaises(part_key.Unfollowable):
                part_key.part_key(_asks_for_load)
