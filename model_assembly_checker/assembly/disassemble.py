"""How the product comes apart by straight moves along the axes.

Every candidate (a body, or a group the project names) is moved once in every
direction against all other installed bodies. The answers say which bodies
block it; after that nothing is evaluated again. A direction is free when all
its blockers are gone, and removing bodies never adds a blocker, so taking
away whatever is free, one after another, finds every body that these moves
can free: no other order would free more.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from itertools import product
from math import ceil, prod

from model_assembly_checker.boxes import AXES, parse_axis, swept_box
from model_assembly_checker.forking import WORKERS, forked
from model_assembly_checker.operation import Operation, Step
from .engine import AT_RISK, CLEAR, evaluate

# What the geometry cannot tell of a pair; any other doubt is only a risk.
UNTOLD = ("no_pose_witness", "CAD error")
NOISE_MM3 = 1e-6


def disassemble(scene, state, groups, *, workers=WORKERS, timeout=None):
    """(the steps in order, what blocks the bodies that are left)."""
    order = [key for key in state.installed if key not in state.excluded]
    candidates = _candidates(order, groups)
    jobs = [(group, axis) for group in candidates for axis in AXES]
    ways = forked(lambda job: _way(scene, state, order, *job), jobs,
                  workers=workers, timeout=timeout)
    left, steps = set(order), []
    while len(left) > 1:
        moves = list(_free(candidates, ways, left))
        if not moves:
            break
        best = min(moves, key=lambda m: (m["result"] != CLEAR, len(m["after"]), len(m["bodies"])))
        steps.append(best)
        left -= set(best["bodies"])
    return steps, _stuck(ways, order, left)


def _candidates(order, groups):
    """Every body alone, then every group of the bodies that are installed."""
    found = [(key,) for key in order]
    for group in sorted(groups):
        present = tuple(key for key in group if key in order)
        if len(present) > 1 and set(present) not in map(set, found):
            found.append(present)
    return found


def _way(scene, state, order, group, axis):
    """One candidate in one direction: the stroke that takes it out, and why
    each (moving, obstacle) pair blocks it or is at risk."""
    stroke = _stroke(scene, order, group, axis)
    answer = evaluate(scene, state, group, Operation(axis, (Step(axis, stroke),)), limit=0.0)
    blocked = {_pair(row): "overlap" for row in answer["witnesses"]}
    risked = {_pair(row): row["reason"] if row.get("reason") in UNTOLD
              else "gap below the clearance" for row in answer["risks"]}
    for row in answer["unresolved"]:
        (blocked if row["reason"] in UNTOLD else risked)[_pair(row)] = row["reason"]
    parts = {part.id: part for part in scene.instances}
    mated = set(map(frozenset, state.mated))
    for one, other in product(group, order):
        if other in group or frozenset((one, other)) not in mated:
            continue
        blocked.pop((one, other), None)
        risked.pop((one, other), None)
        why = _mated(parts[one], parts[other], axis, stroke)
        if why:
            blocked[one, other] = why
    return dict(stroke=stroke, blocked=blocked, risked=risked)


def _pair(row):
    return row["moving"], row["obstacle"]


def _mated(one, other, axis, stroke):
    """Why a pair that overlaps by design blocks a direction, or None.

    Pulled apart, the two must not share more than they do where they stand:
    a screw leaves its thread and does not go sideways. The whole passed space
    is measured, so nothing between two poses is missed, and from both sides:
    what one body passes of the other, and the other way round.
    """
    back = ("-" if axis[0] == "+" else "+") + axis[1]
    try:
        for moving, fixed, way in ((one, other, axis), (other, one, back)):
            rest, passed, inexact = _shared(moving, fixed, way, stroke)
            if passed > 1.01 * rest + inexact + NOISE_MM3:
                return "more overlap than at rest"
    except Exception as error:
        return f"CAD error: {error}"
    return None


def _shared(moving, fixed, axis, stroke):
    if moving.shape is None and fixed.shape is None:  # boxes are arithmetic
        swept = swept_box(moving.bounds, axis, stroke)
        return _common(moving.bounds, fixed.bounds), _common(swept, fixed.bounds), 0.0
    from .probe import shared
    return shared(moving, fixed, axis, stroke)


def _common(a, b):
    return prod(max(0.0, min(a[i + 1], b[i + 1]) - max(a[i], b[i])) for i in (0, 2, 4))


def _stroke(scene, order, group, axis):
    """Far enough to leave the bounds of everything installed, in whole mm."""
    bounds = {part.id: part.bounds for part in scene.instances}
    low, sign = parse_axis(axis)
    if sign > 0:
        reach = max(bounds[k][low + 1] for k in order) - min(bounds[k][low] for k in group)
    else:
        reach = max(bounds[k][low + 1] for k in group) - min(bounds[k][low] for k in order)
    return float(ceil(reach + 1))


def _against(pairs, moving, present):
    """{obstacle: why} of the pairs of the moving bodies with what is present."""
    return {obstacle: why for (one, obstacle), why in sorted(pairs.items())
            if one in moving and obstacle in present}


def _free(candidates, ways, left):
    """Every move that is free now. What is left of a group still moves
    together: its pairs are among those of the whole group."""
    for group in candidates:
        moving = [key for key in group if key in left]
        if not moving or len(moving) == len(left):
            continue
        for axis in AXES:
            way = ways[group, axis]
            if _against(way["blocked"], moving, left):
                continue
            after = sorted({other for one, other in way["blocked"] if one in moving})
            risk = _against(way["risked"], moving, left - set(moving))
            yield dict(bodies=moving, axis=axis, stroke_mm=way["stroke"],
                       result=AT_RISK if risk else CLEAR, after=after, at_risk=risk)


def _stuck(ways, order, left):
    if len(left) < 2:
        return {}
    return {key: {axis: _against(ways[(key,), axis]["blocked"], [key], left)
                  for axis in AXES}
            for key in order if key in left}
