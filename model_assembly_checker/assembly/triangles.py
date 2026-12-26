"""Solids as triangles (Manifold): the space a body passes through, and gaps.

The sweep of the CAD kernel is not used: for a moving ball or a rounded box it
may return only a part of the space, call it valid, and a wall in the way is
missed. The passed space of triangles is exact for those triangles.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import manifold3d
import numpy as np

TOLERANCE_MM = 0.02
"""how far a triangle may lie from the curved surface it stands for"""

_ANGLE = 0.2
_UNION = manifold3d.OpType.Add


def mesh(shape):
    """(the triangles of a shape, how far they may lie from it)."""
    solids = [_mesh(solid) for solid in shape.solids() if solid.volume != 0]
    if not solids:
        raise ValueError("a shape without a volume")
    flat = all(edge.geom_type.name == "LINE" for edge in shape.edges())
    return manifold3d.Manifold.batch_boolean(solids, _UNION), 0.0 if flat else TOLERANCE_MM


def _mesh(solid):
    corners, triangles = solid.tessellate(TOLERANCE_MM, _ANGLE)
    # Every face has corners of its own: the equal ones are made one.
    corners, same = np.unique(np.round([tuple(corner) for corner in corners], 5),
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
