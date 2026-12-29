"""`agent3d run` (the checks of a project) and `agent3d ready` (the run before printing)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import importlib.util
import inspect
from argparse import Namespace
from pathlib import Path

from agent3d import ask, project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.commands import brief as lines_of, check, printing
from agent3d.commands.ask import _answer, _load

FOUND = 3
"""the exit code of a run that found something"""
FOLDER = "checks"
"""next to model3d.py: a file NAME.py with check(model, *args) -> findings"""


def _files(model):
    return sorted((model.cache.parent / FOLDER).glob("*.py"))


def _finding(one):
    """A finding, a string or {what, at}, as one line."""
    if not isinstance(one, dict):
        return str(one)
    at = one.get("at")
    where = ", ".join(f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in at) \
        if isinstance(at, (list, tuple)) else at
    return f"{one['what']}" + (f" at {where}" if where else "")


def _checked(model, file, *args):
    """The findings of one check as lines; an error of the check is one line."""
    try:
        spec = importlib.util.spec_from_file_location(f"agent3d_check_{file.stem}", file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return [_finding(one) for one in module.check(model, *args)]
    except Exception as error:  # the project's code: whatever it does, one line
        line = getattr(error.__traceback__.tb_next, "tb_lineno", None) if error.__traceback__ else None
        return [f"{file.name}{f' line {line}' if line else ''}: {type(error).__name__}: {error}"]


def run(args):
    """Answers: what the project's own checks find. They are files checks/NAME.py next to
    model3d.py, each with check(model, *args) that returns a list of findings: a string, or a
    dict with `what` and `at` (a point). model is what agent3d.load() returns. A check that
    pays off for any project belongs in agent3d: report it as an issue.

    Without NAME: the checks of the project and what each is for (the first line of its
    docstring). With NAME [ARG ...]: runs that check, ARG as strings (put -- before one that
    begins with a dash), one line per finding; exit 3 when there are findings, 0 when none."""
    model = _load(args)
    files = {file.stem: file for file in _files(model)}
    if not args.task:
        rows = [dict(check=name, about=_about(file)) for name, file in files.items()]
        return _answer(args, rows, *([] if rows else [
            f"no checks: write {FOLDER}/NAME.py next to model3d.py with check(model, *args) "
            "returning a list of findings"]))
    name, *more = args.task
    if name not in files:
        raise Refusal(NOT_FOUND, f"no check {name!r}", checks=sorted(files))
    found = _checked(model, files[name], *more)
    args.brief = lambda record: "\n".join(record["findings"] or [f"{name}: nothing found"])
    return {"findings": found}, FOUND if found else 0


def _about(file):
    """The first line of the docstring of the check, or of the file."""
    spec = importlib.util.spec_from_file_location(f"agent3d_about_{file.stem}", file)
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return (inspect.getdoc(module.check) or inspect.getdoc(module) or "").split("\n")[0]
    except Exception as error:
        return f"does not load: {type(error).__name__}: {error}"


def _overlaps(model):
    return [f"{row['a']} / {row['b']}: {row['mm3']} mm3, {row['depth_mm']} mm deep, at "
            f"{', '.join(f'{v:g}' for v in row['at'])}" + (f", {row['clears']}" if row["clears"] else "")
            for row in ask.overlaps(model) if row["declared"] is None]


def _screws(model):
    return [f"{row['screw']}: {fault}" for row in ask.screws(model) for fault in row["faults"]]


def _thin(model):
    """Thin walls of the bodies that are made here, a bought one has its own."""
    made = lambda name: getattr(model.bodies[name].body, "made", None) != "bought"
    return [f"{row['body']}: wall {row['mm']} mm over {row['area_mm2']} mm2 at "
            f"{', '.join(f'{v:g}' for v in row['at'])}" for row in ask.thin(model) if made(row["body"])]


def _ways(args, model):
    """What `check` finds on the ways the project declares (not the rest of it)."""
    module = project.open_project(args.project)
    _, _, requests = project.read(module, args.params, args.model)
    ways = [name for name in requests if not name.startswith((project.ASSEMBLED, project.APART, "screw:"))]
    if not ways:
        raise Refusal(BAD_REQUEST, "no ways declared")
    own = Namespace(**{**vars(args), "request": ways, "stage": None, "report": None,
                       "since": None})
    return lines_of._lines(check._run_model(module, own)[0]["problems"])


def _printing(args):
    """What `printing` finds; a short overhang is not one, and `thin` has the thin walls."""
    own = Namespace(**{**vars(args), "state": args.state, "body": [], "printer": None})
    rows = printing.printing(own)["problems"]
    return [f"{row['body']}: {row['kind']} {row.get('value_mm', row.get('value_mm2'))}"
            + (f" x{row['count']}" if row["count"] > 1 else "")
            + (f" at {', '.join(f'{v:g}' for v in row['at'])}" if row.get("at") else "")
            for row in rows if row["kind"] not in ("small_overhangs", "thin_wall")]


def ready(args):
    """Answers: is the product fit to print. The run before printing: bodies that overlap and
    are not declared to, the ways the project declares (what `check` says of them), screws,
    thin walls, what the printer will not print (`printing`) and every check of the project
    (`run`). It prints only findings, a line each, `source: finding`; the last line says what
    was not checked (nothing declared to check). Exit 3 when something is found, 0 when not.
    It takes a minute or more on a large model; one question at a time is quicker."""
    model = _load(args)
    sources = {"overlaps": lambda: _overlaps(model), "ways": lambda: _ways(args, model),
               "screws": lambda: _screws(model), "thin": lambda: _thin(model),
               "printing": lambda: _printing(args)}
    sources |= {file.stem: lambda file=file: _checked(model, file) for file in _files(model)}
    found, skipped = [], []
    if not model.scene.screws:
        sources.pop("screws"), skipped.append("screws (none declared)")
    for source, work in sources.items():
        try:
            found += [dict(source=source, what=line) for line in work()]
        except Refusal as refusal:
            skipped.append(f"{source} ({refusal.record['reason']})")
    args.brief = lambda record: "\n".join(
        [*(f"{row['source']}: {row['what']}" for row in record["findings"]),
         *([] if record["findings"] else ["nothing found"]),
         *([f"not checked: {', '.join(record['not_checked'])}"] if record["not_checked"] else [])])
    return {"findings": found, "not_checked": skipped}, FOUND if found else 0
