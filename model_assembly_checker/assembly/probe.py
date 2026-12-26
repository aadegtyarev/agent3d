"""What happens between a moving body and a fixed one along one step, when at
least one of them is a solid.

Triangles find where the bodies may meet and how far apart they stay; the CAD
kernel confirms an overlap on the solids themselves, in one pose.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import build123d

from model_assembly_checker.boxes import along, shifted, swept_box
from model_assembly_checker.cad import bounds, box, volume
from . import sweep, triangles

FAR_MM = 20.0
"""a gap is measured up to this distance"""

# id of a shape -> what was computed of it. The shape is kept too, so that its
# id cannot be reused by another body.
_MESHES, _SWEEPS = {}, {}


def probe(moving, fixed, axis, stroke, limit, offset=(0.0, 0.0, 0.0)):
    """Decide one pair against a real solid.

    The space the moving body passes through only bounds the overlap from
    above; a witness needs one pose.
    """
    space, slack = _space(moving, axis, stroke, offset)
    obstacle, more = _mesh(fixed)
    slack += more
    common = space ^ obstacle
    upper = common.volume()
    if upper > limit:
        solid = _solid(fixed)
        for distance in _poses(moving, axis, stroke, common.bounding_box(), offset):
            overlap = volume(_pose(moving, axis, distance, offset) & solid)
            if overlap > limit:
                return dict(method="CAD_pose", offset_mm=distance, overlap_mm3=overlap)
        if not _only_touch(common, slack):
            return dict(reason="no_pose_witness", passed_overlap_mm3=upper, gap_mm=0.0)
    gap = max(0.0, space.min_gap(obstacle, FAR_MM) - slack)
    return dict(reason="no_overlap", gap_mm=gap)


def overlap(first, second, limit):
    """The overlap of two bodies where they stand: evidence, or None."""
    one, slack = _mesh(first)
    other, more = _mesh(second)
    common = one ^ other
    if common.volume() <= limit or _only_touch(common, slack + more):
        return None
    found = volume(_solid(first) & _solid(second))
    if found > limit:
        return dict(method="CAD", overlap_mm3=found)
    return dict(reason="the triangles overlap and the solids do not",
                triangles_overlap_mm3=common.volume())


def _solid(part):
    return part.shape if part.shape is not None else box(*part.bounds)


def _only_touch(common, slack):
    """True when every piece of the common part is as thin as the triangles
    are inexact: surfaces that slide along each other."""
    return all(2 * piece.volume() <= max(slack, 1e-6) * piece.surface_area()
               for piece in common.decompose())


def _mesh(part):
    """(the triangles of a body, how far they may lie from it)."""
    if part.shape is None:
        return triangles.box(part.bounds), 0.0
    if id(part.shape) not in _MESHES:
        _MESHES[id(part.shape)] = triangles.mesh(part.shape), part.shape
    return _MESHES[id(part.shape)][0]


def _space(moving, axis, stroke, offset):
    """(the space the moving body passes through in one step, its slack)."""
    if moving.shape is None:
        return triangles.box(swept_box(moving.bounds, axis, stroke)), 0.0
    body, slack = _mesh(moving)
    key = id(moving.shape), axis, stroke
    if key not in _SWEEPS:
        _SWEEPS[key] = triangles.swept(body, along(axis, stroke))
    return _SWEEPS[key].translate(offset), slack


def _pose(moving, axis, distance, offset):
    """The moving body at one distance along the step."""
    step = along(axis, distance)
    if moving.shape is None:
        # The bounds of a moving box already stand at the offset.
        return box(*shifted(moving.bounds, step))
    return moving.shape.moved(build123d.Location(tuple(o + s for o, s in zip(offset, step))))


def _poses(moving, axis, stroke, common, offset):
    """The distances along the step where a contact is possible; common is the
    box (x0, y0, z0, x1, y1, z1) of the meeting."""
    meeting = tuple(common[i] for i in (0, 3, 1, 4, 2, 5))
    extent = (moving.bounds if moving.shape is None
              else shifted(bounds(moving.shape), offset))
    window = sweep.contact_window(sweep.extent_along(extent, axis),
                                  sweep.extent_along(meeting, axis), axis, stroke)
    return sweep.pose_offsets(stroke, window)
