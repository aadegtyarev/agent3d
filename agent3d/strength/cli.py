"""`agent3d strength`: one body in one case, one answer; or every declared
pair of a project at once.

The answer is meant for an agent: it repeats the conditions of the
calculation, says what the largest principal tensile stress is and whether
it stays within the limit, and says what the answer does not prove.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from functools import partial
from pathlib import Path

from agent3d import project, report
from agent3d.answer import BAD_REQUEST, Refusal, emit


def arguments(parser):
    """The options of `agent3d strength`, beside --project."""
    parser.add_argument("--case", help="the case of loading")
    parser.add_argument("--body", help="the body to check")
    parser.add_argument("--mesh-mm", type=float,
                        help="the size of a tetrahedron, mm; 2 by default")
    parser.add_argument("--list", action="store_true",
                        help="the cases and the bodies of the project")
    parser.add_argument("--run-all", action="store_true",
                        help="check every declared pair of case and body")
    parser.add_argument("--report", type=Path,
                        help="write the answer to this file as well; with --run-all "
                             "an earlier run in it is compared first (all MODELS: a folder)")
    parser.add_argument("--since", type=Path,
                        help="with --run-all: an earlier report; compute only the "
                             "pairs whose question changed since it")
    parser.add_argument("--workers", type=int, default=1,
                        help="with --run-all: pairs computed in parallel, 1 by default; "
                             "one large body takes gigabytes, so each more worker may")


def command(args):
    if not args.run_all and (args.since or args.workers != 1):
        raise Refusal(BAD_REQUEST, "--since and --workers belong to --run-all")
    if args.list and (args.run_all or args.case or args.body or args.report):
        raise Refusal(BAD_REQUEST, "--list only lists: no --run-all, --case, --body "
                                   "or --report")
    if args.run_all and (args.case or args.body):
        raise Refusal(BAD_REQUEST, "--run-all checks every pair: no --case and --body")
    module = project.open_project(args.project)
    if args.list:
        return _list(module, args)
    if not args.run_all and not (args.case and args.body):
        raise Refusal(BAD_REQUEST, "--case and --body are needed, or --run-all",
                      project=args.project)
    try:  # here, so that --list needs nothing of the extra
        from . import core, runner
    except ImportError as error:
        raise Refusal(BAD_REQUEST, f"the strength check needs the extra [strength]: {error}")
    if args.run_all:
        run = partial(_run_all, core, runner)
        if not project.several(module, args.model):
            emit(run(module, args))
            return
        project.refuse_params(args.params)
        return report.each_model(module, args, run, _brief, "not_within_limit")
    scene, _, _ = project.read(module, args.params, args.model)
    answer = dict(core.check(scene, args.case, args.body, size_mm=args.mesh_mm),
                  params=args.params)
    emit(answer)
    if args.report:
        _write(args.report, answer)


def _brief(out):
    """What is not within the limit in one model, by name."""
    return dict(not_within_limit={name: record["status"]
                                  for name, record in out["not_within_limit"].items()})


def _run_all(core, runner, module, args):
    """Every pair; the answers that are not within the limit are printed whole."""
    scene, _, _ = project.read(module, args.params, args.model)
    base, earlier = report.earlier(args.since, args.report, "results")
    if earlier:  # before hours of computing, not after them
        report.same_model(earlier, dict(model=scene.model))
    current = dict(project=args.project, params=args.params,
                   **runner.run(scene, args.mesh_mm, base, workers=args.workers))
    out = dict(project=args.project, model=scene.model, params=args.params,
               **report.other_params(earlier, args.params),
               **report.outcome(current, "status"), **report.recalculated(base, current),
               changes=report.diff(earlier, current, item="pair", verdict="status"),
               not_within_limit={name: record
                                 for name, record in current["results"].items()
                                 if record["status"] != core.WITHIN})
    if args.report:
        _write(args.report, current)
        out["report"] = str(args.report)
    return out


def _write(path, record):
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def _list(module, args):
    """What the project can answer: its cases, its bodies and its limits."""
    scene, _, _ = project.read(module, args.params, args.model)
    emit({
        "project": args.project,
        "model": scene.model,
        "params": args.params,
        "bodies": [instance.id for instance in scene.instances],
        "cases": [{"case": case, "limit_mpa": entry[0], "bodies": list(entry[1])}
                  for case, entry in sorted(scene.limits.items())],
    })
