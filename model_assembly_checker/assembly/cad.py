"""The CAD kernel behind the check: solids that are not boxes.

The engine asks one thing here, probe(): what happens between a moving body
and a fixed one along one step. The rest is what a project needs to describe
its solids: their bounds and the version of their geometry.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import math
from dataclasses import replace
from hashlib import sha256

import build123d as cad

from model_assembly_checker.boxes import along, grown_box, shifted, swept_box
from model_assembly_checker.scene import Instance
from . import sweep

# The space a body passes through. The shape is kept with it, so that its id
# cannot be reused by another body.
_SWEEPS = {}


def box(x0, x1, y0, y1, z0, z1):
    """The solid of a box given by its bounds."""
    return (cad.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            * cad.Box(x1 - x0, y1 - y0, z1 - z0))


def bounds(shape):
    bb = shape.bounding_box()
    return tuple(v for pair in zip(bb.min, bb.max) for v in pair)


def volume(shape):
    value = shape.volume
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid volume {value}")
    return value


def version(shape):
    """The version of the geometry of a solid: the hash of its BREP."""
    buffer = io.BytesIO()
    cad.export_brep(shape, buffer, binary=True, triangulation=False)
    return sha256(buffer.getvalue()).hexdigest()[:16]


def solid(id, shape, body=None):
    """The instance of a solid: its bounds and its version come from the shape."""
    return Instance(id, bounds(shape), shape, body=body, geometry=version(shape))


def reshaped(instance, shape):
    """The same body with another solid."""
    return replace(instance, shape=shape, bounds=bounds(shape), geometry=version(shape))


def is_box(instance):
    """True when the solid of the body is exactly its bounding box."""
    return instance.shape is None or math.isclose(
        volume(instance.shape), volume(box(*instance.bounds)), abs_tol=1e-6)


def moved(instance, axis, mm):
    return reshaped(instance, instance.shape.moved(cad.Location(along(axis, mm))))


def grown(instance, axis, mm):
    """A solid that is exactly a box, grown along a signed axis.

    Any other shape is refused: an offset fails on a thin plate, and a sweep
    of the faces fills the pockets and reports a clash that is not there.
    """
    if not is_box(instance):
        raise ValueError(f"{instance.id} is not a box: it can be moved, not grown")
    return reshaped(instance, box(*grown_box(instance.bounds, axis, mm)))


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
        line = cad.Line((0, 0, 0), along(axis, stroke))
        first, *rest = (cad.Solid.sweep(solid, line) for solid in moving.shape.solids())
        for part in rest:
            first = first + part
        _SWEEPS[key] = (first, moving.shape)
    return _SWEEPS[key][0].moved(cad.Location(offset))


def _pose(moving, axis, distance, offset):
    """The moving body at one distance along the step."""
    step = along(axis, distance)
    if moving.shape is None:
        # The bounds of a moving box already stand at the offset.
        return box(*shifted(moving.bounds, step))
    return moving.shape.moved(cad.Location(tuple(o + s for o, s in zip(offset, step))))


def _poses(moving, axis, stroke, common, offset):
    """The distances along the step where a contact is possible."""
    extent = (moving.bounds if moving.shape is None
              else shifted(bounds(moving.shape), offset))
    window = sweep.contact_window(sweep.extent_along(extent, axis),
                                  sweep.extent_along(bounds(common), axis), axis, stroke)
    return sweep.pose_offsets(stroke, window)


def _meet(first, second):
    return all(first[i] <= second[i + 1] and second[i] <= first[i + 1] for i in (0, 2, 4))
