"""Where a moving body can meet another one along its path.

A body that moves along an axis passes through a space. Two bodies can
only meet inside the overlap of that space with the other one, and that
overlap lies in a window of the path. Outside the window a pose cannot
witness anything, so it is not worth the price of a boolean in the CAD
kernel.

These are the rules of that window. They are plain arithmetic on numbers,
so they can be read and tested without a CAD kernel; the kernel itself is
called by probe.py.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from model_assembly_checker.boxes import parse_axis

# The poses of the even grid over the whole stroke.
POSES = 11


def extent_along(bounds, axis):
    """The two bounds of a body along one axis."""
    index, _ = parse_axis(axis)
    return bounds[index], bounds[index + 1]


def contact_window(extent, overlap, axis, stroke):
    """The distances along the path where a contact is possible.

    The extent is the range of the moving body along the axis, at the
    position where the path starts. The overlap is the range of the common
    part of the traversed space and the obstacle, along the same axis. The
    answer is the range of distances, or None when the bodies cannot meet.

    The overlap is the range of the common part, not of the part itself:
    the range of a solid is wider than the solid. The window is therefore
    wider than the strict answer — it may hold poses where the bodies do
    not really meet, but it never holds fewer, so no witness is lost.
    """
    _, sign = parse_axis(axis)
    low, high = extent
    first, last = overlap
    if sign > 0:
        window = (first - high, last - low)
    else:
        window = (low - last, high - first)
    start = max(window[0], 0.0)
    end = min(window[1], float(stroke))
    if end < start:
        return None
    return start, end


def pose_offsets(stroke, window):
    """The distances along the path that are worth a pose, in the order to try.

    First the poses of the even grid over the whole stroke, kept only where a
    contact is possible; then, for a contact that falls between them, as many
    spread evenly over the window itself.
    """
    if window is None:
        return []
    start, end = window
    grid = [stroke * k / (POSES - 1) for k in range(POSES)
            if start <= stroke * k / (POSES - 1) <= end]
    closer = [start + (end - start) * k / (POSES - 1) for k in range(POSES)]
    return grid + [offset for offset in dict.fromkeys(closer) if offset not in grid]
