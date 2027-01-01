"""`agent3d quick`: the quick questions of what changed since the last `ready`, in seconds."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import time
from argparse import Namespace
from pathlib import Path

from agent3d import ask, fastening, project
from agent3d.checks import incremental, runner
from agent3d.common import build, command_line, options
from agent3d.answer import Refusal
from agent3d.commands import requests as asked
from agent3d.commands.ready import FOUND, ONCE, _files, _line, _merged, _sources, _ways
from agent3d.checks.engine import AT_RISK, BLOCKED

ASKED = ("overlaps", "screws", "thin", "printing")
"""the sources of `ready` that `quick` runs, on the changed bodies"""
NOT_QUICK = (project.APART, "screw:", project.ASSEMBLED)
"""the requests that are left for `ready`: whole states taken apart, the access of screwdrivers"""


def quick(args):
    """Answers: what the quick questions say of the bodies that changed since the last `ready`
    of the model (its kept report in .cache/, beside model3d.py), in seconds, and what is left
    for `ready`. Run it after each edit; run `ready` once when all the edits are done.

    The changed bodies are those whose shape, pose, `Body`, `Pair` or `Screw` differ from the
    report, new and removed ones too. On them only: `overlaps` with their neighbours, `thin`,
    `printing` of the printed ones, `screws` that touch them, the wires and the declared ways
    that name them (a way by its first straight move, no search). No report kept: all bodies.
    Nothing changed: nothing is run. Left for `ready` are the order of taking apart (`apart:`),
    the screwdriver's access, the plugins, strength, heat and drop, each with its command.
    Exit 3 when something is found. `fit` asks about a box you name: it stays yours."""
    args.brief = _text
    module = project.open_project(args.project)
    scene, states, requests = build(module, args)
    file = asked.kept(module, scene)[1]
    old = runner.last_report(file)
    names = {part.id for part in scene.instances}
    touched = names if old is None else incremental.changed(old["geometry"], incremental.versions(scene))
    here, gone = sorted(touched & names), sorted(touched - names)
    since = old and time.strftime("%d.%m %H:%M", time.localtime(file.stat().st_mtime))
    found, ran = [], []
    if here:
        only = None if old is None else set(here)
        runs = _models(args, module, scene, states, only)
        for own, model in runs:
            mine = None if old is None else only & set(model.bodies)
            states_of = [model.state.name] if len(fastening.declared(states)) > 1 else []
            for source, work in _sources(args, own, model, None, mine).items():
                if source in ASKED and not (source in ONCE and source in ran):  # printing is of no state
                    try:
                        found += [dict(source=source, states=states_of, what=line, check=check,
                                       severity=_severity(line)) for line, check in work()]
                        ran.append(source)
                    except Refusal:  # nothing of the kind to ask about (no printed body)
                        pass
        found += _requests(args, scene, states, requests, old, touched, ran)
    found = [dict(row, check=row["check"].split("; ")[0]) if row.get("check") else row  # one of the states
             for row in _merged(found)]
    return {"since": since, "bodies": len(names), "changed": here, "removed": gone, "findings": found,
            "ran": list(dict.fromkeys(ran)), "left": _left(args, module, scene, requests)}, \
        FOUND if found else 0


def _models(args, module, scene, states, only):
    """(args, model) of --state or of each state that holds a changed body, from the one build:
    a large model has many states, and building it takes seconds."""
    names = [args.state] if args.state else [
        name for name, state in fastening.declared(states).items() if only is None or only & set(state.installed)]
    return [(Namespace(**{**vars(args), "state": name}), ask.in_one_state(module, scene, states, name))
            for name in names]


def _severity(line):
    return BLOCKED if getattr(line, "kind", None) else AT_RISK


def _requests(args, scene, states, requests, old, touched, ran):
    """The findings of the wires and the declared ways that a change touches; a way is asked by
    its first move. They join `ran`."""
    mine = {name: {**one, **({"paths": one["paths"][:1]} if "paths" in one else {})}
            for name, one in requests.items() if not name.startswith(NOT_QUICK)}
    results = (old or {}).get("results", {})
    wires = {name: one for name, one in mine.items() if "wire" in one}
    chosen = [*incremental.select(results, touched, scene, states, {n: r for n, r in mine.items() if n not in wires}),
              *(name for name, one in wires.items()  # not every wire of a state that holds a changed body
                if name not in results or incremental.dependencies(results[name]) & touched
                or touched & {one["wire"], *next(p.wire.ends for p in scene.instances if p.id == one["wire"])})]
    if not chosen:
        return []
    ran.append(f"ways and wires ({len(chosen)})")
    found = runner.run_requests(scene, states, {name: mine[name] for name in chosen}, **options(args))
    here = lambda command, *rest, **more: command_line(args, command, *rest)
    return [dict(source="ways", states=[], what=line, check=check, severity=_severity(line))
            for line, check in _ways({"requests": asked._problems(found)}, here)]


def _left(args, module, scene, requests):
    """(what, its command) of the questions that `quick` leaves, those of one command together."""
    apart = sum(name.startswith(project.APART) for name in requests)
    plugins = _files(Path(module.__file__).parent)
    every = [("apart: of %d states" % apart, "ready") if apart else None,
             ("the access of screwdrivers", "ready") if any(name.startswith("screw:") for name in requests) else None,
             ("plugins " + ", ".join(plugins), "ready") if plugins else None,
             ("strength", "strength") if scene.loads or scene.limits else None,
             ("heat", "heat") if scene.heat else None, ("drop", "drop") if scene.drop else None]
    return [(", ".join(what for what, one in filter(None, every) if one == command), command_line(args, command))
            for command in dict.fromkeys(one[1] for one in filter(None, every))]


def _text(record):
    """Only the problems, then what was run and what is left for `ready`."""
    names, more = record["changed"], len(record["changed"]) - 5
    changed = (f"{len(names)} of {record['bodies']} bodies changed since the ready of {record['since']}"
               + (f" ({', '.join(names[:5])}{f' +{more}' * (more > 0)})" if names else "")
               if record["since"] else f"no ready kept: all {record['bodies']} bodies")
    removed = f"; removed: {', '.join(record['removed'])}" if record["removed"] else ""
    lines = [f"quick: {len(record['findings']) or 'nothing'} found, {changed}{removed}",
             *map(_line, record["findings"]),
             f"ran: {', '.join(record['ran'])}" if record["ran"] else "nothing changed: nothing was run",
             *(f"left: {what} \u2192 {command}" for what, command in record["left"])]
    return "\n".join(lines)
