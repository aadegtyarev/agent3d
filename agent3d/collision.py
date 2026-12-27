"""What a simulator may touch in place of a solid, and how far that departs.

MuJoCo takes the convex hull of a mesh, which closes every hollow. In order:
a box, cylinder or sphere, or the hull, when what it adds to the body is filled
anyway by bodies that never collide with it (a tyre round its hub is a
cylinder); otherwise convex pieces by CoACD, unless a simple shape sticks out
no further than they do (a ribbed tyre).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import build123d
import coacd
import manifold3d
import numpy as np
import pyvista

from . import cad
from .boxes import box_gap
from .checks import triangles
from .visual.model import solid

SLACK = 0.005
"""the share of a simple shape that may be empty, or of the body outside it, and
the shape still be taken"""
NEAR_MM = 0.5
"""a simple shape may stick out this much further than the pieces do"""
CONCAVITY = 0.05
"""CoACD: how much hollow a piece may keep, relative to the body (its default)"""
MOST_PIECES = 32


def shape(part, around):
    """dict(seen=the triangles of the solid, touch=[(geom type, its numbers)],
    solid=the union of what touches, told=what the answer says of it). around:
    the other bodies that never collide with it: those of the same simulator
    body and of the one that carries it."""
    seen = triangles.mesh(solid(part))[0]
    near = {o.id: triangles.mesh(solid(o))[0] for o in around
            if box_gap(part.bounds, o.bounds) == 0}
    filled = seen + _union(list(near.values()))
    simple = [*_primitives(solid(part)), ("hull", [("mesh", seen.hull())], seen.hull())]
    found = next((one for one in simple if _same(one[2], seen, filled)), None)
    if found is None:  # a simple shape that sticks out no further than pieces is better
        pieces = _pieces(seen)
        limit = _outside(pieces[2], filled) + NEAR_MM
        found = next((one for one in simple if _holds(one[2], seen)
                      and _outside(one[2], filled) <= limit), pieces)
    kind, touch, union = found
    told = dict(shape=kind, **({"pieces": len(touch)} if len(touch) > 1 else {}),
                added_mm3=round((union - filled).volume()),
                lost_mm3=round((seen - union).volume()),
                extra_mm=_outside(union, filled), missing_mm=_outside(seen, union))
    used = sorted(key for key, other in near.items() if (other ^ (union - seen)).volume() > 1)
    if used and kind != "pieces" and (union - seen).volume() > SLACK * union.volume():
        told["filled_by"] = used
    return dict(seen=seen, touch=touch, solid=union, told=told)


def _union(solids):
    return manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add) \
        if solids else manifold3d.Manifold()


def _holds(union, seen):
    return (seen - union).volume() <= SLACK * union.volume()


def _same(union, seen, filled):
    """The shape covers the body and adds nothing that is not filled anyway."""
    return _holds(union, seen) and (union - filled).volume() <= SLACK * union.volume()


def _primitives(body):
    """(type, [(type, numbers)], solid) of the boxes, cylinders and spheres
    round the body, the smallest first."""
    bounds = cad.bounds(body)
    low, high = np.reshape(bounds, (3, 2)).T
    size, centre = high - low, (low + high) / 2
    found = [("box", bounds, cad.box(*bounds))]
    for i, axis in enumerate(np.eye(3)):
        across = np.delete(size, i)
        if np.isclose(*across, atol=1e-3):
            start, radius = centre - axis * size[i] / 2, across[0] / 2
            found.append(("cylinder", (start, start + axis * size[i], radius),
                          build123d.Solid.make_cylinder(radius, size[i], build123d.Plane(
                              origin=tuple(start), z_dir=tuple(axis)))))
    if np.allclose(size, size[0], atol=1e-3):
        found.append(("sphere", (centre, size[0] / 2),
                      build123d.Pos(*centre) * build123d.Sphere(size[0] / 2)))
    meshed = [(kind, [(kind, numbers)], triangles.mesh(one)[0]) for kind, numbers, one in found]
    return sorted(meshed, key=lambda one: one[2].volume())


def _pieces(seen):
    mesh = seen.to_mesh64()
    coacd.set_log_level("error")  # stdout is for the answer
    found = coacd.run_coacd(coacd.Mesh(np.asarray(mesh.vert_properties)[:, :3],
                                       np.asarray(mesh.tri_verts).astype(int)),
                            threshold=CONCAVITY, max_convex_hull=MOST_PIECES, seed=0)
    hulls = [manifold3d.Manifold.hull_points(np.asarray(points)) for points, _ in found]
    hulls = [hull for hull in hulls if hull.volume() > 1e-3]
    return "pieces", [("mesh", hull) for hull in hulls], _union(hulls)


def _outside(first, second):
    """How far the surface of first gets outside second, mm."""
    if first.is_empty():
        return 0.0
    box = np.reshape(first.bounding_box(), (2, 3))
    fine = first.refine_to_length(max(0.5, np.linalg.norm(box[1] - box[0]) / 100))
    points = np.asarray(fine.to_mesh64().vert_properties)[:, :3]
    mesh = second.to_mesh64()
    surface = pyvista.PolyData.from_regular_faces(np.asarray(mesh.vert_properties)[:, :3],
                                                  np.asarray(mesh.tri_verts).astype(int))
    far = pyvista.PolyData(points).compute_implicit_distance(surface)["implicit_distance"]
    return round(max(0.0, float(far.max())), 2)
