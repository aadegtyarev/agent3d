"""A straight move along a tilted direction is judged in a frame turned so that
the direction is the nearest signed axis: all the rest of the check is as for
a move along an axis.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace

import numpy as np

from agent3d.boxes import AXES, nearest_axis, unit

# (id of a shape, axis) -> (it turned, the shape, kept so that its id stays its own)
_TURNED = {}


def rotation(axis):
    """The smallest turn of a tilted direction onto its nearest signed axis."""
    way, to = np.array(unit(axis)), np.array(unit(nearest_axis(axis)))
    x, y, z = np.cross(way, to)
    cross = np.array(((0, -z, y), (z, 0, -x), (-y, x, 0)))
    return np.eye(3) + cross + cross @ cross / (1 + way @ to)


def back(point, axis):
    """A point of the turned frame where it is in the model; an axis needs no turn."""
    if axis in AXES:
        return point
    return [round(float(value), 2) + 0.0 for value in rotation(axis).T @ point]


def straight(one, other, axis, offset):
    """(one, other, axis, offset) of two bodies on a move, turned if it is tilted."""
    if axis in AXES:
        return one, other, axis, offset
    moved = tuple(map(float, rotation(axis) @ offset))
    return (*turned((one, other), axis), nearest_axis(axis), moved)


def straight_step(moving, obstacles, step, offset):
    """(moving, obstacles, step, offset) of a step in the frame where it goes
    along an axis: the same when it already does."""
    if step.axis in AXES:
        return moving, obstacles, step, offset
    return (turned(moving, step.axis), turned(obstacles, step.axis),
            replace(step, axis=nearest_axis(step.axis)),
            tuple(map(float, rotation(step.axis) @ offset)))


def turned(parts, axis):
    """The bodies in that frame; their wires too."""
    return [_turned(part, axis) for part in parts]


def _turned(part, axis):
    from agent3d import cad
    turn = rotation(axis)
    key = id(part.shape) if part.shape is not None else part.bounds, axis
    if key not in _TURNED:
        pose = np.eye(4)
        pose[:3, :3] = turn
        solid = part.shape if part.shape is not None else cad.box(*part.bounds)
        _TURNED[key] = cad.posed(solid, pose), part.shape
    shape = _TURNED[key][0]
    wire = part.wire and replace(part.wire, points=tuple(
        tuple(map(float, turn @ point)) for point in part.wire.points))
    return replace(part, shape=shape, bounds=cad.bounds(shape), wire=wire)
