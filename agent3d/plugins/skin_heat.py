"""The temperature of the wall of a case that heats from inside, by the outer area.

  agent3d run skin_heat BODY[,BODY] --power 5.5 --ambient 30 --h 5..10 [--except Y=0] [--limit 55]

The bodies are fused (a box and its lid are one case); the area counts the faces that look
out: not the walls of a closed hollow inside, not those shared by the bodies, not those
against any other body of the model, not those on the plane of --except (a case on a
wall). --power W, --ambient C, --h W/(m2 K) as a range
A..B or a number (5..10 is still air indoors). It prints the area and the wall at the ends
and the middle of the range: ambient + power / (h * area). It is a problem when the wall at
the lowest h is over --limit C.

It does not prove: the air inside and the parts above the wall (only the wall is found),
vents, radiation apart from h, the sun, a hot spot (the wall is taken as one temperature)."""
import argparse
from functools import reduce

import numpy as np
from manifold3d import Manifold, Mesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from agent3d.common import select


def _slab(parts, plane):
    """A big body beyond the plane, on the side the case is not: what the case stands on."""
    axis, height = "xyz".index(plane[0].lower()), float(plane.split("=")[1])
    low, high = np.min([p.bounds[::2] for p in parts], 0), np.max([p.bounds[1::2] for p in parts], 0)
    big = 10 * (high - low).max()
    corner = (low + high) / 2 - big / 2
    corner[axis] = height - big if low[axis] + high[axis] > 2 * height else height
    return Manifold.cube([big] * 3).translate(corner)


def _filled(case):
    """The case without its closed hollows: only the skins that bound it from outside (a
    hollow's skin turns inwards, so its signed volume is negative)."""
    mesh = case.to_mesh()
    corners, triangles = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)
    ends = np.roll(triangles, 1, axis=1).ravel()
    _, skin = connected_components(coo_matrix((np.ones(ends.size), (triangles.ravel(), ends)),
                                              shape=(len(corners),) * 2))
    a, b, c = (corners[triangles[:, n]] for n in range(3))
    volume = np.bincount(skin[triangles[:, 0]], (a * np.cross(b, c)).sum(axis=1))
    outer = triangles[volume[skin[triangles[:, 0]]] > 0]
    return Manifold(Mesh(vert_properties=corners.astype(np.float32),
                         tri_verts=outer.astype(np.uint32)))


def check(model, *args):
    parser = argparse.ArgumentParser("skin_heat", add_help=False)
    parser.add_argument("bodies")
    parser.add_argument("--power", type=float, required=True)
    parser.add_argument("--ambient", type=float, required=True)
    parser.add_argument("--h", required=True)
    parser.add_argument("--except", dest="plane")
    parser.add_argument("--limit", type=float)
    got = parser.parse_args(args)
    names = select(model.bodies, got.bodies.split(","), "body")
    case = _filled(reduce(Manifold.__add__, (model.bodies[name].mesh for name in names)))
    others = [model.bodies[name] for name in model.bodies if name not in names]
    covers = [one.mesh for one in others] + ([_slab(list(model.bodies.values()), got.plane)]
                                              if got.plane else [])
    # what sits inside the case (its boards) is not against its outer skin
    cover = reduce(Manifold.__add__, covers) - case if covers else None
    pressed = (case.surface_area() + cover.surface_area() - (case + cover).surface_area()) / 2 if cover else 0.0
    area = (case.surface_area() - pressed) / 1e6
    low, _, high = got.h.partition("..")
    lo, hi = float(low), float(high or low)
    print(f"{'+'.join(names)}: outer area {area * 1e6:.0f} mm2 (the whole skin {case.surface_area():.0f}, "
          f"against others {pressed:.0f})")
    walls = {h: got.ambient + got.power / (h * area) for h in (lo, (lo + hi) / 2, hi)}
    print("; ".join(f"h {h:g}: wall {t:.1f} C" for h, t in walls.items()) +
          f" ({got.power:g} W, ambient {got.ambient:g} C)")
    worst = walls[lo]
    return [f"wall {worst:.1f} C at h {lo:g} is over the limit {got.limit:g} C"] \
        if got.limit is not None and worst > got.limit else []
