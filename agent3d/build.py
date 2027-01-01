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
import time
from pathlib import Path

from .cachedir import cache_of
from .checks.memo import UNUSED_HOURS
from .forking import WORKERS, forked
from .part_key import Unfollowable, part_key


PART_FUNCTIONS = set()
""""file:function:line" of every function given to `build()` as a part; `origin` reads it"""
REBUILD = set()
"""`origin`: "file:function:line" of the part functions to build again, in this process and with
their shapes noted: neither read from the cache nor kept in it"""


def _where(function):
    code = getattr(function, "__code__", None)
    return code and f"{code.co_filename}:{code.co_name}:{code.co_firstlineno}"


def _cache_of(file):
    """.cache beside the nearest model3d.py in the file's folder or above it, not beyond the root
    of its repository or package (a module of a package by node); else beside the file."""
    here = Path(file).resolve().parent
    for folder in (here, *here.parents):
        if (folder / "model3d.py").exists():
            return cache_of(folder)
        if (folder / ".git").exists() or (folder / "pyproject.toml").exists():
            break
    return cache_of(here)


def build(parts, *, cache=None, workers=None):
    """{name: result} of the parts {name: function}."""
    cache = Path(cache or _cache_of(sys._getframe(1).f_code.co_filename))
    files, results = {}, {}
    for name, function in parts.items():
        if _where(function) in REBUILD:
            continue
        try:
            files[name] = cache / f"{_stem(name)}.{part_key(function)}.pkl"
        except Unfollowable as reason:
            print(f"[build] {name} is built every time ({reason}): every command builds it again, "
                  "and ready and --since may not reuse what they keep about it (guide: parts.md, "
                  "the cache of parts)", file=sys.stderr)
    for name, file in files.items():
        try:
            results[name] = _load(file)
        except Exception:  # absent or unreadable: built again
            pass
    todo = {name: function for name, function in parts.items() if name not in results}
    started = time.monotonic()
    built = _run(todo, 1 if REBUILD else workers or WORKERS)
    _say_slow(built, time.monotonic() - started)
    for name, result in built.items():
        results[name] = result
        if name in files:
            results[name] = _store(files[name], result)
    for name, function in parts.items():
        for shape in _shapes(results[name]) if _where(function) else ():
            _cad().MADE_BY.setdefault(id(shape), (shape, _where(function)))
        PART_FUNCTIONS.add(_where(function))
    return {name: results[name] for name in parts}


SLOW_S, MANY = 10.0, 20
"""a piece that takes this long to build and holds this many bodies is better split by node"""


def _say_slow(built, seconds):
    """One line on stderr when large pieces took long: an edit anywhere in one builds all of it."""
    big = [f"{name} ({count} bodies)" for name, result in built.items() if (count := _bodies(result)) >= MANY]
    if big and seconds >= SLOW_S:
        print(f"[build] {', '.join(big)} built in {seconds:.0f} s: an edit anywhere in a piece builds all its "
              "bodies again; a piece per node through build() builds only the node edited "
              "(guide: editing.md, Layout)", file=sys.stderr)


def _bodies(thing):
    """How many bodies a result holds: CAD shapes and the parts of agent3d (cad.solid)."""
    if isinstance(thing, dict):
        return sum(map(_bodies, thing.values()))
    if isinstance(thing, (list, tuple)):
        return sum(map(_bodies, thing))
    return int(hasattr(thing, "wrapped") or hasattr(getattr(thing, "shape", None), "wrapped"))


def _stem(name):
    """The file name of a part: two names never share one."""
    stem = re.sub(r"\W", "_", name)
    return stem if stem == name else f"{stem}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def _run(parts, workers):
    """Call every part: in forked workers when that can help."""
    if min(workers, len(parts)) < 2 or multiprocessing.parent_process() is not None:
        return {name: function() for name, function in parts.items()}
    return forked(lambda name: parts[name](), list(parts), workers=workers, what="parts built")


def _load(file):
    """A result from its cache file; a file read keeps its mtime within the hour, so that the
    others of the same part go by how long no run has read them."""
    data = file.read_bytes()
    try:
        if time.time() - file.stat().st_mtime > 3600:
            os.utime(file)
    except OSError:  # a cache that cannot be written is read all the same
        pass
    return _read(data)


def _store(file, result):
    """Write the cache file whole or not at all; drop the other versions of the part that no run
    has read for UNUSED_HOURS (worktrees share the folder: a fresh one is another's). Return the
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
        try:
            if old != file and time.time() - old.stat().st_mtime > UNUSED_HOURS * 3600:
                old.unlink()
        except FileNotFoundError:  # another run dropped it
            pass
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
