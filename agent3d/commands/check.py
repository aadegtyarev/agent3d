"""`agent3d check` and `agent3d challenge`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json

from agent3d import project, report
from agent3d.answer import ANSWERED, DOUBTED
from agent3d.checks import runner, variants
from agent3d.checks.challenge import never_installed
from agent3d.checks.clearance import declared_bases
from agent3d.checks.engine import (AT_RISK, BLOCKED, CLEAR, UNKNOWN, bad_pairs,
                                   comparable, what_is_wrong)
from agent3d.checks.measure import measure_first
from agent3d.common import build, command_line, one_model, select
from agent3d.forking import WORKERS
from agent3d.render import scalar
from agent3d.wires import RESERVE_MM

LIMITATION = ("The check covers the swept volume of the moving body against the "
              "installed obstacles of this state; an assembled: answer covers "
              "overlaps of the bodies where they stand. It does not prove the order of "
              "assembly, and the numerical accuracy of the CAD kernel is not "
              "established.")
DOUBT = ("Only overlaps are challenged: not the measured gaps, not the required margin, "
         "not how a screw sits, not mated pairs. The exact solids are placed along the free paths in "
         "steps of step_mm where they are close: an overlap that lasts for less of the "
         "way can be missed. At most three faults are planted per path, on the nearest "
         "obstacles; assembled: requests and pairs of two boxes get none, and a request "
         "with faults 0 has no proof that an overlap there would be seen. cad.bounds "
         "and the CAD kernel are common to both calculations. Sizes of parts and what "
         "model3d.py does not declare are not checked.")


WIRES = (" In wires, buy_mm is the bought length, else the path with slack_mm and "
         f"{RESERVE_MM} mm for the ends; spare_mm is the length beyond the path: it is not "
         "drawn, room for it is not checked; bend_mm is the tightest corner and min_mm the "
         "smallest inside radius allowed, an assumption unless the model gives bend_mm. A "
         "wire is a stiff tube along the given points: no sag, no routing is searched; "
         "within end_mm of an end its contact with that end's body is not judged; a move "
         "of one end body does not look at what the wire meets on the way.")

SEATS = (" A pair listed in seats was measured only after the move had left the seat: "
         "a lip or rib beside it can stay unseen as a shortage "
         "(check.md: what seats does not see).")
MATED = (" No clearance is applied anywhere on the two bodies of a mated pair: a path "
         "judges how their overlap changes.")
ONE_STATE = (" screw: looks only at the state in which the screw is driven; wire: judges "
             "bend and length once, and the ends in the states that hold the wire and "
             "shape an end body.")

ORDER = (BLOCKED, UNKNOWN, AT_RISK, CLEAR)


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
        record["next"] = [command_line(args, "check", ("--model", troubled[0]))]
    return record, code


def _run_model(module, args):
    """(the answer about one build, the number of its bodies): run the selected
    requests and compare with an earlier run. With --variant the answer is of
    the edited build and is compared with the ordinary one."""
    scene, states, requests = project.read(module, args.params, args.model)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")}
    edits = None if args.variant is None else variants.edits(module, args.variant)
    since, earlier = report.earlier(args.since, args.report, "results", "geometry")
    if earlier:  # before the run, not after it
        report.same_model(earlier, dict(model=scene.model))
    if since and since.get("variant"):
        since = None  # nothing of a what-if is carried into another run
    # A request named by the caller is run, whether it changed or not.
    current = runner.run(args.project, scene, states, chosen,
                         base=None if args.request else since, **options(args))
    recalculated = report.recalculated(since, current)
    if edits is not None:
        earlier = dict(current, params=args.params)  # the ordinary build
        scene = variants.apply(scene, edits)
        states = variants.apply_to_states(states, edits)
        chosen = variants.apply_to_requests(chosen, edits)
        current = runner.run(args.project, scene, states, chosen, base=earlier,
                             **options(args))
    current.update(project.head(args, scene), params=args.params)
    current["measure_first"] = measure_first(current["results"], scene.instances)
    current["never_installed"] = never_installed(scene, states)
    current["declared_bases"] = declared_bases(
        scene, *(request["scene"] for request in chosen.values() if "scene" in request))
    out = {**_answer(args, scene, current, earlier), **recalculated}
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    ready = _next(args, out["problems"], scene, states, chosen, current)
    wired = [record["wire"] for _, record in sorted(current["results"].items())
             if "wire" in record]
    if wired:
        out["wires"] = wired
    out.update(results=report.verdicts(current, "result"),
               limitation=LIMITATION + (WIRES if wired else "")
               + _limits(current["results"], states),
               **({"next": ready} if ready else {}))
    return out, len(scene.instances)


def _limits(records, states):
    """What else these answers do not say."""
    paths = [path for record in records.values() for path in record.get("paths", ())]
    mated = any(path.get("mated") or any("why" in row for kind in ("witnesses", "risks",
                "unresolved") for row in path[kind]) for path in paths)
    shaped = any(state.shapes for state in states.values()) and any(
        name.startswith(("screw:", "wire:")) for name in records)
    return (SEATS if any(path.get("seats") for path in paths) else "") \
        + (MATED if mated else "") + (ONE_STATE if shaped else "")


def _answer(args, scene, current, earlier):
    """The verdicts, then the bad pairs; the whole evidence only when asked
    for by --request."""
    return {**project.head(args, scene), "summary": current["summary"],
            "problems": _problems(current["results"]),
            **({"never_installed": current["never_installed"]}
               if current["never_installed"] else {}),
            **({"declared_bases": current["declared_bases"]}
               if current["declared_bases"] else {}),
            **_details(args, current["results"]),
            **report.counts(current),
            **({"changes": report.diff(earlier, current)} if earlier else {}),
            **report.other_build(earlier, args),
            "measure_first": current["measure_first"]}


def _details(args, records):
    """The whole evidence of the asked requests, the bad ones first; one path is
    not repeated."""
    if not args.request:
        return {}
    worst = sorted(records.items(), key=lambda item: (ORDER.index(item[1]["result"]), item[0]))
    return dict(details={name: {key: value for key, value in record.items()
                                if key != "paths" or len(value) > 1}
                         for name, record in worst})


def _problems(records):
    """One row per bad pair of every request that is not clear, the worst first."""
    rows = [row for name, record in sorted(records.items()) if record["result"] != CLEAR
            for row in _rows(name, record)]
    return sorted(rows, key=lambda row: ORDER.index(row["result"]))


def _rows(name, record):
    rows = [dict(request=name, result=result, bodies=bodies, at=_at(record, row),
                 what=what_is_wrong(row)) for result, bodies, row in bad_pairs(record)]
    return rows or [dict(request=name, result=record["result"], bodies=[],
                         at=record.get("operation"), what={})]


def _at(record, row):
    """The path of a problem and how far along it, when that is known."""
    if "angle_deg" in row:
        shift = f", {scalar(row['offset_mm'])} mm" if row["offset_mm"] else ""
        return (f"{record.get('operation')} step {row['step']} at "
                f"{scalar(row['angle_deg'])} deg{shift}")
    if "path_mm" not in row:
        return record.get("operation")
    return f"{record.get('operation')} at {scalar(row['path_mm'])} mm"


def _show(args, problems):
    """The commands about the first problem: its picture, and its whole
    evidence unless it was asked for."""
    ready = []
    shown = next((row["request"] for row in problems if row["bodies"]), None)
    if shown:
        ready.append(command_line(args, "picture", ("--problem", shown)))
    if problems and not args.request:
        ready.append(command_line(args, "check", ("--request", problems[0]["request"])))
    return ready


def _next(args, problems, scene, states, requests, current):
    """With nothing blocked or unknown and something to compare, challenge
    before printing."""
    ready = _show(args, problems)
    if not {row["result"] for row in problems} & {BLOCKED, UNKNOWN} and any(
            comparable(scene, states, requests[name]) for name in current["results"]):
        ready.append(command_line(args, "challenge"))
    return ready


def challenge(args):
    """The exit code says whether anything spoke against the answers."""
    module = project.open_project(args.project)
    from agent3d.checks import challenge as second
    scene, states, requests = build(module, args)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")
              if "wire" not in requests[name]}
    out = second.challenge(scene, states, chosen, **options(args))
    problems = _doubts(out)
    without = sorted(name for name, one in out["challenged"].items() if not one["faults"])
    verdict = ("not_confirmed" if problems else
               "no_disagreement" if out["challenged"] else "nothing_challenged")
    answer = {**project.head(args, scene), "verdict": verdict,
              "summary": {"requests": len(chosen), "challenged": len(out["challenged"])},
              "problems": problems, "without_faults": without,
              "not_challenged": out["not_challenged"],
              **({"details": {key: value for key, value in out.items()
                              if key != "not_challenged"}} if args.request else {}),
              "not_checked": second.not_checked(scene, states, requests), "limitation": DOUBT}
    if problems and not args.request:
        answer["next"] = [command_line(args, "challenge", ("--request", problems[0]["request"]))]
    return answer, ANSWERED if verdict == "no_disagreement" else DOUBTED


def _doubts(out):
    """One row per thing the second calculation says against an answer."""
    return [dict(request=row["request"], result=result,
                 bodies=[row[key] for key in ("moving", "obstacle") if key in row],
                 at=row.get("operation"),
                 what={key: row[key] for key in ("overlap_mm3", "reason", "detail")
                       if key in row})
            for kind, result in (("disagreements", "disagreement"),
                                 ("missed_faults", "missed_fault"),
                                 ("not_verified", "not_verified"))
            for row in out[kind]]
