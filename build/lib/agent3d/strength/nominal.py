"""The nominal stress: the field read away from the singular points.

At the held boundary, at the spot of the load and at a re-entrant edge the
stress of the linear solution has no finite limit; the nominal keeps a margin
from these places.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
from scipy.spatial import cKDTree

NOMINAL_MM = 1.0
"""how far the nominal stress reads from a singular point, mm"""

def singular_points(points, tets, triangles, margin_mm):
    """The singular places as points: the triangles of the held boundary, of
    the load and of the contacts, and the re-entrant edges and corners."""
    return np.concatenate([_samples(triangles, margin_mm),
                           _reentrant(points, tets, margin_mm)])


def read(stress, at, singular, margin_mm):
    """(the nominal, the largest beside the singular points) of a field of
    stress, MPa: the largest no closer than the margin to a singular point, and
    the largest closer than it. Either is None, if no point is there.
    """
    near = (cKDTree(singular).query(at)[0] < margin_mm if len(singular)
            else np.zeros(len(stress), bool))
    return tuple(float(part.max()) if len(part) else None
                 for part in (stress[~near], stress[near]))


def _samples(triangles, margin_mm):
    """The triangles as points, so a distance to the set can be asked.

    Every triangle is subdivided until an edge is half the margin: any point of
    the boundary is then no farther than that from a sample, and a point the
    margin away from the samples is close to the margin away from the set.
    """
    if not len(triangles):
        return np.zeros((0, 3))
    edges = np.linalg.norm(triangles[:, [1, 2, 0]] - triangles, axis=2)
    for _ in range(int(np.ceil(np.log2(edges.max() / (margin_mm / 2))))):
        middle = (triangles + np.roll(triangles, -1, axis=1)) / 2
        triangles = np.concatenate(
            [np.stack([triangles[:, 0], middle[:, 0], middle[:, 2]], 1),
             np.stack([middle[:, 0], triangles[:, 1], middle[:, 1]], 1),
             np.stack([middle[:, 2], middle[:, 1], triangles[:, 2]], 1),
             np.stack([middle[:, 0], middle[:, 1], middle[:, 2]], 1)])
    return np.unique(triangles.reshape(-1, 3), axis=0)


def _reentrant(points, t, margin_mm):
    """The re-entrant edges and corners of the body, as points.

    A vertex of the boundary is singular when the material's solid angle round
    it is above 2.4 pi: 2 pi on a smooth face, 3 pi on a 90-degree re-entrant
    edge. The boundary edges between two such vertices are sampled, a step of
    a quarter of the margin, so a point near the middle of such an edge is
    near a sample too.
    """
    t = t.T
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
