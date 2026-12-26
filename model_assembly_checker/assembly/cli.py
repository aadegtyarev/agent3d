"""Command line for the checker: requests in, answers for an agent out.

An answer repeats the conditions of the request, lists every confirmed
overlap and every undecided pair, and says what it does not prove.

Exit codes: 0 the request was answered, 1 no such request or variant, 2 the
request or the run was invalid.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import json
import sys
from fnmatch import fnmatch
from pathlib import Path

from model_assembly_checker import project
from model_assembly_checker.answer import BAD_REQUEST, NOT_FOUND, Refusal, emit, run_command
from model_assembly_checker.forking import WORKERS
from . import runner, variants
from .engine import CLEAR

LIMITATION = ("The check covers the swept volume of the moving body against the "
              "installed obstacles of this state. It does not prove the order of "
              "assembly, and the numerical accuracy of the CAD kernel is not "
              "established.")


def _parser():
    parser = argparse.ArgumentParser(
        prog="assembly-check", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default=".",
                        help="the folder with checks.py, or a .py file; "
                             "the current folder by default")
    parser.add_argument("--list", action="store_true",
                        help="list the requests, the variants and the parameters")
    parser.add_argument("--request", action="append", default=[],
                        help="request to answer, by name; may be repeated")
    parser.add_argument("--pattern", action="append", default=[],
                        help="requests to answer by name pattern, for example 'X5*'")
    parser.add_argument("--run-all", action="store_true",
                        help="run the selected requests (all by default) and "
                             "report the summary and the changes")
    parser.add_argument("--report", type=Path,
                        help="with --run-all: file to write the run to; an earlier "
                             "run in it is compared first")
    parser.add_argument("--since", type=Path,
                        help="with --run-all: an earlier report; run only what "
                             "changed since it")
    parser.add_argument("--variant", help="with --run-all: a what-if question of the project")
    parser.add_argument("--params",
                        help="another build of the model, as JSON: '{\"RI\": 90}'; "
                             "with --request or --pattern the answers are of that "
                             "build, with --run-all it is compared with the default one")
    parser.add_argument("--workers", type=int, default=WORKERS,
                        help=f"parallel processes, {WORKERS} by default")
    parser.add_argument("--timeout", type=float, default=runner.TIMEOUT,
                        help="seconds a run may take")
    return parser


def _params(text):
    """The parameters of --params; none when the option is not given."""
    if text is None:
        return {}
    params = json.loads(text)
    if not isinstance(params, dict):
        raise ValueError("expected a JSON object")
    return params


def main(argv=None):
    args = _parser().parse_args(argv)
    return run_command(_command, args)


def _command(args):
    args.params = _params(args.params)
    if not args.run_all and (args.report or args.since or args.variant):
        raise Refusal(BAD_REQUEST, "--report, --since and --variant belong to --run-all")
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
    scene, states, requests = project.read(module)
    emit(dict(project=args.project, model=scene.model,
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
    scene, states, requests = project.read(module, args.params)
    answers = runner.run_requests(scene, states, _selected(requests, args),
                                  workers=args.workers, timeout=args.timeout)
    emit(dict(project=args.project, model=scene.model, params=args.params,
              limitation=LIMITATION, answers=answers))


def _run_all(module, args):
    """Run the selected requests; compare with an earlier run and with what-ifs."""
    scene, states, requests = project.read(module)
    requests = _selected(requests, args)
    edits = None if args.variant is None else _edits(module, args.variant)
    since = _read(args.since) if args.since else None
    earlier = since or (_read(args.report) if args.report and args.report.exists() else {})

    # A request named by the caller is run, whether it changed or not.
    base = None if args.request or args.pattern else since
    current = runner.run(args.project, scene, states, requests, base=base,
                         workers=args.workers, timeout=args.timeout)
    out = dict(project=args.project, model=scene.model, workers=args.workers,
               **_outcome(current), changes=runner.diff(earlier, current))
    if edits is not None:
        out["variant"] = dict(name=args.variant, **_what_if(
            args, current, variants.apply(scene, edits), states,
            variants.apply_to_requests(requests, edits)))
    if args.params:
        scene, states, other = project.read(module, args.params)
        out["assembly"] = dict(params=args.params, **_what_if(
            args, current, scene, states, _selected(other, args)))
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    emit(out)


def _what_if(args, current, scene, states, requests):
    """A run of another scene next to the current one. Its evidence is printed
    for what is not clear: no --request shows it."""
    other = runner.run(args.project, scene, states, requests, base=current,
                       workers=args.workers, timeout=args.timeout)
    return dict(**_outcome(other), changes=runner.diff(current, other),
                not_clear={name: record for name, record in other["results"].items()
                           if record["result"] != CLEAR})


def _outcome(report):
    carried = len(report["carried_over"])
    return dict(checked=len(report["results"]) - carried, carried_over=carried,
                summary=report["summary"],
                results={name: record["result"]
                         for name, record in sorted(report["results"].items())})


def _edits(module, name):
    known = getattr(module, "VARIANTS", {})
    if name not in known:
        raise Refusal(NOT_FOUND, "no such variant of this project", variant=name)
    return known[name]


def _read(path):
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        report["results"], report["geometry"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refusal(BAD_REQUEST, f"{path} is not a report of a run: {error}")
    return report


if __name__ == "__main__":
    sys.exit(main())
