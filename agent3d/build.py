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


def _cache_of(file):
    """.cache beside the nearest model3d.py in the file's folder or above it, not beyond the root
    of its repository or package (a module of a package by node); else beside the file."""
    here = Path(file).resolve().parent
    for folder in (here, *here.parents):
        if (folder / "model3d.py").exists():
            return folder / ".cache"
        if (folder / ".git").exists() or (folder / "pyproject.toml").exists():
            break
    return here / ".cache"


def build(parts, *, cache=None, workers=None):
    """{name: result} of the parts {name: function}."""
    cache = Path(cache or _cache_of(sys._getframe(1).f_code.co_filename))
    files, results = {}, {}
    for name, function in parts.items():
        try:
            files[name] = cache / f"{_stem(name)}.{part_key(function)}.pkl"
        except Unfollowable as reason:
            print(f"[build] {name} is built every time ({reason}): every command builds it again, "
                  "and ready and --since may not reuse what they keep about it (guide: parts.md, "
                  "the cache of parts)", file=sys.stderr)
    for name, file in files.items():
        try:
            results[name] = _read(file.read_bytes())
        except Exception:  # absent or unreadable: built again
            pass
    todo = {name: function for name, function in parts.items() if name not in results}
    for name, result in _run(todo, workers or WORKERS).items():
        results[name] = result
        if name in files:
            results[name] = _store(files[name], result)
    for name, function in parts.items():
        _made_by(results[name], function)
    return {name: results[name] for name in parts}


MADE_BY = {}
"""id(result) -> (result, "file:function:line" of the part function): read by cad.solid,
so that `list` says where a body was built; the result is held so its id stays its own."""


def _made_by(result, function):
    code = getattr(function, "__code__", None)
    if code is not None:
        MADE_BY[id(result)] = (result, f"{code.co_filename}:{code.co_name}:{code.co_firstlineno}")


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
    data = pickle.dumps(result)
    result = pickle.loads(data)
    data = pickle.dumps((data, [_cad().measures(shape) for shape in _shapes(result)]))
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as temporary:
        temporary.write(data)
    os.replace(temporary.name, file)
    for old in file.parent.glob(f"{file.name.split('.')[0]}.*.pkl"):
        if old != file:
            old.unlink(missing_ok=True)
    return result


def _read(data):
    """A result from its file, the measures of its shapes known again: measuring
    a hundred solids takes longer than reading them."""
    data, kept = pickle.loads(data)
    result = pickle.loads(data)
    for shape, measures in zip(_shapes(result), kept, strict=True):
        _cad().remember(shape, measures)
    return result


def _shapes(thing):
    """The CAD shapes in a result, in a fixed order: in dicts, lists and tuples."""
    if isinstance(thing, dict):
        yield from (shape for value in thing.values() for shape in _shapes(value))
    elif isinstance(thing, (list, tuple)):
        yield from (shape for value in thing for shape in _shapes(value))
    elif hasattr(thing, "wrapped") and hasattr(thing, "solids"):
        yield thing


def _cad():
    from . import cad  # only a result with shapes needs the CAD kernel
    return cad
