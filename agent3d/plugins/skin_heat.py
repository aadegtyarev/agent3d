"""The temperature of the wall of a case that heats from inside, by the outer area.

  agent3d run skin_heat BODY[,BODY] --power 5.5 --ambient 30 --h 5..10 [--except Y=0] [--limit 55]

The bodies are fused (a box and its lid are one case). The area is that of the convex hull
of the case, minus the faces of the hull pressed against any other body of the model or on
the plane of --except (a case on a wall). So the inner walls, the openings (a port, a
vent) and what sits inside add nothing. --power W, --ambient C, --h W/(m2 K) as a range
A..B or a number (5..10 is still air indoors). It prints the area and the wall at the ends
and the middle of the range: ambient + power / (h * area). It is a problem when the wall at
the lowest h is over --limit C.

It does not prove: the air inside and the parts above the wall (only the wall is found),
fins, ribs and recesses add no area (a finned or L-shaped case comes out hotter than it is),
vents are not modelled, radiation apart from h, the sun, a hot spot (the wall is taken as one
temperature)."""
import argparse
from functools import reduce

import numpy as np
from manifold3d import Manifold

from agent3d.common import select


def _slab(parts, plane):
    """A big body beyond the plane, on the side the case is not: what the case stands on."""
    axis, height = "xyz".index(plane[0].lower()), float(plane.split("=")[1])
    low, high = np.min([p.bounds[::2] for p in parts], 0), np.max([p.bounds[1::2] for p in parts], 0)
    big = 10 * (high - low).max()
    corner = (low + high) / 2 - big / 2
    corner[axis] = height - big if low[axis] + high[axis] > 2 * height else height
    return Manifold.cube([big] * 3).translate(corner)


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
    whole = reduce(Manifold.__add__, (model.bodies[name].mesh for name in names))
    case = whole.hull()
    others = [model.bodies[name] for name in model.bodies if name not in names]
    covers = [one.mesh for one in others] + ([_slab(list(model.bodies.values()), got.plane)]
                                              if got.plane else [])
    # what sits inside the hull (its boards) is not against its outer skin
    cover = reduce(Manifold.__add__, covers) - case if covers else None
    pressed = (case.surface_area() + cover.surface_area() - (case + cover).surface_area()) / 2 if cover else 0.0
    area = (case.surface_area() - pressed) / 1e6
    low, _, high = got.h.partition("..")
    lo, hi = float(low), float(high or low)
    print(f"{'+'.join(names)}: outer area {area * 1e6:.0f} mm2 (the hull {case.surface_area():.0f}, "
          f"against others {pressed:.0f})")
    walls = {h: got.ambient + got.power / (h * area) for h in (lo, (lo + hi) / 2, hi)}
    print("; ".join(f"h {h:g}: wall {t:.1f} C" for h, t in walls.items()) +
          f" ({got.power:g} W, ambient {got.ambient:g} C)")
    worst = walls[lo]
    return [f"wall {worst:.1f} C at h {lo:g} is over the limit {got.limit:g} C"] \
        if got.limit is not None and worst > got.limit else []
