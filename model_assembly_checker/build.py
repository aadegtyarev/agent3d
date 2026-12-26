"""Build the parts of a project, and only the ones that changed.

    parts = build({"lid": lid, "tray": tray})

A part is a function without arguments that returns a solid. Parts are built
side by side in forked workers, and a part that did not change is read from
the cache: `.cache/` next to the file that calls build(); a project keeps it
out of git.

A part is unchanged when nothing its function reaches has changed: its code,
its default and closed-over values, the functions, constants and modules of
the project it uses, and the installed packages. A part that uses what cannot
be followed is built every time: a class of the project or an object of one,
a module of the project used as a value, getattr() or eval(), a file, the
environment, time or chance.

Not detected: a file read inside an installed package on the project's
behalf, a list or a dict changed inside such a package, and state that a part
changes while another one is built. When in
doubt delete `.cache/`.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import dis
import functools
import hashlib
import importlib
import importlib.util
import io
import multiprocessing
import os
import pickle
import re
import sys
import sysconfig
import tempfile
import types
from concurrent.futures import ProcessPoolExecutor
from importlib import metadata
from pathlib import Path

from .forking import single_threaded_cad

# A function that names one of these depends on something the key cannot see.
_UNSEEN = {"getattr", "eval", "exec", "globals", "locals", "vars", "__import__",
           "import_module", "__dict__",
           "open", "read_text", "read_bytes", "listdir", "scandir", "iterdir", "glob", "import_step", "import_stl",
           "import_brep", "import_svg",
           "loadtxt", "genfromtxt", "fromfile", "read_csv",
           "environ", "getenv", "argv", "random", "time", "now", "today", "utcnow"}
_PLAIN = (bool, int, float, complex, str, bytes, type(None))
_STDLIB = Path(sysconfig.get_path("stdlib")).resolve()
_TOOL = Path(__file__).resolve().parent
"""covered by the hash of their sources, as installed packages by their version"""
_PARTS = {}


class _Unfollowable(Exception):
    """Something a part reaches cannot be put into its key."""


def build(parts, *, cache=None, workers=None):
    """{name: result} of the parts {name: function}."""
    if cache is None:
        cache = Path(sys._getframe(1).f_code.co_filename).resolve().parent / ".cache"
    cache = Path(cache)
    keys = {name: key(function) for name, function in parts.items()}
    files = {name: cache / f"{_stem(name)}.{keys[name]}.pkl"
             for name in parts if keys[name]}
    for name in parts:
        if not keys[name]:
            print(f"[build] {name} is built every time: it uses what the cache "
                  "cannot follow", file=sys.stderr)
    results = {}
    for name, file in files.items():
        try:
            results[name] = pickle.loads(file.read_bytes())
        except Exception:  # absent or unreadable: built again
            pass
    todo = {name: function for name, function in parts.items() if name not in results}
    for name, result in _run(todo, workers or min(16, os.cpu_count() or 1)).items():
        results[name] = result
        if name in files:
            _store(files[name], result)
    return {name: results[name] for name in parts}


def _stem(name):
    """The file name of a part: two names never share one."""
    stem = re.sub(r"\W", "_", name)
    return stem if stem == name else f"{stem}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def key(function):
    """The hash of everything the function reaches, or None if it cannot be said."""
    digest = hashlib.sha256(repr((sys.version_info[:2], _installed())).encode())
    try:
        _value(function, digest, {})
    except (_Unfollowable, RecursionError, ImportError):
        return None
    return digest.hexdigest()[:20]


def _run(parts, workers):
    """Call every part: in forked workers when that can help."""
    workers = min(workers, len(parts))
    if workers < 2 or multiprocessing.parent_process() is not None:
        return {name: function() for name, function in parts.items()}
    _PARTS.update(parts)
    try:
        with single_threaded_cad(), ProcessPoolExecutor(
                workers, mp_context=multiprocessing.get_context("fork")) as pool:
            return dict(zip(parts, pool.map(_work, parts)))
    finally:
        _PARTS.clear()


def _work(name):
    return _PARTS[name]()


def _store(file, result):
    """Write the cache file whole or not at all; drop the older ones."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as temporary:
        temporary.write(pickle.dumps(result))
    os.replace(temporary.name, file)
    for old in file.parent.glob(f"{file.name.split('.')[0]}.*.pkl"):
        if old != file:
            old.unlink(missing_ok=True)


