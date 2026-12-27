"""What a simulator may touch in place of a solid, and how far that departs.

MuJoCo takes the convex hull of a mesh, which closes every hollow. In order:
a box, cylinder or sphere, or the hull, when what it adds to the body is filled
anyway by bodies that never collide with it (a tyre round its hub is a
cylinder); otherwise convex pieces by CoACD, unless a simple shape sticks out
no further than they do (a ribbed tyre). CoACD may run for hours on a
perforated plate, so it runs in a child process with a limit of time and memory;
a body it was stopped on is its hull.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
import pickle
import resource
import sys
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import build123d
import coacd
import manifold3d
import numpy as np
import pyvista
from scipy.spatial.transform import Rotation

from . import cad
from .boxes import box_gap
from .build import _stem, _store
from .checks import triangles
from .forking import forked
from .visual.model import solid

SLACK = 0.005
"""the share of a simple shape that may be empty, or of the body outside it, and
the shape still be taken"""
NEAR_MM = 0.5
"""a simple shape may stick out this much further than the pieces do"""
CONCAVITY = 0.05
"""CoACD: how much hollow a piece may keep, relative to the body (its default)"""
MOST_PIECES = 32
SIMPLIFY_MM = 0.1
"""how far the triangles given to CoACD may leave those of the body"""
TIMEOUT = 300.0
"""seconds for the decomposition of one body, without --timeout"""
MEMORY = 3 * 1024 ** 3
"""bytes a decomposition may take over what the process holds"""
GRID = 30
"""points a side of the grid that looks for hollows filled inside a shape"""


def shape(part, rigid, carried, cut):
    """dict(seen=the triangles of the solid, touch=[(geom type, its numbers)],
    solid=the union of what touches, told=what the answer says of it). rigid and
    carried: {ID: triangles} of what fills space beside it and never collides
    with it; cut(part, seen): the convex pieces, or None."""
    seen = triangles.mesh(solid(part))[0]
    near = {key: other for key, other in {**rigid, **carried}.items()
            if key != part.id and not other.is_empty()
            and _touch(part.bounds, other.bounding_box())}
    filled = seen + _union(list(near.values()))
    kind, touch, union = _pick(part, seen, filled, cut)
    told = dict(shape=kind, **({"pieces": len(touch)} if len(touch) > 1 else {}),
                added_mm3=round((union - filled).volume()),
                lost_mm3=round((seen - union).volume()),
                extra_mm=_outside(union, filled), missing_mm=_outside(seen, union))
    used = sorted(key for key, other in near.items() if (other ^ (union - seen)).volume() > 1)
    if used and kind != "pieces" and (union - seen).volume() > SLACK * union.volume():
        told["filled_by"] = used
    return dict(seen=seen, touch=touch, solid=union, told=told)


def _touch(bounds, box):
    """Whether the bounds of a part meet the (xmin, ymin, zmin, xmax, …) of a mesh."""
    return box_gap(bounds, tuple(np.reshape(box, (2, 3)).T.ravel())) == 0


def _pick(part, seen, filled, cut):
    """(kind, what touches, its union)."""
    hull = ("hull", [("mesh", seen.hull())], seen.hull())
    simple = [*_primitives(solid(part)), hull]
    found = next((one for one in simple if _same(one[2], seen, filled)), None)
    if found:
        return found
    points = cut(part, seen)
    if points is None:
        return hull
    hulls = [manifold3d.Manifold.hull_points(one) for one in points]
    hulls = [one for one in hulls if one.volume() > 1e-3]
    pieces = "pieces", [("mesh", one) for one in hulls], _union(hulls)
    limit = _outside(pieces[2], filled) + NEAR_MM  # no worse than pieces
    return next((one for one in simple if _holds(one[2], seen)
                 and _outside(one[2], filled) <= limit), pieces)


def turning(filler, about, axis):
    """What of a mesh stays filled while it turns about the axis: what it has in
    common with itself at every 5.625 degrees."""
    unit = np.array(axis, float) / np.linalg.norm(axis)
    for angle in (180, 90, 45, 22.5, 11.25, 5.625):
        turn = Rotation.from_rotvec(np.radians(angle) * unit).as_matrix()
        filler = filler ^ filler.transform(np.column_stack([turn, about - turn @ about]))
    return filler


def cutter(cache, timeout, problems):
    """cut(part, seen) for shape(): CoACD in a child process, its pieces kept in
    the cache folder by the version of the body; why it was stopped goes to
    problems."""
    def cut(part, seen):
        file = cache and part.geometry and Path(cache) / (
            f"coacd-{_stem(part.id)}.{_key(part.geometry)}.pkl")
        if file and file.is_file():
            return pickle.loads(file.read_bytes())
        print(f"[export] {part.id}: cutting into convex pieces", file=sys.stderr, flush=True)
        points, why = _limited(part.id, seen.simplify(SIMPLIFY_MM), timeout)
        if why:
            problems.append(dict(
                body=part.id, what=f"the convex decomposition {why}; exported as its convex "
                                   "hull: every hollow and recess of it is closed to contacts",
                do="split the body or draw it simpler, or give more --timeout; or replace "
                   "its geom in your own file"))
            return None
        return _store(file, points) if file else points
    return cut


def _key(geometry):
    settings = (geometry, CONCAVITY, MOST_PIECES, SIMPLIFY_MM, version("coacd"))
    return sha256(repr(settings).encode()).hexdigest()[:16]


def _limited(name, mesh, timeout):
    """(the corners of each piece, None) or (None, why there are none)."""
    try:
        return forked(lambda _: _coacd(mesh), [name], workers=1, timeout=timeout)[name], None
    except TimeoutError:
        return None, f"did not finish in {timeout:g} s"
    except Exception as error:  # the child ran out of memory or died
        return None, f"failed ({type(error).__name__}: {error})"


def _coacd(mesh):
    """In the child."""
    os.dup2(2, 1)  # stdout is for the answer
    used = int(Path("/proc/self/statm").read_text().split()[0]) * resource.getpagesize()
    resource.setrlimit(resource.RLIMIT_AS, (used + MEMORY, resource.RLIM_INFINITY))
    mesh = mesh.to_mesh64()
    coacd.set_log_level("error")
    found = coacd.run_coacd(coacd.Mesh(np.asarray(mesh.vert_properties)[:, :3],
                                       np.asarray(mesh.tri_verts).astype(int)),
                            threshold=CONCAVITY, max_convex_hull=MOST_PIECES, seed=0)
    return [np.asarray(points) for points, _ in found]


def _union(solids):
    return manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add) \
        if solids else manifold3d.Manifold()


def _holds(union, seen):
    return (seen - union).volume() <= SLACK * union.volume()


def _same(union, seen, filled):
    """The shape covers the body and adds nothing that is not filled anyway,
    neither by volume nor as a hollow too small to count in it."""
    return (_holds(union, seen) and (union - filled).volume() <= SLACK * union.volume()
            and _outside(union, filled) <= NEAR_MM)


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


def _outside(first, second):
    """How far the solid first, its surface and inside, gets outside second, mm.
    Inside is told by the winding number: the sign of a distance to triangles is
    wrong beside sharp ones."""
    if first.is_empty():
        return 0.0
    low, high = np.reshape(first.bounding_box(), (2, 3))
    fine = first.refine_to_length(max(0.5, np.linalg.norm(high - low) / 100))
    grid = np.stack(np.meshgrid(*np.linspace(low, high, GRID).T), -1).reshape(-1, 3)
    points = np.vstack([np.asarray(fine.to_mesh64().vert_properties)[:, :3],
                        grid[_inside(grid, first)]])
    free = points[~_inside(points, second)]
    if not len(free):
        return 0.0
    mesh = second.to_mesh64()
    surface = pyvista.PolyData.from_regular_faces(np.asarray(mesh.vert_properties)[:, :3],
                                                  np.asarray(mesh.tri_verts).astype(int))
    far = pyvista.PolyData(free).compute_implicit_distance(surface)["implicit_distance"]
    return round(float(np.abs(far).max()), 2)


def _inside(points, solid):
    return np.array(solid.winding_number(points)) != 0
