"""`agent3d printing` and `agent3d parts`: before the print is started."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from concurrent.futures.process import BrokenProcessPool
from contextlib import nullcontext
from dataclasses import asdict

from agent3d import fastening, project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import is_number
from agent3d.common import build, command_line, select
from agent3d.checks import memo
from agent3d.commands.look import safe
from agent3d.commands.moves import state_of
from agent3d.commands.requests import kept
from agent3d.forking import WORKERS, forked, took_kept
from agent3d.printing.analysis import analysed, known
from agent3d.scene import SKETCH, Printer, sketches

PARTS_AT_ONCE = 6
"""parts judged at the same time, each in a process with its own meshes"""
LIMITS = ("An empty problems is not a promise that it prints; what is not looked at: "
          "the page of the command.")
POSES = ("No state holds all of these bodies: some may be one part drawn in several "
         "poses, --state NAME takes one state.")


def printer_of(module, name=None):
    """(the printer of the project, was it declared): PRINTER, or of
    PRINTERS = {name: Printer} the named one, else the first."""
    printers = getattr(module, "PRINTERS", None)
    if printers is not None and hasattr(module, "PRINTER"):
        raise ValueError("model3d.py declares both PRINTER and PRINTERS: leave one")
    if name is not None and name not in (printers or ()):
        raise Refusal(BAD_REQUEST, f"--printer {name}: PRINTERS of model3d.py has "
                                   f"{list(printers or ())}")
    printer = printers[name or next(iter(printers))] if printers else getattr(module, "PRINTER", None)
    if printer is None:
        return Printer(), False
    if not isinstance(printer, Printer):
        raise ValueError("PRINTER in model3d.py is not a Printer(...)")
    numbers = (*printer.bed_mm, printer.nozzle_mm, printer.overhang_deg, printer.gap_mm,
               printer.wall_mm or 1)
    if len(printer.bed_mm) != 3 or not all(is_number(v) and v > 0 for v in numbers) \
            or printer.overhang_deg >= 90:
        raise ValueError(f"PRINTER: expected positive sizes and an angle below 90: {printer}")
    return printer, True


def _through_nozzle(bodies, printer, declared):
    """Refuse settings that the declared nozzle cannot print, as a slicer would."""
    if not declared:
        return
    for part in bodies:
        one = part.body.print_settings if part.body else None
        if one and (one.layer_mm > printer.nozzle_mm
                    or not 0.8 * printer.nozzle_mm <= one.line_mm <= 2 * printer.nozzle_mm):
            raise ValueError(f"{part.id!r}: layer_mm {one.layer_mm} must not be above the nozzle "
                             f"{printer.nozzle_mm}, line_mm {one.line_mm} within 0.8 to 2 of it")


def chosen(args, command, built=lambda module, scene: None):
    """(module, scene, states, [part to print], note): the bodies of --body,
    else all made="printed"; of --state, else of all states."""
    module = project.open_project(args.project)
    scene, states, _ = build(module, args)
    built(module, scene)
    ids = [part.id for part in scene.instances]
    named = set(select(ids, args.body, "body", commas=True)) if args.body else {
        part.id for part in scene.instances if part.body is not None and part.body.made == "printed"}
    skipped = sorted(named & set(sketches(scene)))  # a sketch is not printed, `ready` says so under "not checked"
    named -= set(skipped)
    if args.state:
        named &= set(state_of(args, command, scene, states).installed)
    if not named:
        raise Refusal(BAD_REQUEST, SKETCH.format(skipped[0]) if skipped
                      else 'no body is made="printed"; name one with --body')
    bodies = [p for p in scene.instances if p.id in named]
    _through_nozzle(bodies, *printer_of(module, args.printer))
    note = "; ".join(filter(None, [*(f"{one}: a sketch, skipped" for one in skipped),
                                   None if args.state else _poses(named, states)])) or None
    return module, scene, states, _jobs(args, bodies, states), note


def _poses(named, states):
    """A warning when the bodies may be one part drawn in several poses."""
    together = not states or any(named <= set(state.installed) for state in states.values())
    return None if together else POSES


def _jobs(args, bodies, states):
    """[{copies, down, counted_in}], one per part and side."""
    from agent3d.printing import orient, parts
    jobs = []
    for group in parts.same(bodies):
        for copies, down in orient.sides(group):
            made, state = (copies, None) if args.state else parts.counted(copies, states)
            jobs.append(dict(copies=made, down=orient.moved(down, copies[0], made[0]), counted_in=state))
    return jobs


def store_of(module, scene):
    """The store of what bodies meet, beside the model: `analysed` keeps its answers in it."""
    cache = kept(module, scene.model)[0]
    return memo.store(cache and cache / "meets.sqlite")


def analyses(jobs, printer, store=nullcontext()):
    """`analysed` of every job, in processes of their own: the CAD mesher takes
    gigabytes for a part with very many faces, and dies when it does not get
    them. Then they run again one by one, which leaves each the whole memory.
    store: store_of(), open while they run; none keeps nothing."""
    with store:
        done = {number: got for number, job in enumerate(jobs) if (got := known(job, printer)) is not None}
        took_kept("parts judged", len(done))  # read here: only the rest goes to children (and to an estimate)
        cold = [number for number in range(len(jobs)) if number not in done]
        try:
            done |= dict(zip(cold, _in_children(jobs, printer, cold, workers=min(PARTS_AT_ONCE, WORKERS))))
        except (BrokenProcessPool, MemoryError):
            done |= {number: _alone(jobs, printer, number) for number in cold}
        return [done[number] for number in range(len(jobs))]


def _in_children(jobs, printer, numbers, workers):
    done = forked(lambda number: analysed(jobs[number], printer), numbers,
                  workers=workers, what="parts judged")
    return [done[number] for number in numbers]


def _alone(jobs, printer, number):
    try:
        return _in_children(jobs, printer, [number], workers=1)[0]
    except (BrokenProcessPool, MemoryError):
        name = jobs[number]["copies"][0].id
        raise Refusal(BAD_REQUEST, f"the analysis of {name!r} died, most likely out of "
                                   "memory: simplify its mesh (fewer holes or faces) or leave "
                                   "it out with --body", bodies=[name]) from None


def _brief(record):
    """A body that prints clear is one line with its side down; the orientations tried are in --json."""
    clear = [one for one in record["bodies"] if one["result"] == "clear"]
    return {**record, "bodies": [one for one in record["bodies"] if one not in clear],
            "clear": [f"{', '.join(one['bodies'])}: clear" + (f", down {_side(one['orientations'][0]['down'])}"
                                                              if one["orientations"] else "") for one in clear]}


def _side(down):
    return down if isinstance(down, str) else f"({', '.join(f'{v:g}' for v in down)})"


def printing(args):
    args.brief = _brief
    module, scene, states, jobs, note = chosen(args, "printing")
    printer, declared = printer_of(module, args.printer)
    bodies, problems, on_supports, look = [], [], [], None
    for job, done in zip(jobs, analyses(jobs, printer, store_of(module, scene))):
        first = job["copies"][0]
        problems += [one for one in done["rows"] if not one.get("supported")]
        on_supports += [one for one in done["rows"] if one.get("supported")]
        look = look or _first_place(first, done)
        bodies.append(dict(
            bodies=[part.id for part in job["copies"]], result=done["result"],
            chosen_by="print_down" if job["down"] is not None else "tool",
            counted_in=job["counted_in"], orientations=done["orientations"]))
    results = [one["result"] for one in bodies]
    return {**project.head(args, scene),
            "printer": {**asdict(printer), "wall_mm": printer.wall_mm or 2 * printer.nozzle_mm,
                        "declared": declared},
            "summary": {key: results.count(key) for key in sorted(set(results))},
            "problems": problems, **({"on_supports": on_supports} if on_supports else {}),
            "bodies": bodies, "note": note, "limitation": LIMITS,
            "next": [*_see(args, states, look),
                     command_line(args, "export 3mf", *_selection(args), ("--out", "plate.3mf"))]}


def _selection(args):
    return ([("--state", args.state)] if args.state else []) \
        + [("--body", one) for one in args.body]


def _first_place(part, done):
    """(body, up, at) of its first finding that makes it at_risk, or None."""
    if done["result"] == "clear":
        return None
    return next(((part.id, done["up"], one["at"]) for one in done["rows"]
                 if "at" in one and one["kind"] != "small_overhangs" and not one.get("supported")), None)


def _see(args, states, look):
    """A picture cut through the first finding, level as the body is printed."""
    # picture draws the bodies of the only state, or all when there are several.
    states = fastening.declared(states)
    if look is None or len(states) == 1 and look[0] not in next(iter(states.values())).installed:
        return []
    body, up, at = look
    axis = max(range(3), key=lambda i: abs(up[i]))
    return [command_line(args, "picture", ("--body", body), ("--cut", f"{'XYZ'[axis]}={at[axis]}")),
            command_line(args, "origin", ("--state", args.state), rest=(body, *(f"{v:g}" for v in at)))]


def parts_list(args):
    module = project.open_project(args.project)
    scene, states, _ = build(module, args)
    from agent3d.printing import parts
    state = state_of(args, "parts", scene, states).name if args.state else None
    found = parts.lists(scene, states, state)
    out = args.out or f"{safe(scene.model)}-parts.csv"
    parts.write_csv(out, found)
    weighed = [row["total_g"] for row in found["print"]]
    printed = {one for row in found["print"] for one in row["bodies"]}
    return {**project.head(args, scene), "state": state, "file": out,
            "printed_g": None if None in weighed else round(sum(weighed), 1),
            **found, **parts.mass_note(scene, state, states),
            "note": None if state else _poses(printed, states),
            "limitation": parts.NOT_RECOGNISED + " Mass of a printed part is mass_g, or an "
            "estimate from print_settings or fill and the density: not the slicer's."}
