"""Solids as triangles (Manifold): the space a body passes through, and gaps.

The sweep of the CAD kernel is not used: for a moving ball or a rounded box it
may return only a part of the space, call it valid, and a wall in the way is
missed. The passed space of triangles is exact for those triangles.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import manifold3d
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from nanocct.BRep import BRep_Tool
from nanocct.BRepMesh import BRepMesh_IncrementalMesh
from nanocct.BRepTools import BRepTools
from nanocct.TopLoc import TopLoc_Location

TOLERANCE_MM = 0.02
"""how near to a curved surface its triangles are asked to be"""

_FINENESS = 1e-4
"""the same for a large body, as a part of its diagonal: 0.1 mm at one metre"""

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
    corners = np.array([tuple(corner) for corner in corners])
    # Every face has corners of its own: the equal ones are made one. They keep
    # their place: rounded, two turned bodies that only touch would overlap.
    _, first, same = np.unique(np.round(corners, 5), axis=0, return_index=True, return_inverse=True)
    a, b, c = same.reshape(-1)[np.array(triangles)].T
    distinct = (a != b) & (b != c) & (a != c)
    return manifold3d.Manifold(manifold3d.Mesh64(
        corners[first], np.stack([a, b, c], axis=1)[distinct].astype(np.uint64)))


def box(bounds):
    low, high = np.array(bounds[::2]), np.array(bounds[1::2])
    return manifold3d.Manifold.cube(high - low).translate(low)


def swept(body, way):
    """The space a body passes through along a vector."""
    return joined(swept_pieces(body, way))


def joined(pieces):
    return manifold3d.Manifold.batch_boolean(pieces, _UNION)


def swept_pieces(body, way):
    """The space a body passes through along a vector, in pieces: the body at both
    ends and what lies between over every part of its surface that faces the way."""
    way = np.array(way, float)
    mesh = body.to_mesh64()
    corners, triangles = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)
    a, b, c = (corners[column] for column in triangles.T)
    facing = triangles[np.cross(b - a, c - a) @ way > 0]
    between = [piece for patch in _patches(facing) for piece in _drawn_out(corners, patch, way)]
    return [body, body.translate(way), *between]


def _patches(triangles):
    """The triangles, apart by what hangs together over common edges."""
    edges = np.sort(triangles[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    order = np.lexsort(edges.T)
    same = (edges[order][1:] == edges[order][:-1]).all(axis=1)
    owner, count = order // 3, len(triangles)
    links = coo_matrix((np.ones(same.sum()), (owner[1:][same], owner[:-1][same])), (count, count))
    number, label = connected_components(links, directed=False)
    return [triangles[label == n] for n in range(number)]


def _drawn_out(corners, patch, way):
    """The bodies between a patch and the patch moved along the way: one, if no
    part of it is behind another, else those of its near and its far half."""
    if len(patch) == 1:
        return [manifold3d.Manifold.hull_points(np.vstack([corners[patch[0]], corners[patch[0]] + way]))]
    if _seen_whole(corners[patch], way):
        used, local = np.unique(patch, return_inverse=True)
        local, count = local.reshape(-1, 3), len(used)
        edges = local[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
        inner = set(map(tuple, edges[:, ::-1]))
        rim = np.array([edge for edge in map(tuple, edges) if edge not in inner])
        i, j = rim.T
        sides = np.vstack([np.stack([i, j, j + count], 1), np.stack([i, j + count, i + count], 1)])
        body = manifold3d.Manifold(manifold3d.Mesh64(
            np.vstack([corners[used], corners[used] + way]),
            np.vstack([local[:, ::-1], local + count, sides]).astype(np.uint64)))
        if body.status() == manifold3d.Error.NoError:
            return [body]
    order = np.argsort(corners[patch].sum(1) @ way, kind="stable")
    return [piece for half in np.array_split(patch[order], 2) for part in _patches(half)
            for piece in _drawn_out(corners, part, way)]


def _seen_whole(patch, way):
    """True when, looked at along the way, no triangle of a patch covers another."""
    way = way / np.linalg.norm(way)
    right = np.cross(way, np.eye(3)[np.argmin(np.abs(way))])
    right /= np.linalg.norm(right)
    flat = patch @ np.stack([right, np.cross(way, right)], 1)  # all counter-clockwise
    one, two = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
    seen = (one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]).sum() / 2
    return seen - manifold3d.CrossSection(list(flat)).area() <= 1e-6 * seen
