"""A pair that overlaps by design (State.mated) along one straight step.

The proof that the move takes the two apart is the planner's and the check's;
where it fails the check looks at poses, to tell a drag from a growth.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from functools import partial
from math import ceil, prod

from agent3d.boxes import along, opposite, shifted, swept_box
from agent3d.operation import Step
from . import frame
from .sweep import contact_window, extent_along

NOISE_MM3 = 1e-6
TOLERANCE = 0.01
"""a pose may share this much of the volume at rest more without it counting as growth"""
POSE_MM = 0.25
"""poses this near to each other tell whether the overlap grows"""
POSES_MAX = 2000
"""a longer contact is not claimed to be looked at"""
STILL = (0.0, 0.0, 0.0)

DRAGS = ("mated: the overlap does not grow, but one body drags through the material "
         "of the other: fine for a soft lip, not for a rigid part")
TOO_LONG = ("mated: one body drags through the material of the other, and the contact "
            "is too long to tell whether the overlap grows")


def excess(one, other, axis, stroke, offset=STILL, limit=0.0):
    """(does a body pass through more of the other than they share at rest,
    the volume at rest, a point of what is more or None) on a step that begins at the offset.

    The whole passed space is measured, so nothing between two poses is missed,
    and from both sides: what one body passes of the other, and the other way
    round. Only what lies outside the overlap at rest counts.
    """
    said = axis
    one, other, axis, offset = frame.straight(one, other, axis, offset)
    back = tuple(-v for v in offset)
    for moving, fixed, way, start in ((one, other, axis, offset),
                                      (other, one, opposite(axis), back)):
        rest, new, inexact = _passed(moving, fixed, way, stroke, start)
        if new > max(inexact + NOISE_MM3, limit):
            from .probe import carried_point, passed_point
            at = passed_point(moving, fixed, way, stroke, start)
            if moving is not one:  # found in `one` as drawn: say it in `other`
                at = carried_point(at, moving, axis, start, offset)
            return True, rest, frame.back(at, said)
    return False, rest, None


def leaves(one, other, axis, stroke, offset, rest):
    """Does a pair that the step passes through more of than they share at rest
    come out of each other at once, and the overlap never grow? rest: the
    volume at rest. A hollow body (an arch) over the material of the other one
    drags through it on the way out, and a pair meant to overlap is not held
    by that: it is a drag as in `judge`, and the way out is free."""
    one, other, axis, offset = frame.straight(one, other, axis, offset)
    way = tuple(o + s for o, s in zip(offset, along(axis, min(POSE_MM, stroke))))
    volume, inexact, _ = next(iter(_shared_at(one, other, [way])))
    return (volume + inexact < (1 - TOLERANCE) * rest
            and judge(one, other, Step(axis, stroke), offset, 0.0)[0] != "witnesses")


def turns_out(moving, fixed, axis, stroke, offset, screw, limit=0.0):
    """Does the move of a screw out of its thread pass nothing of the holder
    beyond what they share at rest? The volume at rest, or None. The other side,
    the holder across the end of the screw, is the thread and is not looked at:
    the head may run into the holder by less than the thread shares with it."""
    if moving.id != screw:
        moving, fixed, axis = fixed, moving, opposite(axis)
        offset = tuple(-v for v in offset)
    moving, fixed, axis, offset = frame.straight(moving, fixed, axis, offset)
    rest, new, inexact = _passed(moving, fixed, axis, stroke, offset)
    return rest if new <= max(inexact + NOISE_MM3, limit) else None


def judge(moving, fixed, step, offset, limit, screw=None):
    """(the kind of evidence, what to add to the row) of a mated pair whose
    boxes meet: "mated" when the move takes it apart, "risks" when one body
    drags through the other, "witnesses" when the overlap grows. screw: the ID
    of the one of the two that this move turns out of its thread."""
    try:
        if screw:
            rest = turns_out(moving, fixed, step.axis, step.stroke, offset, screw, limit)
            if rest is not None:
                return "mated", dict(rest_mm3=rest)
        more, rest, _ = excess(moving, fixed, step.axis, step.stroke, offset, limit)
        if not more:
            return "mated", dict(rest_mm3=rest)
        grown, volume, distance, elsewhere, all_seen = _poses(moving, fixed, step, offset,
                                                              rest, limit)
    except Exception as error:
        return "unresolved", dict(reason="CAD error", detail=str(error))
    if grown:
        from .probe import grown_point
        way = tuple(o + s for o, s in zip(offset, along(step.axis, distance)))
        return "witnesses", dict(method="mated_pose", offset_mm=distance, overlap_mm3=volume,
                                 rest_mm3=rest, at=grown_point(moving, fixed, way))
    if not all_seen:
        return "unresolved", dict(reason=TOO_LONG, rest_mm3=rest)
    new, place = elsewhere
    said = dict(reason=DRAGS, rest_mm3=rest)
    if new > NOISE_MM3:
        from .probe import grown_point
        way = tuple(o + s for o, s in zip(offset, along(step.axis, place)))
        said.update(new_mm3=new, offset_mm=place, at=grown_point(moving, fixed, way))
    return "risks", said


def _poses(moving, fixed, step, offset, rest, limit):
    """(does the overlap grow in a pose, the largest volume seen and where, the
    largest volume outside the overlap at rest and where (not looked for after
    the overlap grows), was the whole contact looked at closely enough)."""
    extent = extent_along(shifted(moving.bounds, offset), step.axis)
    window = contact_window(extent, extent_along(fixed.bounds, step.axis),
                            step.axis, step.stroke)
    if window is None:
        return False, 0.0, 0.0, (0.0, 0.0), True
    start, end = window
    wanted = max(1, ceil((end - start) / POSE_MM))
    count = min(wanted, POSES_MAX)
    distances = [start + (end - start) * k / count for k in range(count + 1)]
    ways = [tuple(o + s for o, s in zip(offset, along(step.axis, d))) for d in distances]
    grown, largest, elsewhere = False, (0.0, 0.0), (0.0, 0.0)
    for distance, (volume, inexact, new) in zip(distances, _shared_at(moving, fixed, ways)):
        grown |= volume > max((1 + TOLERANCE) * rest + inexact + NOISE_MM3, limit)
        largest = max(largest, (volume, distance), key=lambda seen: seen[0])
        if not grown:  # a growth answers with the largest volume alone
            elsewhere = max(elsewhere, (new(), distance), key=lambda seen: seen[0])
    return grown, *largest, elsewhere, wanted <= POSES_MAX


def _boxes(one, other):
    return one.shape is None and other.shape is None


def _passed(moving, fixed, axis, stroke, offset):
    """(volume at rest, what the moving body passes of the fixed one beyond it,
    what the triangles may add to the latter); the moving body as drawn."""
    if _boxes(moving, fixed):
        swept = swept_box(shifted(moving.bounds, offset), axis, stroke)
        rest = _meet(moving.bounds, fixed.bounds)
        passed = _meet(swept, fixed.bounds)
        return _volume(rest), _volume(passed) - _volume(_meet(passed, rest)), 0.0
    from .probe import passed
    return passed(replace(moving, bounds=shifted(moving.bounds, offset)), moving,
                  fixed, axis, stroke, offset)


def _shared_at(moving, fixed, ways):
    """(volume the two share, what the triangles may add, a call for the
    volume of it outside the overlap at rest) at every offset."""
    if _boxes(moving, fixed):
        rest = _meet(moving.bounds, fixed.bounds)
        shared = ((_meet(shifted(moving.bounds, way), fixed.bounds), way) for way in ways)
        return ((_volume(one), 0.0, partial(_outside, one, rest, way)) for one, way in shared)
    from .probe import shared_at
    return shared_at(moving, fixed, ways)


def _outside(one, rest, way):
    """New to the fixed body, or to the moving one, which carries rest along."""
    return _volume(one) - min(_volume(_meet(one, rest)), _volume(_meet(one, shifted(rest, way))))


def _meet(a, b):
    """The box two boxes share, maybe an empty one."""
    return tuple(v for i in (0, 2, 4) for v in (max(a[i], b[i]), min(a[i + 1], b[i + 1])))


def _volume(bounds):
    return prod(max(0.0, bounds[i + 1] - bounds[i]) for i in (0, 2, 4))
