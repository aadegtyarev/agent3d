"""`agent3d check` and `agent3d challenge`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
from pathlib import Path

from agent3d import project, report
from agent3d.answer import ANSWERED, BAD_REQUEST, DOUBTED, Refusal
from agent3d.checks import apart, memo, runner, variants
from agent3d.checks.challenge import never_installed
from agent3d.checks.clearance import declared_bases
from agent3d.checks.engine import (AT_RISK, BLOCKED, CLEAR, SHOWN_MM, UNKNOWN, accepted_pairs,
                                   bad_pairs, comparable, what_is_wrong)
from agent3d.checks.measure import measure_first, no_source
from agent3d.boxes import opposite
from agent3d.common import build, command_line, one_model, select
from agent3d.forking import WORKERS
from agent3d.render import scalar
from agent3d.scene import in_state
from agent3d.wires import RESERVE_MM
from .brief import brief

LIMITATION = ("The check covers the swept volume of the moving body against the "
              "installed obstacles of this state; an assembled: answer covers "
              "overlaps of the bodies where they stand; apart: straight moves along the "
              "axes and the declared paths (a way of two moves is searched by agent3d "
              "disassemble, not here), no hands or tools. The accuracy of the CAD kernel "
              "is not established.")
DOUBT = ("Only overlaps are challenged: not the measured gaps, not the required margin, "
         "not how a screw sits, not mated pairs. The exact solids are placed along the free paths in "
         "steps of step_mm where they are close: an overlap that lasts for less of the "
         "way can be missed. At most three faults are planted per path, on the nearest "
         "obstacles; assembled: requests and pairs of two boxes get none, and a request "
         "with faults 0 has no proof that an overlap there would be seen. cad.bounds "
         "and the CAD kernel are common to both calculations; apart: questions are not "
         "challenged. Sizes of parts and what "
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


STAGES = {"look": (lambda name, request: name.startswith(project.ASSEMBLED),
                   ["the requests of the project (moves, wires, screws)",
                    "whether the product comes apart"]),
          "layout": (lambda name, request: "apart" not in request,
                     ["whether the product comes apart"])}
"""--stage -> (the requests it runs, what it does not look at)"""


def check(args):
    module = project.open_project(args.project)
    args.brief = brief  # the text is short; --json has every row and, with --request, the details
    if args.model is not None or not hasattr(module, "MODELS"):
        report.in_folder(args)
        return run_model(module, args)[0]
    one_model(module, args, "request", "variant")
    record, code = report.each_model(
        module, args, run_model, ("clear", "at_risk", "blocked", "unknown"),
        dict(request=None, result="failed", bodies=[], at=None), "what")
    record["limitation"] = LIMITATION
    if "checks" in record:
        record["checks"] = record.pop("checks")  # the answer ends with it
    troubled = [*record["failed"], *(row["model"] for row in record["problems"])]
    if troubled:
        record["next"] = [command_line(args, "check", ("--model", troubled[0]))]
    return record, code


def run_model(module, args):
    """(the answer about one build, the number of its bodies): run the selected
    requests and compare with an earlier run. With --variant the answer is of
    the edited build and is compared with the ordinary one."""
    scene, states, requests = project.read(module, args.params, args.model)
    asked, left_out = STAGES[args.stage] if args.stage else (lambda *_: True, None)
    staged = [name for name, request in requests.items() if asked(name, request)]
    out_of_stage = [name for name in args.request or () if name in requests and name not in staged]
    if out_of_stage:
        raise Refusal(BAD_REQUEST, f"--stage {args.stage} leaves this request out: drop one of "
                                   "the two", request=out_of_stage[0])
    chosen = {name: requests[name] for name in select(staged, args.request, "request")}
    stage = dict(stage=args.stage, not_checked=left_out) if args.stage else {}
    edits = None if args.variant is None else variants.edits(module, args.variant)
    report.make_folder(args.report)
    since, earlier = report.earlier(args.since, args.report, "results", "geometry")
    if earlier:  # before the run, not after it
        report.same_model(earlier, dict(model=scene.model))
    if since and since.get("variant"):
        since = None  # nothing of a what-if is carried into another run
    file = getattr(module, "__file__", None)  # none: nothing is kept
    store = file and Path(file).parent / ".cache" / "meets.sqlite"
    # A request named by the caller is run, whether it changed or not.
    current = runner.run(args.project, scene, states, chosen,
                         base=None if args.request else since,
                         store=store, **options(args))
    recalculated = report.recalculated(since, current)
    if edits is not None:
        earlier = dict(current, params=args.params)  # the ordinary build
        scene = variants.apply(scene, edits)
        states = variants.apply_to_states(states, edits)
        chosen = variants.apply_to_requests(chosen, edits)
        current = runner.run(args.project, scene, states, chosen, base=earlier,
                             store=store, **options(args))
    current.update(project.head(args, scene), params=args.params, **stage)
    current["measure_first"] = measure_first(current["results"], scene.instances)
    current["never_installed"] = never_installed(scene, states)
    current["no_source"] = no_source(scene.instances)
    current["declared_bases"] = declared_bases(
        scene, *(request["scene"] for request in chosen.values() if "scene" in request))
    out = {**project.head(args, scene), **stage,
           **_answer(args, scene, current, earlier), **recalculated}
    with memo.store(store):
        _note_clears(out, scene, states, chosen, current)
    if args.report:
        args.report.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        out["report"] = str(args.report)
    ready = _next(args, out["problems"], scene, states, chosen, current)
    wired = [record["wire"] for _, record in sorted(current["results"].items())
             if "wire" in record]
    if wired:
        out["wires"] = wired
    out.update(results=dict(sorted(_verdicts(current["results"]).items())),
               limitation=LIMITATION + (WIRES if wired else "")
               + _limits(current["results"], states),
               **({"next": ready} if ready else {}))
    return out, len(scene.instances)


def _note_clears(out, scene, states, requests, current):
    """To each overlap at rest that is shown, whether a small shift of one body
    would clear it: an overlap on one side only is a drawing slip, not a snap."""
    from agent3d.checks.probe import clears

    def note(row, request, bodies):
        asked = requests[request]
        parts = {part.id: part for part in in_state(
            asked.get("scene", scene), states[asked["state"]]).instances}
        if way := clears(parts[bodies[0]], parts[bodies[1]], current["results"][request]["limit_mm3"]):
            row["clears"] = way

    for row in out["problems"]:
        if row["request"].startswith(project.ASSEMBLED) and "overlap_mm3" in row["what"]:
            note(row["what"], row["request"], row["bodies"])
    for row in out.get("declared_overlaps", ()):
        note(row, row["request"], row["bodies"])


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
            **_not_printable(current["results"]),
            **accepted_pairs(current["results"]), **_declared_overlaps(current["results"]),
            **_snapped(current["results"]),
            **_not_held(current["results"]),
            **({"never_installed": current["never_installed"]}
               if current["never_installed"] else {}),
            **({"declared_bases": current["declared_bases"]}
               if current["declared_bases"] else {}),
            **_details(args, current["results"]),
            **report.counts(current),
            **({"changes": report.diff(earlier, current)} if earlier else {}),
            **report.other_build(earlier, args),
            "measure_first": current["measure_first"],
            **({"no_source": current["no_source"]} if current["no_source"] else {})}


def _not_printable(records):
    """Why the order is not good to print although no row may say so, and what
    of a state was left out."""
    bodies = {body for record in records.values() for body in record.get("to_measure", ())}
    out = {key: why for record in records.values()
           for key, why in record.get("left_out", {}).items()}
    why = [f"{len(bodies)} bodies to measure first: gaps on the way out are short beside "
           "guessed sizes (measure_first)"] if bodies else []
    if loose := _not_held(records):
        why.append(f"nothing declared holds the parts of {len(loose['not_held'])} rows of "
                   'not_held: draw the fastening or say it, Pair(part, to, "held", why)')
    if held := {key for record in records.values() for key in apart.unjudged(record)}:
        why.append(f"{len(held)} bodies left out of the question (left_out)")
    return {**({"not_good_to_print": "; ".join(why)} if why else {}),
            **({"left_out": out} if out else {})}


def _verdicts(records):
    """One word per request, and of a state that is not asked apart whose
    answer covers it."""
    return {**{project.APART + other: f"in {name}" for name, record in records.items()
               for other in record.get("stands_for", ())},
            **{name: record["result"] for name, record in records.items()}}


def _snapped(records):
    """The snaps that the order takes by hand, one row per pair, of the state
    where it is deepest: how far one of the two must give is for the developer
    to judge."""
    found = {}
    for name, record in records.items():
        for step in record.get("steps", ()):
            for row in step.get("snapped", ()):
                pair = tuple(sorted(row["bodies"]))
                if pair not in found or (row.get("depth_mm") or 0) > (found[pair]["depth_mm"] or 0):
                    found[pair] = dict(request=name, **row, **_ask(row["why"], row.get("depth_mm")))
    return {"snapped": list(found.values())} if found else {}


def _declared_overlaps(records):
    """The pairs that the project declares meant and that overlap where they
    stand, one row per pair, of the state where it is deepest: a declaration
    hides no depth."""
    found = {}
    deep = lambda row: (row["depth_mm"] or 0, row["overlap_mm3"])
    for name, record in records.items():
        for row in (*record.get("witnesses", ()), *record.get("mated", ())):
            pair = tuple(sorted(row.get("bodies", ())))
            if "declared" in row and (pair not in found or deep(row) > deep(found[pair])):
                found[pair] = dict(
                    request=name, bodies=row["bodies"], declared=row["declared"],
                    why=row["why"], depth_mm=row["depth_mm"],
                    overlap_mm3=round(row["overlap_mm3"], 3), **_ask(row["why"], row["depth_mm"]))
    return {"declared_overlaps": list(found.values())} if found else {}


def _ask(why, depth):
    """What to ask about an overlap deeper than every length its why gives."""
    said = [float(length.replace(",", ".")) for length in re.findall(r"(\d+(?:[.,]\d+)?) ?mm\b", why)]
    meant = said and depth is not None and depth <= max(said) + SHOWN_MM
    return {} if meant else {"ask": "is it meant? measure or confirm"}


def _not_held(records):
    """The parts that nothing holds, each said once over the states."""
    found = {}
    for name, record in sorted(records.items()):
        for row in record.get("not_held", ()):
            found.setdefault(tuple(row["bodies"]), dict(request=name, **row))
    return {"not_held": list(found.values())} if found else {}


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
    """One row per bad pair of every request that is not clear, the worst first.
    Of states that are each taken apart, the same row is said once."""
    said = _said(records)
    rows = [row for name, record in sorted(records.items()) if record["result"] != CLEAR
            for row in _rows(name, record, said if name.startswith(project.APART) else ())]
    once = {}
    for number, row in enumerate(rows):
        what = tuple(sorted((key, value) for key, value in row["what"].items() if key not in ("also", "at")))
        same = (row["result"], tuple(row["bodies"]), what)
        once.setdefault(same if row["request"].startswith(project.APART) else number, row)
    return sorted(once.values(), key=lambda row: ORDER.index(row["result"]))


def _said(records):
    """{(moving, obstacle, axis): the smallest gap} of the bad pairs of a
    straight way of the project's own requests, seen from either body."""
    found = {}
    for name, record in records.items():
        if name.startswith(project.APART):
            continue
        for _, bodies, row in bad_pairs(record):
            axis = row.get("axis")
            if len(bodies) == 2 and isinstance(axis, str) and "angle_deg" not in row:
                (one, other), gap = bodies, _gap_of(row)
                for key in ((one, other, axis), (other, one, opposite(axis))):
                    if gap is not None:
                        found[key] = min(gap, found.get(key, gap))
    return found


