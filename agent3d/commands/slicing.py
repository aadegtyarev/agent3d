"""`agent3d slice`: from the model to files ready for the printer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.commands.export import _items, _old, _plates
from agent3d.commands.look import safe
from agent3d.commands.printing import chosen, printer_of, store_of
from agent3d.forking import say

DECLARE = ('declare the printer in model3d.py by the names the slicer has: Printer(bed_mm=..., '
           'nozzle_mm=..., profile="..." or "exported.ini", filaments={"petg": "..."})')
LIMITS = ("Sliced by {} only, nothing sent anywhere; no picture of the plate. An empty problems "
          "is not a promise that it prints.")
MADE = "agent3d-sliced.txt"
"""the sliced files of the last run, one name a line: the next run removes them"""


def slice_plates(args):
    found = {}

    def forget(module, scene):
        """Before any refusal: nothing that looks sliced stays. A mistyped
        --printer is refused first, so that no other printer's files go."""
        printer_of(module, args.printer)
        name = args.printer or next(iter(getattr(module, "PRINTERS", None) or ()), None)
        found["name"] = name
        found["out"] = Path(args.out or "-".join(filter(None, (safe(scene.model), "sliced",
                                                             name and safe(name)))))
        _forget(found["out"])

    module, scene, _, jobs, note = chosen(args, "slice", built=forget)
    name, out = found["name"], found["out"]
    printer, declared = printer_of(module, args.printer)
    slicer, ready = _declared(printer, jobs, Path(module.__file__).parent)
    plates = _old(out / "plates")  # refused before the long part
    say("printed bodies judged for the printer", f": {len(jobs)}")
    items, judged, risky, _, places = _items(scene, jobs, printer, store_of(module, scene))
    heights = _heights(judged, printer, ready["area"])
    laid = _plates(out / "plates", plates, items, printer, declared, ready["area"], named=True)
    rows = [_plate(ready, one, jobs, heights, risky, out) for one in laid["files"]]
    problems = [found for row in rows for found in _problems(row, risky, places)]
    for row in rows:
        del row["warned"]
    return {**project.head(args, scene), "slicer": slicer.NAME,
            **({"printer": name} if name else {}), "profile": printer.profile, "out": str(out),
            "plates": len(rows),
            "summary": {key: sum(row["result"] == key for row in rows)
                        for key in sorted({row["result"] for row in rows})},
            "problems": problems, "files": rows, "at_risk": list(risky),
            "note": "; ".join(filter(None, (note, ready["note"]))) or None,
            "limitation": LIMITS.format(slicer.NAME)}


def _forget(out):
    """Remove the sliced files of an earlier run."""
    listed = out / MADE
    made = listed.read_text(encoding="utf-8").splitlines() if listed.is_file() else []
    for file in [*(out / Path(name).name for name in made), *_old(out)]:
        file.unlink(missing_ok=True)
    listed.unlink(missing_ok=True)


def _slicer(printer):
    """The adapter of the program that PRINTER is for: named, or the one of the
    installed that has the profile."""
    from agent3d.printing import bambuslice, prusaslice, sliced
    known = {one.KEY: one for one in (bambuslice, prusaslice)}
    if printer.slicer:
        if printer.slicer not in known:
            raise sliced.unknown(f"slicer: agent3d knows no slicer {printer.slicer!r}",
                                 printer.slicer, list(known))
        return known[printer.slicer]
    if str(printer.profile).endswith(".ini"):
        return prusaslice
    names, missing = {}, []
    for one in known.values():
        try:
            names[one] = one.printers()
        except Refusal as error:
            missing.append(error.record["reason"])
    found = [one for one, has in names.items() if printer.profile in has]
    if len(found) == 1:
        return found[0]
    if found:
        raise Refusal(BAD_REQUEST, f"both slicers have the profile {printer.profile!r}: say "
                                   f"Printer(slicer=...), one of {list(known)}")
    refusal = sliced.unknown(f"profile: no installed slicer has the printer profile "
                             f"{printer.profile!r}", printer.profile,
                             [name for has in names.values() for name in has])
    raise Refusal(BAD_REQUEST, "; ".join([refusal.record["reason"], *missing]))


