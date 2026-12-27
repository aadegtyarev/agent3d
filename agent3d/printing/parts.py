"""What to print and what to buy: identical bodies counted together."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import csv

from build123d import Location

from agent3d import cad, rest

NOT_RECOGNISED = ("Identical means the same solid moved, or turned by a move of the CAD "
                  "model. Copies built apart in another turn, and mirrored parts, are "
                  "counted on their own lines.")


def _own(part):
    """The solid in its own frame, its lowest corner at zero."""
    if part.shape is None:
        low, high = part.bounds[::2], part.bounds[1::2]
        return cad.box(*(v for a, b in zip(low, high) for v in (0, b - a)))
    local = part.shape.located(Location())
    return local.moved(Location(tuple(-v for v in cad.bounds(local)[::2])))


def same(instances):
    """[[bodies that are one part]], in the order of the model."""
    found = {}
    for part in instances:
        body = part.body
        made = (body.made, body.material, body.mass_g, body.fill) if body else None
        found.setdefault((cad.version(_own(part)), made), []).append(part)
    return list(found.values())


def _row(group):
    """One line of the list."""
    first = group[0]
    body = first.body
    mass = rest.mass_of(first)
    known = not isinstance(mass, str)
    edges = cad.bounds(_own(first))
    return dict(name=first.id, count=len(group), material=body.material if body else None,
                mass_g=round(float(mass), 1) if known else None,
                total_g=round(float(mass) * len(group), 1) if known else None,
                size_mm=[round(edges[i], 1) for i in (1, 3, 5)],
                bodies=[part.id for part in group])


def _screws(screws):
    """Screws of one size are one line, wherever they are."""
    found = {}
    for one in screws:
        found.setdefault((one.thread_mm, one.length_mm, *one.head_mm), []).append(one.id)
    return [dict(name=f"screw {thread:g}x{length:g}, head {head:g}x{height:g}", count=len(ids),
                 thread_mm=thread, length_mm=length, bodies=ids)
            for (thread, length, head, height), ids in found.items()]


def lists(scene):
    """{"print": rows, "buy": rows, "other": rows}."""
    screws = {one.id for one in scene.screws}
    made = lambda part: part.body.made if part.body else None
    rest_of = [part for part in scene.instances
               if part.id not in screws and made(part) != "virtual"]
    of = lambda *kinds: [_row(group) for group in same([p for p in rest_of if made(p) in kinds])]
    return {"print": of("printed"), "buy": _screws(scene.screws) + of("bought"),
            "other": [{**row, "made": made_of} for made_of in ("machined", None)
                      for row in of(made_of)]}


COLUMNS = ("list", "name", "count", "material", "made", "mass_g", "total_g", "size_mm",
           "thread_mm", "length_mm", "bodies")


def write_csv(path, found):
    """One table of all the lists, for a spreadsheet."""
    with open(path, "w", newline="", encoding="utf-8") as file:
        table = csv.DictWriter(file, COLUMNS)
        table.writeheader()
        for name, rows in found.items():
            for row in rows:
                joined = {key: " x ".join(map(str, row[key])) if key == "size_mm" else
                          " ".join(row[key]) if key == "bodies" else row[key] for key in row}
                table.writerow(dict(joined, list=name))
