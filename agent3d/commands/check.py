"""`agent3d check` and `agent3d challenge`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from copy import copy

from agent3d import project, report
from agent3d.answer import ANSWERED, DOUBTED
from agent3d.checks import runner, variants
from agent3d.checks.engine import CLEAR, EVIDENCE
from agent3d.checks.measure import measure_first
from agent3d.common import build, command_line, extra, one_model, select
from agent3d.forking import WORKERS

LIMITATION = ("The check covers the swept volume of the moving body against the "
              "installed obstacles of this state; an assembled: answer covers "
              "overlaps of the bodies where they stand. It does not prove the order of "
              "assembly, and the numerical accuracy of the CAD kernel is not "
              "established.")
DOUBT = ("Only overlaps are challenged: not the measured gaps, not the required margin, "
         "not how a screw sits. The exact solids are placed along the free paths in "
         "steps of step_mm where they are close: an overlap that lasts for less of the "
         "way can be missed. At most three faults are planted per path, on the nearest "
         "obstacles; assembled: requests and pairs of two boxes get none, and a request "
         "with faults 0 has no proof that an overlap there would be seen. cad.bounds "
         "and the CAD kernel are common to both calculations. Sizes of parts and what "
         "model3d.py does not declare are not checked.")


def options(args):
    """What runner takes from the command line."""
    return dict(workers=args.workers or WORKERS, timeout=args.timeout or runner.TIMEOUT)


def check(args):
    module = project.open_project(args.project)
    if args.model is not None or not hasattr(module, "MODELS"):
        return _run_model(module, args)
    one_model(module, args, "request", "variant")
    record, code = report.each_model(module, args, _run_model, "result")
    troubled = [*record["failed"], *record["not_clear"]]
    if troubled:
        record["next"] = [command_line(args, "check", "--model", troubled[0])]
    return record, code


def _run_model(module, args):
    """Run the selected requests of one build; compare with an earlier run and
    with a what-if."""
    scene, states, requests = project.read(module, args.params, args.model)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")}
    edits = None if args.variant is None else variants.edits(module, args.variant)
    base_args = copy(args)
    base_args.variant = None  # the answer is of the build, the variant stands beside
    since, earlier = report.earlier(args.since, args.report, "results", "geometry")
    if earlier:  # before the run, not after it
        report.same_model(earlier, dict(model=scene.model))
    # A request named by the caller is run, whether it changed or not.
    current = runner.run(args.project, scene, states, chosen,
                         base=None if args.request else since, **options(args))
    current.update(project.head(base_args, scene))
    out = _answer(base_args, scene, current, since, earlier)
    if edits is not None:
        out["variant"] = dict(name=args.variant, **_what_if(
            args, current, variants.apply(scene, edits), states,
            variants.apply_to_requests(chosen, edits)))
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    out["limitation"] = LIMITATION
    out["next"] = _next(base_args, out["not_clear"])
    return out


def _answer(args, scene, current, since, earlier):
    """Verdicts first, then what is not clear, then the details."""
    named = {name: current["results"][name] for name in args.request
             if name in current["results"] and current["results"][name]["result"] == CLEAR}
    out = {**project.head(args, scene), "summary": current["summary"],
           "not_clear": _not_clear(current),
           **({"asked_and_clear": named} if named else {}),
           **report.outcome(current, "result"),
           **({"changes": report.diff(earlier, current)} if earlier else {}),
           **report.recalculated(since, current), **report.other_build(earlier, args)}
    out["measure_first"], out["measure_not_needed"] = measure_first(current["results"],
                                                                    scene.instances)
    return out


def _what_if(args, current, scene, states, requests):
    """A run of the edited scene next to the current one."""
    other = runner.run(args.project, scene, states, requests, base=current, **options(args))
    return dict(model=scene.model, not_clear=_not_clear(other),
                **report.outcome(other, "result"), changes=report.diff(current, other))


def _wrong_first(record):
    """The verdict, what is wrong, then the conditions; in the rows of the
    evidence the long clearance stands last."""
    first = {key: record[key] for key in ("result", "operation", *EVIDENCE) if key in record}
    for kind in EVIDENCE:
        if kind in first:
            first[kind] = [dict(sorted(row.items(), key=lambda item: item[0] == "clearance"))
                           for row in first[kind]]
    return {**first, **{key: value for key, value in record.items() if key not in first}}


def _not_clear(run):
    """The whole evidence of what is not clear; the model and the only path are
    not repeated."""
    return {name: {key: value for key, value in _wrong_first(record).items()
                   if key != "model" and (key != "paths" or len(value) > 1)}
            for name, record in sorted(run["results"].items()) if record["result"] != CLEAR}


def _next(args, not_clear):
    """Show the first problem that has a pair to show; with nothing blocked or
    unknown, challenge before printing."""
    shown = [name for name, record in not_clear.items()
             if any(record.get(kind) for kind in EVIDENCE)][:1]
    ready = [command_line(args, "picture", "--problem", name) for name in shown]
    if not {record["result"] for record in not_clear.values()} & {"blocked", "unknown"}:
        ready.append(command_line(args, "challenge"))
    return ready


def challenge(args):
    """The exit code says whether the answers were confirmed."""
    module = project.open_project(args.project)
    try:
        from agent3d.checks import challenge as second
    except ImportError as error:
        raise extra("challenge", "cad", error)
    scene, states, requests = build(module, args)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")}
    out = second.challenge(scene, states, chosen, **options(args))
    confirmed = bool(out["challenged"]) and not any(
        out[kind] for kind in ("disagreements", "missed_faults", "not_verified"))
    return ({**project.head(args, scene), "confirmed": confirmed, **out,
             "not_checked": second.not_checked(scene, states, requests), "limitation": DOUBT},
            ANSWERED if confirmed else DOUBTED)
