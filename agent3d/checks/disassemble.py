"""What the order of disassembly is made of (apart.py): the groups that are
moved, how far, and what an answer about one move says of each pair."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from math import ceil

from agent3d.boxes import AXES, parse_axis, shifted
from . import frame, mated

# What the geometry cannot tell of a pair; any other doubt is only a risk.
UNTOLD = ("no_pose_witness", "CAD error")


def giving(scene):
    """{(one, other): why} of the pairs where one gives way."""
    return {(p.part, p.to): p.why for p in scene.pairs if p.kind == "snaps"}


def _present(order, group, unit):
    """The bodies of a group that are installed, with what is glued to them, in order."""
    held = {key for one in group if one in unit for key in unit[one]}
    return tuple(key for key in order if key in held)


def _candidates(order, groups, unit):
    """Every unit alone, then every group of the bodies that are installed, with
    what is glued to them."""
    found = list(dict.fromkeys(unit[key] for key in order))
    for group in sorted(groups):
        present = _present(order, group, unit)
        if present and set(present) not in map(set, found):
            found.append(present)
    return found


def of_groups(scene, order, groups, unit):
    """(the groups to try, those of them that are groups of GROUPS, each at any depth, and not
    a request's): these are asked only while complete (knots.py)."""
    named = sorted({tuple(group.bodies) for group in scene.groups.values()})
    marked = {_present(order, group, unit) for group in named} - {_present(order, group, unit) for group in groups}
    return [*groups, *named], [group for group in marked if len(group) > 1]


def met(answer):
    """(blocked, where each overlaps, at risk, the rows at risk) by (moving,
    obstacle) of an answer of `evaluate`."""
    blocked = {_pair(row): "overlap" for row in answer["witnesses"]}
    seen = {_pair(row): {key: row[key] for key in ("overlap_mm3", "offset_mm", "at") if key in row}
            for row in answer["witnesses"]}
    short = {_pair(row): row for row in answer["risks"]}
    risked = {pair: row["reason"] if row.get("reason") in UNTOLD
              else "gap below the clearance" for pair, row in short.items()}
    for row in answer["unresolved"]:
        short[_pair(row)] = row
        (blocked if row["reason"] in UNTOLD else risked)[_pair(row)] = row["reason"]
    return blocked, seen, risked, short


def _pair(row):
    return row["moving"], row["obstacle"]


def _mated(one, other, axis, stroke, start=(0.0, 0.0, 0.0), screw=None):
    """{why, at} when a pair that overlaps by design blocks a direction: pulled
    apart, the two must not share more than they do where they stand (a screw
    leaves its thread and does not go sideways). start is where the move of
    `one` begins, off its place; screw: the ID of the one of the two that the
    move turns out of its thread. A step that only takes them apart, dragging one
    through the material of the other, is `risk`, not held."""
    try:
        if screw and mated.turns_out(one, other, axis, stroke, start, screw) is not None:
            return None
        more, _, at = mated.excess(one, other, axis, stroke, start)
        if more and mated.comes_out(one, other, axis, stroke, start):
            return dict(why=mated.DRAGS, risk=True)  # as the group query says: at risk
    except Exception as error:
        return dict(why=f"CAD error: {error}")
    return dict(why="more overlap than at rest", at=at) if more else None


def _depth(one, other, axis, stroke, start=(0.0, 0.0, 0.0)):
    """mm one of the two must give for the other to pass: the thickness, across
    the move, of what they would share beyond what they share where they stand.
    0 when the move only takes them apart."""
    from .probe import _mesh, thickness
    one, other, axis, start = frame.straight(one, other, axis, start)
    fixed = _mesh(other)[0]
    new = (_passed_from(one, axis, stroke, start) ^ fixed) - (_mesh(one)[0] ^ fixed)
    low, _ = parse_axis(axis)
    way = [0.0, 0.0, 0.0]
    way[low // 2] = 1.0
    return thickness(new, way) or 0.0


def _snap_depth(one, other, axis, stroke, start=(0.0, 0.0, 0.0)):
    """mm one of the two of a snap gives: the least of the depths that are not
    zero, of the move chosen and of the six axes from where they stand. The
    move chosen may be one that only the neighbours force (a tyre rolled off
    sideways), and a ring then reads as wide as it is."""
    box = [(min if i % 2 == 0 else max)(a, b) for i, (a, b) in enumerate(zip(one.bounds, other.bounds))]
    reach = lambda way: float(ceil(box[parse_axis(way)[0] + 1] - box[parse_axis(way)[0]] + 1))
    found = [_depth(one, other, axis, stroke, start)]
    found += [_depth(one, other, way, reach(way)) for way in AXES if way != axis]
    return min((depth for depth in found if depth), default=0.0)


def _passed_from(part, axis, mm, start):
    """The space a body passes on a move that begins `start` off its place."""
    from .probe import _space  # a box is taken where its bounds say, a solid at the offset
    return _space(replace(part, bounds=shifted(part.bounds, start)), axis, mm, start)[0]


def _stroke(scene, order, group, axis):
    """Far enough to leave the bounds of everything installed, in whole mm."""
    bounds = {part.id: part.bounds for part in scene.instances}
    low, sign = parse_axis(axis)
    if sign > 0:
        reach = max(bounds[k][low + 1] for k in order) - min(bounds[k][low] for k in group)
    else:
        reach = max(bounds[k][low + 1] for k in group) - min(bounds[k][low] for k in order)
    return float(ceil(reach + 1))
