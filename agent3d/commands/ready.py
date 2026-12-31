"""`agent3d run` (the plugins of the tool and of a project) and `agent3d ready` (the run before printing)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import importlib.util
import io
import inspect
from argparse import Namespace
from pathlib import Path

from agent3d import ask, fastening, project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.commands import brief as lines_of, check, printing
from agent3d.commands.ask import _answer, _load

FOUND, FAILED = 3, 4
"""the exit codes of a run that found something, and of a plugin that failed"""
FOLDER = "plugins"
"""next to model3d.py: a file NAME.py with check(model, *args) -> findings"""
SHIPPED = Path(__file__).parent.parent / "plugins"
"""the plugins of agent3d, the same contract, each with a test"""
ONCE = ("ways", "held", "printing")
"""the sources that do not depend on the state"""
TOOL, PROJECT = "agent3d, tested", "project, not tested"


def _files(folder):
    """The plugins of the project in this folder: name -> file."""
    return {file.stem: file for file in sorted((Path(folder) / FOLDER).glob("[!_]*.py"))}


def _plugins(folder):
    """name -> (file, origin); a plugin of the project shadows the one of the tool."""
    found = {file.stem: (file, TOOL) for file in sorted(SHIPPED.glob("[!_]*.py"))}
    return found | {name: (file, PROJECT + (", shadows agent3d's" if name in found else ""))
                    for name, file in _files(folder).items()}


def _finding(one):
    """A finding, a string or {what, at}, as one line."""
    if not isinstance(one, dict):
        return str(one)
    at = one.get("at")
    where = ", ".join(f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in at) \
        if isinstance(at, (list, tuple)) else at
    return f"{one['what']}" + (f" at {where}" if where else "")


def _module(file):
    spec = importlib.util.spec_from_file_location(f"agent3d_plugin_{file.stem}", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _checked(model, file, *args):
    """(what the plugin printed, its findings as lines, whether it failed); an error of it is
    one line."""
    printed, failed = io.StringIO(), False
    try:
        with contextlib.redirect_stdout(printed):
            found = [_finding(one) for one in _module(file).check(model, *args)]
    except (Exception, SystemExit) as error:  # the plugin's code: whatever it does, one line
        line = getattr(error.__traceback__.tb_next, "tb_lineno", None) if error.__traceback__ else None
        found, failed = [f"{file.name}{f' line {line}' if line else ''}: {type(error).__name__}: "
                         f"{error}"], True
    return printed.getvalue().splitlines(), found, failed


def run(args):
    """Answers: what a plugin finds. A plugin is a file NAME.py with a docstring (what it
    answers, the arguments, what it does not prove) and check(model, *args): it prints numbers
    and returns the problems, each a string or a dict with `what` and `at` (a point). model is
    what agent3d.load() returns. The project's own are in plugins/ next to model3d.py; the
    tool brings its own, tested ones. A plugin of the project with the name of one of the tool
    shadows it. A plugin that pays off for any project belongs in agent3d/plugins/ (a PR with
    a test on a model with a known answer).

    Without NAME: the plugins and their origin. NAME --help: what it answers. NAME [ARG ...]:
    runs it, ARG as strings (the options of agent3d go before NAME); what it prints, then one
    line per problem; exit 3 when there are problems, 0 when none, 4 when the plugin itself
    failed (its error is the one line)."""
    folder = Path(args.project or ".")
    plugins = _plugins(folder.parent if folder.suffix == ".py" else folder)  # no model needed
    if not args.task:
        rows = [dict(plugin=name, origin=origin, about=_about(file))
                for name, (file, origin) in plugins.items()]
        return _answer(args, rows)
    name, *more = args.task
    if name not in plugins:
        raise Refusal(NOT_FOUND, f"no plugin {name!r}", plugins=sorted(plugins))
    file, origin = plugins[name]
    if "--help" in more or "-h" in more:
        args.brief = lambda record: record["help"]
        return {"help": f"{name} ({origin})\n\n{inspect.getdoc(_module(file))}"}
    printed, found, failed = _checked(_load(args), file, *more)
    args.brief = lambda record: "\n".join(
        record["printed"] + (record["findings"] or [f"{name}: nothing found"]))
    return {"printed": printed, "findings": found, "failed": failed}, \
        FAILED if failed else FOUND if found else 0


def _about(file):
    """The first line of the docstring of the plugin."""
    try:
        return (inspect.getdoc(_module(file)) or "").split("\n")[0]
    except Exception as error:
        return f"does not load: {type(error).__name__}: {error}"


def _overlaps(model):
    """The pairs that overlap and are not declared to, and those that could not be told."""
    return [f"{row['a'] and row['a'] + ' / ' + row['b'] or 'state'}: not known, {row['unknown']}"
            if row["mm3"] is None else
            f"{row['a']} / {row['b']}: {row['mm3']} mm3, {row['depth_mm']} mm deep, at "
            f"{', '.join(f'{v:g}' for v in row['at'])}" + (f", {row['clears']}" if row["clears"] else "")
            for row in ask.overlaps(model) if row["declared"] is None]


def _screws(model):
    return [f"{row['screw']}: {fault}" for row in ask.screws(model) for fault in row["faults"]]


def _thin(model):
    """Thin walls of the bodies that are made here, a bought one has its own."""
    made = lambda name: getattr(model.bodies[name].body, "made", None) != "bought"
    return [f"{row['body']}: wall {row['mm']} mm over {row['area_mm2']} mm2 at "
            f"{', '.join(f'{v:g}' for v in row['at'])}" for row in ask.thin(model) if made(row["body"])]


def _check(args):
    """The answer of `check` on the ways and the apart: requests of the project (what `overlaps`
    says of the bodies at rest, `assembled:`, is left out)."""
    module = project.open_project(args.project)
    _, _, requests = project.read(module, args.params, args.model)
    ways = [name for name in requests if not name.startswith(project.ASSEMBLED)]
    if not ways:
        raise Refusal(BAD_REQUEST, "no ways declared")
    own = Namespace(**{**vars(args), "request": ways, "stage": None, "report": None,
                       "since": None})
    return check.run_model(module, own)[0]


def _ways(answer):
    """What `check` finds on the ways the project declares, on each state taken apart and on the
    access of the screwdriver to each screw (not the rest of it); a graze under the volume floor
    of `overlaps` is none."""
    return lines_of.lines([row for row in answer["problems"] if not (
        row["request"].startswith("screw:") and (
            row["what"].get("reason") == fastening.NO_HOLE  # `screws` says that
            or row["what"].get("overlap_mm3", ask.LEAST_MM3) < ask.LEAST_MM3))])


def _held(answer):
    """The parts with a free way that nothing declared holds, a line each."""
    return [f"{row['model'] + ' ' if row.get('model') else ''}{' + '.join(row['bodies'])}: leaves by "
            f"{', '.join(row['leaves'])} and nothing declared holds it: draw the fastening or say "
            'it, Pair(part, to, "held", why)' for row in answer.get("not_held", ())]


def _no_source(answer):
    """The item of `not checked` for the bought bodies with no source of their size."""
    names = answer.get("no_source", ())
    more = f" +{len(names) - 3}" if len(names) > 3 else ""
    return [f"sizes of {len(names)} bought bodies with no source ({', '.join(names[:3])}{more})"] \
        if names else []


def _printing(args):
    """What `printing` finds; a short overhang is not one, and `thin` has the thin walls."""
    own = Namespace(**{**vars(args), "state": args.state, "body": [], "printer": None})
    rows = printing.printing(own)["problems"]
    return [f"{row['body']}: {row['kind']} {row.get('value_mm', row.get('value_mm2'))}"
            + (f" x{row['count']}" if row["count"] > 1 else "")
            + (f" at {', '.join(f'{v:g}' for v in row['at'])}" if row.get("at") else "")
            for row in rows if row["kind"] not in ("small_overhangs", "thin_wall")]


def _sources(args, model, checked):
    """name -> the work that finds lines, for the model of one state; args are those of the
    command, whatever its state: the ways, the held and the printing are of all states. `check`
    runs once, for both ways and held: its answer is kept in `checked`."""
    answer = lambda: checked[0] if checked else (checked.append(_check(args)), checked[0])[1]
    sources = {"overlaps": lambda: _overlaps(model), "ways": lambda: _ways(answer()),
               "held": lambda: _held(answer()),
               "screws": lambda: _screws(model), "thin": lambda: _thin(model),
               "printing": lambda: _printing(args)}
    sources |= {name: lambda file=file: _checked(model, file)[1] for name, file in _files(model.cache.parent).items()}
    return sources


def _models(args):
    """(args, model) of --state, of the only state, or of each state of the project."""
    try:
        return [(args, _load(args))]
    except Refusal as several:
        if args.state or "states" not in several.record:
            raise
        own = [Namespace(**{**vars(args), "state": name}) for name in several.record["states"]]
        return [(one, _load(one)) for one in own]


def ready(args):
    """Answers: is the product fit to print. The one run before printing, for what the questions
    (`overlaps`, `screws`, `thin`, `fit`, ...) answer one at a time while you edit: bodies that
    overlap and are not declared to (or cannot be told), screws, thin walls, what the printer
    will not print (`printing`), every plugin of the project (`run`) and what `check` finds
    of the ways the project declares, of each state taken apart (every part must come out by a
    straight move, else `disassemble`), of the access of the screwdriver to each screw and of
    the parts that nothing declared holds (`held`). A project with several states is run in
    each; a finding of several states is given once, with them. It prints only findings, a
    line each, `source [states]: finding`; the last line says what was not checked (nothing
    declared to check, bought bodies with no source of their size).
    Exit 3 when something is found, 0 when not. It takes minutes on a large model: run it
    once when a series of changes is done and again after the fixes, until it finds nothing
    or the owner accepts each line in writing. While editing, ask the question of the change
    (seconds)."""
    runs = _models(args)
    found, skipped, checked = [], [], []
    for number, (own, model) in enumerate(runs):
        state = [model.state.name] if len(runs) > 1 else []
        sources = _sources(args, model, checked)
        if number:  # these do not depend on the state: once, with no label
            for once in ONCE:
                sources.pop(once)
        if not model.scene.screws:
            sources.pop("screws"), skipped.append("screws (none declared)")
        for source, work in list(sources.items()):
            if source not in sources:
                continue
            states = [] if source in ONCE else state
            try:
                found += [dict(source=source, states=states, what=line) for line in work()]
            except Refusal as refusal:
                skipped.append(f"{source}{_label(states)} ({refusal.record['reason']})")
                if source == "ways":  # `held` has the same answer to wait for
                    sources.pop("held", None)
    skipped = list(dict.fromkeys(skipped)) + (_no_source(checked[0]) if checked else [])
    found = _merged(found)
    args.brief = lambda record: "\n".join(
        [*(f"{row['source']}{_label(row['states'])}: {row['what']}" for row in record["findings"]),
         *([] if record["findings"] else ["nothing found"]),
         *([f"not checked: {', '.join(record['not_checked'])}"] if record["not_checked"] else [])])
    return {"findings": found, "not_checked": skipped}, FOUND if found else 0


def _merged(found):
    """One row per source and finding, with every state it was found in."""
    states = {}
    for row in found:
        states.setdefault((row["source"], row["what"]), []).extend(row["states"])
    return [dict(source=source, states=names, what=what) for (source, what), names in states.items()]


def _label(names):
    """ [a, b, c +2]: the states of a finding, the first three by name."""
    more = f" +{len(names) - 3}" if len(names) > 3 else ""
    return f" [{', '.join(names[:3])}{more}]" if names else ""
