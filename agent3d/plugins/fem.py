"""A linear-elastic finite-element run of one body, fixed and loaded on regions of its surface.

  agent3d run fem BODY --fix Y=6 --load "Z=42,Y>71" --force 0,-12,0 [--move "X<5" --to X=-1.4]
                       [--allowed 20] [--strain 4] [--across Y] [--away 1] [--mm 3] [--E 2000 --nu 0.38]

A region is the points of the surface that meet all its conditions, comma-joined: AXIS=value
(within 0.01 mm), AXIS>value, AXIS<value (mm). --fix REGION: held in place. --load REGION
--force FX,FY,FZ: N, the total, spread evenly over the area of the region. --move REGION --to
X=-1.4: those components of the region's points are moved by that many mm, the rest are free.
Each of the three may repeat (--load and --force pair in order). The material is PETG
(E 2000 MPa, nu 0.38) unless --E (MPa) and --nu say otherwise. It solves quadratic tetrahedra of
size --mm (default 3, or 1/50 of the diagonal of a large body; fillets and curves are refined)
and again on a mesh 1.5 times finer, and prints both; a change over 10 % is "not settled: give
--mm smaller". A region moved is moved whole, so its face stays as it was turned.

It prints (MPa, %, mm, each with its place) the largest first principal stress, the largest
first principal strain, the largest stress along --across (the normal stress along an axis, for
the layers of a printed part) and the largest displacement, each as the peak anywhere on the
surface and as the largest farther than --away mm (default 1) from the regions and from sharp
re-entrant edges (a fillet is not sharp). A problem is --allowed (stress) or --strain (percent)
exceeded by the value away from them: the peak alone grows at a sharp corner without bound.

It does not prove: contact, friction, a load that is not a surface traction, material that is not
linear (PETG over about 2 % strain), the printed layers (the stress along them differs by the
direction: use --across), fatigue, creep, a peak at a sharp corner. A value on a gradient (1 mm
from a clamped edge) is read at the nearest vertex beyond --away: it moves with the mesh."""
import argparse
import os
import re
import tempfile

import build123d
import netgen.occ as occ
import ngsolve as ng
import numpy as np
from scipy.spatial import cKDTree

from agent3d.checks import probe
from agent3d.common import select
from agent3d.strength.nominal import singular_points

TOL, SETTLED, FINER, PENALTY, GRADINGS = 0.01, 0.10, 1.5, 1e4, (0.9, 0.3)
CONDITION = re.compile(r"\s*([xyz])\s*([=<>])\s*(-?[\d.]+)\s*$", re.I)


def _margins(point, region):
    """One number per condition of the region, not negative where it holds; point: the three
    coordinates, arrays or NGSolve functions."""
    out = []
    for text in region.split(","):
        axis, op, value = CONDITION.match(text).groups()
        p, v = point["xyz".index(axis.lower())], float(value)
        out.append(TOL ** 2 - (p - v) ** 2 if op == "=" else p - v + TOL if op == ">" else v + TOL - p)
    return out


def _pinned(got):
    """[(region, {axis: mm}, force)]: the fixed, the moved (the given components) and the loaded."""
    move = [{"xyz".index(a.lower()): float(v) for a, _, v in (w.partition("=") for w in to.split(","))}
            for to in got.to]
    force = [tuple(float(v) for v in f.split(",")) for f in got.force]
    if len(move) != len(got.move) or len(force) != len(got.load):
        raise ValueError("give a --to for each --move and a --force for each --load")
    return ([(r, dict.fromkeys(range(3), 0.0), None) for r in got.fix]
            + [(r, m, None) for r, m in zip(got.move, move)] + [(r, {}, f) for r, f in zip(got.load, force)])


def _mesh(shape, size, curve):
    with tempfile.TemporaryDirectory() as folder:
        build123d.export_brep(shape, os.path.join(folder, "body.brep"))
        geometry = occ.OCCGeometry(os.path.join(folder, "body.brep"))
    for grading in GRADINGS:  # a fast one first; a body it cannot mesh is meshed by a slower one
        try:
            return ng.Mesh(geometry.GenerateMesh(maxh=size, curvaturesafety=curve, grading=grading))
        except Exception as error:  # netgen raises its own NgException
            last = error
    raise ValueError(f"netgen could not mesh the body at --mm {size:g}: {last}; give another --mm")


def _solve(mesh, pins, E, nu):
    """The displacement of the mesh: quadratic tetrahedra, a stiff penalty on the pinned regions."""
    mu, lam = E / (2 * (1 + nu)), E * nu / ((1 + nu) * (1 - 2 * nu))
    space = ng.VectorH1(mesh, order=2)
    u, v = space.TnT()
    strain = lambda w: ng.Sym(ng.Grad(w))
    a, f = ng.BilinearForm(space), ng.LinearForm(space)
    a += (2 * mu * ng.InnerProduct(strain(u), strain(v)) + lam * ng.Trace(strain(u)) * ng.Trace(strain(v))) * ng.dx
    for region, moves, force in pins:
        on = ng.CF(1)
        for margin in _margins((ng.x, ng.y, ng.z), region):
            on = on * ng.IfPos(margin, 1, 0)
        if force:
            area = ng.Integrate(on, mesh, ng.BND)
            if area < 1e-6:
                raise ValueError(f"the region {region!r} holds no part of the surface")
            f += ng.CF(tuple(c / area for c in force)) * v * on * ng.ds
        for axis, to in moves.items():
            a += PENALTY * E * u[axis] * v[axis] * on * ng.ds
            f += PENALTY * E * to * v[axis] * on * ng.ds
    w = ng.GridFunction(space)
    with ng.TaskManager():
        a.Assemble()
        f.Assemble()
        w.vec.data = a.mat.Inverse(space.FreeDofs(), inverse="sparsecholesky") * f.vec
    return w, 2 * mu * ng.Sym(ng.Grad(w)) + lam * ng.Trace(ng.Sym(ng.Grad(w))) * ng.Id(3)


