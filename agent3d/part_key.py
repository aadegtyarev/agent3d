"""The key of a part: it changes when anything the part depends on does.

Starting from the function of the part, its code is searched for names. Every
name is looked up in every loaded module of the project, whatever object it is
read from, and in the library modules met on the way; what is found goes into
the key, and a function found this way is searched in turn, until nothing new
is found. A name that only happens to be the same costs a needless rebuild,
never an outdated part.

A class of the project is followed like a function: its metaclass and qualname,
its own namespace (functions by their code, plain values) and its bases; an
object of it by pickle's usual reduce. What a dataclass or a NamedTuple makes
for itself is code like any other.

The installed packages are in the key. This tool counts as one of them (its functions
are not followed: they read files and globals that change from run to run), but in
place of its version the key holds the sources of agent3d.build and of the modules of
the tool that the part reaches (a module, a function or a class of it), with what these
import in the tool: an update of a command, the screen or the guide keeps the parts.

A part has no key, and is built every time, when it uses what cannot be
followed: getattr() or eval(), a file, the environment, time or chance, a
class or an object whose content is one of these or cannot be pickled.

Not detected: a file read inside an installed package on the project's
behalf, a setting deep inside such a package, and state that a part changes
while another one is built.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import ast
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


def part_key(function, modules=True):
    """The hash of everything the function depends on.

    Unfollowable, with the reason, when that cannot be said. modules: a name is looked up in every
    loaded module of the project; False (a plugin): only where the function and what it reaches
    are defined, a name of the project's own modules it does not import means nothing to it.
    """
    digest = hashlib.sha256(repr((sys.version_info[:2], packages())).encode())
    reached, names, texts, seen, walked = [], {"__getattr__"}, set(), set(), 0
    try:
        digest.update(_content(function, reached))
        while walked < len(reached):
            new, walked = reached[walked:], len(reached)
            for one in new:
                if isinstance(one, types.FunctionType):
                    more, said = _code(one.__code__, one.__globals__, digest, reached, one.__doc__)
                    names |= more
                    texts |= said
                    digest.update(_content(_own(one), reached))
                elif isinstance(one, type):
                    digest.update(_content(_shape(one), reached))
            if names & _UNSEEN:
                raise Unfollowable(f"it uses {', '.join(sorted(names & _UNSEEN))}")
            for name, place, space in _found(names | texts, reached, modules):
                if (name, place) not in seen:
                    seen.add((name, place))
                    digest.update(name.encode() + _content(space[name], reached))
        digest.update(_code_hash(("agent3d.build", *sorted(one.__name__ for one in reached
                                                           if isinstance(one, types.ModuleType)
                                                           and _is_tool(getattr(one, "__file__", None))))).encode())
    except Unfollowable:
        raise
    except Exception as error:  # what cannot be read cannot be followed either
        raise Unfollowable(f"{type(error).__name__}: {error}") from error
    return digest.hexdigest()[:20]


def _found(names, reached, modules=True):
    """Where the names are defined: (name, the place of the namespace, the namespace)."""
    owners = [module for _, module in sorted(sys.modules.items())
              if modules and isinstance(module, types.ModuleType) and not _library_module(module)]
    owners += reached + [builtins]
    spaces = [(one, one.__globals__ if isinstance(one, types.FunctionType) else vars(one))
              for one in owners]
    # vars() of a class is a new object at each call: its owner is its place
    return [(name, id(space) if type(space) is dict else id(owner), space)
            for name in sorted(names) for owner, space in spaces if name in space]


def _own(function):
    """The values a function carries itself."""
    return (function.__defaults__, function.__kwdefaults__, function.__dict__,
            [cell.cell_contents for cell in function.__closure__ or ()])


def _shape(cls):
    """What a class of the project is: its metaclass, name, bases and own namespace, but not
    what Python adds that changes from run to run or tells nothing (its docstring, the line it
    stands on, the registers of ABC and of weak references) and not its module, which is named
    by the path of the project: a function does not depend on it either."""
    skipped = ("__doc__", "__dict__", "__weakref__", "__firstlineno__", "_abc_impl", "__module__")
    return (type(cls), cls.__qualname__, cls.__bases__,
            sorted((name, value) for name, value in vars(cls).items() if name not in skipped))


def _code(code, space, digest, reached, doc=None):
    """Put the bytecode into the key; return (the names that it uses, the names that its text
    constants may mean). A text constant may name something, and so may the fields of a
    format, but it is no use of what it says (a word of `_UNSEEN` in a text is no getattr); the docstring, doc, does not. What the code imports is imported
    here, so that its names can be found.
    """
    digest.update(repr((code.co_code, code.co_names, code.co_varnames, code.co_argcount,
                        code.co_posonlyargcount, code.co_kwonlyargcount, code.co_flags,
                        code.co_exceptiontable)).encode())
    names, texts = set(code.co_names), set()
    instructions = list(dis.get_instructions(code))
    for position, instruction in enumerate(instructions):
        if instruction.opname == "IMPORT_NAME":
            level, listed = (one.argval for one in instructions[position - 2:position])
            module = __import__(instruction.argval, space, None, listed or (), level)
            digest.update(_content(module, reached))
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            more, said = _code(constant, space, digest, reached)
            names |= more
            texts |= said
            continue
        digest.update(_content(constant, reached))
        if isinstance(constant, str) and constant != doc:
            texts |= {constant, *(re.findall(r"\w+", constant) if "{" in constant else ())}
    return names, texts


def _content(value, reached):
    """The bytes of a value; the functions and modules in it are reached."""
    buffer = io.BytesIO()
    _Content(buffer, reached).dump(value)
    return buffer.getvalue()


class _Content(pickle.Pickler):
    """Pickles anything but code: a function or a class of the project is replaced by its
    number among those reached (a class is then searched by `_shape`), a module by its name."""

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
                self._tool(thing)
                return tuple, ([thing.__code__.co_qualname, _own(thing)],)
            return str, (f"function {self._number(thing)}",)
        if isinstance(thing, (staticmethod, classmethod)):  # in a namespace of a class
            return tuple, ([type(thing).__name__, thing.__func__],)
        if isinstance(thing, (property, functools.cached_property)):
            return tuple, ([type(thing).__name__, *(getattr(thing, name) for name in (
                "fget", "fset", "fdel", "func", "attrname") if hasattr(thing, name))],)
        if isinstance(thing, types.MemberDescriptorType):  # a slot of a class
            return str, (thing.__name__,)
        if isinstance(thing, types.MappingProxyType):
            return dict, (dict(thing),)
        if isinstance(thing, types.MethodType):
            return tuple, ([thing.__self__, thing.__func__],)
        if isinstance(thing, types.BuiltinMethodType) and not isinstance(
                thing.__self__, (types.ModuleType, type(None))):
            return tuple, ([thing.__self__, thing.__name__],)
        if isinstance(thing, type) and thing.__module__ != "builtins":
            # A class of a compiled library may name a module that is not loaded.
            package = thing.__module__.partition(".")[0]
            if not _library_module(sys.modules.get(thing.__module__) or sys.modules[package]):
                return str, (f"class {self._number(thing)}",)
            self._tool(thing)
            return str, (f"{thing.__module__}.{thing.__qualname__}",)
        if type(thing).__name__ == "nb_func" and _library_module(sys.modules[thing.__module__]):
            # A function of the CAD kernel, which cannot be pickled.
            return str, (f"{thing.__module__}.{thing.__name__}",)
        return NotImplemented

    def _tool(self, thing):
        """What the tool's own code is asked for is a module reached: its sources are in the key."""
        if _is_tool(getattr(sys.modules.get(thing.__module__), "__file__", None)):
            self._number(sys.modules[thing.__module__])

    def _number(self, thing):
        """The place of a function or a module among those reached."""
        for number, one in enumerate(self.reached):
            if one is thing:
                return number
        self.reached.append(thing)
        return len(self.reached) - 1


