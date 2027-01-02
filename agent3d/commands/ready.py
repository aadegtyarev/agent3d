"""`agent3d run` (the plugins of the tool and of a project) and `agent3d ready` (the run before printing)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import re
import json
import inspect
from collections import Counter
from argparse import Namespace
from pathlib import Path

from agent3d import ask, fastening, forking, journal, project, render, report
from agent3d.answer import NOT_FOUND, Refusal, trace
from agent3d.scene import ACCEPTED, sketches
from agent3d.checks import runner
from agent3d.checks.engine import AT_RISK, BLOCKED, SHOWN_MM, accepted_pairs
from agent3d.checks.pairs import whole
from agent3d.common import build, command_line, one_model
from agent3d.forking import WORKERS
from agent3d.commands import brief as lines_of, plugins, printing, requests as asked, rules
from agent3d.commands.brief import said
from agent3d.commands.ask import _answer, _load

FOUND, FAILED = 3, 4
"""the exit codes of a run that found something, and of a plugin that failed"""
LISTS = ("requests", "not_held", "snapped", "no_source", "never_installed", "wires",
         "measure_first", "waiting", "declared_bases", "accepted")
"""the rows of the requests that --json keeps, and `accepted`: the pairs and the findings of one body
that the model holds or accepts in writing"""
ONCE = ("ways", "held", "snaps", "printing", "sketch", "envelopes")
"""the sources that do not depend on the state"""


def run(args):
    """Answers: what a plugin finds. A plugin is a file NAME.py with a docstring (what it
    answers, the arguments, what it does not prove) and one of two entry points. `check(model, *args)`
    judges the whole model: it prints numbers and returns the problems, each a string or a dict
    with `what` and `at` (a point); model is what agent3d.load() returns. `check_pair(model, pair,
    known)` judges one declared pair: `KIND = "snaps"` (a kind, or a tuple of kinds, as a literal)
    names the pairs it is asked about (`params["state"]`, a name or a tuple of them, limits a pair to
    those states), `pair.params` (`Pair(..., params={...})`) is what the project
    says of it, known is what the tool knows: `out`, the direction pair.part leaves pair.to in (the
    first step of its declared way, else its step in the order of taking apart of the last `ready`,
    else None), `gap_mm` and `at`, the nearest points, `near`, the names of the other bodies within REACH_MM. REACH_MM = 5 (default 0) says how far from the
    two bodies another body may lie and still change the answer. `ready` asks it for every pair, in
    workers, and `quick` for those whose key differs from the last `ready`'s. It judges from the pair, its two
    bodies, the bodies in reach (`known["near"]`), the state and `known`, nothing else of the model: the answer is
    kept until the code it reaches (`agent3d/part_key.py`: no getattr, open, time and so on), those bodies
    (shape, `Body`, wire), the state, the params or `known` change, and what else it reads goes stale unseen.
    `check(model)` is never kept (it runs at each `ready`): for speed, judge pairs with `check_pair`.
    A failed plugin is not kept, and one pair that takes longer than --timeout is the line `unknown`. The project's own are in plugins/ next to
    model3d.py; the tool brings its own, tested ones. A plugin of the project with the name of one
    of the tool shadows it. A plugin that pays off for any project belongs in agent3d/plugins/ (a PR
    with a test on a model with a known answer).

    Without NAME: the plugins and their origin. NAME --help: what it answers. NAME [ARG ...]:
    runs it, ARG as strings (the options of agent3d go before NAME); what it prints, then one
    line per problem; exit 3 when there are problems, 0 when none, 4 when the plugin itself
    failed (its error is the one line). A plugin of pairs: NAME judges all its pairs in one load
    of the model, NAME PART TO one, and --key=value after the two names replace params of that
    pair for this run (a number where it reads as one), --state S the state (after the names too)."""
    folder = Path(args.project or ".")
    found = plugins.found(folder.parent if folder.suffix == ".py" else folder)  # no model needed
    if not args.task:
        rows = [dict(plugin=name, origin=origin, about=_about(file))
                for name, (file, origin) in found.items()]
        return _answer(args, rows)
    name, *more = args.task
    if name not in found:
        raise Refusal(NOT_FOUND, f"no plugin {name!r}", plugins=sorted(found))
    file, origin = found[name]
    if "--help" in more or "-h" in more:
        args.brief = lambda record: record["help"]
        return {"help": f"{name} ({origin})\n\n{inspect.getdoc(plugins.module_of(file))}"}
    printed, lines, failed = (plugins.run_pairs(args, name, file, more) if plugins.kinds(file)
                              else plugins.checked(_load(args), file, *more))
    args.brief = lambda record: "\n".join(
        record["printed"] + (record["findings"] or [f"{name}: nothing found"]))
    return {"printed": printed, "findings": lines, "failed": failed}, \
        FAILED if failed else FOUND if lines else 0


def _about(file):
    """The first line of the docstring of the plugin."""
    try:
        return (inspect.getdoc(plugins.module_of(file)) or "").split("\n")[0]
    except Exception as error:
        return f"does not load: {type(error).__name__}: {error}"


def _meant(why, depth):
    """Is a depth one that the why gives (a length in mm, SHOWN_MM over)?"""
    said = [float(length.replace(",", ".")) for length in re.findall(r"(\d+(?:[.,]\d+)?) ?mm\b", why)]
    return bool(said) and depth is not None and depth <= max(said) + SHOWN_MM


def _accepted(row):
    """Is an overlap at rest one that the model accepts: a thread, or a mated pair whose why
    gives a length as large as the depth. Glued, sliding and snapping pairs may not overlap."""
    return row["kind"] == "mated" and (row["why"] == fastening.THREAD or _meant(row["why"], row["depth_mm"]))


def _overlaps(model, here, only=None):
    """The pairs that overlap and are not accepted, and those that could not be told, each with
    its check. A mated pair deeper than its why says is asked: is it meant? only: the pairs of
    these bodies, as `quick` asks."""
    return [(said(f"{row['a'] and row['a'] + ' / ' + row['b'] or 'state'}: not known, {row['unknown']}"
            if row["mm3"] is None else
            f"{row['a']} / {row['b']}: {row['mm3']} mm3, {row['depth_mm']} mm deep, at "
            f"{', '.join(f'{v:g}' for v in row['at'])}" + (f", {row['clears']}" if row["clears"] else "")
            + (f", declared {row['declared']}: is it meant? measure or confirm" if row["kind"] == "mated"
               else f", declared {row['declared']}: it may not overlap where it stands; a meant "
                    "press fit goes into State.mated with its depth in mm" if row["kind"] else ""),
                  [f"{row['a']} / {row['b']}" if row["a"] else "not known"],
                  None if row["mm3"] is None or row["kind"] == "mated" else "overlaps not declared"),
             here("overlaps", *filter(None, (row["a"], row["b"]))))
            for row in (ask.overlaps(model, *only) if only else [] if only is not None else ask.overlaps(model))
            if not _accepted(row)]


def _screws(model, here, only=None):
    """only: the screws that are, or whose holder or passed body is, one of these bodies."""
    mine = {one.id for one in model.scene.screws if only is None or only & {one.id, one.into, *one.through}}
    return [] if not mine else [(said(f"{row['screw']}: {fault}", [row["screw"]]), here("screws"))
            for row in ask.screws(model) if row["screw"] in mine for fault in row["faults"]]


def _taken(model, body, kind, value, text, keys):
    """The line of a finding of one body: {} in `text` is where ` (accepted X)` goes when the Body
    accepted a better measure of it than this. One no worse than the Body accepted is the line
    with its `accepted` row, which `_over` counts and does not show."""
    part = next(one for one in model.scene.instances if one.id == body)  # printing is of every state
    mark, why = ((part.body and part.body.accepted) or {}).get(kind, (None, None))
    if mark is None:
        return said(f"{body}: " + text.format(""), keys)
    line = said(f"{body}: " + text.format(f" (accepted {mark:g})"), keys)
    if ACCEPTED[kind] * (value - mark) <= SHOWN_MM:
        line.accepted = dict(body=body, kind=kind, measure=value, accepted=mark, why=why)
    return line


def _at(line, here, row):
    """The line of a finding that gives a point, with the command that names the line of code which
    made the face there (its own field `origin`: the check stays one command)."""
    if row.get("at"):
        line.origin = here("origin", row["body"], *(f"{v:g}" for v in row["at"]))
    return line


def _thin(model, here, only=None):
    """Thin walls of the bodies that are made here, a bought one has its own."""
    skip = set(sketches(model.scene))
    made = lambda name: getattr(model.bodies[name].body, "made", None) != "bought" and name not in skip
    rows = [row for name in sorted(model.bodies if only is None else only) if made(name)
            for row in ask.thin(model, name)]
    return [(_at(_taken(model, row["body"], "thin", row["mm"], f"wall {row['mm']} mm{{}} over {row['area_mm2']} mm2 at "
                    f"{', '.join(f'{v:g}' for v in row['at'])}", [row["body"]]), here, row),
             here("thin", row["body"]))
            for row in rows]


def _ways(answer, here):
    """What the requests find on the ways the project declares, on each state taken apart and on
    the access of the screwdriver to each screw (not the rest of it); a graze under the volume
    floor of `overlaps` is none, and a gap that is clear once the guessed bodies are measured
    is in `not checked` (the rows stay in --json). The check of a line is that of the request
    it names first, when that is a state taken apart."""
    rows = lines_of.lines([row for row in answer["requests"] if not (
        row["request"].startswith("screw:") and (
            row["what"].get("reason") == fastening.NO_HOLE  # `screws` says that
            or row["what"].get("overlap_mm3", ask.LEAST_MM3) < ask.LEAST_MM3))])
    return [(line, _apart(here, line, line.bodies)) for line in rows]


def _apart(here, text, bodies=()):
    """The check of a text that names a state taken apart (apart:STATE, or --state STATE at its
    end): `disassemble` of it, of the bodies of the line (`--body`); none when it names none
    (a declared way, a screw)."""
    named = re.search(r"apart:([^\] +]+)|--state (\S+)$", text)
    return named and here("disassemble", state=named[1] or named[2],
                          options=tuple(("--body", one) for one in bodies))


def _held(answer, here):
    """The parts with a free way that nothing declared holds, a line each."""
    return [(said(f"{' + '.join(row['bodies'])}: leaves by {', '.join(row['leaves'])} and nothing declared "
                  'holds it: draw the fastening or say it, Pair(part, to, "held", why)',
                  [" + ".join(sorted(row["bodies"]))], "parts nothing holds"),
             _apart(here, row["request"], row["bodies"]))
            for row in answer.get("not_held", ())]


def _snaps(answer, model, here):
    """The snaps that the order takes by hand deeper than they stand, whose why gives no length
    that big: is it meant?"""
    stands = {frozenset((row["a"], row["b"])): row["depth_mm"] or 0
              for row in ask.overlaps(model) if row["mm3"] is not None}
    return [(said(f"{' / '.join(row['bodies'])}: parted by hand on the way out, {row['depth_mm']} mm deep, "
                  f"declared snaps ({row['why']}): is it meant? measure or confirm",
                  [" / ".join(sorted(row["bodies"]))]),
             _apart(here, row["request"], row["bodies"]))
            for row in answer["snapped"] if (row["depth_mm"] or 0) > stands.get(frozenset(row["bodies"]), -1)
            and not _meant(row["why"], row["depth_mm"])]


def _few(names):
    """(a, b, c +2): the first three names."""
    return f"({', '.join(names[:3])}{f' +{len(names) - 3}' if len(names) > 3 else ''})"


def still(names):
    """2 bodies are still sketches (a, b), or 1 body is still a sketch (a)."""
    return (f"{len(names)} bodies are still sketches" if len(names) > 1 else "1 body is still a sketch") \
        + f" {_few(names)}"


def _sketch(model):
    """One blocked line while a body is a sketch: a box cannot be printed."""
    names = sketches(model.scene)
    return [(said(f"{still(names)}: draw each real part in its place, or put in the bought part's model, "
                  "and drop `sketch=True` (guide/sketch.md)", names, "sketch"), None)] if names else []


def envelopes(scene, here):
    """The blocked lines of the envelopes of GROUPS: a body sticks out of its box."""
    return [(said(text, [f"{kind} {' / '.join(names)}"], kind), here("quick"))
            for text, kind, names in scene.envelopes]


def _unsaid(answer):
    """The items of `not checked` that the requests leave: no ways, sizes that are not known,
    bodies left out of the question of taking apart."""
    many = lambda names, one, more: f"{len(names)} {one if len(names) == 1 else more}"
    elsewhere = [f"{name}: in {model}" for record in answer["report"]["results"].values()
                 for name, model in record.get("apart_in", {}).items()]
    return [*dict.fromkeys(elsewhere),
            *([] if answer["ways_declared"] else [
                  "ways (no ways declared" + (": only straight moves were checked)"
                                              if answer["report"]["results"] else ")")]),
            *([] if answer["wires_declared"] else ["wires (none declared)"]),
            *(f"{what} {_few(names)}" for names, what in (
                (answer["never_installed"], many(answer["never_installed"], "body in no state, never asked about", "bodies in no state, never asked about")),
                (answer["no_source"], f"sizes of {many(answer['no_source'], 'bought body', 'bought bodies')} with no source"),
                (answer["unjudged"], f"{many(answer['unjudged'], 'body', 'bodies')} left out of the question of taking apart"))
              if names)]


def _signature(part):
    """What makes a printed body the same wherever it stands, turned or not: its body, volume and
    the areas of its faces (a cut elsewhere or of another size changes them)."""
    from agent3d import cad
    solid = part.shape if part.shape is not None else cad.box(*part.bounds)
    return part.body, round(cad.volume(solid), 3), sorted(round(face.area, 2) for face in solid.faces())


def _printed_elsewhere(module, scene, requests):
    """({body ID: model}, [why an owner is not used]): the bodies of the groups that requests
    give to another model (`apart_in`) that that model builds as the same printed body (the
    same body, volume and face areas wherever it stands). Each owner is built once."""
    owners, notes, built = {}, [], {}
    here = {part.id: part for part in scene.instances}
    for request in requests.values():
        name = request.get("apart_in")
        if name is None or "scene" in request:
            continue
        try:
            built[name] = built.get(name) or project.built(module, name)[0]
        except Exception as error:  # the owner's own fault is not the fixture's
            notes.append(f"printing of the group of {request['group'][0]} in {name} "
                         f"(the model does not build: {type(error).__name__}: {error})")
            continue
        theirs = {part.id: part for part in built[name].instances}
        owners.update({i: name for i in request["group"] if i in here and i in theirs
                       and here[i].body and here[i].body.made == "printed"
                       and _signature(here[i]) == _signature(theirs[i])})
    return owners, notes


def _printing(args, here, model, only=None, elsewhere=()):
    """What `printing` finds; a short overhang is not one, and `thin` has the thin walls. A line
    says the side that was taken down (chosen by the tool unless `print_down` says) and the
    place, so the face can be found."""
    sketch = sketches(model.scene)
    skip = {*elsewhere, *sketch}
    made = {part.id: getattr(part.body, "made", None) for part in model.scene.instances}
    asked = sorted(made) if only is None else sorted(only)
    mine = [name for name in asked if made.get(name) == "printed" and name not in skip]
    narrowed = only is not None or bool(elsewhere)
    if not mine and (narrowed or sketch):  # a model of sketches has nothing to print yet
        return []
    own = Namespace(**{**vars(args), "state": args.state, "body": mine if narrowed else [], "printer": None})
    answer = printing.printing(own)
    down = {one["bodies"][0]: (one["orientations"][0]["down"], one["chosen_by"])
            for one in answer["bodies"] if len(one["bodies"]) == 1 and one["orientations"]}
    return [(_at(_taken(model, row["body"], row["kind"], row.get("value_mm", row.get("value_mm2")),
                    f"{row['kind']} {row.get('value_mm', row.get('value_mm2'))}"
                    + (" mm" if "value_mm" in row else " mm2") + "{}"
                    + (f" x{row['count']}" if row["count"] > 1 else "")
                    + (f" at {', '.join(f'{v:g}' for v in row['at'])}" if row.get("at") else "")
                    + _down(*down.get(row["body"], (None, None))), [f"{row['body']} {row['kind']}"]), here, row),
             here("printing", state=args.state, options=(("--body", row["body"]),)))
            for row in answer["problems"] if row["kind"] not in ("small_overhangs", "thin_wall")]


def _down(side, chosen):
    """, printed -Y down (print_down says it) or (tool's choice; set print_down)."""
    if side is None:
        return ""
    side = side if isinstance(side, str) else f"({', '.join(f'{v:g}' for v in side)})"
    return f", printed with {side} down" + ("" if chosen == "print_down" else " (the tool's choice: set print_down)")


def _sources(args, own, model, answer, only=None, printed=None, elsewhere=()):
    """name -> the work that finds (line, check) pairs, for the model of one state: args are those
    of the command, whatever its state, own those of this state (what the requests say and the
    printing are of all states). `answer` is what the requests of the project said, run once;
    None when they were refused. only: the names of the bodies of this state that `quick` asks
    about, printed: those of any state for `printing`; with them the plugins of the project are
    left out."""
    here = lambda command, *rest, state=own.state, options=(): command_line(
        own, command, ("--state", state), *options, rest=rest)
    sources = {"overlaps": lambda: _overlaps(model, here, only)}
    if only is None:
        sources["sketch"] = lambda: _sketch(model)
    if only is None and model.scene.envelopes:
        sources["envelopes"] = lambda: envelopes(model.scene, here)
    if answer:
        sources |= {"ways": lambda: _ways(answer, here), "held": lambda: _held(answer, here),
                    "snaps": lambda: _snaps(answer, model, here)}
    sources |= {"screws": lambda: _screws(model, here, only), "thin": lambda: _thin(model, here, only)}
    if printed is None or printed:
        sources["printing"] = lambda: _printing(args, here, model, printed, elsewhere)
    sources |= plugins.pair_sources(model, here, getattr(args, "workers", None) or WORKERS,
                                    getattr(args, "timeout", None) or runner.TIMEOUT, only is not None)
    if only is None:
        sources |= {name: lambda name=name, file=file: [(line, here("run", name))
                                                         for line in plugins.whole(model, file)[1]]
                    for name, file in plugins.files(model.folder).items() if not plugins.kinds(file)}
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
    overlap (only a `mated` pair may, as deep as its why says) or cannot be told, screws, thin walls, what the printer
    will not print (`printing`), every plugin of the project (`run`) and every request of the
    project but `assembled:`: its ways, wires, the access of the screwdriver to each screw,
    each state taken apart (every part must come out by a straight move, else `disassemble`)
    and the parts that nothing declared holds (`held`). A project with several states is run in
    each, one with several MODELS (no --model) in each model; a finding of several states is
    given once, with them. It prints the summary line, then what the design must fix (`blocked`), what is at risk, what waits
    for a measurement, what was fixed since the last run, and what was not checked; a finding is
    `source [states]: finding → check` (the command that checks its fix), with `open since`
    when it stays open. The accepted are counted only. --json has the rows of the requests too; --report FILE writes the run of the
    requests for `view --show` (`picture --problem` runs its request again); with several
    MODELS it needs --model.
    Exit 3 when something is found, 0 when not. It takes minutes on a large model: run it
    once when all the changes are done and once more after its lines are fixed, then give
    the owner what it still finds. Check a fix with the command its line ends with (seconds), not
    with ready. While editing, ask the question of the change."""
    plugins.fresh()
    module = project.open_project(args.project)
    report.make_folder(args.report)
    several = args.model is None and hasattr(module, "MODELS")
    if several:
        one_model(module, args, "variant", "report", "params")
    found, skipped, rows, checks, fixed, ran = [], [], {key: [] for key in LISTS}, {}, {}, []
    for name in sorted(module.MODELS) if several else [args.model]:
        own = Namespace(**{**vars(args), "model": name})
        if forking.ESTIMATING:  # the model before was all kept: this one is built, not counted, first
            forking.ESTIMATING = "build"
        try:
            got, left, ran, lists = _one(own, module)
        except Exception as error:  # a model that does not build is a finding; the rest are run
            if not several:
                raise
            trace(error)
            why = "not asked" if isinstance(error, Refusal) else "not built"
            what = f"{why}: " + (error.record["reason"] if isinstance(error, Refusal) else
                                 f"{type(error).__name__}: {error}")
            got, left, ran, lists = [dict(source="model", states=[], severity=BLOCKED, kind="models not built",
                                          what=what, keys=[f"model|{why}|"])], [], [], {key: [] for key in LISTS}
        if several and not forking.ESTIMATING:  # the journal notes a run of one model; of several it is told of each
            journal.note(own, kept := {"findings": got, "not_checked": left, "ran": ran, "accepted": lists["accepted"]})
            checks[name] = kept.get("checks")
            if kept.get("fixed"):  # the time of the first model: the run before this one was the same
                fixed = fixed or {"since": kept["fixed"]["since"], "findings": []}
                fixed["findings"] += map(named_by(name), kept["fixed"]["findings"])
        named = (lambda one: f"{name}: {one}" if isinstance(one, str) else dict(one, model=name)
                 ) if several else (lambda one: one)
        found += [dict(row, what=named(row["what"])) for row in got]
        skipped += map(named, left)
        for key in LISTS:
            rows[key] += map(named, lists[key])
    forking.stop_if_estimating()  # every model is kept: jobs 0, and nothing is written
    found = _merged(found)

    args.brief = _text
    summary = _summary(found, rows)
    return {"summary": summary, "findings": found, "not_checked": list(dict.fromkeys(skipped)), **rows,
            **({"checks": checks} if any(checks.values()) else {}),
            **({"fixed": fixed} if fixed else {}), **({} if several else {"ran": ran}),
            **({"rules": stale} if (stale := rules.stale(args.project)) else {})}, FOUND if found else 0


def _over(args, runs, answer, only=None, printed=None, elsewhere=()):
    """One store of what bodies meet for all the states: see _states."""
    with ask.kept(runs[0][1]) if runs else contextlib.nullcontext():
        return _states(args, runs, answer, only, printed, elsewhere)


def _states(args, runs, answer, only=None, printed=None, elsewhere=()):
    """(findings, what was not checked, the sources that ran, the findings of one body that its
    Body accepts) of the sources over the states of `runs`; `quick` gives `only` (state name -> its
    bodies to ask about) and `printed`."""
    found, skipped, ran, taken = [], [], [], {}
    for number, (own, model) in enumerate(runs):
        state = [model.state.name] if len(runs) > 1 else []
        sources = _sources(args, own, model, answer, only and only[model.state.name], printed, elsewhere)
        for once in ONCE if number else ():  # these do not depend on the state: once, no label
            sources.pop(once, None)
        if not model.scene.screws:
            sources.pop("screws"), skipped.append("screws (none declared)")
        for source, work in sources.items():
            states = [] if source in ONCE else state
            try:
                for line, check in work():
                    keys = [f"{source}|{key}|{''.join(states)}" for key in getattr(line, "keys", (line,))]
                    if row := getattr(line, "accepted", None):  # counted, never shown
                        old = taken.setdefault((row["body"], row["kind"]), dict(row, keys=[]))
                        if ACCEPTED[row["kind"]] * (row["measure"] - old["measure"]) > 0:
                            old.update(measure=row["measure"])
                        old["keys"] += keys
                        continue
                    found.append(dict(source=source, states=states, what=line, check=check, origin=getattr(line, "origin", None),
                                      severity=BLOCKED if getattr(line, "kind", None) else AT_RISK,
                                      kind=getattr(line, "kind", None), keys=keys))
                ran.append(f"{source}|{''.join(states)}")
            except Refusal as refusal:
                skipped.append(f"{source}{_label(states)} ({refusal.record['reason']})")
    skipped += plugins.notes()
    return found, skipped, ran, list(taken.values())


def _one(args, module):
    """(findings, what was not checked, the sources that ran, the rows of the requests) of one model."""
    runs = _models(args)
    built = build(module, args)
    elsewhere, skipped = _printed_elsewhere(module, built[0], built[2])
    if elsewhere:
        skipped.append(f"printing of {', '.join(sorted(elsewhere))} (printed in "
                       f"{', '.join(sorted(set(elsewhere.values())))})")
    if names := [part.id for part in built[0].instances if part.body and part.body.sketch
                 and part.body.made == "printed"]:
        skipped.append(f"printing of {_few(names)[1:-1]} (sketch)")
    try:
        answer = asked.run(args, module, *built)
    except Refusal as refusal:
        answer = None
        skipped.append(f"ways ({refusal.record['reason']})")
    found, left, ran, alone = _over(args, runs, answer, elsewhere=elsewhere)
    if forking.ESTIMATING:  # all of this model is kept: nothing is written, the next model is counted
        return found, left, ran, {key: () for key in LISTS} | {"accepted": []}
    skipped += left
    if answer:
        skipped += _unsaid(answer)
        answer["report"]["pair_keys"] = plugins.keys_seen()
        if args.report:
            args.report.write_text(json.dumps(answer["report"], ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        if not args.state and (done := asked.baseline(asked.kept(module, answer["report"]["model"])[1])):
            whole(done, answer["report"])  # another worktree's quick may read it meanwhile
    elif args.report:
        skipped.append("report (not written: no requests were run)")
    return found, list(dict.fromkeys(skipped)), ran, {key: (answer or {}).get(key, ()) for key in LISTS} | {
        "accepted": (accepted_pairs(answer["report"]["results"]).get("accepted", []) if answer else []) + alone}


def _merged(found):
    """One row per source and finding, with every state it was found in and the check (and the
    origin) of each."""
    rows = {}
    for row in found:
        one = rows.setdefault((row["source"], row["what"]), dict(row, states=[], check=[], origin=[], keys=[]))
        one["states"] += row["states"]
        one["keys"] += row.get("keys", ())
        for key in ("check", "origin"):
            one[key] += filter(None, [row.get(key)])
    return [{key: "; ".join(dict.fromkeys(value)) if key in ("check", "origin") else value
             for key, value in row.items() if value or key not in ("check", "origin")}
            for row in rows.values()]


def named_by(name):
    return lambda line: f"{name}: {line}"


def _label(names):
    """ [a, b, c +2]: the states of a finding, the first three by name."""
    more = f" +{len(names) - 3}" if len(names) > 3 else ""
    return f" [{', '.join(names[:3])}{more}]" if names else ""


def _summary(found, rows):
    """The counts that the first line says: blocked (by kind), at risk, waiting for a measurement, accepted."""
    blocked = [row for row in found if row["severity"] == BLOCKED]
    return dict(blocked=len(blocked), blocked_by=dict(Counter(row["kind"] for row in blocked)),
                at_risk=len(found) - len(blocked), waiting=len(rows["measure_first"]),
                accepted=len(rows["accepted"]))


def _text(record):
    """The answer in the order of what to do: the summary, what the design must fix, what is at risk,
    what waits for a measurement, what was fixed since the last run, what was not checked. The
    accepted are counted in the summary only."""
    count = record["summary"]
    kinds = ", ".join(f"{n} {kind}" for kind, n in count["blocked_by"].items())
    said = [f"{count['blocked']} blocked ({kinds})" if count["blocked"] else "",
            f"{count['at_risk']} at risk" if count["at_risk"] else "",
            f"{count['waiting']} wait for measurements" if count["waiting"] else ""]
    lines = ["ready: " + (", ".join(filter(None, said)) or "nothing found")
             + (f", {count['accepted']} accepted" if count["accepted"] else "")]
    for title, severity in (("fix in the design", BLOCKED), ("at risk", AT_RISK)):
        rows = [row for row in record["findings"] if row["severity"] == severity]
        lines += [f"{title}:"] * bool(rows) + [_line(row) for row in rows]
    if names := [row["body"] for row in record["measure_first"]]:
        more = f" +{len(names) - render.LIMIT}" * (len(names) > render.LIMIT)
        lines.append(f"wait for measurements: {len(names)} bodies to measure, gaps beside their guessed "
                     f"sizes wait ({', '.join(names[:render.LIMIT])}{more})")
    if record.get("fixed"):
        lines += [f"fixed since the last run ({record['fixed']['since']}):", *record["fixed"]["findings"]]
    run = (record.get("checks") or {}).get("run")
    left = [*record["not_checked"], *([f"not run: {run}"] if run else [])]
    return "\n".join(lines + ([record["rules"]] if record.get("rules") else []) + ([f"not checked: {', '.join(left)}"] if left else []))


def _line(row):
    """`source [states]: finding → check`, and how long it has been open."""
    runs = row.get("runs", 0)
    return (f"{row['source']}{_label(row['states'])}: {row['what']}"
            + (f" \u2192 {row['check']}" if row.get("check") else "")
            + (f" (made by: {row['origin']})" if row.get("origin") else "")
            + (f" | open since {row['since'][8:]}.{row['since'][5:7]}, {runs} run{'s' * (runs != 1)}"
               if runs > 1 else ""))
