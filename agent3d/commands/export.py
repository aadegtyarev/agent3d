"""`agent3d export FORMAT`: the model for another program."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import project
from agent3d.commands.look import safe
from agent3d.commands.printing import chosen, printer_of
from agent3d.common import command_line

NOT_CARRIED = ["walls, infill, layer height, supports and temperatures: set them in the slicer",
               "the material is a name only: choose the filament in the slicer",
               "the declared fill is not an infill setting"]


def export(args):
    return FORMATS[args.format](args)


def threemf(args):
    module, scene, _, groups = chosen(args)
    from agent3d.printing import orient, threemf as writer
    from agent3d.visual import model
    printer, _ = printer_of(module)
    colours = model.colours(scene.instances)
    items, rows, tolerance = [], [], 0.0
    for group in groups:
        first = group[0]
        solid, error = orient.mesh(first)
        used = orient.choose(first, solid, printer)[0]
        tolerance = max(tolerance, error)
        material = first.body.material if first.body else None
        items.append(dict(name=first.id, solid=used.solid, material=material,
                          color=colours[first.id], count=len(group)))
        rows.append(dict(bodies=[part.id for part in group], copies=len(group),
                         material=material, down=used.row["down"], size_mm=used.row["size_mm"],
                         volume_mm3=round(float(used.solid.volume()), 1)))
    out = args.out or f"{safe(scene.model)}-3mf"
    beyond = []
    for path, those in _files(out, items):
        places = writer.write(path, those, printer.bed_mm[0])
        sizes = (i for i in those for _ in range(i["count"]))
        if any(y + i["solid"].bounding_box()[4] > printer.bed_mm[1]
               for (_, y), i in zip(places, sizes)):
            beyond.append(str(path))
    return {**project.head(args, scene), "out": out, "bodies": rows,
            "tolerance_mm": round(tolerance, 3), "more_than_one_plate": beyond,
            "not_carried": NOT_CARRIED,
            "limitation": "Meshes of the solids, within tolerance_mm of them; a body is not "
                          "checked here.",
            "next": [command_line(args, "printing")]}


def _files(out, items):
    """[(path, its items)]: one .3mf file, or a folder with a file per part."""
    if Path(out).suffix.lower() == ".3mf":
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        return [(Path(out), items)]
    Path(out).mkdir(parents=True, exist_ok=True)
    return [(Path(out) / f"{safe(item['name'])}.3mf", [item]) for item in items]


FORMATS = {"3mf": threemf}
