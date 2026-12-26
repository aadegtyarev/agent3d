"""Run a function in forked children, also in a process that uses the CAD kernel.

A child that inherits a parent which has done CAD operations with running
threads may hang on them, so the thread pool of the kernel is set to one
thread while children are forked.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager

WORKERS = min(8, os.cpu_count() or 1)

# Inherited by the children, so the function needs no pickling.
_FUNCTION = None


def forked(function, names, *, workers=WORKERS, timeout=None):
    """{name: function(name)}, computed in forked children. A run past the
    timeout kills them; a child that dies is reported as BrokenProcessPool."""
    global _FUNCTION
    _FUNCTION = function
    try:
        with _single_threaded_cad():
            pool = ProcessPoolExecutor(max(1, min(workers, len(names))),
                                       mp_context=multiprocessing.get_context("fork"))
            try:
                return dict(zip(names, pool.map(_call, names, timeout=timeout)))
            except TimeoutError:
                for child in multiprocessing.active_children():
                    child.kill()
                raise TimeoutError(f"the run did not finish in {timeout} s") from None
            finally:
                pool.shutdown(cancel_futures=True)
    finally:
        _FUNCTION = None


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
