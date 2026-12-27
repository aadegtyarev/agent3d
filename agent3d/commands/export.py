"""`agent3d export FORMAT`: the model for another program."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import project
from agent3d.commands.look import safe
from agent3d.commands.printing import analysed, chosen, in_child, printer_of
from agent3d.common import command_line

NOT_CARRIED = ["walls, infill, layer height, supports and temperatures: set them in the slicer",
               "the material is a name only: choose the filament in the slicer",
               "the declared fill is not an infill setting"]
LIMITS = ("Meshes of the solids, within tolerance_mm of them; copies lie in one row, "
          "arrange them on plates in the slicer.")


def export(args):
    return FORMATS[args.format](args)


def threemf(args):
    module, scene, _, jobs, note = chosen(args, "export")
    printer, _ = printer_of(module)
    items, rows, risky, tolerance = _items(scene, jobs, printer)
    out = args.out or f"{safe(scene.model)}-3mf"
    from agent3d.printing import threemf as writer
    for path, those in _files(out, items):
        writer.write(path, those, printer.bed_mm)
    return {**project.head(args, scene), "out": out, "bodies": rows,
            "tolerance_mm": round(tolerance, 3), "at_risk": risky, "not_carried": NOT_CARRIED,
            "note": note, "limitation": LIMITS,
            "next": [command_line(args, "printing")]}


def _items(scene, jobs, printer):
    """(what to write, rows of the answer, the parts printing does not pass, the
    largest tolerance)."""
    from agent3d.visual import model
    colours = model.colours(scene.instances)
    items, rows, risky, tolerance = [], [], [], 0.0
    for job in jobs:
        first = job["copies"][0]
        done = in_child(lambda: analysed(job, printer), first)
        tolerance = max(tolerance, done["error"])
        material = first.body.material if first.body else None
        items.append(dict(name=first.id, vertices=done["vertices"], faces=done["faces"],
                          material=material, color=colours[first.id], count=len(job["copies"])))
        best = done["orientations"][0]
        rows.append(dict(bodies=[part.id for part in job["copies"]], copies=len(job["copies"]),
                         material=material, down=best["down"], size_mm=best["size_mm"],
                         volume_mm3=round(done["volume"], 1), counted_in=job["counted_in"]))
        if done["result"] != "clear":
            risky.append(first.id)
    return items, rows, risky, tolerance


def _files(out, items):
    """[(path, its items)]: one .3mf file, or a folder with a file per part."""
    if Path(out).suffix.lower() == ".3mf":
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        return [(Path(out), items)]
    Path(out).mkdir(parents=True, exist_ok=True)
    named = {}
    for item in items:  # two sides of one part are two files
        stem, n = safe(item["name"]), 1
        while (name := stem if n == 1 else f"{stem}-{n}") in named:
            n += 1
        named[name] = item
    return [(Path(out) / f"{name}.3mf", [item]) for name, item in named.items()]


FORMATS = {"3mf": threemf}
