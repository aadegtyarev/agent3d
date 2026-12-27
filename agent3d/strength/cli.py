"""`agent3d strength`: every declared pair of case and body, or the selected
ones.

The answer is meant for an agent: it says what is not within the limit, with
the conditions of the calculation, and what the answer does not prove.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from functools import partial

from agent3d import project, report
from agent3d.answer import NOT_FOUND, Refusal
from agent3d.common import build, extra, one_model, select


def command(args):
    module = project.open_project(args.project)
    try:
        from . import core, runner
    except ImportError as error:
        raise extra("strength", "strength", error)
    run = partial(_run_model, core, runner)
    if args.model is not None or not hasattr(module, "MODELS"):
        return run(module, args)
    one_model(module, args, "case", "body", "variant")
    return report.each_model(module, args, run, "status")


def _chosen(pairs, args):
    """(the selected pairs or None for all, those asked for by name)."""
    if not (args.case or args.body):
        return None, []
    cases = select(dict.fromkeys(case for case, _ in pairs.values()), args.case, "case")
    bodies = select(dict.fromkeys(body for _, body in pairs.values()), args.body, "body")
    names = [name for name, (case, body) in pairs.items() if case in cases and body in bodies]
    if not names:
        raise Refusal(NOT_FOUND, "no declared pair of case and body matches",
                      case=args.case, body=args.body)
    named = [name for name in names
             if all(not wanted or part in wanted
                    for wanted, part in zip((args.case, args.body), pairs[name]))]
    return names, named


def _run_model(core, runner, module, args):
    """The pairs of one build; what is not within the limit is printed whole."""
    scene, _, _ = build(module, args)
    names, named = _chosen(runner.pairs(scene), args)
    since, earlier = report.earlier(args.since, args.report, "results")
    if earlier:  # before hours of computing, not after them
        report.same_model(earlier, dict(model=scene.model))
    # A pair named by the caller is computed, whether it changed or not.
    since = None if names else since
    current = dict(project.head(args, scene), **runner.run(
        scene, args.mesh_mm, since, workers=args.workers or 1, only=names))
    records = {name: {key: value for key, value in record.items() if key != "note"}
               for name, record in current["results"].items()}
    within = {name: records[name] for name in named
              if records[name]["status"] == core.WITHIN}
    changes = report.diff(earlier, current, item="pair", verdict="status") if earlier else None
    out = {**project.head(args, scene), "summary": current["summary"],
           "not_clear": {name: record for name, record in records.items()
                         if record["status"] != core.WITHIN},
           **({"asked_and_clear": within} if within else {}),
           **report.outcome(current, "status"), **({"changes": changes} if changes else {}),
           **report.recalculated(since, current), **report.other_build(earlier, args)}
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        out["report"] = str(args.report)
    out["limitation"] = core.LIMITATION
    return out
