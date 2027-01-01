"""The plugins of `run` and `ready`: files NAME.py, the tool's and the project's. One that judges pairs
(`KIND`, `check_pair`) is asked for each declared pair of its kind, a whole-model one (`check`) once
per state; the answers of the first kind are kept between runs (R-PLUG-001..005)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import ast
import contextlib
import functools
import importlib.util
import io
import json
import signal
from concurrent.futures.process import BrokenProcessPool
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from shlex import quote
from types import SimpleNamespace

from agent3d import ask, fastening, forking, project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.boxes import box_gap, is_number, unit
from agent3d.checks import memo, probe, runner
from agent3d.commands import requests as asked
from agent3d.commands.brief import said
from agent3d.common import build
from agent3d.part_key import part_key
from agent3d.scene import PAIRS

FOLDER = "plugins"
"""next to model3d.py: a file NAME.py with check(model, *args) -> findings"""
SHIPPED = Path(__file__).parent.parent / "plugins"
"""the plugins of agent3d, the same contract, each with a test"""
TOOL, PROJECT = "agent3d, tested", "project, not tested"


def files(folder):
    """The plugins of the project in this folder: name -> file."""
    return {file.stem: file for file in sorted((Path(folder) / FOLDER).glob("[!_]*.py"))}


def found(folder):
    """name -> (file, origin); a plugin of the project shadows the one of the tool."""
    tool = {file.stem: (file, TOOL) for file in sorted(SHIPPED.glob("[!_]*.py"))}
    return tool | {name: (file, PROJECT + (", shadows agent3d's" if name in tool else ""))
                   for name, file in files(folder).items()}


def finding(one):
    """A finding, a string or {what, at}, as one line."""
    if not isinstance(one, dict):
        return str(one)
    at = one.get("at")
    where = ", ".join(f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in at) \
        if isinstance(at, (list, tuple)) else at
    return f"{one['what']}" + (f" at {where}" if where else "")


def module_of(file):
    spec = importlib.util.spec_from_file_location(f"agent3d_plugin_{file.stem}", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checked(model, file, *args, entry="check"):
    """(what the plugin printed, its findings as lines, whether it failed); an error of it is
    one line."""
    printed, failed = io.StringIO(), False
    try:
        with contextlib.redirect_stdout(printed):
            lines = [finding(one) for one in getattr(module_of(file), entry)(model, *args)]
    except (Exception, SystemExit) as error:  # the plugin's code: whatever it does, one line
        line = getattr(error.__traceback__.tb_next, "tb_lineno", None) if error.__traceback__ else None
        lines, failed = [f"{file.name}{f' line {line}' if line else ''}: {type(error).__name__}: "
                         f"{error}"], True
    return printed.getvalue().splitlines(), lines, failed


LITERALS = ("KIND", "REACH_MM")
"""the constants of a plugin that the tool reads without running it, so they are literals"""


@functools.cache
def _literals(file, stamp):
    """The constants of a module that the tool reads, read without running it."""
    found = {}
    with contextlib.suppress(SyntaxError):  # the plugin fails when it runs: one line
        for node in ast.parse(file.read_text(encoding="utf-8")).body:
            target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else getattr(node, "target", None)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(target, ast.Name) and target.id in LITERALS:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    raise Refusal(BAD_REQUEST, f"{file.name}: {target.id} is read without running the plugin: "
                                               "write a literal (a number, a string, a tuple of strings)") from None
    return found


def _constant(file, name, default=None):
    return _literals(file, file.stat().st_mtime_ns).get(name, default)


def kinds(file):
    """The kinds of pairs that the plugin judges (`KIND`); none: a plugin of a whole model."""
    kind = _constant(file, "KIND", ())
    got = (kind,) if isinstance(kind, str) else tuple(kind)
    if unknown := [one for one in got if one not in PAIRS]:
        raise Refusal(BAD_REQUEST, f"{file.name}: KIND {', '.join(map(repr, unknown))} is no kind of a Pair; "
                                   f"the kinds: {', '.join(PAIRS)}")
    return got


def _stands(pair, file, name, installed):
    """Is the pair one the plugin judges in this state: its kind, both bodies installed, and
    params["state"], a name or a tuple of them, if there is one, naming the state."""
    named = pair.params.get("state", name)
    return (pair.kind in kinds(file) and {pair.part, pair.to} <= set(installed)
            and name in ((named,) if isinstance(named, str) else named))


def pairs_of(model, file):
    """The pairs the plugin judges in the state."""
    return list(dict.fromkeys(pair for pair in model.scene.pairs if _stands(pair, file, model.state.name, model.bodies)))


def _reach(model, pair, mm):
    """The two bodies of the pair and, when mm is over 0, those of the state within mm of either."""
    two = {pair.part, pair.to}
    return two | {name for name, body in model.bodies.items() if mm and any(
        box_gap(body.bounds, model.bodies[one].bounds) <= mm for one in two)}


@functools.cache
def _results(file, stamp):
    return (runner.last_report(file) or {}).get("results", {})


def _out(model, part):
    """The way `part` leaves: the first step of the way the project declares for it, else its step
    in the order of taking apart of this state in the last `ready`; None when neither says."""
    file = asked.kept_in(model.folder, model.scene.model)[1]
    results = _results(file, file and file.exists() and file.stat().st_mtime_ns)
    ways = [record["steps"][0]["axis"] for name, record in sorted(results.items())
            if part in record.get("group", ()) and record.get("steps")]
    order = [step["axis"] for record in results.values()
             if model.state.name == record.get("state") or model.state.name in record.get("stands_for", ())
             for step in record.get("steps", ()) if part in step.get("bodies", ())]
    return next((list(map(lambda value: round(value, 4), unit(axis))) for axis in ways + order), None)


def known(model, pair, near):
    """What the tool knows of a pair, for a plugin: `out` (the way pair.part leaves pair.to), `gap_mm`
    and `at`, the nearest points of the two bodies, `near`, the other bodies within REACH_MM."""
    gap, here, there = probe.nearest(model.bodies[pair.part], model.bodies[pair.to])
    return dict(out=_out(model, pair.part), gap_mm=round(gap, 2), at=[here, there], near=sorted(near))


_CODES, _WHY, _IDLE, _SEEN = {}, {}, {}, {}
"""(file, entry) -> its key in this run; why the answers of a plugin are not kept; the plugins whose kind no
Pair of the project has; the key of each pair asked in this run, for the report of `ready`"""
RECORDED = {}
"""the keys of the pairs in the last `ready` that finished: `quick` shows the pairs whose key differs"""


def fresh():
    """A new run: the plugins are read again."""
    for one in (_CODES, _WHY, _IDLE, _SEEN, RECORDED):
        one.clear()


def notes():
    """What `ready` says of the plugins that did not judge: answers it could not keep, a kind that no Pair has."""
    return [f"answers of plugin {name} not kept ({why})" for name, why in _WHY.items()] + [
        f"plugin {name}: no Pair of the kind {kind} in the project" for name, kind in _IDLE.items()]


def _code(file, entry):
    """What the entry of the plugin reaches, as a key, following only what it imports and defines (the
    names of the project's other modules mean nothing to it); None (and the reason in `unkept`) when that
    cannot be followed. The code of the tool is not followed by part_key, so a plugin of the tool counts
    by its whole file."""
    if (file, entry) not in _CODES:
        try:
            _CODES[file, entry] = part_key(getattr(module_of(file), entry, None), modules=False) + (
                sha256(file.read_bytes()).hexdigest() if file.parent == SHIPPED else "")
        except (Exception, SystemExit) as why:
            _CODES[file, entry] = None
            _WHY[file.stem] = str(why)
            forking.say(f"plugin {file.stem}", f": its answers are not kept, {why}")
    return _CODES[file, entry]


def _setting(model, names):
    """What a plugin may read of the state and of these bodies besides their shapes: the state, the `Body`
    and the wire of each."""
    parts = [model.bodies[name] for name in sorted(names)]
    return repr((runner.said(model.state), model.state.power_w, model.state.max_c)), [
        (asdict(part.body) if part.body else None, repr(part.wire)) for part in parts]


def _key(model, code, entry, names, *more):
    """The key of an answer: the code, the bodies by name and version, their `Body` and the state, more
    (repr says it all)."""
    bodies = [(name, memo.body_key(model.bodies[name])) for name in sorted(names)]
    return None if code is None or None in [one for _, one in bodies] else memo.address(
        entry, code, bodies, _setting(model, names), *more)


class _Late(BaseException):
    """The time of one pair is up."""


def _late(*_):
    raise _Late


def _sound(answer):
    return not answer[2]


def store(model):
    """Open while a plugin is asked: its answers and what it asks of the bodies are kept in it."""
    return memo.store(model.cache / "meets.sqlite")


def whole(model, file):
    """(printed, findings, failed) of check(model): whatever it reads of the model, so never kept; a plugin that
    judges pairs (`check_pair`) is the fast one."""
    forking.say(f"plugin {file.stem}", ": running")
    return checked(model, file)


def _dead():
    return [], ["unknown: its worker died (out of memory?)"], False


def answers(model, file, pairs, workers, timeout, quick=False):
    """{pair: (printed, findings, failed)} of check_pair for these pairs, inside `store(model)`: what it has,
    read here once, and the rest judged in workers. The key holds the code, the pair with its params, what is
    known of it, the state, and the bodies of the pair and those within REACH_MM with their `Body` and wire.
    Each key is noted for the report of `ready`; quick: only the pairs whose key is not the one `ready` noted."""
    reach, code, jobs = _constant(file, "REACH_MM", 0), _code(file, "check_pair"), []
    for pair in pairs:
        names = _reach(model, pair, reach)
        more = known(model, pair, names - {pair.part, pair.to})
        key = _key(model, code, "check_pair", names, repr(pair), more)
        _SEEN[f"{file.stem}|{model.state.name}|{pair!r}"] = key
        if not quick or key is None or RECORDED.get(f"{file.stem}|{model.state.name}|{pair!r}") != key:
            jobs.append((pair, more, key))

    def one(number):
        pair, more, key = jobs[number]
        signal.signal(signal.SIGALRM, _late)
        signal.setitimer(signal.ITIMER_REAL, timeout)
        try:
            return memo.keep(key, lambda: checked(model, file, pair, more, entry="check_pair"), _sound)
        except _Late:  # not kept: a later run, with more time, may answer
            return [], [f"unknown: no answer in {timeout:g} s (--timeout)"], False
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    got = {number: memo.recall(key) for number, (_, _, key) in enumerate(jobs)}
    cold = [number for number, one_ in got.items() if one_ is None]
    what = f"{file.stem} pairs"
    limit = timeout + 60  # the pair's own alarm comes first; this one, when the kernel ignores it
    try:
        got.update(forking.forked(one, cold, workers=workers, what=what, item_s=limit) if cold else {})
    except forking.Stuck as error:  # a kernel that spins past the alarm: unknown, never tried again
        got.update(error.done)
        got.update({number: ([], [f"unknown: no answer in {limit:g} s"], False)
                    for number in cold if number not in error.done})
    except BrokenProcessPool as error:  # one worker died and took the pool with it: the rest one by one
        got.update(error.done)
        for number in (number for number in cold if number not in error.done):
            try:
                got.update(forking.forked(one, [number], workers=1, what=what, item_s=limit))
            except (BrokenProcessPool, forking.Stuck):
                got[number] = _dead()
    return {pair: got[number] for number, (pair, _, _) in enumerate(jobs)}


def pair_sources(model, here, workers, timeout, quick=False):
    """name -> the work of each plugin that has pairs in this state (`quick`: only the pairs that changed since the
    last `ready`): (line, check) of each finding."""
    def work(name, file, pairs):
        with store(model):
            found = answers(model, file, pairs, workers, timeout, quick)
        return [(said(f"{pair.part} / {pair.to}: {line}", [f"{pair.part} / {pair.to}"]),
                 f"{here('run', name, pair.part, pair.to, state=None)} --state {quote(model.state.name)}")
                for pair, (_, lines, _) in found.items() for line in lines]
    for name, (file, _) in found(model.folder).items():
        if kinds(file) and not any(pair.kind in kinds(file) for pair in model.scene.pairs):
            _IDLE[name] = ", ".join(kinds(file))
    return {name: functools.partial(work, name, file, pairs) for name, (file, _) in found(model.folder).items()
            if kinds(file) and (pairs := pairs_of(model, file))}


def _asked(words):
    """([names], {key: value}, state) of the words after NAME: names, then --key=value (a number where it
    reads as one), --state S."""
    names = words[:next((n for n, word in enumerate(words) if word.startswith("--")), len(words))]
    given, state, rest = {}, None, iter(words[len(names):])
    for word in rest:
        key, equal, value = word.removeprefix("--").partition("=")
        if word == "--state" or key == "state":
            state = value if equal else next(rest, None)
        elif word.startswith("--") and equal:
            given[key] = _value(value)
        else:
            raise Refusal(BAD_REQUEST, f"expected --key=value or --state S, got {word!r}")
    return names, given, state


def _value(text):
    try:
        number = json.loads(text)
    except ValueError:
        return text
    return number if is_number(number) else text


def keys_seen():
    """The keys of the pairs asked in this run: `ready` notes them in its report."""
    return dict(_SEEN)


def _with(pair, given):
    try:
        return replace(pair, params={**pair.params, **given})
    except ValueError as error:
        raise Refusal(BAD_REQUEST, str(error)) from None


def run_pairs(args, name, file, words):
    """The answer of `run NAME [PART TO [--key=value ...]] [--state S]` of a plugin that judges pairs: the
    pairs of all its kinds, or one, in the states where both bodies stand, in one load of the model."""
    fresh()
    names, given, state = _asked(words)
    if len(names) not in (0, 2) or (given and not names):
        raise Refusal(BAD_REQUEST, f"{name}: PART TO name one pair, --key=value change its params; no names: all pairs")
    module = project.open_project(args.project)
    scene, states, _ = build(module, SimpleNamespace(params=args.params, model=args.model, variant=args.variant))
    wanted = state or args.state
    models = [ask.in_one_state(module, scene, states, one) for one in [wanted] if wanted] or [
        ask.in_one_state(module, scene, states, name) for name, one in fastening.declared(states).items()
        if any(_stands(pair, file, name, one.installed) for pair in scene.pairs)]
    printed, lines, failed, judged = [], [], False, 0
    with store(models[0]) if models else contextlib.nullcontext():
        for model in models:
            pairs = [_with(pair, given) for pair in pairs_of(model, file) if not names or {pair.part, pair.to} == set(names)]
            judged += len(pairs)
            label = f" [{model.state.name}]" if len(models) > 1 else ""
            for pair, (said_, found_, bad) in answers(model, file, pairs, args.workers or forking.WORKERS, args.timeout or runner.TIMEOUT).items():
                prefix = f"{pair.part} / {pair.to}{label}: "
                printed += [prefix + line for line in said_]
                lines += [prefix + line for line in found_]
                failed = failed or bad
    if names and not judged:
        raise Refusal(NOT_FOUND, f"no pair {' / '.join(names)} of the kind {', '.join(kinds(file))} stands in "
                                 f"{'state ' + wanted if wanted else 'any state'}")
    if not models:
        raise Refusal(NOT_FOUND, f"no pair of the kind {', '.join(kinds(file))} stands in any state")
    return printed, lines, failed
