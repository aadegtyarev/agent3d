"""Command line for the strength check: one body in one case, one answer; or
every declared pair of a project at once.

The answer is meant for an agent: it repeats the conditions of the
calculation, says what the largest principal tensile stress is and whether
it stays within the limit, and says what the answer does not prove.

Exit codes: 0 the request was answered, 1 no such request, 2 the request or
the run was wrong.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import json
import sys
from pathlib import Path

from model_assembly_checker import project, report
from model_assembly_checker.answer import BAD_REQUEST, Refusal, emit, run_command


def _parser():
    parser = argparse.ArgumentParser(prog="strength-check", epilog=project.GUIDE,
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     description="The strength of one body in one case of loading")
    parser.add_argument("--project", default=".",
                        help="the folder with checks.py, or a .py file; "
                             "the current folder by default")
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
                             "an earlier run in it is compared first")
    parser.add_argument("--since", type=Path,
                        help="with --run-all: an earlier report; compute only the "
                             "pairs whose question changed since it")
    return parser


def main(argv=None):
    return run_command(_command, _parser().parse_args(argv))


def _command(args):
    if args.since and not args.run_all:
        raise Refusal(BAD_REQUEST, "--since belongs to --run-all")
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
    scene, _, _ = project.read(module)
    if args.run_all:
        return _run_all(core, runner, scene, args)
    answer = core.check(scene, args.case, args.body, size_mm=args.mesh_mm)
    emit(answer)
    if args.report:
        _write(args.report, answer)


def _run_all(core, runner, scene, args):
    """Every pair; the answers that are not within the limit are printed whole."""
    base, earlier = report.earlier(args.since, args.report, "results")
    if earlier:  # before hours of computing, not after them
        report.same_model(earlier, dict(model=scene.model))
    current = dict(project=args.project, **runner.run(scene, args.mesh_mm, base))
    out = dict(project=args.project, model=scene.model,
               **report.outcome(current, "status"),
               changes=report.diff(earlier, current, item="pair", verdict="status"),
               not_within_limit={name: record
                                 for name, record in current["results"].items()
                                 if record["status"] != core.WITHIN})
    if args.report:
        _write(args.report, current)
        out["report"] = str(args.report)
    emit(out)


def _write(path, record):
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def _list(module, args):
    """What the project can answer: its cases, its bodies and its limits."""
    scene, _, _ = project.read(module)
    emit({
        "project": args.project,
        "model": scene.model,
        "bodies": [instance.id for instance in scene.instances],
        "cases": [{"case": case, "limit_mpa": entry[0], "bodies": list(entry[1])}
                  for case, entry in sorted(scene.limits.items())],
    })


if __name__ == "__main__":
    sys.exit(main())
