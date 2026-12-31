"""Run a function in forked children, also in a process that uses the CAD kernel.

A child that inherits a parent which has done CAD operations with running
threads may hang on them, so the thread pool of the kernel is set to one
thread while children are forked.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing
import os
import resource
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager

WORKERS = min(8, os.cpu_count() or 1)
RESERVE = 0.1
"""the share of the machine's memory that workers leave free"""

# Inherited by the children, so the function needs no pickling.
_FUNCTION = None
_SAID = set()
QUIET_S = 20
"""a stage says where it is after this long without a line"""
_last = 0.0


def say(stage, detail=""):
    """One line on stderr, once per stage of a run: what is being done."""
    global _last
    if stage not in _SAID:
        _SAID.add(stage)
        _last = time.monotonic()
        print(f"agent3d: {stage}{detail}", file=sys.stderr, flush=True)


def progress(done, total, what):
    """One line on stderr that a person watching a long run sees change; where
    nobody watches, that the stage has begun and then a line every QUIET_S."""
    global _last
    if not sys.stderr.isatty():
        if total > 1:
            say(what, f": {total}")
        if time.monotonic() - _last >= QUIET_S:
            _last = time.monotonic()
            print(f"agent3d: {what}: {done} of {total} done", file=sys.stderr, flush=True)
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
            workers = _by_memory(max(1, min(workers, len(names))))
            pool = ProcessPoolExecutor(workers,
                                       mp_context=multiprocessing.get_context("fork"),
                                       initializer=_one_thread if workers > 1 else None)
            try:
                runs = {pool.submit(_call, name): name for name in names}
                progress(0, len(runs), what)
                done = {}
                for run in _as_they_end(runs, timeout, lambda: progress(len(done), len(runs), what)):
                    done[runs[run]] = run.result()
                    progress(len(done), len(runs), what)
                return {name: done[name] for name in names}
            except BrokenProcessPool as error:
                error.done = done  # what ended before a child died
                raise
            except TimeoutError:
                for child in multiprocessing.active_children():
                    child.kill()
                raise TimeoutError(f"the run did not finish in {timeout} s") from None
            finally:
                pool.shutdown(cancel_futures=True)
    finally:
        _FUNCTION = None


def _by_memory(workers):
    """As many workers as the free memory holds, each taken as large as this process
    has grown: a forked child shares its pages until it writes them, so it takes
    no more than that unless its own work is larger. Not known: as asked."""
    try:
        with open("/proc/meminfo") as file:
            info = dict(line.split()[:2] for line in file
                        if line.startswith(("MemTotal:", "MemAvailable:")))
        room = int(info["MemAvailable:"]) - RESERVE * int(info["MemTotal:"])
    except (OSError, ValueError, KeyError):
        return workers
    each = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # kB, the most so far
    fits = max(1, int(room // each))
    if fits < workers:
        say(f"workers: {fits} of {workers}", f", as many as {max(room, 0) / 2**20:.1f} GB of free "
                                             f"memory holds at up to {each / 2**20:.1f} GB each")
    return min(workers, fits)


def _as_they_end(runs, timeout, waiting):
    """as_completed that also calls `waiting` every QUIET_S with nothing ended."""
    end = time.monotonic() + timeout if timeout else float("inf")
    pending = set(runs)
    while pending:
        ready, pending = wait(pending, min(QUIET_S, max(end - time.monotonic(), 0)),
                              return_when=FIRST_COMPLETED)
        if not ready:
            if time.monotonic() >= end:
                raise TimeoutError
            waiting()
        yield from ready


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
