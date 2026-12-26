"""Forking a process that uses the CAD kernel.

A child that inherits running CAD threads may hang on them, so the thread
pool of the kernel is set to one thread while children are forked.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from contextlib import contextmanager


@contextmanager
def single_threaded_cad():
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
