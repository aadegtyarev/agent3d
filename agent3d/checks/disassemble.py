"""What the order of disassembly is made of (apart.py): the groups that are
moved, how far, and what an answer about one move says of each pair."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from math import ceil

from agent3d.boxes import parse_axis, shifted
from agent3d.operation import Step
from . import frame, mated

# What the geometry cannot tell of a pair; any other doubt is only a risk.
UNTOLD = ("no_pose_witness", "CAD error")


def giving(scene):
    """{(one, other): why} of the pairs where one gives way."""
    return {(p.part, p.to): p.why for p in scene.pairs if p.kind == "snaps"}


def _candidates(order, groups, unit):
    """Every unit alone, then every group of the bodies that are installed, with
    what is glued to them."""
    found = list(dict.fromkeys(unit[key] for key in order))
    for group in sorted(groups):
        held = {key for one in group if one in unit for key in unit[one]}
        present = tuple(key for key in order if key in held)
        if present and set(present) not in map(set, found):
            found.append(present)
    return found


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


def _mated(one, other, axis, stroke, start=(0.0, 0.0, 0.0), unscrews=False):
    """{why, at} when a pair that overlaps by design blocks a direction: pulled
    apart, the two must not share more than they do where they stand (a screw
    leaves its thread and does not go sideways). start is where the move of
    `one` begins, off its place; unscrews: the move turns a screw out of its
    thread, which only a growing overlap blocks."""
    try:
        more, _, at = mated.excess(one, other, axis, stroke, start)
        more = more and not (unscrews and _turns_out(one, other, axis, stroke, start))
    except Exception as error:
        return dict(why=f"CAD error: {error}")
    return dict(why="more overlap than at rest", at=at) if more else None


def _turns_out(one, other, axis, stroke, start):
    one, other, axis, start = frame.straight(one, other, axis, start)
    return mated.judge(one, other, Step(axis, stroke), start, 0.0, True)[0] == "mated"


def _depth(one, other, axis, stroke, start=(0.0, 0.0, 0.0)):
    """mm one of the two must give for the other to pass: the narrowest width,
    across the move, of what they would share."""
    from .probe import NOISE_MM3, _mesh
    one, other, axis, start = frame.straight(one, other, axis, start)
    common = _passed_from(one, axis, stroke, start) ^ _mesh(other)[0]
    along_it = parse_axis(axis)[0] // 2
    widths = [min(box[i + 3] - box[i] for i in range(3) if i != along_it)
              for box in (piece.bounding_box() for piece in common.decompose()
                          if piece.volume() > NOISE_MM3)]
    return round(max(widths, default=0.0), 2)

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
