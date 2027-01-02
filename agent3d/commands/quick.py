"""`agent3d quick`: the quick questions of what changed since the last `ready`, in seconds."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import time
from argparse import Namespace
from pathlib import Path

from agent3d import ask, fastening, forking, project
from agent3d.part_key import checks_hash
from agent3d.checks import incremental, runner
from agent3d.common import build, command_line, options
from agent3d.commands import plugins, requests as asked, rules
from agent3d.commands.ready import FOUND, _line, _merged, _over, _ways, envelopes, still
from agent3d.checks.engine import AT_RISK, BLOCKED
from agent3d.scene import sketches

ASKED = ("overlaps", "screws", "thin", "printing")
"""the sources of `ready` that `quick` runs, on the changed bodies"""
NOT_QUICK = (project.APART, "screw:", project.ASSEMBLED)
"""the requests that are left for `ready`: whole states taken apart, the access of screwdrivers"""


def quick(args):
    """Answers: what the quick questions say of the bodies that changed since the last `ready`
    of the model (its kept report in .cache/, beside model3d.py), in seconds, and what is left
    for `ready`. Run it after each edit; run `ready` once when all the edits are done.

    The changed bodies are those whose shape, pose, `Body`, printing settings, `Pair` or `Screw`
    differ from the last `ready` that asked every state and finished (a partial or a failed run
    does not move it), new and removed ones too; a state that says something else counts all its
    bodies as changed. On them only: `overlaps` with their neighbours, `thin`,
    `printing` of the printed ones, `screws` that touch them, the wires and the declared ways
    that a change touches (their own straight moves, no search). Always asked, for it costs nothing:
    the envelopes of GROUPS. No such `ready`: all bodies.
    Nothing changed: nothing is run; a check that was refused is said under `not checked`. Left for `ready` are the order of taking apart (`apart:`),
    the screwdriver's access, the plugins of whole models, strength, heat and drop, each with its command.
    Exit 3 when something is found. `fit` asks about a box you name: it stays yours."""
    args.brief = _text
    plugins.fresh()
    forking.LOCK = False  # a quick question never waits behind the hour of a `ready`
    try:
        return _quick(args)
    finally:
        forking.LOCK = True


def _quick(args):
    module = project.open_project(args.project)
    scene, states, requests = build(module, args)
    file = asked.baseline(asked.kept(module, scene.model)[1])
    old = runner.last_report(file)
    plugins.RECORDED.update((old or {}).get("pair_keys", {}))
    names = {part.id for part in scene.instances}
    now, before = asked.seen(module, scene, states), (old or {}).get("seen", {})
    touched = names if old is None else incremental.changed(old["geometry"], incremental.versions(scene)) | {
        name for name, print_ in now["printing"].items() if before.get("printing", {}).get(name) != print_}
    moved = {name for name, print_ in now["states"].items() if before.get("states", {}).get(name) != print_}
    here, gone = sorted(touched & names), sorted(touched - names)
    since = old and time.strftime("%d.%m %H:%M", time.localtime(file.stat().st_mtime))
    runs = _models(args, module, scene, states, touched, moved)
    only = {model.state.name: set(model.bodies) if model.state.name in moved else touched & set(model.bodies)
            for _, model in runs}
    sketch = sketches(scene)
    printed = {part.id for part in scene.instances if part.id in touched and getattr(part.body, "made", None) == "printed"
               and part.id not in sketch}
    found, skipped, ran, _ = _over(args, runs, None, only, printed)
    found += _requests(args, module, scene, states, requests, old, ran)
    found += [dict(source="envelopes", states=[], what=line, check=check, severity=BLOCKED, kind=line.kind)  # bounds only: always asked
              for line, check in envelopes(scene, lambda command: command_line(args, command))]
    ran += ["envelopes"] * any(group.box for group in scene.groups.values())
    found = [dict(row, **{key: row[key].split("; ")[0] for key in ("check", "origin") if row.get(key)})  # one of the states
             for row in _merged(found)]
    return {"since": since, "bodies": len(names), "changed": here, "removed": gone, "states_changed": sorted(moved) if old else [],
            "updated": bool(old) and old.get("tool") != checks_hash(),
            "sketches": sketch, "findings": found, "not_checked": [one for one in dict.fromkeys(skipped) if not one.endswith("(none declared)")],
            "ran": list(dict.fromkeys(one.split("|")[0] for one in ran)),
            "left": _left(args, module, scene, requests), **({"rules": stale} if (stale := rules.stale(module.__file__)) else {})}, FOUND if found else 0


def _models(args, module, scene, states, touched, moved):
    """(args, model) of --state or of each state that holds a changed body or says something
    else, from the one build: a large model has many states, and building it takes seconds."""
    names = [name for name, state in fastening.declared(states).items()
             if (not args.state or name == args.state) and (name in moved or touched & set(state.installed))]
    return [(Namespace(**{**vars(args), "state": name}), ask.in_one_state(module, scene, states, name))
            for name in names]


def _severity(line):
    return BLOCKED if getattr(line, "kind", None) else AT_RISK


def _requests(args, module, scene, states, requests, old, ran):
    """The findings of the wires and the declared ways that a change touches (`runner.outdated`,
    as `ready` picks them); they join `ran`. The answers are kept beside the report of `ready`
    (`ready.MODEL.quick.json`) and in the store of what bodies meet, so the next `quick`
    computes only what its edit touched."""
    stale = set(requests) if old is None else runner.outdated(old, scene, states, requests)
    chosen = {name: requests[name] for name in sorted(stale) if not name.startswith(NOT_QUICK)}
    if not chosen:
        return []
    ran.append(f"ways and wires ({len(chosen)})|")
    cache, last = asked.kept(module, scene.model)
    found = runner.run(args.project, scene, states, chosen, store=cache and cache / "meets.sqlite",
                       last=last and last.with_suffix(".quick.json"), **options(args))["results"]
    here = lambda command, *rest, **more: command_line(args, command, *rest)
    return [dict(source="ways", states=[], what=line, check=check, severity=_severity(line))
            for line, check in _ways({"requests": asked._problems(found)}, here)]


def _left(args, module, scene, requests):
    """(what, its command) of the questions that `quick` leaves, those of one command together."""
    apart = sum(name.startswith(project.APART) for name in requests)
    whole = [name for name, file in plugins.files(Path(module.__file__).parent).items() if not plugins.kinds(file)]
    every = [("apart: of %d states" % apart, "ready") if apart else None,
             ("the access of screwdrivers", "ready") if any(name.startswith("screw:") for name in requests) else None,
             ("plugins " + ", ".join(whole), "ready") if whole else None,
             ("strength", "strength") if scene.loads or scene.limits else None,
             ("heat", "heat") if scene.heat else None, ("drop", "drop") if scene.drop else None]
    return [(", ".join(what for what, one in filter(None, every) if one == command), command_line(args, command))
            for command in dict.fromkeys(one[1] for one in filter(None, every))]


def _text(record):
    """Only the problems, then what was not checked, what was run and what is left for `ready`."""
    names, more = record["changed"], len(record["changed"]) - 5
    changed = (f"{len(names)} of {record['bodies']} bodies changed since the ready of {record['since']}"
               + (f" ({', '.join(names[:5])}{f' +{more}' * (more > 0)})" if names else "")
               + (f"; states changed: {', '.join(record['states_changed'])}" if record["states_changed"] else "")
               + ("; agent3d was updated since then" if record["updated"] else "")
               if record["since"] else f"no finished ready of all states: all {record['bodies']} bodies")
    removed = f"; removed: {', '.join(record['removed'])}" if record["removed"] else ""
    count = len(record["findings"])
    nothing = "nothing changed: nothing was run" * (not record["removed"]) or "nothing was run"
    lines = [f"quick: {count or 'nothing'} found{' in what ran' * bool(record['ran'] and not count)}, {changed}{removed}",
             *map(_line, record["findings"]),
             *([f"not checked: {', '.join(record['not_checked'])}"] if record["not_checked"] else []),
             *([f"sketch: {still(record['sketches'])}: ready blocks until "
                                  f"{'they are' if len(record['sketches']) > 1 else 'it is'} drawn"] if record["sketches"] else []),
             f"ran: {', '.join(record['ran'])}" if record["ran"] else nothing,
             *(f"left: {what} \u2192 {command}" for what, command in record["left"]),
             *filter(None, [record.get("rules")])]
    return "\n".join(lines)
