"""The walls of a body thinner than asked (`thin`), the surface of a body as a locator of rays
(`screws` uses it too). `_regions` is kept by memo.py, so that it is in the code that key holds."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
import pyvista as pv
import vtk
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from agent3d.checks import memo

SPACING_MM = 0.5
"""how far apart the points are that `thin` feels the wall at"""
MIN_PATCH_MM2 = 1.0
"""a wall thinner than asked over less than this is a nick, not a wall"""
ACROSS = 0.3
"""an axis a wall is thin along has at least this share of the way through it"""
NOISE_MM = 0.02
PARALLEL = 0.9
"""cos of the most the far face may lean: a wedge, taper or chamfer edge is not a wall"""
AT_LIMIT_MM = 0.01
"""a wall drawn at the limit is not thinner than it, within this"""


def surface(part):
    """(corners of the triangles, their cross products, a locator of the first hit)."""
    mesh = part.mesh.to_mesh64()
    corners = mesh.vert_properties[:, :3][mesh.tri_verts]
    locator = vtk.vtkStaticCellLocator()
    locator.SetDataSet(pv.PolyData.from_regular_faces(mesh.vert_properties[:, :3], mesh.tri_verts))
    locator.BuildLocator()
    return corners, np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), locator


def walls(part, under):
    """The regions of a body where the wall is thinner than under: rows with its name."""
    return [dict(body=part.id, **row) for row in _regions(part, under)]


@memo.kept
def _regions(part, under):
    """The rows of walls without the name of the body: what the shape tells, kept between runs."""
    corners, cross, seen = surface(part)
    area = np.linalg.norm(cross, axis=1) / 2
    normals = cross / np.maximum(2 * area, 1e-12)[:, None]
    chosen = np.repeat(np.arange(len(area)), np.random.default_rng(0).poisson(area / SPACING_MM**2))
    weights = np.random.default_rng(1).dirichlet((1, 1, 1), len(chosen))
    points = np.einsum("ij,ijk->ik", weights, corners[chosen])
    inward = -normals[chosen]
    found, ends, widths = [], [], []
    hit, at, ignore, cell = vtk.mutable(0.0), [0.0] * 3, [0.0] * 3, vtk.mutable(0)
    for number, (point, way) in enumerate(zip(points, inward)):
        start = point + way * 1e-3
        if seen.IntersectWithLine(start, point + way * (under - AT_LIMIT_MM), 1e-6, hit, at, ignore,
                                  vtk.mutable(0), cell) and hit.get() * under > NOISE_MM \
                and normals[cell.get()] @ way > PARALLEL:
            found.append(number)
            ends.append(at[:])
            widths.append(np.linalg.norm(np.array(at) - point))
    return _patches(points[found], np.array(ends), np.array(widths))


def _patches(points, ends, widths):
    """The patches of thin points that touch, as rows; the small ones are left out."""
    if not len(points):
        return []
    pairs = cKDTree(points).query_pairs(1.6 * SPACING_MM, output_type="ndarray")
    graph = coo_matrix((np.ones(len(pairs)), pairs.T), (len(points),) * 2)
    count, label = connected_components(graph, directed=False)
    rows = []
    for one in range(count):
        here = label == one
        if here.sum() * SPACING_MM**2 < MIN_PATCH_MM2:
            continue
        thinnest = np.argmin(np.where(here, widths, np.inf))
        size = points[here].max(0) - points[here].min(0)
        way = (ends[thinnest] - points[thinnest]) / widths[thinnest]
        rows.append(dict(mm=round(float(widths[thinnest]), 2),
                         across="".join(axis for axis, part in zip("XYZ", way) if abs(part) > ACROSS),
                         area_mm2=round(float(here.sum() * SPACING_MM**2), 1),
                         size_mm="x".join(f"{value:.1f}" for value in size),
                         at=[round(float(v), 2) for v in (points[thinnest] + ends[thinnest]) / 2]))
    return rows
