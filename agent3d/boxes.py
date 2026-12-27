"""Axis-aligned boxes: moving them, their distance and their overlap.

Offsets are measured from the seated position in the requested direction.
For a plateau of maximal overlap, the earliest offset is returned.
"""

# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from numbers import Real

AXES = ('+Z', '+Y', '-Y', '+X', '-X', '-Z')


def is_number(value):
    """A finite real number, not a bool."""
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def parse_axis(axis):
    """(index of the low bound, sign) of a signed axis such as "+X"."""
    if axis not in AXES:
        raise ValueError(f"invalid axis: {axis!r}")
    return 2 * "XYZ".index(axis[1]), 1 if axis[0] == "+" else -1


def unit(axis):
    """A signed axis or any vector, one long."""
    if isinstance(axis, str):
        i, sign = parse_axis(axis)
        return tuple(float(sign) if k == i // 2 else 0.0 for k in range(3))
    length = math.hypot(*axis)
    return tuple(value / length for value in axis)


def said(axis):
    """A direction as a name says it: a signed axis as it is, a vector short."""
    if isinstance(axis, str):
        return axis
    return "({:.3g}, {:.3g}, {:.3g})".format(*unit(axis))


def nearest_axis(axis):
    """The signed axis nearest to a signed axis or a vector."""
    way = unit(axis)
    k = max(range(3), key=lambda k: abs(way[k]))
    return ("-" if way[k] < 0 else "+") + "XYZ"[k]


def opposite(axis):
    """The other way along the same axis."""
    if not isinstance(axis, str):
        return tuple(-value + 0.0 for value in axis)
    i, sign = parse_axis(axis)
    return ("-" if sign > 0 else "+") + axis[1]


def validate_box(bounds):
    """Validate six finite bounds in xmin, xmax, ymin, ymax, zmin, zmax order."""
    if not isinstance(bounds, tuple) or len(bounds) != 6:
        raise ValueError('box must be a tuple of six bounds')
    if not all(is_number(value) for value in bounds):
        raise ValueError('box bounds must be finite real numbers')
    if any(bounds[i] >= bounds[i + 1] for i in (0, 2, 4)):
        raise ValueError('box minimum must be below its maximum')


def shifted(bounds, offset):
    """The box moved by a vector."""
    return tuple(bounds[i] + offset[i // 2] for i in range(6))


def along(axis, distance):
    """The vector of a distance along a signed axis or any vector."""
    return tuple(distance * value + 0.0 for value in unit(axis))


def swept_box(bounds, axis, stroke):
    """The bounding box of the entire translation: faces moved outwards."""
    if not isinstance(axis, str):
        way = along(axis, stroke)
        return tuple(bounds[i] + (max if i % 2 else min)(way[i // 2], 0.0) for i in range(6))
    i, sign = parse_axis(axis)
    result = list(bounds)
    result[i if sign < 0 else i + 1] += sign * stroke
    return tuple(result)


def grown_box(bounds, axis, mm):
    """The box with one face moved outwards by mm (inwards when negative)."""
    parse_axis(axis)  # one face: a signed axis only
    result = swept_box(bounds, axis, mm)
    validate_box(result)
    return result


def middle(first, second):
    """The centre of the part two overlapping boxes share, to two places."""
    return [round((max(first[i], second[i]) + min(first[i + 1], second[i + 1])) / 2, 2)
            for i in (0, 2, 4)]


def box_gap(first, second):
    """The distance between two axis-aligned boxes."""
    return math.hypot(*(max(first[i] - second[i + 1], second[i] - first[i + 1], 0.0)
                        for i in (0, 2, 4)))


def peak_overlap(moving, obstacle, axis, stroke):
    """Return earliest maximal-overlap offset and volume in cubic millimetres."""
    i, sign = parse_axis(axis)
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
