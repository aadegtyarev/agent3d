"""`agent3d check` and `agent3d challenge`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from copy import copy

from agent3d import project, report
from agent3d.answer import ANSWERED, DOUBTED
from agent3d.checks import runner, variants
from agent3d.checks.engine import (AT_RISK, BLOCKED, CLEAR, EVIDENCE, RISK, UNKNOWN,
                                   UNRESOLVED, WITNESS)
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
        return _run_model(module, args)[0]
    one_model(module, args, "request", "variant")
    record, code = report.each_model(
        module, args, _run_model, ("clear", "at_risk", "blocked", "unknown"),
        dict(request=None, result="failed", bodies=[], at=None), "what")
    record["limitation"] = LIMITATION
    troubled = [*record["failed"], *(row["model"] for row in record["problems"])]
    if troubled:
        record["next"] = [command_line(args, "check", "--model", troubled[0])]
    return record, code


def _run_model(module, args):
    """(the answer about one build, the number of its bodies): run the selected
    requests; compare with an earlier run and with a what-if."""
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
    current.update(project.head(base_args, scene), params=args.params)
    current["measure_first"], current["measure_not_needed"] = measure_first(
        current["results"], scene.instances)
    out = _answer(base_args, scene, current, since, earlier)
    if edits is not None:
        out["variant"] = dict(name=args.variant, **_what_if(
            args, current, variants.apply(scene, edits), states,
            variants.apply_to_requests(chosen, edits)))
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    out.update(results=report.verdicts(current, "result"), limitation=LIMITATION,
               next=_next(base_args, out["problems"]))
    return out, len(scene.instances)


def _answer(args, scene, current, since, earlier):
    """The verdicts, then the bad pairs; the whole evidence only when asked
    for by --request."""
    return {**project.head(args, scene), "summary": current["summary"],
            "problems": _problems(current["results"]),
            **_details(args, current["results"]),
            **report.counts(current),
            **({"changes": report.diff(earlier, current)} if earlier else {}),
            **report.recalculated(since, current), **report.other_build(earlier, args),
            "measure_first": current["measure_first"],
            **({"measure_not_needed": current["measure_not_needed"]} if args.request else {})}


def _what_if(args, current, scene, states, requests):
    """A run of the edited scene next to the current one."""
    other = runner.run(args.project, scene, states, requests, base=current, **options(args))
    return dict(model=scene.model, summary=other["summary"],
                problems=_problems(other["results"]), **_details(args, other["results"]),
                **report.counts(other), changes=report.diff(current, other),
                results=report.verdicts(other, "result"))


def _details(args, records):
    if not args.request:
        return {}
    return dict(details={name: _wrong_first(record) for name, record in sorted(records.items())})


def _wrong_first(record):
    """The verdict, what is wrong, then the conditions; in the rows of the
    evidence the long clearance stands last."""
    first = {key: record[key] for key in ("result", "operation", *EVIDENCE) if key in record}
    for kind in EVIDENCE:
        if kind in first:
            first[kind] = [dict(sorted(row.items(), key=lambda item: item[0] == "clearance"))
                           for row in first[kind]]
    return {**first, **{key: value for key, value in record.items() if key not in first}}


def _problems(records):
    """One row per bad pair of every request that is not clear, the worst first."""
    rows = [row for name, record in sorted(records.items()) if record["result"] != CLEAR
            for row in _pairs(name, record)]
    return sorted(rows, key=lambda row: (BLOCKED, UNKNOWN, AT_RISK).index(row["result"]))


def _pairs(name, record):
    """The pairs behind the verdict of a request, each by its worst evidence.
    A thread is no problem: it changes no verdict."""
    found = {}
    for kind, result in ((WITNESS, BLOCKED), (UNRESOLVED, UNKNOWN), (RISK, AT_RISK)):
        for row in sorted(record.get(kind) or (), key=_badness):
            bodies = list(row.get("bodies") or (row["moving"], row["obstacle"]))
            found.setdefault(tuple(bodies), dict(
                request=name, result=result, bodies=bodies, at=record.get("operation"),
                what=_what(row)))
    return list(found.values()) or [dict(request=name, result=record["result"], bodies=[],
                                         at=record.get("operation"), what={})]


def _badness(row):
    """A larger overlap and a smaller gap come first."""
    return -row.get("overlap_mm3", 0), row.get("gap_mm", 0)


def _what(row):
    for keys in (("overlap_mm3",), ("reason",), ("gap_mm", "required_mm")):
        if keys[0] in row:
            return {key: row[key] for key in keys if key in row}
    return {}


def _next(args, problems):
    """Show the first problem, give its whole evidence unless it was asked for;
    with nothing blocked or unknown, challenge before printing."""
    ready = []
    shown = next((row["request"] for row in problems if row["bodies"]), None)
    if shown:
        ready.append(command_line(args, "picture", "--problem", shown))
    if problems and not args.request:
        ready.append(command_line(args, "check", "--request", problems[0]["request"]))
    if not {row["result"] for row in problems} & {BLOCKED, UNKNOWN}:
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
    problems = [dict(request=row["request"], result=result, bodies=_two(row),
                     at=row.get("operation"),
                     what={key: row[key] for key in ("overlap_mm3", "reason", "detail")
                           if key in row})
                for kind, result in (("disagreements", "disagreement"),
                                     ("missed_faults", "missed_fault"),
                                     ("not_verified", "not_verified"))
                for row in out[kind]]
    confirmed = bool(out["challenged"]) and not problems
    answer = {**project.head(args, scene), "confirmed": confirmed,
              "summary": {key: len(out[key]) for key in ("challenged", "not_challenged")},
              "problems": problems,
              **({"details": {key: value for key, value in out.items()
                              if key != "not_challenged"}} if args.request else {}),
              "not_challenged": out["not_challenged"],
              "not_checked": second.not_checked(scene, states, requests), "limitation": DOUBT}
    if problems and not args.request:
        answer["next"] = [command_line(args, "challenge", "--request", problems[0]["request"])]
    return answer, ANSWERED if confirmed else DOUBTED


def _two(row):
    return [row[key] for key in ("moving", "obstacle") if key in row]
