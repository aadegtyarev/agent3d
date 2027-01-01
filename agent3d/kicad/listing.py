"""What is on a board, for `agent3d board`: every component with its fields, its
nets, its place and size. It computes no power and interprets no value."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re

from agent3d import cad
from agent3d.cachedir import cache_of

from . import LARGE, component, extent, file as pcb, folders, read_tree
from .models import Finder

PASSIVE = ("R", "C", "RN", "CN")
"""the references that text only counts, unless the component is large"""
FIRST = ("U", "IC", "Q", "FET", "T", "D", "L", "J", "CON", "K", "REL", "F", "M")
"""the references listed first: what may heat, and the connectors"""


def _row(reference, footprint, corner, thickness, finder, cache):
    fields = pcb.fields(footprint)
    x, y, *angle = pcb.values(footprint, "at")
    row = dict(reference=reference, value=fields.get("Value"),
               footprint=str(footprint[1]), side="bottom" if pcb.is_bottom(footprint) else "top",
               x_mm=round(x - corner[0], 3), y_mm=round(-y - corner[2], 3),
               angle_deg=(angle or [0])[0],
               fields={key: value for key, value in fields.items()
                       if key not in ("Reference", "Value")},
               nets=pcb.nets(footprint))
    if pcb.not_fitted(footprint):
        row["not_fitted"] = True
    shape, why, damaged = component(footprint, None, thickness, finder, cache)
    if shape is None:
        return {**row, "no_model": why}
    if why:
        row["not_drawn"] = why
    if damaged:
        row["damaged_model"] = f"its model is damaged, taken as its box: {', '.join(damaged)}"
    x0, x1, y0, y1, z0, z1 = cad.bounds(shape)
    x0, x1, y0, y1 = x0 - corner[0], x1 - corner[0], y0 - corner[2], y1 - corner[2]
    box = {axis: [round(low, 2), round(high, 2)]
           for axis, low, high in (("x", x0, x1), ("y", y0, y1), ("z", z0, z1))}
    height, _ = extent(shape, pcb.is_bottom(footprint), thickness)
    return {**row, "box_mm": box, "size_mm": [round(x1 - x0, 2), round(y1 - y0, 2)],
            "height_mm": round(height, 2)}


def _large(row):
    return "height_mm" in row and (row["height_mm"] >= LARGE[0] or max(row["size_mm"]) >= LARGE[1])


def _prefix(row):
    return re.match(r"[A-Za-z_-]*", row["reference"])[0].upper()


def _order(row):
    natural = [int(part) if part.isdigit() else part
               for part in re.split(r"(\d+)", row["reference"])]
    return not (_prefix(row) in FIRST or _large(row)), natural


def describe(path, models, library, project):
    """The record of one .kicad_pcb; project: the folder of the cache and of the
    models of KiCad's library."""
    cache = cache_of(project)
    finder = Finder(path.parent, folders(models, project), project, library)
    tree, _ = read_tree(path, path.stem, cache)
    thickness = pcb.thickness(tree)
    slab, drills = pcb.slab(tree, 2.0, path.name)
    corner = cad.bounds(slab)
    footprints = pcb.named(pcb.every(tree, "footprint"))
    rows = sorted((_row(reference, one, corner, thickness, finder, cache)
                   for reference, one in footprints.items() if pcb.is_component(one)), key=_order)
    return dict(board=str(path), size_mm=[round(corner[1] - corner[0], 3),
                                          round(corner[3] - corner[2], 3)],
                thickness_mm=thickness,
                holes=[dict(x_mm=round(x - corner[0], 3), y_mm=round(y - corner[2], 3),
                            diameter_mm=round(min(width, length), 3))
                       for (x, y, _), width, length, _ in drills],
                components=rows,
                no_pads_no_model=[reference for reference, one in footprints.items()
                                  if not pcb.is_component(one)],
                limitation="What the file and the 3D models say: no power, no current and no "
                           "mode of work; sizes are drawings, not measurements.")


def _line(row):
    """One component on one line: reference, value, footprint, side, height, fields."""
    height = f"{row['height_mm']:g} mm" if "height_mm" in row else "no model"
    said = [row["reference"], row["value"] or "-", row["footprint"].split(":")[-1], row["side"],
            height, *(row[key] for key in ("not_drawn", "damaged_model") if key in row),
            *(["NOT FITTED"] if row.get("not_fitted") else []),
            *(f"{key}={value}" for key, value in row["fields"].items()
              if not key.startswith(("Sheet", "ki_")))]
    return " | ".join(said)


def brief(record):
    """The record as a person reads it: the small resistors and capacitors that
    have their models counted, a line for every other component, no nets."""
    small = [row for row in record["components"] if _prefix(row) in PASSIVE and not _large(row)
             and "height_mm" in row and not {"not_drawn", "damaged_model"} & set(row)]
    count = {}
    for row in small:
        count[_prefix(row)] = count.get(_prefix(row), 0) + 1
    rows = [_line(row) for row in record["components"] if row not in small]
    return {**record, "components": rows, "small_passives": count,
            "next": ["the same with --json: every component, its place, size and nets"]}
