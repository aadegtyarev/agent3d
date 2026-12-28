"""`agent3d slice`: from the model to files ready for the printer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.commands.export import _items, _old, _plates
from agent3d.commands.look import safe
from agent3d.commands.printing import chosen, printer_of
from agent3d.forking import say

DECLARE = ('declare the printer in model3d.py by the names Bambu Studio has: Printer(bed_mm=..., '
           'nozzle_mm=..., profile="...", filaments={"petg": "..."})')
LIMITS = ("Sliced by Bambu Studio only, nothing sent anywhere; no picture of the plate. An "
          "empty problems is not a promise that it prints. PrusaSlicer: export 3mf, and slice "
          "there.")


def slice_plates(args):
    module, scene, _, jobs, note = chosen(args, "slice")
    out = Path(args.out or f"{safe(scene.model)}-sliced")
    for file in _old(out):  # first: a refused run leaves nothing that looks sliced
        file.unlink()
    printer, declared = printer_of(module)
    program, profiles, bed_type, model_id, left = _declared(printer, jobs)
    plates = _old(out / "plates")  # refused before the long part
    say("printed bodies judged for the printer", f": {len(jobs)}")
    items, judged, risky, _ = _items(scene, jobs, printer)
    heights = _heights(judged, printer, left)
    laid = _plates(out / "plates", plates, items, printer, declared, left)
    rows = [_plate(program, profiles, bed_type, model_id, one, jobs, heights, risky, out)
            for one in laid["files"]]
    problems = [found for row in rows for found in _problems(row, risky)]
    return {**project.head(args, scene), "out": str(out), "plates": len(rows),
            "summary": {key: sum(row["result"] == key for row in rows)
                        for key in sorted({row["result"] for row in rows})},
            "problems": problems, "files": rows, "at_risk": list(risky), "note": note,
            "limitation": LIMITS}


def _declared(printer, jobs):
    """(program, {material: its profiles}, the build plate, the model's id, the
    mm of the bed kept empty): every name checked before the long part."""
    from agent3d.printing import bambuslice
    if not (printer.profile and isinstance(printer.filaments, dict)):
        raise Refusal(BAD_REQUEST, DECLARE)
    materials = {job["copies"][0].body.material if job["copies"][0].body else None for job in jobs}
    missing = sorted(str(one) for one in materials - set(printer.filaments))
    if missing:
        raise Refusal(BAD_REQUEST, f"PRINTER.filaments has no filament for material {missing}")
    program, root = bambuslice.find()
    machine = bambuslice.profile(root, "machine", printer.profile, "profile")
    wrong = bambuslice.differences(printer, machine)
    if wrong:
        raise Refusal(BAD_REQUEST, f"{printer.profile!r}: " + "; ".join(wrong))
    process = bambuslice.profile(root, "process",
                                 printer.process or machine.get("default_print_profile"),
                                 "process", printer.profile)
    profiles = {material: dict(machine=machine, process=process,
                               filament=bambuslice.profile(root, "filament",
                                                           printer.filaments[material],
                                                           f"filaments[{material!r}]",
                                                           printer.profile))
                for material in materials}
    model = bambuslice.machine_model(root, machine)
    return (program, profiles, model.get("default_bed_type"), model.get("model_id"),
            bambuslice.excluded(machine))


def _heights(judged, printer, left):
    """{name on a plate: its height}; a part larger than the bed is refused."""
    room = (printer.bed_mm[0] - left, *printer.bed_mm[1:])
    large = [row["bodies"][0] for row in judged
             if any(size > side for size, side in zip(row["size_mm"], room))]
    if large:
        raise Refusal(BAD_REQUEST, f"larger than the {list(room)} mm that are printed on: {large}")
    return {row["bodies"][0]: row["size_mm"][2] for row in judged}


def _problems(row, risky):
    """What the slicer warns of on a plate, and what printing finds there."""
    if row.get("warning"):
        yield dict(plate=row["file"], what=row["warning"],
                   bodies=[name for name in row["parts"]
                           if f"object {name} has" in row["warning"]])
    for name in row["parts"]:
        if name in risky:
            yield dict(plate=row["file"], what=f"printing finds {', '.join(risky[name])}",
                       bodies=[name])


def _plate(program, profiles, bed_type, model_id, plate, jobs, heights, risky, out):
    """The row of one plate."""
    from agent3d.printing import bambuslice
    file = out / f"{Path(plate['file']).stem}.gcode.3mf"
    say("slicing", f": {file.name}")
    tallest = max(plate["parts"], key=heights.get)
    done = bambuslice.sliced(program, profiles[plate["material"]], bed_type, model_id, plate["file"], plate["parts"],
                             file, (tallest, heights[tallest]))
    at_risk = done["warning"] or any(name in risky for name in plate["parts"])
    return dict(file=str(file), material=plate["material"], color=plate["color"],
                parts=plate["parts"], result="at_risk" if at_risk else "clear",
                **done, **_estimate(jobs, plate["parts"]))


def _estimate(jobs, parts):
    """Our own mass of the plate, when every body on it says its print_settings."""
    from agent3d import rest
    firsts = {job["copies"][0].id: job["copies"][0] for job in jobs}
    grams = [(rest.mass_of(firsts[name]), count) for name, count in parts.items()
             if firsts[name].body and firsts[name].body.print_settings]
    if len(grams) < len(parts) or any(isinstance(one, str) for one, _ in grams):
        return {}
    return {"estimated_g": round(sum(one * count for one, count in grams), 1)}
