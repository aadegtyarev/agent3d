"""What bodies meet is kept between runs (checks/memo.py): a kept answer is
never another than a computed one."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing
import os
import signal
import sqlite3
import tempfile
import unittest
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from agent3d import Operation, Scene, State, Step, cad
from agent3d.checks import memo, runner

CALLS = []


@memo.kept
def size(part, more=0):
    """A pure function of a body that says when it was computed."""
    CALLS.append(part.id)
    if more < 0:
        raise ValueError("no answer")
    return dict(mm3=part.shape.volume + more)


def cube(id="a", side=10.0):
    return cad.solid(id, cad.box(0, side, 0, side, 0, side))


class Memo(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / ".cache" / "meets.sqlite"
        CALLS.clear()

    def ask(self, *args, **options):
        with memo.store(self.file):
            return size(*args, **options)

    def test_the_same_bodies_are_computed_once_whatever_their_names(self):
        first = self.ask(cube())
        self.assertEqual(self.ask(cube("b"), more=0), first)
        self.assertEqual(CALLS, ["a"])

    def test_another_body_or_argument_is_computed(self):
        self.ask(cube())
        self.assertAlmostEqual(self.ask(cube(side=11))["mm3"], 1331)
        self.assertAlmostEqual(self.ask(cube(), more=1)["mm3"], 1001)
        self.assertEqual(len(CALLS), 3)

    def test_a_copy_with_another_shape_and_the_old_version_is_computed(self):
        whole = cube()
        self.ask(whole)
        cut = replace(whole, shape=whole.shape - cad.box(0, 5, 0, 5, 0, 5))  # as wires.py trims
        self.assertEqual(cut.geometry, whole.geometry)
        self.assertAlmostEqual(self.ask(cut)["mm3"], 875)

    def test_nothing_is_kept_of_a_solid_without_a_version_or_of_an_error(self):
        unnamed = replace(cube(), geometry=None)
        self.ask(unnamed), self.ask(unnamed)
        self.assertEqual(len(CALLS), 2)
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.ask(cube(), more=-1)
        self.assertEqual(len(CALLS), 4)

    def test_without_an_open_store_nothing_is_read(self):
        self.ask(cube())
        size(cube())
        self.assertEqual(len(CALLS), 2)

    def test_a_broken_file_is_made_anew(self):
        self.file.parent.mkdir()
        self.file.write_bytes(b"not a database, " * 100)
        self.assertEqual(self.ask(cube()), self.ask(cube()))
        self.assertEqual(len(CALLS), 1)

    def test_a_folder_that_cannot_be_made_means_compute(self):
        (self.folder / ".cache").write_text("a file where the folder would be")
        self.assertEqual(self.ask(cube()), self.ask(cube()))
        self.assertEqual(len(CALLS), 2)

    def test_a_locked_file_means_compute(self):
        first = self.ask(cube())
        other = sqlite3.connect(self.file, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        before, memo.WAIT_S = memo.WAIT_S, 0.1
        self.addCleanup(setattr, memo, "WAIT_S", before)
        self.assertAlmostEqual(self.ask(cube(side=11))["mm3"], 1331)
        self.assertEqual(self.ask(cube()), first)

    def test_a_store_that_fails_while_an_answer_is_computed(self):
        """The inner answer finds the file locked, the outer one is then kept nowhere."""
        @memo.kept
        def outer(part):
            other.execute("BEGIN IMMEDIATE")
            return size(part)

        before, memo.WAIT_S = memo.WAIT_S, 0.1
        self.addCleanup(setattr, memo, "WAIT_S", before)
        with memo.store(self.file):
            other = sqlite3.connect(self.file, isolation_level=None)
            self.addCleanup(other.close)
            self.assertAlmostEqual(outer(cube())["mm3"], 1000)

    def test_a_store_that_fails_on_the_mark_of_the_day(self):
        self.ask(cube())
        other = sqlite3.connect(self.file, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("UPDATE answers SET used = used - 1")
        before, memo.WAIT_S = memo.WAIT_S, 0.1
        self.addCleanup(setattr, memo, "WAIT_S", before)
        with memo.store(self.file):
            other.execute("BEGIN IMMEDIATE")
            self.assertAlmostEqual(size(cube())["mm3"], 1000)

    def test_a_solid_moved_in_place_is_another(self):
        for how in ("locate", "move"):
            with self.subTest(how):
                body = cube()
                before = cad.version_of(body.shape)
                getattr(body.shape, how)(cad.cad.Location((3, 0, 0)))
                self.assertNotEqual(cad.version_of(body.shape), before)

    def test_a_store_of_the_same_file_inside_one_is_that_store_and_prunes_nothing_again(self):
        with patch.object(memo, "_prune", wraps=memo._prune) as prune:
            with memo.store(self.file):
                for _ in range(3):
                    with memo.store(self.file):
                        size(cube())
        self.assertEqual((len(CALLS), prune.call_count), (1, 2))  # first and last, of the outer

    def test_what_was_not_asked_for_long_is_dropped(self):
        self.ask(cube())
        with sqlite3.connect(self.file) as db:
            db.execute("UPDATE answers SET used = used - ?", (memo.UNUSED_HOURS + 1,))
        db.close()
        with memo.store(self.file):  # a run that reads nothing drops it
            pass
        self.ask(cube())
        self.assertEqual(len(CALLS), 2)

    def test_what_a_run_reads_is_kept_though_old(self):
        self.ask(cube())
        with sqlite3.connect(self.file) as db:
            db.execute("UPDATE answers SET used = used - ?", (memo.UNUSED_HOURS + 1,))
        db.close()
        self.ask(cube())  # reads first, prunes after
        self.ask(cube())
        self.assertEqual(len(CALLS), 1)


def scene(pin):
    """A pin lifted out of a hole 6 mm wide, both solids."""
    nest = cad.box(0, 20, 0, 20, 0, 10) - cad.cylinder(6, -1, 11).moved(cad.cad.Location((10, 10, 0)))
    body = cad.cylinder(pin, 0, 10).moved(cad.cad.Location((10, 10, 0)))
    parts = cad.solid("nest", nest), cad.solid("pin", body)
    request = dict(state="closed", group=("pin",), limit_mm3=0,
                   paths=[Operation("up", (Step("+Z", 30),))])
    return (Scene("fault", parts), {"closed": State("closed", installed=("nest", "pin"))},
            {"out": request})


def results(folder, pin):
    store = folder and Path(folder) / "meets.sqlite"
    return runner.run("m", *scene(pin), store=store, workers=1)["results"]


def results_on(folder, pins, out):
    out.put([results(folder, pin) for pin in pins])


def killed(folder):
    """A run whose computing child is killed just after its first answer."""
    put = memo._put

    def die(*args):
        put(*args)
        os.kill(os.getpid(), signal.SIGKILL)

    memo._put = die  # the forked child inherits it
    try:
        results(folder, 7)
    except BrokenProcessPool:
        pass


class Runs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_an_edit_after_a_kept_run_is_seen_and_taken_back(self):
        for pin in (5, 7, 5):
            kept = results(self.folder, pin)
            self.assertEqual(kept, results(None, pin))
            self.assertEqual(kept["out"]["result"], "blocked" if pin > 6 else "clear")

    def test_two_runs_at_once_share_one_store(self):
        pins = [5, 5.5, 7, 5, 5.5, 7]
        context = multiprocessing.get_context("spawn")
        out = context.Queue()
        runs = [context.Process(target=results_on, args=(self.folder, pins, out))
                for _ in range(2)]
        for run in runs:
            run.start()
        found = [out.get(timeout=300) for _ in runs]
        for run in runs:
            run.join()
        alone = [results(None, pin) for pin in pins]
        self.assertEqual(found, [alone, alone])

    def test_a_run_killed_halfway_leaves_a_store_that_answers_right(self):
        # Spawned: a fork of this process, whose kernel has run, may hang.
        run = multiprocessing.get_context("spawn").Process(target=killed, args=(self.folder,))
        run.start()
        run.join(timeout=300)
        self.assertEqual(run.exitcode, 0)
        with sqlite3.connect(Path(self.folder) / "meets.sqlite") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM answers").fetchone(), (1,))
        db.close()
        self.assertEqual(results(self.folder, 7), results(None, 7))


if __name__ == "__main__":
    unittest.main()