def _fields(shape, size, curve, pins, E, nu, away):
    """(the surface vertices, their stress tensors, displacements, and whether each is farther than
    `away` from the regions and the sharp places) of the body solved on a mesh of this size."""
    mesh = _mesh(shape, size, curve)
    w, sigma = _solve(mesh, pins, E, nu)
    nodal = ng.GridFunction(ng.H1(mesh, order=1, dim=12))
    nodal.Set(ng.CF((*(sigma[i, j] for i in range(3) for j in range(3)), *w)))
    points = np.array([v.point for v in mesh.vertices])
    triangles = np.array([[v.nr for v in e.vertices] for e in mesh.Elements(ng.BND)])
    tets = np.array([[v.nr for v in e.vertices] for e in mesh.Elements(ng.VOL)])
    centres = points[triangles].mean(1).T
    held = np.zeros(len(triangles), bool)
    for region, *_ in pins:
        held |= np.min(_margins(centres, region), 0) >= 0
    sharp = singular_points(points, tets, points[triangles[held]], away)
    on = np.unique(triangles)
    field = nodal.vec.FV().NumPy().reshape(-1, 12)[on]
    far = cKDTree(sharp).query(points[on])[0] >= away if len(sharp) else np.ones(len(on), bool)
    return points[on], field[:, :9].reshape(-1, 3, 3), field[:, 9:], far


def _top(values, points, mask):
    """(the largest value where the mask holds, its place) or None."""
    if not mask.any():
        return None
    n = np.flatnonzero(mask)[values[mask].argmax()]
    return float(values[n]), points[n].round(2).tolist()


def _quantities(sigma, u, E, nu, across):
    """name -> (unit, values over the vertices): the first principal stress and strain, the stress
    along `across`, the displacement."""
    eps = ((1 + nu) * sigma - nu * np.trace(sigma, axis1=1, axis2=2)[:, None, None] * np.eye(3)) / E
    out = {"first principal stress": ("MPa", np.linalg.eigvalsh(sigma)[:, -1]),
           "first principal strain": ("%", 100 * np.linalg.eigvalsh(eps)[:, -1]),
           "largest displacement": ("mm", np.linalg.norm(u, axis=1))}
    if across:
        axis = "xyz".index(across.lower())
        out[f"stress along {across.upper()}"] = ("MPa", sigma[:, axis, axis])
    return out


def check(model, *args):
    parser = argparse.ArgumentParser("fem", add_help=False)
    parser.add_argument("body")
    for name in ("fix", "load", "force", "move", "to"):
        parser.add_argument(f"--{name}", action="append", default=[])
    parser.add_argument("--allowed", type=float)
    parser.add_argument("--strain", type=float)
    parser.add_argument("--across")
    parser.add_argument("--away", type=float, default=1.0)
    parser.add_argument("--mm", type=float)
    parser.add_argument("--E", type=float, default=2000.0)
    parser.add_argument("--nu", type=float, default=0.38)
    got = parser.parse_args(args)
    [name] = select(model.bodies, [got.body], "body")
    pins = _pinned(got)
    shape = probe.solid(model.bodies[name])
    low, high = np.reshape(model.bodies[name].bounds, (3, 2)).T
    got.mm = got.mm or max(3.0, np.linalg.norm(high - low) / 50)
    fields = [_fields(shape, got.mm / k, 4 * k, pins, got.E, got.nu, got.away) for k in (1, FINER)]
    runs = [{label: (unit, _top(v, points, np.ones(len(v), bool)), _top(v, points, far))
             for label, (unit, v) in _quantities(sigma, u, got.E, got.nu, got.across).items()}
            for points, sigma, u, far in fields]
    limits = {"first principal stress": got.allowed, "first principal strain": got.strain}
    problems = []
    for label, (unit, peak, away) in runs[1].items():
        coarse = runs[0][label]
        text = "peak {:.3g} at {} (coarse {:.3g})".format(*peak, coarse[1][0])
        main = (peak, coarse[1])  # what the change and the limit are read from
        if away and coarse[2] and "displacement" not in label:
            main = (away, coarse[2])
            text += "; {:g} mm away {:.3g} at {} (coarse {:.3g})".format(got.away, *away, coarse[2][0])
        change = abs(main[0][0] - main[1][0]) / max(abs(main[0][0]), 1e-9)
        print(f"{label}, {unit}: {text}; change {100 * change:.0f} %"
              + ("; not settled: give --mm smaller" if change > SETTLED else ""))
        if limits.get(label) is not None and main[0][0] > limits[label]:
            problems.append(f"{name}: {label} {main[0][0]:.3g} {unit} at {main[0][1]} is over {limits[label]:g}")
    return problems
