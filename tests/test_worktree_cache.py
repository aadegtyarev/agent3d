"""A linked git worktree uses the cache of the main checkout; its journal stays its own."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from agent3d.build import _cache_of
from agent3d.cachedir import cache_of
from agent3d.checks.pairs import Kept
from agent3d.journal import _kept


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=folder,
                   check=True, capture_output=True)


class WorktreeCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name).resolve() / "main"
        (self.main / "robot").mkdir(parents=True)
        (self.main / "robot" / "model3d.py").write_text("")
        git(self.main, "init", "-q")
        git(self.main, "add", ".")
        git(self.main, "commit", "-qm", "one")
        self.tree = Path(tmp.name).resolve() / "tree"
        git(self.main, "worktree", "add", "-q", str(self.tree))

    def test_a_worktree_uses_the_cache_of_the_main_checkout(self):
        (self.main / "robot" / ".cache").mkdir()
        (self.main / "robot" / ".cache" / "part.pkl").write_text("kept")
        found = _cache_of(self.tree / "robot" / "model3d.py")
        self.assertEqual(found, self.main / "robot" / ".cache")
        self.assertEqual((found / "part.pkl").read_text(), "kept")
        self.assertEqual(cache_of(self.main / "robot"), self.main / "robot" / ".cache")

    def test_a_folder_the_main_checkout_lacks_is_made_there(self):
        (self.tree / "new").mkdir()
        self.assertEqual(cache_of(self.tree / "new"), self.main / "new" / ".cache")
        self.assertTrue((self.main / "new" / ".cache").is_dir())

    def test_the_plugins_are_those_of_the_worktree(self):
        (self.tree / "robot" / "model3d.py").write_text(
            "from agent3d import *\nfrom agent3d import cad\ndef load():\n"
            "    return Scene('t', (cad.solid('a', cad.box(0, 1, 0, 1, 0, 1)),)), {'s': State('s', ('a',))}, {}\n")
        from agent3d import ask
        model = ask.load(str(self.tree / "robot"))
        self.assertEqual((model.folder, model.cache), (self.tree / "robot", self.main / "robot" / ".cache"))

    def test_the_journal_stays_in_the_worktree(self):
        module = type("M", (), {"__file__": str(self.tree / "robot" / "model3d.py")})
        self.assertTrue(str(_kept(module, None)).startswith(str(self.tree / "robot" / ".cache" / "journal")))

    def test_a_bare_main_checkout_falls_back(self):
        bare = self.main.parent / "bare.git"
        git(self.main, "clone", "-q", "--bare", str(self.main), str(bare))
        git(bare, "worktree", "add", "-q", str(self.main.parent / "other"), "HEAD")
        folder = self.main.parent / "other" / "robot"
        self.assertEqual(cache_of(folder), folder / ".cache")

    def test_no_git_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cache_of(tmp), Path(tmp).resolve() / ".cache")

    def test_an_unwritable_main_falls_back(self):
        (self.main / "robot" / ".cache").write_text("a file, not a folder")
        self.assertEqual(cache_of(self.tree / "robot"), self.tree / "robot" / ".cache")

    def test_a_shared_cache_is_not_pruned(self):
        def keep(folder, keys):
            file = cache_of(folder) / "apart.m.json"
            kept = Kept(file)
            kept.old = kept.old or {}
            for key in keys:
                kept.asked[key] = 1
            kept.save(prune=True)
            return set(Kept(file).old)
        self.assertEqual(keep(self.tree / "robot", {"a"}), {"a"})
        self.assertEqual(keep(self.main / "robot", {"b"}), {"a", "b"})  # the main one has a worktree
        # an answer unused for 12 hours goes even from a shared cache; a file without days is "today"
        file = cache_of(self.tree / "robot") / "apart.m.json"
        data = json.loads(file.read_text())
        data["hours"]["a"] = int(time.time() // 3600) - 13
        file.write_text(json.dumps(data))
        self.assertEqual(keep(self.tree / "robot", {"c"}), {"b", "c"})
        del data["hours"]
        file.write_text(json.dumps(data))
        self.assertEqual(set(Kept(file).old) | set(Kept(file).hours), set(data["pairs"]))
        # the same prune in a folder outside a worktree drops what was not asked for
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / ".cache" / "apart.m.json"
            for keys in ({"a"}, {"b"}):
                kept = Kept(file)
                kept.asked = dict.fromkeys(keys, 1)
                kept.save(prune=True)
            self.assertEqual(set(Kept(file).old), {"b"})


if __name__ == "__main__":
    unittest.main()
