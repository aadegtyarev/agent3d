"""The answers of the pure functions of probe.py and of printing/analysis.py, kept between runs in a file.

While a store is open (runner.py for a `ready`, never a `challenge`; printing, export 3mf and slice for the judgement of parts) a function
under `@kept` asks the file first. Its key is the code the checks run (part_key.checks_hash), the version of the shape and the bounds of every body, and every other
argument. An error is not kept. A store that cannot be read or written means:
compute.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import functools
import inspect
import base64
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from hashlib import sha256

import numpy as np

from agent3d import forking
from agent3d.part_key import checks_hash
from agent3d.scene import Instance

UNUSED_HOURS = 12
"""an answer that no run read for this long is dropped (a model is developed over a few days)"""
WAIT_S = 2.0
"""for another process that writes; then the answer is computed or not kept"""

_FILE, _TOOL = None, None  # of the open store; forked children inherit both
_DB = None  # the connection of this process
_MISS = object()


@contextmanager
def store(file):
    """Keep answers in this file inside the block; None keeps nothing. Inside a block of the same
    file it is the same store: opened and pruned once by the outer one."""
    global _FILE, _TOOL
    if file and file == _FILE:
        yield
        return
    before = _FILE, _TOOL
    _close()
    if forking.ESTIMATING and file and not file.exists():  # `--estimate` makes no file
        file = None
    _FILE, _TOOL = file, file and checks_hash()
    try:
        _prune()
        yield
    finally:
        _prune(last=True)  # what this run needed it has read by now
        _close()
        _FILE, _TOOL = before


def kept(function):
    """Remember what a pure function says about bodies: only their shapes and
    bounds may tell in it."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def call(*args, **options):
        key = _FILE and _key(function.__name__, signature.bind(*args, **options))
        return keep(key, lambda: function(*args, **options))
    return call


def recalled(function, *args, **options):
    """What a kept function answered before for these arguments, None when nothing: it is not run."""
    plain = function.__wrapped__
    return recall(_FILE and _key(plain.__name__, inspect.signature(plain).bind(*args, **options)))


def address(*parts):
    """The key of an answer that a plugin keeps: the checks hash and these parts, whose `repr` says all
    that the answer depends on (`body_key` of a body)."""
    return sha256(repr((_TOOL, parts)).encode()).hexdigest()


def recall(key):
    """The answer under this key, None when there is none (no answer is None)."""
    found = _get(key) if key and _FILE else _MISS
    return None if found is _MISS else found


def keep(key, compute, worth=lambda value: True):
    """compute(), kept under the key (none: kept nowhere) when worth(value) says so; an error is not kept."""
    found = _get(key) if key and _FILE else _MISS
    if found is not _MISS:
        return found
    value = compute()
    if key and _FILE and worth(value):  # it may have failed since
        _put(key, value)
    return value


def _key(name, bound):
    """None when a body has a solid that the project gave no version."""
    bound.apply_defaults()
    said = []
    for value in bound.arguments.values():
        if isinstance(value, Instance):
            value = body_key(value)
            if value is None:
                return None
        said.append(value)
    return sha256(repr((_TOOL, name, said)).encode()).hexdigest()


def body_key(part):
    """The version of the shape that is there now, not of the one the body was
    built with: a turned or trimmed copy may still carry that."""
    bounds = [round(float(value), 9) for value in part.bounds]
    if part.shape is None:
        return None, bounds
    if part.geometry is None:
        return None
    from agent3d import cad
    return cad.version_of(part.shape), bounds


def _db():
    global _DB
    if _DB is None and forking.ESTIMATING:  # read only: `--estimate` writes nothing
        _DB = sqlite3.connect(f"file:{_FILE}?mode=ro", uri=True, timeout=WAIT_S, isolation_level=None)
    elif _DB is None:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        _DB = sqlite3.connect(_FILE, timeout=WAIT_S, isolation_level=None)  # _close ends it
        _DB.execute("PRAGMA journal_mode=WAL")
        _DB.execute("PRAGMA synchronous=NORMAL")
        _DB.execute("CREATE TABLE IF NOT EXISTS answers"
                    "(key TEXT PRIMARY KEY, value TEXT, used INTEGER)")
    return _DB


def _close():
    """Also before every fork: a connection must not cross one."""
    global _DB
    if _DB is not None:
        _DB.close()
        _DB = None


os.register_at_fork(before=_close)


def hour():
    return int(time.time() // 3600)


def _get(key):
    try:
        row = _db().execute("SELECT value, used FROM answers WHERE key=?", (key,)).fetchone()
        if row is None:
            return _MISS
        if row[1] != hour() and not forking.ESTIMATING:  # at most once an hour
            _db().execute("UPDATE answers SET used=? WHERE key=?", (hour(), key))
        return json.loads(row[0], object_hook=_unpack)
    except (sqlite3.Error, OSError, ValueError, TypeError) as error:
        _failed(error)
        return _MISS


def _put(key, value):
    if forking.ESTIMATING:
        return
    try:
        _db().execute("INSERT OR REPLACE INTO answers VALUES(?,?,?)",
                      (key, json.dumps(value, default=_pack), hour()))
    except (sqlite3.Error, OSError, ValueError, TypeError) as error:
        _failed(error)


def _pack(thing):
    """An array of numbers, as the json of a kept answer has it."""
    if isinstance(thing, np.generic):
        return thing.item()
    if isinstance(thing, np.ndarray):
        return {"__ndarray__": [str(thing.dtype), thing.shape, base64.b64encode(thing.tobytes()).decode()]}
    raise TypeError(type(thing))


def _unpack(found):
    if found.keys() != {"__ndarray__"}:
        return found
    dtype, shape, data = found["__ndarray__"]
    return np.frombuffer(base64.b64decode(data), dtype).reshape(shape).copy()


def _failed(error):
    """Locked for longer than WAIT_S, full or unwritable: this process stops
    asking, so that a run never waits again and again."""
    global _FILE
    if isinstance(error, (sqlite3.OperationalError, OSError)):
        _close()
        _FILE = None


def _prune(last=False):
    """First: make the store, before any child does (a file that is no database is made anew),
    and stamp the rows of the old format (a day, not an hour) as used now. Last: drop what no run
    read for UNUSED_HOURS."""
    if not _FILE or forking.ESTIMATING:
        return
    try:
        if last:
            _db().execute("DELETE FROM answers WHERE used<?", (hour() - UNUSED_HOURS,))
        else:
            _db().execute("UPDATE answers SET used=? WHERE used<?", (hour(), 10 ** 5))
    except (sqlite3.OperationalError, OSError) as error:
        _failed(error)
    except sqlite3.DatabaseError:
        _close()
        try:
            _FILE.unlink()
            _db()
        except (sqlite3.Error, OSError) as error:
            _failed(error)
