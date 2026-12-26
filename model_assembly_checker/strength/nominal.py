"""The nominal stress: the field read away from the singular points.

At the held boundary, at the spot of the load and at a re-entrant edge the
stress of the linear solution has no finite limit; the nominal keeps a margin
from these places.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np

NOMINAL_MM = 1.0
"""how far the nominal stress reads from a singular point, mm"""

NOMINAL_REGION = ("the points of the field no closer than the margin to the "
                  "held boundary, the spot of the load and a re-entrant edge "
                  "or corner of the body")
"""how the region of the nominal stress is chosen"""

WINDOW_REGION = ("the points of the field no closer than the margin to the "
                 "held boundary, the faces of the load's window and a "
                 "re-entrant edge or corner of the body")
"""the same, when the load names a window instead of a spot"""


def singular_points(mesh, facet_sets, margin_mm):
    """The singular places as points: the faces of the held boundary and of
    the load, and the re-entrant edges and corners of the body."""
    return np.concatenate(
        [_samples(mesh, facets, margin_mm) for facets in facet_sets]
        + [_reentrant(mesh, margin_mm)])


def nominal(result, margin_mm):
    """The largest principal tensile stress no closer than the margin to a
    singular point, MPa; nothing, if no point of the field is that far.
    """
    from scipy.spatial import cKDTree
    far = cKDTree(result["singular"]).query(result["at"])[0] >= margin_mm
    return None if not far.any() else float(result["stress"][far].max())


def _samples(mesh, facets, margin_mm):
    """The faces as points, so a distance to the set can be asked.

    Every face is subdivided until an edge is half the margin: any point of
    the boundary is then no farther than that from a sample, and a point the
    margin away from the samples is close to the margin away from the set.
    """
    if not len(facets):
        return np.zeros((0, 3))
    triangles = np.transpose(mesh.p[:, mesh.facets[:, facets]], (2, 1, 0))
    edges = np.linalg.norm(triangles[:, [1, 2, 0]] - triangles, axis=2)
    for _ in range(int(np.ceil(np.log2(edges.max() / (margin_mm / 2))))):
        middle = (triangles + np.roll(triangles, -1, axis=1)) / 2
        triangles = np.concatenate(
            [np.stack([triangles[:, 0], middle[:, 0], middle[:, 2]], 1),
             np.stack([middle[:, 0], triangles[:, 1], middle[:, 1]], 1),
             np.stack([middle[:, 2], middle[:, 1], triangles[:, 2]], 1),
             np.stack([middle[:, 0], middle[:, 1], middle[:, 2]], 1)])
    return np.unique(triangles.reshape(-1, 3), axis=0)


def _reentrant(mesh, margin_mm):
    """The re-entrant edges and corners of the body, as points.

    A vertex of the boundary is singular when the material's solid angle round
    it is above 2.4 pi: 2 pi on a smooth face, 3 pi on a 90-degree re-entrant
    edge. The boundary edges between two such vertices are sampled, a step of
    a quarter of the margin, so a point near the middle of such an edge is
    near a sample too.
    """
    points, t = mesh.p.T, mesh.t
    omega = np.zeros(len(points))
    for k in range(4):
        at = points[t[k]]
        a, b, c = (points[t[(k + i) % 4]] - at for i in (1, 2, 3))
        la, lb, lc = (np.linalg.norm(v, axis=1) for v in (a, b, c))
        np.add.at(omega, t[k], 2 * np.arctan2(
            np.abs(np.einsum("ij,ij->i", a, np.cross(b, c))),
            la * lb * lc + np.einsum("ij,ij->i", a, b) * lc
            + np.einsum("ij,ij->i", a, c) * lb + np.einsum("ij,ij->i", b, c) * la))
    faces = np.sort(np.concatenate([t[[0, 1, 2]], t[[0, 1, 3]],
                                    t[[0, 2, 3]], t[[1, 2, 3]]], 1).T, 1)
    unique, counted = np.unique(faces, axis=0, return_counts=True)
    boundary = unique[counted == 1]
    singular = np.zeros(len(points), bool)
    rim = np.unique(boundary)
    singular[rim[omega[rim] > 2.4 * np.pi]] = True
    edges = np.unique(np.sort(np.concatenate([boundary[:, [0, 1]],
                                              boundary[:, [1, 2]],
                                              boundary[:, [0, 2]]]), 1), axis=0)
    edges = edges[singular[edges[:, 0]] & singular[edges[:, 1]]]
    if not len(edges):
        return np.zeros((0, 3))
    longest = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1).max()
    weights = np.linspace(0, 1, int(np.ceil(longest / (margin_mm / 4))) + 1)[1:-1]
    return np.concatenate(
        [points[np.flatnonzero(singular)]] +
        [points[edges[:, 0]] * (1 - w) + points[edges[:, 1]] * w for w in weights])
