"""Build the parts of a project, and only the ones that changed.

    parts = build({"lid": lid, "tray": tray})

A part is a function without arguments that returns a solid. Parts are built
side by side in forked workers, and a part that did not change is read from
the cache: `.cache/` next to the file that calls build(); a project keeps it
out of git.

What makes a part unchanged is said in part_key.py. When in doubt delete
`.cache/`.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import hashlib
import multiprocessing
import os
import pickle
import re
import sys
import tempfile
from pathlib import Path

from .forking import WORKERS, forked
from .part_key import Unfollowable, part_key


def build(parts, *, cache=None, workers=None):
    """{name: result} of the parts {name: function}."""
    if cache is None:
        cache = Path(sys._getframe(1).f_code.co_filename).resolve().parent / ".cache"
    cache = Path(cache)
    files, results = {}, {}
    for name, function in parts.items():
        try:
            files[name] = cache / f"{_stem(name)}.{part_key(function)}.pkl"
        except Unfollowable as reason:
            print(f"[build] {name} is built every time: {reason}. Every command builds it again, "
                  "and a version that changes from run to run loses what ready and --since keep "
                  "(guide: parts.md, the cache of parts)", file=sys.stderr)
    for name, file in files.items():
        try:
            results[name] = pickle.loads(file.read_bytes())
        except Exception:  # absent or unreadable: built again
            pass
    todo = {name: function for name, function in parts.items() if name not in results}
    for name, result in _run(todo, workers or WORKERS).items():
        results[name] = result
        if name in files:
            results[name] = _store(files[name], result)
    return {name: results[name] for name in parts}


def _stem(name):
    """The file name of a part: two names never share one."""
    stem = re.sub(r"\W", "_", name)
    return stem if stem == name else f"{stem}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def _run(parts, workers):
    """Call every part: in forked workers when that can help."""
    if min(workers, len(parts)) < 2 or multiprocessing.parent_process() is not None:
        return {name: function() for name, function in parts.items()}
    return forked(lambda name: parts[name](), list(parts), workers=workers, what="parts built")


def _store(file, result):
    """Write the cache file whole or not at all; drop the older ones. Return the
    result as a later run will read it: a solid fresh from the kernel may not
    have the version that the same solid has from the file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as temporary:
        temporary.write(data := pickle.dumps(result))
    os.replace(temporary.name, file)
    for old in file.parent.glob(f"{file.name.split('.')[0]}.*.pkl"):
        if old != file:
            old.unlink(missing_ok=True)
    return pickle.loads(data)
