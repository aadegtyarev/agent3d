"""What one printed part asks of the printer: the whole judgement of `printing`,
kept between runs by checks/memo.py (its code is in checks_hash)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import asdict

from agent3d.checks import memo

SHOWN = 3
"""how many orientations of a body are compared in the answer"""
SUPPORTED_KINDS = ("overhang", "small_overhangs", "bridge", "in_air")
"""what slicer supports hold up: with `supports` set these rows are `supported`, no problem"""
SMALL_OVERHANG_MM = 2.5
"""a shorter overhang is usually printed as it is: listed, no body is at_risk"""


def analysed(job, printer):
    """What one part asks of the printer, as plain data: rows of findings, the
    orientations and the mesh in the side to print. Kept between runs while a
    memo store is open: it depends on the first copy, its body and the side
    down, not on the number of copies or the state that counts them."""
    first = job["copies"][0]
    return _judged(first, (first.id, first.body and asdict(first.body)), job["down"], printer)


def known(job, printer):
    """What analysed said of this job before, None when nothing: nothing is computed."""
    first = job["copies"][0]
    return memo.recalled(_judged, first, (first.id, first.body and asdict(first.body)), job.get("down"), printer)


@memo.kept
def _judged(first, named, down, printer):
    """named: what the answer says beside the shape: the name and all the fields of the body
    (repr of a Body leaves out print_settings and more)."""
    from agent3d.printing import layers, orient
    solid, error = orient.mesh(first)
    ways = orient.choose(first, solid, printer, down)
    used = ways[0]
    line = first.body.print_settings.line_mm if first.body and first.body.print_settings else 0
    wall = max(printer.wall_mm or 2 * printer.nozzle_mm, line)
    found = [*_walls(layers.narrow(used.layers, wall, "thin_wall"), line),
             *layers.narrow(used.layers, printer.gap_mm, "narrow_gap"), *used.supports]
    rows = _rows(first.id, found, used, first.body and first.body.print_settings)
    data = used.solid.to_mesh64()
    return dict(rows=rows, result=_result(used.row, rows), error=error, up=used.turn[2].tolist(),
                orientations=[one.row for one in ways[:SHOWN]],
                volume=float(used.solid.volume()), vertices=data.vert_properties[:, :3].copy(),
                faces=data.tri_verts.copy())


def _walls(found, line):
    """A wall narrower than the line of the body is not thin: it is left out."""
    return [dict(one, kind="lost_wall") if one["value_mm"] < line - 0.01 else one for one in found]


def _result(row, rows):
    if not row["fits"]:
        return "blocked"
    return "at_risk" if any(one["kind"] != "small_overhangs" and not one.get("supported")
                            for one in rows) else "clear"


def _rows(body, found, placed, settings=None):
    """The findings of a part as rows: equal ones (the teeth of a gear) are one
    with a count and the place of the first; short overhangs are one row."""
    from agent3d.printing import orient
    rows = {}
    for one in found:
        small = one["kind"] == "overhang" and one["value_mm"] <= SMALL_OVERHANG_MM
        key = ("small_overhangs",) if small else (one["kind"], one["value_mm"])
        row = rows.setdefault(key, dict(body=body, kind=key[0], value_mm=one["value_mm"],
                                        count=0, at=placed.scene_point(one["at"])))
        row["count"] += 1
        if one["value_mm"] > row["value_mm"]:
            row.update(value_mm=one["value_mm"], at=placed.scene_point(one["at"]))
    out = list(rows.values())
    if settings and settings.supports:
        for row in out:
            if row["kind"] in SUPPORTED_KINDS:
                row["supported"] = True
    if orient.small_base(placed.row):
        out.append(dict(body=body, kind="small_base", value_mm2=placed.row["bed_mm2"], count=1))
    if not placed.row["fits"]:
        out.insert(0, dict(body=body, kind="too_big", value_mm=max(placed.row["size_mm"]),
                           count=1))
    return out
