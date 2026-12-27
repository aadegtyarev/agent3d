"""How the product comes apart by straight moves along the axes.

Every candidate (a body, or a group the project names) is moved once in every
direction against all other installed bodies. The answers say which bodies
block it; after that nothing is evaluated again. A direction is free when all
its blockers are gone, and removing bodies never adds a blocker, so taking
away whatever is free, one after another, finds every body that these moves
can free: no other order would free more.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from itertools import product
from math import ceil

from agent3d.boxes import AXES, parse_axis
from agent3d.forking import WORKERS, forked
from agent3d.operation import Operation, Step
from agent3d.scene import in_state
from . import mated
from .engine import AT_RISK, CLEAR, evaluate, _mates

# What the geometry cannot tell of a pair; any other doubt is only a risk.
UNTOLD = ("no_pose_witness", "CAD error")


def disassemble(scene, state, groups, *, workers=WORKERS, timeout=None):
    """(the steps in order, what blocks the bodies that are left)."""
    scene = in_state(scene, state)
    order = [key for key in state.installed if key not in state.excluded]
    candidates = _candidates(order, groups)
    jobs = [(group, axis) for group in candidates for axis in AXES]
    ways = forked(lambda job: _way(scene, state, order, *job), jobs,
                  workers=workers, timeout=timeout, what="ways tried")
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
    # Mated pairs are judged below, by the proof alone.
    answer = evaluate(scene, replace(state, mated={}), group,
                      Operation(axis, (Step(axis, stroke),)), limit=0.0)
    blocked = {_pair(row): "overlap" for row in answer["witnesses"]}
    risked = {_pair(row): row["reason"] if row.get("reason") in UNTOLD
              else "gap below the clearance" for row in answer["risks"]}
    for row in answer["unresolved"]:
        (blocked if row["reason"] in UNTOLD else risked)[_pair(row)] = row["reason"]
    parts = {part.id: part for part in scene.instances}
    pairs = _mates(scene, state, group)  # a thread holds here as in `check`
    for one, other in product(group, order):
        if other in group or frozenset((one, other)) not in pairs:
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
    """Why a pair that overlaps by design blocks a direction, or None: pulled
    apart, the two must not share more than they do where they stand (a screw
    leaves its thread and does not go sideways)."""
    try:
        more, _ = mated.excess(one, other, axis, stroke)
    except Exception as error:
        return f"CAD error: {error}"
    return "more overlap than at rest" if more else None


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