def _gap_of(row):
    """The gap of a row, below any for an overlap; None when it tells neither."""
    return -1.0 if "overlap_mm3" in row else row.get("gap_mm")


def _named(said, bodies, row):
    """Does a request of the project already say it, with a gap no larger?"""
    axis = row.get("axis")  # a tilted one is a vector, never one of said
    gap, named = _gap_of(row), said and said.get((*bodies, axis if isinstance(axis, str) else None))
    return gap is not None and isinstance(named, float) and gap >= named - SHOWN_MM


def _rows(name, record, said):
    """A gap that a request of the project names on the same way, as small or
    smaller, is not said twice. Of the order of disassembly, one row per move: its worst gap,
    the other neighbours by name (the report keeps every pair)."""
    found = bad_pairs(record)
    kept = [one for one in found
            if "knot" in one[2] or not _named(said, *one[1:])]
    others = {}
    if name.startswith(project.APART):
        moves = {}
        for one in kept:
            key = tuple(one[2]["group"]) if "knot" not in one[2] else id(one[2])
            moves.setdefault(key, []).append(one)
        kept = []
        for pairs in moves.values():
            pairs.sort(key=lambda one: (ORDER.index(one[0]), one[2].get("gap_mm", 0.0)))
            kept.append(pairs[0])
            also = dict.fromkeys(one[1][1] for one in pairs[1:])
            also.pop(pairs[0][1][1], None)
            if also:
                others[id(pairs[0][2])] = list(also)
    rows = [dict(request=name, result=result, bodies=bodies, at=_at(record, row),
                 what=dict(what_is_wrong(row),
                           **({"also": others[id(row)]} if id(row) in others else {})))
            for result, bodies, row in kept]
    return rows if found else [dict(request=name, result=record["result"], bodies=[],
                                    at=record.get("operation"), what={})]


