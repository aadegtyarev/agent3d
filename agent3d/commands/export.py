"""`agent3d export FORMAT`: the model for another program."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from collections import Counter
from copy import deepcopy
from pathlib import Path

from agent3d.answer import BAD_REQUEST, Refusal
from agent3d import project
from agent3d.cachedir import cache_of
from agent3d.commands.look import safe
from agent3d.printing.analysis import SUPPORTED_KINDS
from agent3d.commands.printing import analyses, chosen, printer_of, store_of
from agent3d.commands.moves import state_of
from agent3d.forking import say
from agent3d.common import build, command_line, select

NOT_CARRIED = ["walls, infill, layer height, supports and temperatures: set them in the slicer",
               "the material is a name only: choose the filament in the slicer",
               "the declared fill is not an infill setting"]
CARRIED = ("walls, solid layers, infill, layer height, line width and supports of the bodies with "
           "print_settings, for PrusaSlicer and Bambu Studio, each in its own file inside: "
           "another slicer ignores them, set them there")
SETTINGS_NOT_CARRIED = [
    "supports of a body that does not set them, temperatures, speeds and the height of the first layer: set them in the slicer",
    "the material is a name only: choose the filament in the slicer"]
MESHES = "Meshes of the solids, within tolerance_mm of them; "
ROW = MESHES + "copies lie in one row, arrange them on plates in the slicer."
PACKED = MESHES + ("packed by their boxes, not their shapes, without turning them on the bed: "
                   "the slicer may fit them on fewer plates.")

NOT_PARAMETRIC = ("The exact solids of one state, a named part each, without the steps they were "
                  "built by: a change made in the other program does not come back to model3d.py by "
                  "itself. Read the changed file there with import_step, or repeat the change.")

NOT_SIMULATED = (
    "Bodies, masses, shapes and hinges only: friction, damping, stiffness, motors, "
    "sensors and control are not set, MuJoCo's defaults stand there until the "
    "project sets them. Nothing is simulated here. Soft bodies are rigid. "
    "MuJoCo does not collide a body with the one that carries it. Collision "
    "shapes depart from the solids as `shapes` says.")


def export(args):
    return FORMATS[args.format](args)


def threemf(args):
    module, scene, _, jobs, note = chosen(args, "export")
    printer, declared = printer_of(module, args.printer)
    out = args.out or f"{safe(scene.model)}-3mf"
    single = Path(out).suffix.lower() == ".3mf"
    old = [] if single else _old(out)  # refused before the long part
    say("printed bodies judged for the printer", f": {len(jobs)}")
    items, rows, risky, tolerance, _ = _items(scene, jobs, printer, store_of(module, scene))
    say("writing the 3MF files")
    laid = _one_file(out, items, printer) if single else _plates(out, old, items, printer, declared)
    return {**project.head(args, scene), "out": out, "bodies": rows, **laid,
            "tolerance_mm": round(tolerance, 3), "at_risk": list(risky), **_carried(items, rows),
            "note": note, "limitation": ROW if single else PACKED,
            "next": [command_line(args, "printing")]}


def _carried(items, rows):
    """What of the settings the files hold."""
    if not any(item["settings"] for item in items):
        return {"not_carried": NOT_CARRIED}
    without = [key for item, row in zip(items, rows) if not item["settings"]
               for key in row["bodies"]]
    return {"carried": CARRIED, **({"without_settings": without} if without else {}),
            "not_carried": SETTINGS_NOT_CARRIED}


def _one_file(out, items, printer):
    from agent3d.printing import threemf as writer
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    writer.write(Path(out), items, printer.bed_mm, overhang_deg=printer.overhang_deg)
    return {}


def _old(folder):
    """The plates of an earlier export in the folder; a refusal when a 3MF file
    there is not one, as it could be printed by mistake."""
    from agent3d.printing import threemf as writer
    found = [one for one in Path(folder).glob("*") if one.suffix.lower() == ".3mf"]
    other = sorted(str(one) for one in found if not writer.is_plate(one))
    if other:
        raise Refusal(BAD_REQUEST, f"3MF files that are not plates of an export: {other}; "
                                   "name another --out")
    return found


def _plates(out, old, items, printer, declared, area=None, named=False):
    """Write a file per plate in place of those of the earlier export; what the
    answer says of them. area: (x0, y0, x1, y1) of the bed that is printed on."""
    from agent3d.printing import plates, threemf as writer
    x0, y0, x1, y1 = area or (0, 0, *printer.bed_mm[:2])
    laid = plates.plates(items, (x1 - x0, y1 - y0, printer.bed_mm[2]))
    Path(out).mkdir(parents=True, exist_ok=True)
    for file in old:
        file.unlink()
    found, numbers = [], Counter()
    for material, colour, placed in laid:
        stem = safe(material or "unknown") + (f"-{colour.lstrip('#')}" if colour else "")
        numbers[stem] += 1
        path = Path(out) / f"{stem}-{numbers[stem]}.3mf"
        writer.write(path, [item for item, _ in placed], printer.bed_mm,
                     [(x + x0, y + y0) for _, places in placed for x, y in places], plate=True,
                     named=named, overhang_deg=printer.overhang_deg)
        found.append(dict(file=str(path), material=material, color=colour,
                          parts={item["name"]: item["count"] for item, _ in placed}))
    return {"plates": len(found), "files": found,
            "bed_mm": list(printer.bed_mm), "bed_declared": declared}


UNSUPPORTED = SUPPORTED_KINDS
"""the kinds of `printing` that have no layer under them: what a slicer warns of"""


def _items(scene, jobs, printer, store):
    """(what to write, rows of the answer, {part printing does not pass: what it
    finds}, the largest tolerance, {part: its unsupported places})."""
    from agent3d.visual import model
    colours = model.colours(scene.instances)
    items, rows, risky, tolerance, places = [], [], {}, 0.0, {}
    for job, done in zip(jobs, analyses(jobs, printer, store)):
        first = job["copies"][0]
        tolerance = max(tolerance, done["error"])
        material = first.body.material if first.body else None
        plastic = first.body.plastic if first.body else None
        items.append(dict(name=first.id, vertices=done["vertices"], faces=done["faces"],
                          material=material, color=plastic or colours[first.id], count=len(job["copies"]),
                          settings=first.body.print_settings if first.body else None,
                          declared=plastic))
        best = done["orientations"][0]
        rows.append(dict(bodies=[part.id for part in job["copies"]], copies=len(job["copies"]),
                         material=material, down=best["down"], size_mm=best["size_mm"],
                         volume_mm3=round(done["volume"], 1), counted_in=job["counted_in"]))
        if done["result"] != "clear":
            risky[first.id] = sorted({found["kind"] for found in done["rows"]
                                      if found["kind"] != "small_overhangs" and not found.get("supported")})
        places[first.id] = [found for found in done["rows"]
                            if found["kind"] in UNSUPPORTED and not found.get("supported")]
    return items, rows, risky, tolerance, places


def mujoco(args):
    """One state of the model for the simulator."""
    if args.body:
        raise Refusal(BAD_REQUEST, "export mujoco writes a whole state: drop --body")
    module = project.open_project(args.project)
    from agent3d import collision, mjcf  # the CAD kernel, VTK and CoACD
    scene, states, _ = build(module, args)
    state = state_of(args, "export mujoco", scene, states)
    folder = args.out or f"{safe(scene.model)}-mujoco"
    cache = cache_of(Path(module.__file__).parent) / safe(args.model or scene.model)
    return {**project.head(args, scene), "state": state.name,
            **mjcf.write(scene, state, folder, cache=cache,
                         timeout=args.timeout or collision.TIMEOUT),
            "limitation": NOT_SIMULATED,
            "next": [command_line(args, "rest", ("--state", state.name))]}


def step(args):
    """One state of the model for another CAD: an assembly of named solids."""
    module = project.open_project(args.project)
    import build123d
    scene, states, _ = build(module, args)
    state = state_of(args, "export step", scene, states)
    virtual = [p.id for p in scene.instances
               if p.id in state.installed and p.body and p.body.made == "virtual"]
    wanted = select(state.installed, args.body, f"body of state {state.name!r}", commas=True)
    solids = _named_solids(scene, state, set(wanted) - set(virtual))
    file = Path(args.out or "-".join(map(safe, (scene.model, state.name, *args.body))) + ".step")
    if file.suffix.lower() not in (".step", ".stp"):
        raise Refusal(BAD_REQUEST, f"--out names a .step file: {file}")
    if not solids:
        raise Refusal(BAD_REQUEST, "nothing to write: only virtual bodies or none at all")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        build123d.export_step(build123d.Compound(label=safe(scene.model), children=solids), file)
    except (OSError, RuntimeError) as error:
        raise Refusal(BAD_REQUEST, f"{file} cannot be written: {error}") from None
    return {**project.head(args, scene), "state": state.name, "file": str(file),
            "bodies": [solid.label for solid in solids],
            **({"left_out_virtual": virtual} if virtual else {}), "limitation": NOT_PARAMETRIC}


def _named_solids(scene, state, wanted):
    """Copies of the solids as they stand in the state, named and coloured."""
    from build123d import Color
    from agent3d import cad
    from agent3d.visual import model
    colours, solids = model.colours(scene.instances), []
    for part in scene.instances:
        if part.id in wanted:
            # Deep: bodies that share one shape would share one name and colour.
            solid = deepcopy(state.shapes.get(part.id, part.shape) or cad.box(*part.bounds))
            solid.label, solid.color = part.id, Color(colours[part.id])
            solids.append(solid)
    return solids


FORMATS = {"3mf": threemf, "mujoco": mujoco, "step": step}
