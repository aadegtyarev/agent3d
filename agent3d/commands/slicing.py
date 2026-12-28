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
    printer, declared = printer_of(module)
    program, profiles, bed_type, model_id = _declared(printer, jobs)
    out = Path(args.out or f"{safe(scene.model)}-sliced")
    old, plates = _old(out), _old(out / "plates")  # refused before the long part
    say("printed bodies judged for the printer", f": {len(jobs)}")
    items, _, risky, _ = _items(scene, jobs, printer)
    laid = _plates(out / "plates", plates, items, printer, declared)
    for file in old:
        file.unlink()
    rows = [_plate(program, profiles, bed_type, model_id, one, jobs, out)
            for one in laid["files"]]
    problems = [dict(plate=row["file"], what=row["warning"],
                     bodies=[name for name in row["parts"] if name in row["warning"]])
                for row in rows if row.get("warning")]
    return {**project.head(args, scene), "out": str(out), "plates": len(rows),
            "summary": {key: sum(row["result"] == key for row in rows)
                        for key in sorted({row["result"] for row in rows})},
            "problems": problems, "files": rows, "at_risk": risky, "note": note,
            "limitation": LIMITS}


def _declared(printer, jobs):
    """(program, {material: its profiles}, the build plate, the model's id):
    every name checked before the long part."""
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
    return program, profiles, model.get("default_bed_type"), model.get("model_id")


def _plate(program, profiles, bed_type, model_id, plate, jobs, out):
    """The row of one plate."""
    from agent3d.printing import bambuslice
    file = out / f"{Path(plate['file']).stem}.gcode.3mf"
    say("slicing", f": {file.name}")
    done = bambuslice.sliced(program, profiles[plate["material"]], bed_type, model_id,
                             plate["file"], plate["parts"], file)
    return dict(file=str(file), material=plate["material"], color=plate["color"],
                parts=plate["parts"], result="at_risk" if done["warning"] else "clear",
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
