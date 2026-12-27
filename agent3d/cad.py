"""Solids for a project's model3d.py: a box, the instance of a shape, its
bounds, volume and version, and edits of a solid. Needs the extra [cad].
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import math
from dataclasses import replace
from hashlib import sha256

import build123d as cad
from nanocct.gp import gp_Trsf

from .boxes import along, grown_box
from .scene import Instance


def box(x0, x1, y0, y1, z0, z1):
    """The solid of a box given by its bounds."""
    return (cad.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            * cad.Box(x1 - x0, y1 - y0, z1 - z0))


def cylinder(diameter, z0, z1):
    """A cylinder on the Z axis between two heights."""
    return cad.Pos(0, 0, (z0 + z1) / 2) * cad.Cylinder(diameter / 2, z1 - z0)


def placed(shape, at, axis):
    """A solid drawn around Z with its foot down, turned so that its -Z points
    along the signed axis, its origin at the point."""
    return shape.moved(cad.Plane(origin=at, z_dir=along(axis, -1.0)).location)


def posed(shape, pose):
    """The solid moved by a rigid 4 × 4 matrix."""
    trsf = gp_Trsf()
    trsf.SetValues(*(float(value) for value in pose[:3].ravel()))
    return shape.moved(cad.Location(trsf))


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
