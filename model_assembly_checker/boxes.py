"""Axis-aligned boxes: moving them, their distance and their overlap.

Offsets are measured from the seated position in the requested direction.
For a plateau of maximal overlap, the earliest offset is returned.
"""

# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from numbers import Real

AXES = ('+Z', '+Y', '-Y', '+X', '-X', '-Z')


def _number(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def validate_box(bounds):
    """Validate six finite bounds in xmin, xmax, ymin, ymax, zmin, zmax order."""
    if not isinstance(bounds, tuple) or len(bounds) != 6:
        raise ValueError('box must be a tuple of six bounds')
    if not all(_number(value) for value in bounds):
        raise ValueError('box bounds must be finite real numbers')
    if any(bounds[i] >= bounds[i + 1] for i in (0, 2, 4)):
        raise ValueError('box minimum must be below its maximum')


def _motion(axis, stroke):
    if axis not in AXES:
        raise ValueError('invalid axis')
    if not _number(stroke) or stroke <= 0:
        raise ValueError('stroke must be a positive finite number')
    return {'X': 0, 'Y': 2, 'Z': 4}[axis[1]], 1 if axis[0] == '+' else -1


def shifted(bounds, offset):
    """The box moved by a vector."""
    return tuple(bounds[i] + offset[i // 2] for i in range(6))


def along(axis, distance):
    """The vector of a distance along a signed axis."""
    i, sign = _motion(axis, 1.0)
    return tuple(sign * distance if k == i // 2 else 0.0 for k in range(3))


def grown_box(bounds, axis, mm):
    """The box with one face moved outwards by mm (inwards when negative)."""
    i, sign = _motion(axis, 1.0)
    result = list(bounds)
    result[i if sign < 0 else i + 1] += sign * mm
    validate_box(tuple(result))
    return tuple(result)


def swept_box(bounds, axis, stroke):
    """Return the bounding box of the entire translation."""
    validate_box(bounds)
    _motion(axis, stroke)
    return grown_box(bounds, axis, stroke)


def box_gap(first, second):
    """The distance between two axis-aligned boxes and the closest points.

    Returns (gap, point on the first box, point on the second box). The
    points are the ones closest to each other, so they say where the two
    bodies come near: that is where the shape of the parts matters.
    """
    validate_box(first)
    validate_box(second)
    gap = 0.0
    point_first, point_second = [], []
    for axis in range(3):
        low = max(first[2 * axis], second[2 * axis])
        high = min(first[2 * axis + 1], second[2 * axis + 1])
        if low > high:
            gap += (low - high) ** 2
            if first[2 * axis + 1] < second[2 * axis]:
                point_first.append(first[2 * axis + 1])
                point_second.append(second[2 * axis])
            else:
                point_first.append(first[2 * axis])
                point_second.append(second[2 * axis + 1])
        else:
            middle = (low + high) / 2
            point_first.append(min(max(middle, first[2 * axis]), first[2 * axis + 1]))
            point_second.append(min(max(middle, second[2 * axis]), second[2 * axis + 1]))
    return gap ** 0.5, tuple(point_first), tuple(point_second)


def peak_overlap(moving, obstacle, axis, stroke):
    """Return earliest maximal-overlap offset and volume in cubic millimetres."""
    validate_box(moving)
    validate_box(obstacle)
    i, sign = _motion(axis, stroke)
    cross_section = 1.0
    for j in (0, 2, 4):
        if j != i:
            cross_section *= max(0, min(moving[j + 1], obstacle[j + 1]) -
                                 max(moving[j], obstacle[j]))
    if cross_section == 0:
        return 0.0, 0.0

    # The overlap length is piecewise linear; its maximum occurs at an
    # endpoint or when one of the moving interval's ends meets an obstacle end.
    candidates = {0.0, float(stroke)}
    for moving_end in moving[i:i + 2]:
        for obstacle_end in obstacle[i:i + 2]:
            offset = (obstacle_end - moving_end) * sign
            if 0 <= offset <= stroke:
                candidates.add(offset)
    best_offset, best_length = 0.0, 0.0
    for offset in sorted(candidates):
        shift = sign * offset
        length = max(0, min(moving[i + 1] + shift, obstacle[i + 1]) -
                     max(moving[i] + shift, obstacle[i]))
        if length > best_length:
            best_offset, best_length = offset, length
    return float(best_offset), float(best_length * cross_section)
