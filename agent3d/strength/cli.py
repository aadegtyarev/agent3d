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
from agent3d.common import build, command_line, one_model, select


NOTHING = "no case of loading is declared (Scene.loads, Scene.limits): nothing was checked"
ORDER = ("exceeded", "unknown", "at_risk", "within_limit")


def command(args):
    module = project.open_project(args.project)
    from . import core, runner
    run = partial(_run_model, core, runner)
    if args.model is not None or not hasattr(module, "MODELS"):
        report.in_folder(args)
        return run(module, args)[0]
    one_model(module, args, "case", "body", "variant", "fields")
    record, code = report.each_model(
        module, args, run, (core.WITHIN, core.AT_RISK, core.EXCEEDED, core.UNKNOWN),
        dict(pair=None, status="failed", peak_mpa=None, limit_mpa=None))
    record["limitation"] = core.LIMITATION
    return record, code


def _shapes_not_used(states, records):
    """The computed bodies that a state gives another shape: strength computes
    them as drawn."""
    bodies = {record["body"] for record in records.values()}
    shaped = sorted(bodies & {key for state in states.values() for key in state.shapes})
    return {"shapes_not_used": shaped} if shaped else {}


def _chosen(pairs, args):
    """The selected pairs, None for all."""
    if not (args.case or args.body):
        return None
    cases = select(dict.fromkeys(case for case, _ in pairs.values()), args.case, "case")
    bodies = select(dict.fromkeys(body for _, body in pairs.values()), args.body, "body")
    names = [name for name, (case, body) in pairs.items() if case in cases and body in bodies]
    if not names:
        raise Refusal(NOT_FOUND, "no declared pair of case and body matches",
                      case=args.case, body=args.body)
    return names


def _run_model(core, runner, module, args):
    """(the answer about one build, the number of its bodies): the pairs not
    within the limit, and their whole records when --case or --body asks."""
    scene, states, _ = build(module, args)
    names = _chosen(runner.pairs(scene, states), args)
    report.make_folder(args.report)
    report.make_folder(args.fields)
    since, earlier = report.earlier(args.since, args.report, "results")
    if earlier:  # before hours of computing, not after them
        report.same_model(earlier, dict(model=scene.model))
    # A pair named by the caller is computed, whether it changed or not.
    since = None if names else since
    kept = None
    if args.fields:
        from . import fields  # numpy is not needed to answer without it
        kept = fields.read(args.fields) if args.fields.exists() else {}
        kept = {name: entry for name, entry in kept.items() if name in runner.pairs(scene, states)}
    current = dict(project.head(args, scene), params=args.params, **runner.run(
        scene, args.mesh_mm, since, workers=args.workers or 1, only=names, fields=kept, states=states))
    records = current["results"]
    cases = {record["case"] for record in records.values()} if names else None
    unjudged = [dict(case=case, bodies=bodies) for case, bodies in core.unjudged(scene, states).items()
                if cases is None or case in cases]
    if unjudged:
        current["not_judged"] = unjudged
    loose = {record["case"]: record["inertia"]["no_joint"] for record in records.values()
             if record.get("inertia", {}).get("no_joint")}
    problems = _problems(core, records)
    changes = report.diff(earlier, current, item="pair", verdict="status") if earlier else None
    out = {**project.head(args, scene), **({} if records else {"note": NOTHING}),
           "summary": current["summary"], "problems": problems,
           **({"not_judged": unjudged} if unjudged else {}),
           **({"no_joint": [dict(case=case, bodies=bodies) for case, bodies in loose.items()]}
              if loose else {}),
           **_shapes_not_used(states, records),
           **({"details": {name: {key: value for key, value in record.items() if key != "note"}
                           for name, record in sorted(records.items(), key=lambda item: (
                               ORDER.index(item[1]["status"]), item[0]))}} if names else {}),
           **report.counts(current), **({"changes": changes} if changes else {}),
           **report.recalculated(since, current), **report.other_build(earlier, args)}
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        out["report"] = str(args.report)
    if args.fields:
        fields.write(args.fields, kept)
        out["fields"] = str(args.fields)
    out.update(results=report.verdicts(current, "status"), limitation=core.LIMITATION)
    if problems and not names:
        worst = records[problems[0]["pair"]]
        out["next"] = [command_line(args, "strength", ("--case", worst["case"]),
                                    ("--body", worst["body"]))]
    return out, len({record["body"] for record in records.values()})


def _problems(core, records):
    """One row per pair that is not within the limit, the worst first."""
    rows = [dict(pair=name, status=record["status"],
                 peak_mpa=record.get("max_principal_mpa"), limit_mpa=record.get("limit_mpa"),
                 reason=record.get("reason") or record.get("risk"))
            for name, record in records.items() if record["status"] != core.WITHIN]
    return sorted(rows, key=lambda row: ORDER.index(row["status"]))