def _at(record, row):
    """The path of a problem and how far along it, when that is known."""
    if "angle_deg" in row:
        shift = f", {scalar(row['offset_mm'])} mm" if row["offset_mm"] else ""
        return (f"{record.get('operation')} step {row['step']} at "
                f"{scalar(row['angle_deg'])} deg{shift}")
    operation = row.get("operation", record.get("operation"))
    if "path_mm" not in row:
        return operation
    return f"{operation} at {scalar(row['path_mm'])} mm"


def _show(args, problems):
    """The commands about the first problem: its picture, and its whole
    evidence unless it was asked for."""
    ready = []
    shown = next((row for row in problems if row["bodies"]), None)
    if shown:
        # One question holds all its pairs: say which one is meant.
        of = f":{shown['bodies'][0]}" if shown["request"].startswith(project.APART) else ""
        ready.append(command_line(args, "picture", ("--problem", shown["request"] + of)))
    if problems and not args.request:
        ready.append(command_line(args, "check", ("--request", problems[0]["request"])) + " --json")
    if held := next((row for row in problems if "knot" in row["what"]), None):
        state = held["request"].removeprefix(project.APART)
        ready.append(command_line(args, "disassemble", ("--state", state)))
    return ready


def _next(args, problems, scene, states, requests, current):
    """With nothing blocked or unknown and something to compare, challenge
    before printing."""
    ready = _show(args, problems)
    if not args.stage and not {row["result"] for row in problems} & {BLOCKED, UNKNOWN} and any(
            comparable(scene, states, requests[name]) for name in current["results"]):
        ready.append(command_line(args, "challenge"))
    return ready


def challenge(args):
    """The exit code says whether anything spoke against the answers."""
    module = project.open_project(args.project)
    from agent3d.checks import challenge as second
    scene, states, requests = build(module, args)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")
              if "wire" not in requests[name] and "apart" not in requests[name]}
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
