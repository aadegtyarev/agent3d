"""Kept.save reads the file again under a lock: runs that save at the same time lose nothing of each other."""
import tempfile
import unittest
from pathlib import Path

from agent3d.checks.pairs import Kept


class KeptMerge(unittest.TestCase):
    def test_two_runs_keep_each_others_answers(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "cache" / "apart.m.json"
            one, other = Kept(file), Kept(file)  # both started before either saved
            one.asked["a"], other.asked["b"] = {"x": 1}, {"y": 2}
            one.save()
            other.save()
            self.assertEqual(set(Kept(file).old), {"a", "b"})

    def test_a_prune_keeps_what_another_run_added_since(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "cache" / "apart.m.json"
            first = Kept(file)
            first.asked["old"] = None
            first.save()
            one, other = Kept(file), Kept(file)
            other.asked["new"] = None
            other.save()
            one.asked["mine"] = None
            one.save(prune=True)
            self.assertEqual(set(Kept(file).old), {"new", "mine"})


if __name__ == "__main__":
    unittest.main()
