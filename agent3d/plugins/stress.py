"""The stress in a body at a cutting plane, against the allowed one.

  agent3d run stress BODY --at Y=10 --force 19.6 --arm 45 --dir -Z [--allowed 30]   bending
  agent3d run stress BODY --at Z=-6 --pull 200 [--allowed 30]                       tension

BODY: a body; --at: the plane (x, y or z = mm); --force N across the body at --arm mm from
the plane, in the direction --dir (an axis of the plane); --pull N along the normal of the
plane; --allowed MPa. It measures the section of the body there (several loops count
together, a hole takes away): area A, and for bending the second moment I and the section
modulus W = I / c about the axis normal to the force through the centroid. It prints them
and sigma = pull / A + force * arm / W (MPa, N, mm), and its ratio to --allowed; it is a
problem when sigma is over it.

It does not prove: a stress concentration (a notch, a hole, a corner), a load path that is
not a beam (a short thick part, a plate), contact, the direction of the layers of a printed
part (you pick the allowed stress), a section that is not the weakest one, fatigue."""
import argparse

import numpy as np

from agent3d import ask
from agent3d.common import select


def _moments(rings, k):
    """(A, the centroid, I about it) of the section of rings (a hole runs the other way); k
    is the column of the coordinate whose second moment is taken."""
    area = first = second = 0.0
    for ring in rings:
        a, b = ring, np.roll(ring, -1, 0)
        cross = a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1]
        u, w = a[:, k], b[:, k]
        area += cross.sum() / 2
        first += ((u + w) * cross).sum() / 6
        second += ((u * u + u * w + w * w) * cross).sum() / 12
    return area, first / area, second - first ** 2 / area


def _bending(found, order, got):
    """sigma of the moment force * arm: M / W, W of the section about the axis normal to the
    force through the centroid (printed)."""
    pushed = "xyz".find(got.dir.lower().lstrip("+-") or "?")
    if pushed not in order[:2]:
        raise ValueError(f"--dir {got.dir!r}: give the axis of the force, one in the plane")
    column = order[:2].index(pushed)
    _, centre, second = _moments(found, column)
    reach = max(abs(point - centre) for ring in found for point in ring[:, column])
    print(f"I {second:.1f} mm4 about the axis normal to {got.dir.lstrip('+-').upper()}, "
          f"W {second / reach:.1f} mm3 (c {reach:.2f} mm), M = {got.force * got.arm:g} N*mm")
    return got.force * got.arm / (second / reach)


def check(model, *args):
    parser = argparse.ArgumentParser("stress", add_help=False)
    parser.add_argument("body")
    parser.add_argument("--at", required=True)
    parser.add_argument("--force", type=float, default=0.0)
    parser.add_argument("--arm", type=float, default=0.0)
    parser.add_argument("--dir", default="")
    parser.add_argument("--pull", type=float, default=0.0)
    parser.add_argument("--allowed", type=float)
    got = parser.parse_args(" ".join(args).replace("--dir ", "--dir=").split())
    if not (got.force and got.arm or got.pull):
        raise ValueError("give --force, --arm and --dir (bending), or --pull (tension)")
    axis, height = ask.cut_plane(got.at)
    [name] = select(model.bodies, [got.body], "body")
    order, found = ask.rings(model.bodies[name], axis, height)
    if not found:
        raise ValueError(f"the plane {got.at} does not cut {name}")
    area, bending = _moments(found, 0)[0], 0.0
    print(f"{name} at {got.at}: A {area:.1f} mm2")
    if got.force:
        bending = _bending(found, order, got)
    sigma = got.pull / area + bending
    print(f"sigma {sigma:.2f} MPa" + (f" = pull {got.pull / area:.2f} + bending {bending:.2f}"
                                      if got.pull and got.force else ""))
    if got.allowed is None:
        return []
    print(f"sigma / allowed = {sigma / got.allowed:.2f} (allowed {got.allowed:g} MPa)")
    return [f"{name} at {got.at}: sigma {sigma:.1f} MPa is over the allowed {got.allowed:g}"] \
        if sigma > got.allowed else []