def _declared(printer, jobs, home):
    """(the slicer's adapter, what it prepared): every name checked before the
    long part."""
    if not (printer.profile and isinstance(printer.filaments, dict)):
        raise Refusal(BAD_REQUEST, DECLARE)
    materials = {job["copies"][0].body.material if job["copies"][0].body else None for job in jobs}
    missing = sorted(str(one) for one in materials - set(printer.filaments))
    if missing:
        raise Refusal(BAD_REQUEST, f"PRINTER.filaments has no filament for material {missing}")
    slicer = _slicer(printer)
    ready = slicer.prepare(printer, materials, home)
    if any(first.body and first.body.print_settings and first.body.print_settings.supports
           for first in (job["copies"][0] for job in jobs)):
        x0, y0, x1, y1 = ready["area"]  # the skirt goes round the supports too
        room = getattr(slicer, "SUPPORTS_MM", 0)
        ready["area"] = (x0 + room, y0 + room, x1 - room, y1 - room)
    return slicer, ready


def _heights(judged, printer, area):
    """{name on a plate: its height}; a part larger than the bed is refused."""
    room = (area[2] - area[0], area[3] - area[1], printer.bed_mm[2])
    large = [row["bodies"][0] for row in judged
             if any(size > side for size, side in zip(row["size_mm"], room))]
    if large:
        raise Refusal(BAD_REQUEST, f"larger than the {list(room)} mm that are printed on: {large}")
    return {row["bodies"][0]: row["size_mm"][2] for row in judged}


NO_PLACE = "printing finds no unsupported place: look in the slicer's preview"


def _where(found):
    """The places `printing` finds of one body, as one line."""
    return "; ".join(f"{one['kind']} {one['value_mm']:g} mm at {', '.join(f'{v:g}' for v in one['at'])}"
                     + (f" (x{one['count']})" if one["count"] > 1 else "") for one in found) or NO_PLACE


def _problems(row, risky, places):
    """What the slicer warns of on a plate with the places printing finds for each warned
    body (its own layer check, the same side down), and what printing finds there."""
    if row["warning"]:
        yield dict(plate=row["file"], what=row["warning"], bodies=row["warned"],
                   places={name: _where(places[name]) for name in row["warned"]})
    for name in row["parts"]:
        if name in risky:
            yield dict(plate=row["file"], what=f"printing finds {', '.join(risky[name])}",
                       bodies=[name])


def _plate(ready, plate, jobs, heights, risky, out):
    """The row of one plate."""
    file = out / f"{Path(plate['file']).stem}{ready['ext']}"
    if file.exists():
        raise Refusal(BAD_REQUEST, f"{file} is not a file of an earlier run: name another --out")
    say("slicing", f": {file.name}")
    tallest = max(plate["parts"], key=heights.get)
    done = ready["slice"](plate["file"], plate["material"], plate["parts"], file,
                          (tallest, heights[tallest]))
    with (out / MADE).open("a", encoding="utf-8") as listed:
        listed.write(f"{file.name}\n")
    at_risk = done["warning"] or any(name in risky for name in plate["parts"])
    return dict(file=str(file), material=plate["material"], color=plate["color"],
                parts=plate["parts"], result="at_risk" if at_risk else "clear",
                **done, **_estimate(jobs, plate["parts"]))


def _estimate(jobs, parts):
    """Our own mass of the plate, when every body on it says its print_settings and none has
    supports (ours leaves them out)."""
    from agent3d import rest
    firsts = {job["copies"][0].id: job["copies"][0] for job in jobs}
    settings = {name: firsts[name].body and firsts[name].body.print_settings for name in parts}
    grams = [rest.mass_of(firsts[name]) for name in parts]
    if not all(settings.values()) or any(one.supports for one in settings.values()) \
            or any(isinstance(one, str) for one in grams):
        return {}
    return {"estimated_g": round(sum(one * parts[name] for one, name in zip(grams, parts)), 1)}
