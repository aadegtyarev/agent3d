"""`agent3d printing` and `agent3d parts`: before the print is started."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import asdict

from agent3d import project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import is_number
from agent3d.common import build, command_line, select
from agent3d.commands.look import safe
from agent3d.scene import Printer

SHOWN = 3
"""how many orientations of a body are compared in the answer"""
LIMITS = ("Level layers 0.25 mm apart (wider above 100 mm), widths to about 0.05 mm. Not "
          "seen: a narrow place lower than 1 mm, a plate thinner than a layer lying "
          "flat, a diagonal fit on the bed, strength across layers, warping, support "
          "removal. An empty problems is not a promise that it prints: slice and look.")


def printer_of(module):
    """(the printer of the project, was it declared)."""
    printer = getattr(module, "PRINTER", None)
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


def chosen(args):
    """(module, scene, states, [[copies of one printed part]]): those of
    --body, else all made="printed"."""
    module = project.open_project(args.project)
    scene, states, _ = build(module, args)
    ids = [part.id for part in scene.instances]
    named = set(select(ids, args.body, "body")) if args.body else {
        part.id for part in scene.instances
        if part.body is not None and part.body.made == "printed"}
    if not named:
        raise Refusal(BAD_REQUEST, 'no body is made="printed"; name one with --body')
    from agent3d.printing import parts
    return module, scene, states, parts.same([p for p in scene.instances if p.id in named])


def _counted(body, found, placed):
    """One row for equal findings of a body (the teeth of a gear): the count and
    the place of the first."""
    rows = {}
    for one in found:
        key = one["kind"], one["value_mm"]
        if key in rows:
            rows[key]["count"] += 1
        else:
            rows[key] = dict(body=body, kind=one["kind"], value_mm=one["value_mm"], count=1,
                             at=placed.scene_point(one["at"]))
    return list(rows.values())


def printing(args):
    module, scene, states, groups = chosen(args)
    from agent3d.printing import layers, orient
    printer, declared = printer_of(module)
    wall = printer.wall_mm or 2 * printer.nozzle_mm
    bodies, problems, look = [], [], None
    for group in groups:
        first = group[0]
        ways = orient.choose(first, orient.mesh(first)[0], printer)
        used = ways[0]
        found = [*layers.narrow(used.layers, wall, "thin_wall"),
                 *layers.narrow(used.layers, printer.gap_mm, "narrow_gap"), *used.supports]
        rows = _counted(first.id, found, used)
        if orient.small_base(used.row):
            rows.append(dict(body=first.id, kind="small_base", value_mm2=used.row["bed_mm2"],
                             count=1))
        if not used.row["fits"]:
            rows.insert(0, dict(body=first.id, kind="too_big",
                                value_mm=max(used.row["size_mm"]), count=1))
        if look is None and any("at" in one for one in rows):
            look = first.id, used.turn[2], next(one["at"] for one in rows if "at" in one)
        problems += rows
        bodies.append(dict(
            bodies=[part.id for part in group],
            result="blocked" if not used.row["fits"] else "at_risk" if rows else "clear",
            chosen_by="print_down" if orient.declared(first) else "tool",
            orientations=[one.row for one in ways[:SHOWN]]))
    results = [one["result"] for one in bodies]
    return {**project.head(args, scene),
            "printer": {**asdict(printer), "wall_mm": wall, "declared": declared},
            "summary": {key: results.count(key) for key in sorted(set(results))},
            "problems": problems, "bodies": bodies, "limitation": LIMITS,
            "next": [*_see(args, states, look), command_line(args, "export 3mf", ("--out", "plate.3mf"))]}


def _see(args, states, look):
    """A picture cut through the first finding, level as the body is printed."""
    # picture draws the bodies of the only state, or all when there are several.
    if look is None or len(states) == 1 and look[0] not in next(iter(states.values())).installed:
        return []
    body, up, at = look
    axis = max(range(3), key=lambda i: abs(up[i]))
    return [command_line(args, "picture", ("--body", body), ("--cut", f"{'XYZ'[axis]}={at[axis]}"))]


def parts_list(args):
    module = project.open_project(args.project)
    scene, _, _ = build(module, args)
    from agent3d.printing import parts
    found = parts.lists(scene)
    out = args.out or f"{safe(scene.model)}-parts.csv"
    parts.write_csv(out, found)
    weighed = [row["total_g"] for row in found["print"]]
    return {**project.head(args, scene), "file": out,
            "printed_g": None if None in weighed else round(sum(weighed), 1),
            **found, "limitation": parts.NOT_RECOGNISED + " Mass of a printed part is its "
            "volume times the declared fill and the density, or mass_g: not the slicer's."}
