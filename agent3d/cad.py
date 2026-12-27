"""Solids for a project's model3d.py: a box, the instance of a shape, its
bounds, volume and version, and edits of a solid.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace
from hashlib import sha256

import build123d as cad
from nanocct.BRepGProp import BRepGProp
from nanocct.GProp import GProp_GProps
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


VERSION_DIGITS = 5
"""the digits after the point (mm) that count as another geometry"""
_BY_EDGES = {cad.GeomType.PLANE, cad.GeomType.CYLINDER, cad.GeomType.CONE,
             cad.GeomType.SPHERE, cad.GeomType.TORUS}


def _measured(measure, shape):
    """The size of a face, an edge or a solid, its centre and its spread."""
    found = GProp_GProps()
    measure(shape.wrapped, found)
    size, centre, spread = found.Mass(), found.CentreOfMass(), found.MatrixOfInertia()
    return _rounded(size, centre.X(), centre.Y(), centre.Z(), *(
        spread.Value(row, column) / size if size else 0.0
        for row in (1, 2, 3) for column in range(row, 4)))


def _rounded(*values):
    return tuple(round(value, VERSION_DIGITS) + 0.0 for value in values)  # no -0.0


def _inside(face):
    """Points on a free-form face: a bulge that balances itself out changes
    neither its measures nor its edges. Other kinds are given by those."""
    if face.geom_type in _BY_EDGES:
        return ()
    return tuple(number for u in (.21, .57) for v in (.33, .79)
                 for number in _rounded(*face.position_at(u, v)))


def version(shape):
    """The version of the geometry of a solid, the same in every process: the
    hash of its measured solids, faces, edges and corners. The BREP itself will
    not do: the kernel writes it in the order of addresses in memory."""
    kinds = (("solid", shape.solids(), BRepGProp.VolumeProperties_s),
             ("face", shape.faces(), BRepGProp.SurfaceProperties_s),
             ("edge", shape.edges(), BRepGProp.LinearProperties_s))
    rows = [(kind, str(item.geom_type), *_measured(measure, item))
            for kind, items, measure in kinds for item in items]
    rows += [("inside", *_inside(face)) for face in shape.faces()]
    rows += [("corner", *_rounded(*corner)) for corner in shape.vertices()]
    return sha256(repr(sorted(rows)).encode()).hexdigest()[:16]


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
