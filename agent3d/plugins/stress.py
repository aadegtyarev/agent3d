"""The stress in a body at a cutting plane, against the allowed one.

  agent3d run stress BODY --at Y=10 --force 19.6 --arm 45 --dir -Z [--allowed 30]   bending
  agent3d run stress BODY --at Z=-6 --pull 200 [--allowed 30]                       tension

BODY: a body; --at: the plane (x, y or z = mm); --force N across the body at --arm mm from
the plane, in the direction --dir (an axis of the plane); --pull N along the normal of the
plane; --allowed MPa. It measures the section of the body there (all its loops count
together, as one cut that the whole force acts on; a hole takes away): area A and the second
moments about the centroid (the integrals of u2, v2 and uv over the section). Bending is the general (unsymmetric) formula with
the product of inertia: sigma = (x, y) . solve(I, M * direction), the largest over the points of
the section. It prints them and sigma = pull / A + that (MPa, N, mm), and its ratio to
--allowed; it is a problem when sigma is over it.

It does not prove: a stress concentration (a notch, a hole, a corner), a load path that is
not a beam (a short thick part, a plate), contact, the direction of the layers of a printed
part (you pick the allowed stress), a section that is not the weakest one, fatigue."""
import argparse

import numpy as np

from agent3d import ask
from agent3d.common import select


def _moments(rings):
    """(A, the centroid, Ixx, Iyy, Ixy about it) of the section of rings (a hole runs the
    other way): x and y are the two columns of a ring, Ixx = the integral of y2 dA."""
    area = np.zeros(6)
    for ring in rings:
        (x, y), (u, v) = ring.T, np.roll(ring, -1, 0).T
        cross = x * v - u * y
        area += [cross.sum() / 2, ((x + u) * cross).sum() / 6, ((y + v) * cross).sum() / 6,
                 ((y * y + y * v + v * v) * cross).sum() / 12,
                 ((x * x + x * u + u * u) * cross).sum() / 12,
                 ((x * v + 2 * x * y + 2 * u * v + u * y) * cross).sum() / 24]
    a, qx, qy, ixx, iyy, ixy = area * np.sign(area[0])
    return abs(a), (qx / a, qy / a), ixx - qy ** 2 / a, iyy - qx ** 2 / a, ixy - qx * qy / a


def _bending(found, order, got):
    """The largest bending stress of the moment force * arm (the general formula, Iyz too):
    the section of the rings, the force along --dir, an axis of the plane."""
    pushed = "xyz".find(got.dir.lower().lstrip("+-") or "?")
    if pushed not in order[:2]:
        raise ValueError(f"--dir {got.dir!r}: give the axis of the force, one in the plane")
    _, centre, ixx, iyy, ixy = _moments(found)
    way = np.eye(2)[order[:2].index(pushed)]
    moment = got.force * got.arm
    slope = np.linalg.solve([[iyy, ixy], [ixy, ixx]], moment * way)  # sigma = slope . (x, y)
    points = np.vstack(found) - centre
    sigma = abs(points @ slope)
    u, v = ("xyz"[axis] for axis in order[:2])
    print(f"second moments about the centroid, mm4: \u222b{u}\u00b2 {iyy:.1f}, \u222b{v}\u00b2 {ixx:.1f}, "
          f"\u222b{''.join(sorted(u + v))} {ixy:.1f}; M = {moment:g} N*mm; the furthest fibre is "
          f"{points[sigma.argmax()].round(2).tolist()} ({u}, {v}) from the centroid")
    return sigma.max()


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
    area, bending = _moments(found)[0], 0.0
    print(f"{name} at {got.at}: A {area:.1f} mm2 of {len(found)} loop(s); the force acts on the "
          f"whole cut, all loops together")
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