@functools.cache
def _installed():
    """The installed packages and this tool: a change of one may change any part."""
    packages = sorted((d.metadata["Name"] or "", d.version,
                       d.read_text("direct_url.json") or "")
                      for d in metadata.distributions())
    return packages, tool_hash()


@functools.cache
def tool_hash():
    """The version of this tool: the hash of its sources and its reference."""
    digest = hashlib.sha256()
    for file in sorted([*_TOOL.rglob("*.py"), _TOOL / "materials.json"]):
        digest.update(file.read_bytes())
    return digest.hexdigest()


def _library(filename):
    """True for the code that _installed() covers and for the standard library."""
    if filename.startswith("<frozen"):
        return True
    path = Path(filename).resolve()
    if "site-packages" in path.parts or "dist-packages" in path.parts:
        return True
    return any(path.is_relative_to(folder) for folder in (_STDLIB, _TOOL))


def _library_module(module):
    if module.__name__ in sys.builtin_module_names:
        return True
    files = [module.__file__] if getattr(module, "__file__", None) else \
        list(getattr(module, "__path__", ()))
    return bool(files) and all(_library(file) for file in files)


def _value(value, digest, seen):
    """Put one value into the key.

    A container of exactly a built-in type is followed item by item: a
    subclass has code of its own and goes the way of any other object. The
    values seen are kept, so that no temporary one gets the id of another, and
    a value met again is named by its number: which names share it counts.
    """
    kind = type(value)
    digest.update(kind.__qualname__.encode())
    if kind in _PLAIN:
        digest.update(repr(value).encode())
        return
    if id(value) in seen:
        digest.update(f"#{seen[id(value)][0]}".encode())
        return
    seen[id(value)] = len(seen), value
    if kind in (tuple, list, dict, set, frozenset):
        digest.update(f"[{len(value)}]".encode())
    if isinstance(value, types.FunctionType):
        _function(value, digest, seen)
    elif kind in (tuple, list):
        for item in value:
            _value(item, digest, seen)
    elif kind is dict:
        for item in value.items():
            _value(item, digest, seen)
    elif kind in (set, frozenset):
        # The order of a set differs from run to run.
        for part in sorted(_alone(item) for item in value):
            digest.update(part)
    elif isinstance(value, functools.partial):
        _value((value.func, value.args, value.keywords), digest, seen)
    elif isinstance(value, types.MethodType):
        _value((value.__func__, value.__self__), digest, seen)
    elif kind is functools._lru_cache_wrapper:
        _value(value.__wrapped__, digest, seen)
    elif isinstance(value, types.ModuleType):
        if not _library_module(value):
            raise _Unfollowable(value)  # a module used as a value
        digest.update(value.__name__.encode())
    elif isinstance(value, type):
        _named(value, digest)
    else:
        _object(value, digest)


def _alone(value):
    digest = hashlib.sha256()
    _value(value, digest, {})
    return digest.digest()


def _named(thing, digest):
    """A class or a function of a library: its name is enough."""
    module = sys.modules.get(getattr(thing, "__module__", None) or "builtins")
    if module is None or not _library_module(module):
        raise _Unfollowable(thing)
    digest.update(f"{module.__name__}.{thing.__qualname__}".encode())


class _Pickler(pickle.Pickler):
    """The content of a library object; nothing of the project may hide in it."""

    def reducer_override(self, thing):
        if isinstance(thing, (type, types.FunctionType)):
            _named(thing, hashlib.sha256())
        return NotImplemented


def _unseen(thing):
    """A library function that reads what the key cannot see, by any name."""
    if getattr(thing, "__name__", None) in _UNSEEN:
        raise _Unfollowable(thing)


def _object(value, digest):
    if isinstance(value, types.BuiltinMethodType):
        _unseen(value)
        owner = value.__self__
        if not isinstance(owner, (types.ModuleType, type(None))):
            _value(owner, digest, {})
        digest.update(value.__qualname__.encode())
        return
    _named(type(value), digest)
    buffer = io.BytesIO()
    try:
        _Pickler(buffer, protocol=5).dump(value)
    except _Unfollowable:
        raise
    except Exception as error:
        raise _Unfollowable(value) from error
    digest.update(buffer.getvalue())


