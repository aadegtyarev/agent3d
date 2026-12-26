"""A project plugs into the tool with one file: checks.py.

It lies in the project's own repository, next to the model, and has load(),
which returns (scene, states, requests); it may have assemble(params) with
PARAMETERS, and VARIANTS. The projects in examples/ show how.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import importlib.util
import sys
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path

FILE = "checks.py"

_NEEDED = {"state", "group", "paths", "limit_mm3"}
_OPTIONAL = {"scene", "every_path"}


def open_project(path="."):
    """The module of a project, from its folder or from the .py file itself."""
    file = Path(path).resolve()
    if file.is_dir():
        file = file / FILE
    if file.suffix != ".py" or not file.is_file():
        raise ValueError(f"no project at {path}: expected a folder with {FILE} "
                         "or a .py file")
    # Python's bytecode cache misses an edit made within the same second.
    sys.dont_write_bytecode = True
    # The project imports the model that lies next to it.
    sys.path.insert(0, str(file.parent))
    name = f"checks_{sha256(str(file).encode()).hexdigest()[:8]}"
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        with redirect_stdout(sys.stderr):  # stdout is for the answer
            spec.loader.exec_module(module)
    except Exception as error:
        raise ValueError(f"{file} failed to load: {type(error).__name__}: {error}") from error
    if not callable(getattr(module, "load", None)):
        raise ValueError(f"{file} has no load()")
    return module


def read(module, params=None):
    """(scene, states, requests) of a project, the requests checked.

    Only the mistakes that would otherwise give a confusing error or an
    answer that means nothing are looked for here.
    """
    if params and not hasattr(module, "assemble"):
        raise ValueError("this project cannot be assembled with other parameters: "
                         "it has no assemble()")
    with redirect_stdout(sys.stderr):
        scene, states, requests = module.assemble(params) if params else module.load()
    for one in (scene, *(r["scene"] for r in requests.values() if "scene" in r)):
        _contained(one)
    for name, request in requests.items():
        problem = _problem(states, request)
        if problem:
            raise ValueError(f"request {name!r}: {problem}")
    return scene, states, requests


def _contained(scene):
    """The bounds of a solid must hold it: pairs are first judged by them."""
    for part in scene.instances:
        if part.shape is None:
            continue
        try:
            from .assembly import cad
        except ImportError as error:
            raise ValueError(f"a body with a CAD shape needs the extra [cad]: {error}")
        real = cad.bounds(part.shape)
        if any(part.bounds[i] > real[i] + 1e-4 or part.bounds[i + 1] < real[i + 1] - 1e-4
               for i in (0, 2, 4)):
            raise ValueError(f"the bounds of {part.id!r} do not contain its shape, "
                             f"which spans {[round(v, 3) for v in real]}")


def _problem(states, request):
    unknown, missing = set(request) - _NEEDED - _OPTIONAL, _NEEDED - set(request)
    if unknown or missing:
        return f"unknown keys {sorted(unknown)}, missing keys {sorted(missing)}"
    if request["state"] not in states:
        return f"no state {request['state']!r}; the states are {sorted(states)}"
    if not request["paths"]:
        return "no paths to try"
    absent = [key for key in request["group"]
              if key not in states[request["state"]].installed]
    if absent:
        return f"the group is not installed in its state: {absent}"
    return None
