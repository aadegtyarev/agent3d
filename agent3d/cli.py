"""One command for the tasks on a model: a question in, JSON for an agent out.
Every answer says what it does not prove.

Exit codes: 0 the request was answered, 1 no such model, request, state, body
or variant, 2 the request or the run was invalid, 3 challenge did not confirm
the answers.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import json
import sys
from fnmatch import fnmatch
from pathlib import Path

from agent3d import project, report
from agent3d.answer import BAD_REQUEST, DOUBTED, NOT_FOUND, Refusal, emit, run_command
from agent3d.checks import runner, variants
from agent3d.checks.disassemble import disassemble
from agent3d.checks.engine import CLEAR
from agent3d.checks.measure import measure_first
from agent3d.forking import WORKERS
from agent3d.project import head, state_problem
from agent3d.strength import cli as strength

LIMITATION = ("The check covers the swept volume of the moving body against the "
              "installed obstacles of this state; an assembled: answer covers "
              "overlaps of the bodies where they stand. It does not prove the order of "
              "assembly, and the numerical accuracy of the CAD kernel is not "
              "established.")
AT_REST = ("Slow tipping without a push or momentum: the bodies of the state as one rigid "
           "thing on a flat hard floor, no slipping, wheels locked, motors not counted.")
STRAIGHT = ("Straight moves along the axes only, one body or declared group at a "
            "time; no turning, no tools or hands; flexible parts are not modelled. "
            "The numerical accuracy of the CAD kernel is not established.")
NOT_A_DRAWING = ("Sheets to compare a print with: no tolerances, sections or title block, "
                 "and not every size; each sheet and not_dimensioned say what is left out.")
SEEN = ("To look at, not to judge: overlaps and gaps are answered by check. Curved "
        "surfaces are drawn by triangles.")
DOUBT = ("Only overlaps are challenged: not the measured gaps, not the required margin, "
         "not how a screw sits. The exact solids are placed along the free paths in "
         "steps of step_mm where they are close: an overlap that lasts for less of the "
         "way can be missed. At most three faults are planted per path, on the nearest "
         "obstacles; assembled: requests and pairs of two boxes get none, and a request "
         "with faults 0 has no proof that an overlap there would be seen. cad.bounds "
         "and the CAD kernel are common to both calculations. Sizes of parts and what "
         "model3d.py does not declare are not checked.")


class _Parser(argparse.ArgumentParser):
    """A wrong command line is answered in JSON as well."""

    def error(self, message):
        emit(Refusal(BAD_REQUEST, message).record)
        super().error(message)


def _shared(*options):
    """A parent parser: options that several commands have, defined once."""
    parent = argparse.ArgumentParser(add_help=False)
    for name, settings in options:
        parent.add_argument(name, **settings)
    return parent


PROJECT = _shared(("--project", dict(
    default=".", help="the folder with model3d.py, or a .py file; "
                      "the current folder by default")))
MODEL = _shared(("--model", dict(
    metavar="NAME", help="one model of a project with MODELS; --run-all without it "
                         "takes them all")))
PARAMS = _shared(("--params", dict(
    help="another build of the model, as JSON: '{\"RI\": 90}'; the answers are of "
         "that build")))
SELECTION = _shared(
    ("--request", dict(action="append", default=[],
                       help="request to answer, by name; may be repeated")),
    ("--pattern", dict(action="append", default=[],
                       help="requests to answer by name pattern, for example 'X5*'")))
POOL = _shared(
    ("--workers", dict(type=int, default=WORKERS,
                       help=f"parallel processes, {WORKERS} by default")),
    ("--timeout", dict(type=float, default=runner.TIMEOUT, help=f"seconds a run may take, {runner.TIMEOUT:g} by default")))


def _parser():
    parser = _Parser(prog="agent3d", description=__doc__, epilog=project.GUIDE,
                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(metavar="command", required=True)

    def command(name, run, about, *parents):
        one = commands.add_parser(name, help=about, description=about, epilog=project.GUIDE,
                                  formatter_class=argparse.RawDescriptionHelpFormatter,
                                  parents=[PROJECT, MODEL, *parents])
        one.set_defaults(run=run)
        return one

    _check_options(command("check", _check, "can the product be assembled and serviced",
                           SELECTION, PARAMS, POOL))
    command("disassemble", _disassemble, "how the bodies of a state come apart by straight moves",
            PARAMS, POOL).add_argument("state", metavar="STATE")
    command("challenge", _challenge,
            "before printing: doubt the clear and at_risk answers of the selected "
            "requests (all by default) by a second calculation", SELECTION, PARAMS, POOL)
    command("rest", _rest, "how the bodies of a state lie on a flat floor and where they roll to",
            PARAMS).add_argument("state", metavar="STATE")
    _sheets_options(command("sheets", _sheets, "write a dimensioned SVG sheet of every printed "
                                               "body, to check the print against", PARAMS))
    strength.arguments(command("strength", strength.command,
                               "the strength of the bodies in the declared cases of loading",
                               PARAMS))
    _picture_options(command("picture", _picture, "draw a PNG of the model", PARAMS))
    view = command("view", _view, "write one HTML file that turns, zooms and cuts the model",
                   PARAMS)
    view.add_argument("file", metavar="FILE.html")
    view.add_argument("--state", help="which bodies; the only state or all bodies by default")
    return parser


def _check_options(parser):
    parser.add_argument("--list", action="store_true",
                        help="list the requests, the variants and the parameters")
    parser.add_argument("--run-all", action="store_true",
                        help="run the selected requests (all by default) and "
                             "report the summary and the changes")
    parser.add_argument("--report", type=Path,
                        help="with --run-all: file to write the run to (all MODELS: a "
                             "folder); an earlier run in it is compared first")
    parser.add_argument("--since", type=Path,
                        help="with --run-all: an earlier report (all MODELS: its folder); "
                             "run only what changed since it")
    parser.add_argument("--variant", help="with --run-all: a what-if question of the project")


def _sheets_options(parser):
    parser.add_argument("folder", metavar="FOLDER")
    parser.add_argument("--body", metavar="ID",
                        help="draw this body only, however it is made")
    parser.add_argument("--page", choices=["A4", "A3"],
                        help="A4 by default, A3 when the part is too big")
    parser.add_argument("--variant", help="a what-if question of the project")


def _picture_options(parser):
    parser.add_argument("file", metavar="FILE.png")
    parser.add_argument("--state", help="which bodies; the only state or all bodies by default")
    parser.add_argument("--from", dest="view", default="iso", metavar="VIEW",
                        help='front, back, left, right, top, bottom, iso (default) or '
                             '"elevation,azimuth"')
    parser.add_argument("--cut", metavar="PLANE", help='a section, for example "Y=0"')
    parser.add_argument("--hide", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--only", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--problem", metavar="REQUEST",
                        help="show the pair of bodies that the answer of a request names")


def _params(text):
    """The parameters of --params; none when the option is not given."""
    if text is None:
        return {}
    params = json.loads(text)
    if not isinstance(params, dict):
        raise ValueError("expected a JSON object")
    return params


def main(argv=None):
    return run_command(_command, _parser().parse_args(argv))


def _command(args):
    if "params" in args:
        args.params = _params(args.params)
    return args.run(args)


def _check(args):
    if not args.run_all and (args.report or args.since or args.variant):
        raise Refusal(BAD_REQUEST, "--report, --since and --variant belong to --run-all")
    if args.list and (args.run_all or args.request or args.pattern):
        raise Refusal(BAD_REQUEST, "--list only lists: no --run-all, --request or --pattern")
    module = project.open_project(args.project)
    if args.list:
        return _list(module, args)
    if not (args.run_all or args.request or args.pattern):
        raise Refusal(BAD_REQUEST, "name a --request or a --pattern (see --list), "
                                   "or use --run-all")
    if args.run_all:
        return _run_all(module, args)
    return _answer(module, args)


def _list(module, args):
    scene, states, requests = project.read(module, args.params, args.model)
    emit(dict(head(args, scene),
              states={name: sorted(state.installed) for name, state in states.items()},
              requests=sorted(requests), variants=sorted(getattr(module, "VARIANTS", {})),
              parameters=getattr(module, "PARAMETERS", {})))


def _selected(requests, args):
    """The requests the agent asked for: by name, by pattern, or all."""
    missing = [name for name in args.request if name not in requests]
    if missing:
        raise Refusal(NOT_FOUND, "no such request for this project", request=missing)
    if not args.request and not args.pattern:
        return requests
    chosen = {name: request for name, request in requests.items()
              if name in args.request or any(fnmatch(name, p) for p in args.pattern)}
    if not chosen:
        raise Refusal(NOT_FOUND, "no request selected")
    return chosen


def _answer(module, args):
    """One answer for all the selected requests."""
    scene, states, requests = project.read(module, args.params, args.model)
    answers = runner.run_requests(scene, states, _selected(requests, args),
                                  workers=args.workers, timeout=args.timeout)
    emit(dict(head(args, scene),
              limitation=LIMITATION, answers=answers))


def _challenge(args):
    """The exit code says whether the answers were confirmed."""
    module = project.open_project(args.project)
    try:
        from agent3d.checks.challenge import challenge, not_checked
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"challenge needs the extra [cad]: {error}")
    scene, states, requests = project.read(module, args.params, args.model)
    out = challenge(scene, states, _selected(requests, args),
                    workers=args.workers, timeout=args.timeout)
    emit(dict(head(args, scene),
              limitation=DOUBT, **out, not_checked=not_checked(scene, states, requests)))
    if (not out["challenged"] or out["disagreements"] or out["missed_faults"]
            or out["not_verified"]):
        return DOUBTED


def _state(module, args, name):
    """(scene, the named state, requests), the state checked against the scene."""
    scene, states, requests = project.read(module, args.params, args.model)
    state = states.get(name)
    if state is None:
        raise Refusal(NOT_FOUND, "no such state of this project", state=name)
    problem = state_problem(scene, state)
    if problem:
        raise Refusal(BAD_REQUEST, problem)
    return scene, state, requests


def _rest(args):
    module = project.open_project(args.project)
    try:
        from agent3d.rest import rest
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"rest needs the extra [cad]: {error}")
    scene, state, _ = _state(module, args, args.state)
    emit(dict(head(args, scene), state=state.name,
              limitation=AT_REST,
              **rest([part for part in scene.instances if part.id in state.installed])))


def _disassemble(args):
    module = project.open_project(args.project)
    scene, state, requests = _state(module, args, args.state)
    groups = {tuple(r["group"]) for r in requests.values()
              if "group" in r and "scene" not in r}
    steps, stuck = disassemble(scene, state, groups, workers=args.workers,
                               timeout=args.timeout)
    emit(dict(head(args, scene),
              state=state.name, limitation=STRAIGHT, steps=steps, stuck=stuck))


def _sheets(args):
    if not args.folder:
        raise Refusal(BAD_REQUEST, "sheets needs a folder")
    module = project.open_project(args.project)
    scene, _, _ = project.read(module, args.params, args.model)
    if args.variant is not None:
        scene = variants.apply(scene, _edits(module, args.variant))
    chosen = [part for part in scene.instances
              if (part.id == args.body if args.body is not None
                  else part.body is not None and part.body.made == "printed")]
    if not chosen:
        if args.body is not None:
            raise Refusal(NOT_FOUND, "no such body in this model", body=args.body)
        raise Refusal(BAD_REQUEST, 'no body is made="printed"; name one with --body')
    try:
        from agent3d.sheets import sheet
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"sheets needs the extra [cad]: {error}")
    emit(dict(head(args, scene),
              limitation=NOT_A_DRAWING, sheets=sheet.write(chosen, args.folder, args.page or "A4")))


def _shown(module, args):
    """(scene, state name, the bodies of --state, requests): by default the
    only state, or every body when there are several."""
    scene, states, requests = project.read(module, args.params, args.model)
    name = args.state or (next(iter(states)) if len(states) == 1 else None)
    if name is None:
        return scene, name, list(scene.instances), requests
    scene, state, requests = _state(module, args, name)
    return scene, name, [p for p in scene.instances if p.id in state.installed], requests


def _filtered(parts, every, hide, only):
    """The bodies the patterns leave; a pattern that names no body of the model
    is a mistake."""
    for pattern in (*hide, *only):
        if not any(fnmatch(part.id, pattern) for part in every):
            raise Refusal(NOT_FOUND, "no body matches the pattern", pattern=pattern)
    return [part for part in parts
            if (not only or any(fnmatch(part.id, p) for p in only))
            and not any(fnmatch(part.id, p) for p in hide)]


def _picture(args):
    module = project.open_project(args.project)
    try:
        from agent3d.visual import model, picture
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"picture needs the extra [picture]: {error}")
    scene, name, parts, requests = _shown(module, args)
    extra, pair = {}, ()
    if args.problem:
        if args.state:
            raise Refusal(BAD_REQUEST, "--problem shows the state of its request: drop --state")
        if args.problem not in requests:
            raise Refusal(NOT_FOUND, "no such request for this project", request=args.problem)
        scene, name, parts, pair, extra = _problem(module, args, requests[args.problem])
    every = scene.instances
    kept = {p.id for p in _filtered(parts, every, args.hide, args.only)} | set(pair)
    parts = [p for p in parts if p.id in kept]
    drawn, cut_away = picture.write(args.file, parts, model.colours(every), view=args.view,
                                    cut=args.cut, pair=pair)
    emit(dict(head(args, scene), file=args.file,
              limitation=SEEN, state=name, view=args.view, cut=args.cut, bodies=drawn, cut_away=cut_away,
              hidden=sorted({p.id for p in every} - {p.id for p in parts}), **extra))


def _problem(module, args, request):
    """(scene, state name, the bodies posed, the pair, what to say) of a request."""
    from agent3d.visual import picture
    scene, states, _ = project.read(module, args.params, args.model)
    record = runner.run_requests(scene, states, {args.problem: request})[args.problem]
    row, others = picture.problem(record)
    scene, name = request.get("scene", scene), request["state"]
    parts = [p for p in scene.instances if p.id in states[name].installed]
    operation = next((o for o in request.get("paths", ())
                      if o.name == record.get("operation")), None)
    parts = picture.posed(parts, row, request.get("group", ()), operation)
    told = ("bodies", "overlap_mm3", "gap_mm", "reason", "axis", "path_mm")
    return scene, name, parts, tuple(row["bodies"]), dict(problem=dict(
        request=args.problem, result=record["result"], other_pairs=others,
        **{key: row[key] for key in told if key in row}))


def _view(args):
    module = project.open_project(args.project)
    try:
        from agent3d.visual import model, page
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"view needs the extra [cad]: {error}")
    scene, name, parts, _ = _shown(module, args)
    colours = model.colours(scene.instances)
    size = page.write(args.file, scene.model, parts, colours)
    emit(dict(head(args, scene), file=args.file,
              limitation=SEEN, state=name, bytes=size, bodies={p.id: colours[p.id] for p in parts}))


def _run_all(module, args):
    if args.model is not None or not hasattr(module, "MODELS"):
        emit(_run_model(module, args))
        return
    if args.request or args.pattern:
        raise Refusal(BAD_REQUEST, "--request and --pattern are of one model: name it "
                                   "with --model", models=sorted(module.MODELS))
    if args.variant is not None:
        raise Refusal(BAD_REQUEST, "--variant is of one model: name it with --model",
                      models=sorted(module.MODELS))
    return report.each_model(module, args, _run_model, _brief, "not_clear")


def _brief(out):
    """What is not clear in one model, by name."""
    return dict(not_clear={name: record["result"]
                           for name, record in out["not_clear"].items()})


def _run_model(module, args):
    """Run the selected requests of one build; compare with an earlier run and
    with a what-if."""
    scene, states, requests = project.read(module, args.params, args.model)
    requests = _selected(requests, args)
    edits = None if args.variant is None else _edits(module, args.variant)
    since, earlier = report.earlier(args.since, args.report, "results", "geometry")
    if earlier:  # before the run, not after it
        report.same_model(earlier, dict(model=scene.model))

    # A request named by the caller is run, whether it changed or not.
    base = None if args.request or args.pattern else since
    current = runner.run(args.project, scene, states, requests, base=base,
                         workers=args.workers, timeout=args.timeout)
    current.update(head(args, scene))
    out = dict(head(args, scene), workers=args.workers, **report.outcome(current, "result"),
               changes=report.diff(earlier, current), not_clear=_not_clear(current),
               **report.recalculated(since, current),
               **report.other_params(earlier, args.params))
    out["measure_first"], out["measure_not_needed"] = measure_first(current["results"],
                                                                    scene.instances)
    if edits is not None:
        out["variant"] = dict(name=args.variant, **_what_if(
            args, current, variants.apply(scene, edits), states,
            variants.apply_to_requests(requests, edits)))
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    return out


def _what_if(args, current, scene, states, requests):
    """A run of the edited scene next to the current one."""
    other = runner.run(args.project, scene, states, requests, base=current,
                       workers=args.workers, timeout=args.timeout)
    return dict(model=scene.model, **report.outcome(other, "result"),
                changes=report.diff(current, other), not_clear=_not_clear(other))


def _not_clear(run):
    """The whole evidence of what is not clear; the model and the only path are
    not repeated."""
    return {name: {key: value for key, value in record.items()
                   if key != "model" and (key != "paths" or len(value) > 1)}
            for name, record in sorted(run["results"].items()) if record["result"] != CLEAR}


def _edits(module, name):
    known = getattr(module, "VARIANTS", {})
    if name not in known:
        raise Refusal(NOT_FOUND, "no such variant of this project", variant=name)
    return known[name]


if __name__ == "__main__":
    sys.exit(main())