def _function(function, digest, seen):
    code = function.__code__
    closed = [cell.cell_contents for cell in function.__closure__ or ()]
    if _library(code.co_filename):
        _unseen(function)
        digest.update(f"{function.__module__}.{function.__qualname__}".encode())
        # A library decorator may hold a function of the project.
        _value((closed, function.__dict__.get("__wrapped__")), digest, seen)
        return
    names, imports = set(), set()
    modules = {name: value for name, value in function.__globals__.items()
               if _projects(value)}
    _code(code, digest, seen, names, imports, modules)
    if names & _UNSEEN:
        raise _Unfollowable(sorted(names & _UNSEEN))
    _value((function.__defaults__, function.__kwdefaults__, closed, function.__dict__),
           digest, seen)
    for name in sorted(names & set(function.__globals__)):
        digest.update(name.encode())
        _reached(function.__globals__[name], names, digest, seen)
    for name in sorted(imports):
        _reached(importlib.import_module(name), names, digest, seen)


def _projects(value):
    return isinstance(value, types.ModuleType) and not _library_module(value)


def _reached(value, names, digest, seen):
    """A global of a function; of a module of the project, the names it uses."""
    if not _projects(value):
        _value(value, digest, seen)
        if isinstance(value, types.ModuleType):  # a setting a project may change
            for name in sorted(names & set(vars(value))):
                if type(vars(value)[name]) in _PLAIN:
                    digest.update(f"{name}={vars(value)[name]!r}".encode())
        return
    digest.update(value.__name__.encode())
    for name in sorted(names & set(vars(value))):
        visit = value.__name__, name, frozenset(names)
        if visit not in seen:
            seen[visit] = len(seen), None
            digest.update(name.encode())
            _reached(vars(value)[name], names, digest, seen)


def _code(code, digest, seen, names, imports, modules):
    """The bytecode with its constants, and the names it and its insides use.

    A module of the project is followed by the attributes read from it, so
    one that is used in any other way cannot be followed.
    """
    digest.update(code.co_code + repr((code.co_names, code.co_varnames, code.co_argcount,
                                       code.co_posonlyargcount, code.co_kwonlyargcount,
                                       code.co_flags, code.co_exceptiontable)).encode())
    names.update(code.co_names)
    modules, package, imported, at = dict(modules), None, None, None
    instructions = list(dis.get_instructions(code))
    for position, instruction in enumerate(instructions):
        operation, value = instruction.opname, instruction.argval
        if operation == "IMPORT_NAME":
            if not value or instructions[position - 2].argval:
                raise _Unfollowable("relative import")
            imports.add(value)
            package = imported = importlib.import_module(value)
            if instructions[position - 1].argval is None:  # import a.b binds a
                package, imported = None, sys.modules[value.partition(".")[0]]
        elif operation == "IMPORT_FROM":  # import a.b.c as d walks down from a
            imported = _imported_from(package or imported, value)
        elif operation.startswith("STORE_"):
            if _projects(imported):
                modules[value] = imported
            imported = None
        elif operation.startswith("LOAD_") and operation != "LOAD_CONST":
            if operation in ("LOAD_ATTR", "LOAD_METHOD"):
                if _projects(at) and not hasattr(at, value):
                    raise _Unfollowable("a module that is not loaded yet")
                used = [getattr(at, value, None) if _projects(at) else None]
            else:
                used = [modules.get(name) for name in
                        (value if isinstance(value, tuple) else (value,))]
            at = used[-1]
            if instructions[position + 1].opname in ("LOAD_ATTR", "LOAD_METHOD"):
                used = used[:-1]
            if any(_projects(one) for one in used):
                raise _Unfollowable("a module used as a value")
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            _code(constant, digest, seen, names, imports, modules)
        else:
            _value(constant, digest, seen)


def _imported_from(module, name):
    """What `from module import name` binds, a submodule imported if it is one."""
    if hasattr(module, "__path__") and importlib.util.find_spec(f"{module.__name__}.{name}"):
        importlib.import_module(f"{module.__name__}.{name}")
    return getattr(module, name, None)