@functools.cache
def packages():
    """The installed packages but this tool: a change of one may change any answer."""
    return sorted((d.metadata["Name"] or "", d.version, d.read_text("direct_url.json") or "")
                  for d in metadata.distributions() if d.metadata["Name"] != "agent3d")


def installed():
    """The installed packages and this tool: a change of one may change any part."""
    return packages(), tool_hash()


def installed_hash():
    return hashlib.sha256(repr(installed()).encode()).hexdigest()


def checks_hash():
    """What the answers of the checks depend on: the installed packages and the sources of
    what agent3d.checks and the judgement of a printed part (printing/analysis.py) import,
    however deep. A change of a command, the screen, the guide
    or the skill is not in it."""
    code = _code_hash(("agent3d.checks", "agent3d.printing.analysis", *(f"agent3d.checks.{file.stem}"
                                           for file in sorted((_TOOL / "checks").glob("*.py")))))
    return hashlib.sha256(repr((packages(), code)).encode()).hexdigest()


@functools.cache
def _code_hash(roots):
    """The hash of the sources of the modules of the tool, and of what they import in it, that
    the roots name, and of the data they read."""
    digest = hashlib.sha256((_TOOL / "materials.json").read_bytes())
    todo, done = list(roots), {}
    while todo:
        name = todo.pop()
        if name not in done:
            done[name], found = _module(name)
            todo += found
    digest.update(repr(sorted(done.items())).encode())
    return digest.hexdigest()


@functools.cache
def _module(name):
    """(the hash of the source of a module of the tool, the modules of the tool it imports,
    with its package); the imports anywhere in it, a lazy one too."""
    file = _TOOL.parent.joinpath(*name.split("."))
    file = file.with_suffix(".py") if file.with_suffix(".py").is_file() else file / "__init__.py"
    if not file.is_file():
        return None, ()
    here = name if file.name == "__init__.py" else name.rpartition(".")[0]
    found = {name.rpartition(".")[0]} - {""}
    for node in ast.walk(ast.parse(file.read_bytes())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(here.split(".")[:len(here.split(".")) - node.level + 1]
                            + ([node.module] if node.module else [])) if node.level else node.module
            found |= {base, *(f"{base}.{alias.name}" for alias in node.names)}
    return hashlib.sha256(file.read_bytes()).hexdigest(), tuple(sorted(
        one for one in found if one.partition(".")[0] == "agent3d"))


def _is_tool(filename):
    return bool(filename) and Path(filename).resolve().is_relative_to(_TOOL)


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
