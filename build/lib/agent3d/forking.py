"""Run a function in forked children, also in a process that uses the CAD kernel.

A child that inherits a parent which has done CAD operations with running
threads may hang on them, so the thread pool of the kernel is set to one
thread while children are forked.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager

WORKERS = min(8, os.cpu_count() or 1)

# Inherited by the children, so the function needs no pickling.
_FUNCTION = None
_SAID = set()


def say(stage, detail=""):
    """One line on stderr, once per stage of a run: what is being done."""
    if stage not in _SAID:
        _SAID.add(stage)
        print(f"agent3d: {stage}{detail}", file=sys.stderr, flush=True)


def progress(done, total, what):
    """One line on stderr that a person watching a long run sees change; where
    nobody watches, only that the stage has begun."""
    if total > 1 and not sys.stderr.isatty():
        say(what, f": {total}")
    elif total > 1:
        print(f"\r{what}: {done} of {total} done, {total - done} left ", end="\n" if
              done == total else "", file=sys.stderr, flush=True)


def forked(function, names, *, workers=WORKERS, timeout=None, what="computing"):
    """{name: function(name)}, computed in forked children. A run past the
    timeout kills them; a child that dies is reported as BrokenProcessPool."""
    global _FUNCTION
    _FUNCTION = function
    try:
        with _single_threaded_cad():
            workers = max(1, min(workers, len(names)))
            pool = ProcessPoolExecutor(workers,
                                       mp_context=multiprocessing.get_context("fork"),
                                       initializer=_one_thread if workers > 1 else None)
            try:
                runs = {pool.submit(_call, name): name for name in names}
                progress(0, len(runs), what)
                done = {}
                for number, run in enumerate(as_completed(runs, timeout=timeout), 1):
                    done[runs[run]] = run.result()
                    progress(number, len(runs), what)
                return {name: done[name] for name in names}
            except TimeoutError:
                for child in multiprocessing.active_children():
                    child.kill()
                raise TimeoutError(f"the run did not finish in {timeout} s") from None
            finally:
                pool.shutdown(cancel_futures=True)
    finally:
        _FUNCTION = None


def _one_thread():
    """Manifold takes a thread per core it sees at its first boolean; children
    that all did would mostly wait for each other. It has no setting for it."""
    from manifold3d import Manifold
    cores = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(cores)})
    ball = Manifold.sphere(1.0, 100)
    (ball - ball.translate((0.5, 0.0, 0.0))).volume()
    os.sched_setaffinity(0, cores)


def _call(name):
    return _FUNCTION(name)


@contextmanager
def _single_threaded_cad():
    """One CAD thread inside the block; nothing to do without the kernel."""
    try:
        from nanocct.OSD import OSD_ThreadPool
    except ImportError:
        yield
        return
    pool = OSD_ThreadPool.DefaultPool_s()
    count = pool.NbThreads()
    pool.Init(1)
    try:
        yield
    finally:
        pool.Init(count)
