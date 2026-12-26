"""The CAD kernel behind the check: what happens between a moving body and a
fixed one along one step, when at least one of them is a solid.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import build123d

from model_assembly_checker.boxes import along, shifted, swept_box
from model_assembly_checker.cad import bounds, box, volume
from . import sweep

# The space a body passes through. The shape is kept with it, so that its id
# cannot be reused by another body.
_SWEEPS = {}


def probe(moving, fixed, axis, stroke, limit, offset=(0.0, 0.0, 0.0)):
    """Decide one pair against a real solid.

    The space the moving body passes through only bounds the overlap from
    above; a witness needs one pose. The distance between that space and the
    obstacle is the gap over the whole step.
    """
    swept = _swept(moving, axis, stroke, offset)
    obstacle = fixed.shape if fixed.shape is not None else box(*fixed.bounds)
    upper, reason = 0.0, "no_contact"
    if _meet(bounds(swept), bounds(obstacle)):
        common = swept & obstacle
        upper = volume(common)
        if upper > limit:
            for distance in _poses(moving, axis, stroke, common, offset):
                overlap = volume(_pose(moving, axis, distance, offset) & obstacle)
                if overlap > limit:
                    return dict(method="CAD_pose", offset_mm=distance, overlap_mm3=overlap)
        reason = "unverified_CAD_bound" if upper <= limit else "no_pose_witness"
    gap, near_moving, near_fixed = swept.distance_to_with_closest_points(obstacle)
    return dict(reason=reason, sweep_overlap_mm3=upper, gap_mm=gap,
                contact_mm=(tuple(near_moving), tuple(near_fixed)))


def _swept(moving, axis, stroke, offset):
    """The space the moving body passes through during one step."""
    if moving.shape is None:
        return box(*swept_box(moving.bounds, axis, stroke))
    key = (id(moving.shape), axis, stroke)
    if key not in _SWEEPS:
        line = build123d.Line((0, 0, 0), along(axis, stroke))
        first, *rest = (build123d.Solid.sweep(solid, line) for solid in moving.shape.solids())
        for part in rest:
            first = first + part
        _SWEEPS[key] = (first, moving.shape)
    return _SWEEPS[key][0].moved(build123d.Location(offset))


def _pose(moving, axis, distance, offset):
    """The moving body at one distance along the step."""
    step = along(axis, distance)
    if moving.shape is None:
        # The bounds of a moving box already stand at the offset.
        return box(*shifted(moving.bounds, step))
    return moving.shape.moved(build123d.Location(tuple(o + s for o, s in zip(offset, step))))


def _poses(moving, axis, stroke, common, offset):
    """The distances along the step where a contact is possible."""
    extent = (moving.bounds if moving.shape is None
              else shifted(bounds(moving.shape), offset))
    window = sweep.contact_window(sweep.extent_along(extent, axis),
                                  sweep.extent_along(bounds(common), axis), axis, stroke)
    return sweep.pose_offsets(stroke, window)


def _meet(first, second):
    return all(first[i] <= second[i + 1] and second[i] <= first[i + 1] for i in (0, 2, 4))
