"""The key of a part: it changes when anything the part depends on does.

Starting from the function of the part, its code is searched for names. Every
name is looked up in every loaded module of the project, whatever object it is
read from, and in the library modules met on the way; what is found goes into
the key, and a function found this way is searched in turn, until nothing new
is found. A name that only happens to be the same costs a needless rebuild,
never an outdated part.

A part has no key, and is built every time, when it uses what cannot be
followed: a class of the project or an object of one, getattr() or eval(), a
file, the environment, time or chance.

Not detected: a file read inside an installed package on the project's
behalf, a setting deep inside such a package, and state that a part changes
while another one is built.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import builtins
import dis
import functools
import hashlib
import io
import pickle
import re
import sys
import sysconfig
import types
from importlib import metadata
from pathlib import Path

# A function that names one of these depends on something the key cannot see.
_UNSEEN = {"getattr", "getattr_static", "__doc__", "getdoc", "eval", "exec", "globals", "locals", "vars", "dir",
           "getmembers", "__import__", "import_module", "__dict__",
           "__getattribute__", "attrgetter", "methodcaller", "open", "FileIO",
           "Mesher", "ZipFile", "read_text", "read_bytes", "linecache", "getline", "listdir",
           "scandir", "iterdir", "glob", "rglob", "walk", "exists", "is_file",
           "is_dir", "stat", "getsize", "getmtime", "subprocess",
           "check_output", "Popen", "system", "popen", "import_step",
           "import_stl", "import_brep", "import_svg", "load", "loadtxt",
           "genfromtxt", "fromfile", "read_csv", "environ", "getenv", "argv",
           "random", "time", "now", "today", "utcnow", "read_board"}
_TOOL = Path(__file__).resolve().parent
_STDLIB = Path(sysconfig.get_path("stdlib")).resolve()


class Unfollowable(Exception):
    """Something a part depends on cannot be put into its key."""


def part_key(function):
    """The hash of everything the function depends on.

    Unfollowable, with the reason, when that cannot be said.
    """
    digest = hashlib.sha256(repr((sys.version_info[:2], installed())).encode())
    reached, names, seen, walked = [], {"__getattr__"}, set(), 0
    try:
        digest.update(_content(function, reached))
        while walked < len(reached):
            new, walked = reached[walked:], len(reached)
            for one in new:
                if isinstance(one, types.FunctionType):
                    names |= _code(one.__code__, one.__globals__, digest, reached, one.__doc__)
                    digest.update(_content(_own(one), reached))
            if names & _UNSEEN:
                raise Unfollowable(f"it uses {', '.join(sorted(names & _UNSEEN))}")
            for name, space in _found(names, reached):
                if (name, id(space)) not in seen:
                    seen.add((name, id(space)))
                    digest.update(name.encode() + _content(space[name], reached))
    except Unfollowable:
        raise
    except Exception as error:  # what cannot be read cannot be followed either
        raise Unfollowable(f"{type(error).__name__}: {error}") from error
    return digest.hexdigest()[:20]


def _found(names, reached):
    """Where the names are defined: (name, the namespace that has it)."""
    spaces = [vars(module) for _, module in sorted(sys.modules.items())
              if isinstance(module, types.ModuleType) and not _library_module(module)]
    spaces += [one.__globals__ if isinstance(one, types.FunctionType) else vars(one)
               for one in reached]
    spaces.append(vars(builtins))
    return [(name, space) for name in sorted(names) for space in spaces if name in space]


def _own(function):
    """The values a function carries itself."""
    return (function.__defaults__, function.__kwdefaults__, function.__dict__,
            [cell.cell_contents for cell in function.__closure__ or ()])


def _code(code, space, digest, reached, doc=None):
    """Put the bytecode into the key; return the names that it mentions.

    A text constant may name something as well, and so may the fields of a
    format; the docstring, doc, does not. What the code imports is imported
    here, so that its names can be found.
    """
    digest.update(repr((code.co_code, code.co_names, code.co_varnames, code.co_argcount,
                        code.co_posonlyargcount, code.co_kwonlyargcount, code.co_flags,
                        code.co_exceptiontable)).encode())
    names = set(code.co_names)
    instructions = list(dis.get_instructions(code))
    for position, instruction in enumerate(instructions):
        if instruction.opname == "IMPORT_NAME":
            level, listed = (one.argval for one in instructions[position - 2:position])
            module = __import__(instruction.argval, space, None, listed or (), level)
            digest.update(_content(module, reached))
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= _code(constant, space, digest, reached)
            continue
        digest.update(_content(constant, reached))
        if isinstance(constant, str) and constant != doc:
            names |= {constant, *(re.findall(r"\w+", constant) if "{" in constant else ())}
    return names


def _content(value, reached):
    """The bytes of a value; the functions and modules in it are reached."""
    buffer = io.BytesIO()
    _Content(buffer, reached).dump(value)
    return buffer.getvalue()


class _Content(pickle.Pickler):
    """Pickles anything but code: a function of the project is replaced by its
    number among those reached, a module by its name; a class of the project
    is refused."""

    def __init__(self, buffer, reached):
        super().__init__(buffer, protocol=5)
        self.reached = reached

    def persistent_id(self, thing):
        """A set by its sorted items: their order differs from run to run."""
        if type(thing) in (set, frozenset):
            return type(thing).__name__, sorted(_content(one, self.reached) for one in thing)
        return None

    def reducer_override(self, thing):
        if isinstance(thing, functools._lru_cache_wrapper):
            return tuple, ([thing.__wrapped__],)
        if isinstance(thing, types.ModuleType):
            self._number(thing)
            return str, (thing.__name__,)
        if isinstance(thing, (types.FunctionType, types.BuiltinFunctionType,
                              types.MethodType, type)) and thing.__name__ in _UNSEEN:
            raise Unfollowable(f"it uses {thing.__name__}")
        if isinstance(thing, types.FunctionType):
            if _library(thing.__code__.co_filename):
                # A decorator of a library holds the function it decorates.
                return tuple, ([thing.__module__, thing.__qualname__, _own(thing)],)
            return str, (f"function {self._number(thing)}",)
        if isinstance(thing, types.MethodType):
            return tuple, ([thing.__self__, thing.__func__],)
        if isinstance(thing, types.BuiltinMethodType) and not isinstance(
                thing.__self__, (types.ModuleType, type(None))):
            return tuple, ([thing.__self__, thing.__name__],)
        if isinstance(thing, type) and thing.__module__ != "builtins":
            # A class of a compiled library may name a module that is not loaded.
            package = thing.__module__.partition(".")[0]
            if not _library_module(sys.modules.get(thing.__module__) or sys.modules[package]):
                raise Unfollowable(f"it uses the class {thing.__qualname__} of the project")
            return str, (f"{thing.__module__}.{thing.__qualname__}",)
        if type(thing).__name__ == "nb_func" and _library_module(sys.modules[thing.__module__]):
            # A function of the CAD kernel, which cannot be pickled.
            return str, (f"{thing.__module__}.{thing.__name__}",)
        return NotImplemented

    def _number(self, thing):
        """The place of a function or a module among those reached."""
        for number, one in enumerate(self.reached):
            if one is thing:
                return number
        self.reached.append(thing)
        return len(self.reached) - 1


@functools.cache
def installed():
    """The installed packages and this tool: a change of one may change any part."""
    packages = sorted((d.metadata["Name"] or "", d.version,
                       d.read_text("direct_url.json") or "")
                      for d in metadata.distributions())
    return packages, tool_hash()


def installed_hash():
    return hashlib.sha256(repr(installed()).encode()).hexdigest()


@functools.cache
def tool_hash():
    """The version of this tool: the hash of its sources and its reference."""
    digest = hashlib.sha256()
    for file in sorted([*_TOOL.rglob("*.py"), _TOOL / "materials.json"]):
        digest.update(file.read_bytes())
    return digest.hexdigest()


@functools.cache
def _library(filename):
    """True for code that installed() covers and for the standard library."""
    path = Path(filename).resolve()
    return (filename.startswith("<frozen") or "site-packages" in path.parts
            or "dist-packages" in path.parts
            or path.is_relative_to(_STDLIB) or path.is_relative_to(_TOOL))


def _library_module(module):
    if module.__name__ in sys.builtin_module_names:
        return True
    files = [module.__file__] if getattr(module, "__file__", None) else \
        list(getattr(module, "__path__", ()))
    return bool(files) and all(map(_library, files))
