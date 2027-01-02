"""Which checks have been run for the model as it is.

The result of every checking command is kept in .cache/journal/ beside
model3d.py with the fingerprint of the model it was made for; the full `ready`
ends with what passed, what to look at and what to run.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import sys
import time
from dataclasses import fields, is_dataclass, replace
from argparse import Namespace
from types import SimpleNamespace
from hashlib import sha256
from pathlib import Path

from . import forking, pace
from .part_key import installed
from .render import PASSED
from .fastening import declared

CHECKS = ("printing", "slice", "strength", "heat", "drop", "rest", "sight", "stack", "challenge")
_PARTS = ("request", "state", "body", "case", "chain", "sight", "mesh_mm", "variant", "params",
          "printer")
"""the options that make a run one of a part, not of the whole"""
ASSEMBLY = ("overlaps", "ways", "held", "snaps")
"""the sources of `ready` that decide whether the assembly may be printed as an instruction"""
_GOOD = ("passed", "read")
"""results that nothing speaks against; read: an answer without a verdict"""

_READ = {}
"""model name or None -> what project.read() has just given"""
HEAVY = ("ready", "challenge", "disassemble", "strength", "drop", "heat", "export")
"""the commands that take minutes on a large model: how long the last run took is kept and said;
of `export` only mujoco"""


def seen(module, model, scene, states, requests):
    """Called by project.read(): the model that the running command answers about."""
    _READ[model] = module, scene, states, requests


def paced_file(args):
    """(the file that keeps the time of the runs of this model, the name to say) of a heavy
    command; None for any other."""
    if args.command not in HEAVY or args.command == "export" and args.format != "mujoco":
        return None
    file = Path(args.project).resolve()
    file = file / "model3d.py" if file.is_dir() else file
    return Path(f"{_kept(SimpleNamespace(__file__=file), args.model)}.open.json"), args.model or file.parent.name


def before(args):
    """At the start of a heavy command, one line on stderr: how long the last run of it took on
    this model and when; the time to measure this run by, none for a command that is quick."""
    if not (paced := paced_file(args)):
        return None
    forking.STAGES.clear()
    forking.KEPT.clear()
    try:
        seconds, at = json.loads(paced[0].read_text(encoding="utf-8"))["took"][args.command]
        print(f"agent3d: last {args.command} of {paced[1]}: "
              f"{f'{seconds / 60:.0f} min' if seconds >= 60 else f'{seconds:.0f} s'}, "
              f"{time.strftime('%d.%m %H:%M', time.localtime(at))}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError):  # no run of it before
        pass
    return time.monotonic()


def after(args, started):
    """Keep how long a heavy command took, in the file of the journal of the model: its `took`,
    and its `pace` per command and state (see pace.py)."""
    if started is None or not (paced := paced_file(args)):
        return
    try:
        try:
            old = json.loads(paced[0].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        seconds = time.monotonic() - started - forking.WAITED
        if not any(getattr(args, name, None) for name in _PARTS if name != "state"):  # a partial run keeps the pace
            old["pace"] = pace.recorded(old.get("pace", {}), args, seconds)
        if not any(getattr(args, name, None) for name in _PARTS):  # a part does not stand for the whole
            old["took"] = {**old.get("took", {}), args.command: [seconds, time.time()]}
        pending = Path(f"{paced[0]}.{os.getpid()}")
        paced[0].parent.mkdir(parents=True, exist_ok=True)
        pending.write_text(json.dumps(old), encoding="utf-8")
        pending.replace(paced[0])
    except (OSError, TypeError, AttributeError):  # a time not kept loses nothing
        pass


def note(args, out):
    """Keep the result of a checking command; end a full `ready` with the list.
    A failure here never loses the answer: it says so in one word."""
    if args.command not in ("ready", *CHECKS) or args.model not in _READ:
        return
    try:
        _note(args, out, *_READ.pop(args.model))
    except Exception:
        out["journal"] = "failed"


def _note(args, out, module, scene, states, requests):
    if getattr(module, "__file__", None) is None:
        return
    kept = _kept(module, args.model)
    now = _fingerprint(module, scene, states, requests)
    part = _part(args, states)
    if not _keep(kept, args.command, part, [now, _result(args.command, out)]):
        out["journal"] = "not_kept"
    if args.command == "ready" and not args.state:  # of all states: of this build too
        _keep(kept, "assembly", part, [now, _result("ready", dict(findings=[
            row for row in out["findings"] if row["source"] in ASSEMBLY]))])
        if not any(item.startswith("printing (") for item in out.get("not_checked", ())):
            _keep(kept, "printing", part, [now, _result("ready", dict(findings=[
                row for row in out["findings"] if row["source"] == "printing"]))])  # ready ran it
    if args.command == "ready" and not part:
        out["checks"] = _standing(kept, now, scene, states, requests,
                                  getattr(module, "NOT_NEEDED", {}),
                                  _printer(module),
                                  list(getattr(module, "PRINTERS", None) or ())[1:])
    _follow(kept, args, part, out)


def _problems(value):
    """The rows of the lists of an answer, at any depth, whose result or status did not pass."""
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, list):
        return
    for one in value:
        verdict = isinstance(one, dict) and one.get("result", one.get("status"))
        if verdict and verdict not in (*PASSED, *_GOOD, "no_disagreement"):
            yield one
        elif not verdict:
            yield from _problems(one)


def _strings(row):
    """What a row says in words, never a number: how a later run knows it again."""
    return " ".join(str(one) for one in row.values() if isinstance(one, str) or isinstance(one, list)
                    and one and all(isinstance(item, str) for item in one))


def _said(fingerprint):
    """`source|what|state` as a line: `source: what [state]`."""
    if "|" not in fingerprint:
        return fingerprint
    source, rest = fingerprint.split("|", 1)
    what, state = rest.rsplit("|", 1)
    return f"{source}: {what}" + f" [{state}]" * bool(state)


def _follow(kept, args, part, out):
    """Each finding of `ready` has `keys`, one fingerprint per fault (`source|what|state`), and gets
    `since` (the date of the first run that found the oldest of them) and `runs`; a fingerprint that
    the last run of this command and part had and this one has not is `fixed`, with the time of that
    run, but only when its source and state ran (`ran`: not refused, not left out). Being there before
    is no acceptance: a finding stays until it is gone, or until the model accepts it in writing
    (`accepted`: closed, not fixed)."""
    key = f"{args.command} {part}".strip()
    ran = out.pop("ran", None)
    rows = out["findings"] if args.command == "ready" else list(_problems(out))
    faults = {fp for row in rows for fp in (row.get("keys", ()) if args.command == "ready" else [_strings(row)])}
    file = Path(f"{kept}.open.json")
    try:
        old = json.loads(file.read_text(encoding="utf-8"))
        before = {fp: (str(since), int(runs)) for fp, (since, runs) in old.get(key, {}).get("rows", {}).items()}
        at = float(old.get(key, {}).get("at", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        old, before, at = {}, {}, 0
    today = time.strftime("%Y-%m-%d")
    new = {fp: [(before.get(fp) or (today, 0))[0], (before.get(fp) or (today, 0))[1] + 1] for fp in faults}
    for row in rows if args.command == "ready" else ():
        if mine := [new[fp] for fp in row.get("keys", ())]:
            row.update(since=min(one[0] for one in mine), runs=max(one[1] for one in mine))
    checked = lambda fp: ran is None or f"{fp.split('|')[0]}|{fp.rsplit('|', 1)[-1]}" in ran
    taken = {fp for row in out.get("accepted", ()) for fp in row.get("keys", ())}
    if gone := [fp for fp in before if fp not in new and fp not in taken and checked(fp)]:
        day = "%H:%M" if time.strftime("%Y%m%d") == time.strftime("%Y%m%d", time.localtime(at)) else "%d.%m %H:%M"
        out["fixed"] = dict(since=time.strftime(day, time.localtime(at)), findings=[_said(fp) for fp in gone])
    unseen = {fp: one for fp, one in before.items() if fp not in new and not checked(fp)}  # not looked at: still open
    pending = Path(f"{file}.{os.getpid()}")
    try:
        pending.write_text(json.dumps({**old, key: {"at": time.time(), "rows": {
            **{fp: list(one) for fp, one in unseen.items()}, **new}}}), encoding="utf-8")
        pending.replace(file)
    except OSError:  # `_keep` says so
        pass


def _printer(module):
    """The default printer of the project."""
    printers = getattr(module, "PRINTERS", None)
    return next(iter(printers.values()), None) if printers else getattr(module, "PRINTER", None)


def _exported(module):
    """{name of an .ini that a printer names: the hash of what it says}."""
    printers = getattr(module, "PRINTERS", None)
    named = {name for one in (printers.values() if printers else
                              [getattr(module, "PRINTER", None)]) if one
             for name in (one.profile, *(one.filaments or {}).values())
             if str(name).endswith(".ini")}
    files = {name: Path(module.__file__).parent / name for name in named}
    return {name: sha256(file.read_bytes()).hexdigest() for name, file in files.items()
            if file.is_file()}


def _result(command, out):
    """"passed", "read", else what was found."""
    if command == "printing":  # its rows are not verdicts
        found = sum(count for result, count in out["summary"].items() if result != "clear")
    else:
        found = len(out.get("findings", out.get("problems", ()))) or "not_judged" * bool(out.get("not_judged"))
    if found:
        return str(found)
    verdict = out.get("verdict", out.get("result", "passed"))
    if verdict == "found":  # rest
        return "read"
    return "passed" if verdict in (*PASSED, "no_disagreement") else verdict


def _kept(module, model):
    """Where the results of one model are kept, without the command."""
    file = Path(module.__file__)
    return file.parent / ".cache" / "journal" / ".".join(filter(None, (file.stem, model)))


def _part(args, states):
    """The options of a run that did not take the whole, as typed; "" for a full one."""
    given = {name: getattr(args, name, None) for name in _PARTS}
    if list(declared(states)) == [given["state"]]:
        given["state"] = None
    return " ".join(f"--{name.replace('_', '-')} {one}" for name, value in given.items() if value
                    for one in (value if isinstance(value, list) else [value]))


def _fingerprint(module, scene, states, requests):
    """Of all that decides an answer: the model as read, the printer, the tool."""
    states = {name: replace(state, installed=sorted(state.installed))  # a set
              for name, state in states.items()}
    asked = {name: {key: value for key, value in one.items() if key != "kept"}
             for name, one in requests.items()}
    said = _plain((sys.version_info[:2], installed(), getattr(module, "PRINTER", None),
                   getattr(module, "PRINTERS", None), _exported(module), scene, states, asked))
    return sha256(repr(said).encode()).hexdigest()[:20]


def _plain(value):
    """The value with every field, a solid by the hash of the solid itself (not
    by what the model says of it), the same in every process. What it does not
    know keeps its repr: at worst never the same again."""
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if is_dataclass(value):
        return type(value).__name__, [(one.name, _plain(getattr(value, one.name)))
                                      for one in fields(value)]
    if isinstance(value, dict):
        return sorted(repr((_plain(key), _plain(one))) for key, one in value.items())
    if isinstance(value, (set, frozenset)):
        return sorted(repr(_plain(one)) for one in value)
    if isinstance(value, (list, tuple)):
        return [_plain(one) for one in value]
    if hasattr(value, "solids"):
        from . import cad
        return cad.version_of(value)
    return repr(value)


def _keep(kept, command, part, run):
    """Add the run to the file of one model and command, replaced whole: two
    runs at once leave one of the two. False when it cannot be written."""
    file = Path(f"{kept}.{command}.json")
    new = Path(f"{file}.{os.getpid()}")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps({**_load(file), part: run}), encoding="utf-8")
        new.replace(file)
        return True
    except OSError:
        return False


def _load(file):
    """{part: (fingerprint, result)}; nothing of a file that is missing, cut
    short or of another form."""
    try:
        return {part: (str(print_), str(result)) for part, (print_, result)
                in json.loads(file.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _needed(command, scene, states):
    """The states that each need a run of their own: the command takes one, and
    the model has several."""
    from .project import state_problem
    takes_one = dict(heat=True, rest=True, drop=scene.drop and scene.drop.state is None,
                     stack=any(chain.state is None for chain in scene.chains),
                     sight=any(sight.state is None for sight in scene.sights))
    if not takes_one.get(command) or len(declared(states)) < 2:
        return []
    return [name for name, state in declared(states).items() if not state_problem(scene, state)]


def _undeclared(scene, states, requests, printer):
    """The checks that model3d.py gives nothing to."""
    from .checks.engine import comparable
    printed = any(p.body and p.body.made == "printed" and not p.body.sketch for p in scene.instances)
    given = dict(printing=printed, slice=printed and getattr(printer, "profile", None),
                 strength=scene.loads or scene.limits, heat=scene.heat, drop=scene.drop,
                 sight=scene.sights, stack=scene.chains,
                 challenge=any(comparable(scene, states, one) for one in requests.values()))
    return {command for command, one in given.items() if not one}


def last_ready(args):
    """The result of the assembly sources of the last full `ready` of the very model that the running
    command has read, of its --variant and --params: "passed", what was found,
    "missing" or "outdated"."""
    module, scene, states, requests = _READ[args.model]
    build = Namespace(variant=args.variant, params=args.params)
    runs = {} if getattr(module, "__file__", None) is None else _load(
        Path(f"{_kept(module, args.model)}.assembly.json"))
    if (run := runs.get(_part(build, states))) is None:
        return "missing"
    print_, result = run
    return result if print_ == _fingerprint(module, scene, states, requests) else "outdated"


def _standing(kept, now, scene, states, requests, not_needed, printer, others):
    """{what to do about it: the checks}, of this model as it is."""
    out = {key: [] for key in ("passed", "look_at", "run", "nothing_declared", "not_needed")}
    undeclared = _undeclared(scene, states, requests, printer)
    for command in CHECKS:
        runs = {part: run for part, run in _load(Path(f"{kept}.{command}.json")).items()
                if "--variant" not in part and "--params" not in part}  # other builds
        current = {part: result for part, (print_, result) in runs.items() if print_ == now}
        if command in undeclared and current.get("") == "nothing_challenged":
            del current[""]
        full, needed = current.pop("", None), _needed(command, scene, states)
        missing = [name for name in needed if f"--state {name}" not in current]
        bad = [f"{command} {part} {result}" for part, result in current.items()
               if result not in _GOOD]
        unsliced = [f"--printer {one}" for one in others if f"--printer {one}" not in current]
        if command == "slice" and unsliced and (full or current):
            out["run"].append(f"slice (not run for {' '.join(unsliced)})")
            out["look_at"] += [f"slice {full}"] if full not in (None, *_GOOD) else bad
            continue
        if full in _GOOD if full else needed and not missing and not bad:
            out["passed"].append(f"{command} (read it)" if command == "rest" else command)
        out["look_at"] += [f"{command} {full}"] if full not in (None, *_GOOD) else bad
        if full is not None or needed and not missing:
            continue
        if current:
            out["run"].append(f"{command} (not run for {' '.join(missing)})" if needed else
                              f"{command} (only {'; '.join(current)})")
        elif command in not_needed:
            out["not_needed"].append(f"{command} ({not_needed[command]})")
        elif command in undeclared:
            out["nothing_declared"].append(command)
        else:
            out["run"].append(f"{command} ({'outdated' if runs else 'never'})")
    return {key: ", ".join(found) for key, found in out.items() if found}
