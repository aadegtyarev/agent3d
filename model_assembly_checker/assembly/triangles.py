"""Solids as triangles (Manifold): the space a body passes through, and gaps.

The sweep of the CAD kernel is not used: for a moving ball or a rounded box it
may return only a part of the space, call it valid, and a wall in the way is
missed. The passed space of triangles is exact for those triangles.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import manifold3d
import numpy as np
from nanocct.BRep import BRep_Tool
from nanocct.BRepMesh import BRepMesh_IncrementalMesh
from nanocct.BRepTools import BRepTools
from nanocct.TopLoc import TopLoc_Location

TOLERANCE_MM = 0.02
"""how near to a curved surface its triangles are asked to be"""

_FINENESS = 1e-4
"""the same for a large body, as a part of its diagonal: 0.1 mm at one metre"""

ROUNDING_MM = 2e-5
"""how thick a common part the rounding of the corners may make up between two
bodies that only touch"""

_DIGITS = 5
_ANGLE = 0.2
_UNION = manifold3d.OpType.Add


def mesh(shape):
    """(the triangles of a shape, how far they may lie from it)."""
    solids = [solid for solid in shape.solids() if solid.volume != 0]
    if not solids:
        raise ValueError("a shape without a volume")
    if any(solid.volume < 0 for solid in solids):
        raise ValueError("a solid that is inside out: its volume is negative")
    if len(shape.faces()) > sum(len(solid.faces()) for solid in shape.solids()):
        raise ValueError("a surface that bounds no solid")
    # Without the clean-up the kernel keeps triangles made before, and a coarse
    # export may have left them; True as the third argument of the mesher, as
    # in build123d, would make the tolerance grow with the size of the body.
    BRepTools.Clean_s(shape.wrapped)
    tolerance = max(TOLERANCE_MM, _FINENESS * shape.bounding_box().diagonal)
    BRepMesh_IncrementalMesh(shape.wrapped, tolerance, False, _ANGLE, True)
    return (manifold3d.Manifold.batch_boolean([_mesh(solid) for solid in solids], _UNION),
            2 * max(_deflection(face) for solid in solids for face in solid.faces()))


def _deflection(face):
    """How far the triangles of a face are from it, as the kernel measured: it
    may miss the tolerance twice over. Zero for a plane."""
    if face.geom_type.name == "PLANE":
        return 0.0
    return BRep_Tool.Triangulation_s(face.wrapped, TopLoc_Location()).Deflection()


def _mesh(solid):
    # Any tolerance will do for the triangles that are there already.
    corners, triangles = solid.tessellate(float("inf"))
    # Every face has corners of its own: the equal ones are made one.
    corners, same = np.unique(np.round([tuple(corner) for corner in corners], _DIGITS),
                              axis=0, return_inverse=True)
    a, b, c = same.reshape(-1)[np.array(triangles)].T
    distinct = (a != b) & (b != c) & (a != c)
    return manifold3d.Manifold(manifold3d.Mesh64(
        corners, np.stack([a, b, c], axis=1)[distinct].astype(np.uint64)))


def box(bounds):
    low, high = np.array(bounds[::2]), np.array(bounds[1::2])
    return manifold3d.Manifold.cube(high - low).translate(low)


def swept(body, way):
    """The space a body passes through along a vector: the body at both ends
    and a prism over every triangle that faces the way."""
    way = np.array(way)
    triangles = body.to_mesh64()
    corners = np.asarray(triangles.vert_properties)[:, :3][np.asarray(triangles.tri_verts)]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    prisms = [manifold3d.Manifold.hull_points(np.vstack([one, one + way]))
              for one in corners[normals @ way > 0]]
    return manifold3d.Manifold.batch_boolean([body, body.translate(way), *prisms], _UNION)
