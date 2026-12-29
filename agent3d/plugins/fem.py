"""A linear-elastic finite-element run of one body, fixed and loaded on regions of its surface.

  agent3d run fem BODY --fix Y=6 --load "Z=42,Y>71" --force 0,-12,0 [--move "X<5" --to X=-1.4]
                       [--allowed 20] [--strain 4] [--across Y] [--away 1] [--mm 3] [--E 2000 --nu 0.38]

A region is the points of the surface that meet all its conditions, comma-joined: AXIS=value
(within 0.01 mm), AXIS>value, AXIS<value (mm). --fix REGION: held in place. --load REGION
--force FX,FY,FZ: N, the total, spread evenly over the area of the region. --move REGION --to
X=-1.4: those components of the region's points are moved by that many mm, the rest are free;
for a push at a contact move a strip about 1 mm wide where it touches: a face moved whole cannot
turn and reads high (a clip: 3.2 % with the whole head, 2.9 with the ramp face, 2.5 with a strip).
Each of the three may repeat (--load and --force pair in order). The material is PETG
(E 2000 MPa, nu 0.38) unless --E (MPa) and --nu say otherwise. It solves quadratic tetrahedra of
size --mm (default 3, or 1/50 of the diagonal of a large body; fillets and curves are refined)
and again on a mesh 1.5 times finer, and prints both; a change over 10 % is "not settled: give
--mm smaller". A region moved is moved whole, so its face stays as it was turned.

It prints (MPa, %, mm, each with its place) the largest first principal stress, the largest
compression (also judged by --allowed, as the safe side), the largest first principal strain, the largest stress along --across (the normal stress along an axis, for
the layers of a printed part) and the largest displacement, each as the peak anywhere on the
surface and as the largest farther than --away mm (default 1) from the regions and from sharp
re-entrant edges (a fillet is not sharp). A problem is --allowed (stress, compression) or --strain (percent)
exceeded by the value away from them (a region too small to hold a mesh triangle, or the whole body, is refused): the peak alone grows at a sharp corner without bound.

It does not prove: contact, friction, a load that is not a surface traction, material that is not
linear (PETG over about 2 % strain), buckling of a thin part, the printed layers (the stress along them differs by the
direction: use --across), fatigue, creep, a peak at a sharp corner. A value on a gradient (1 mm
from a clamped edge) is read at the nearest vertex beyond --away: it moves with the mesh."""
import argparse
import os
import re
import tempfile

# build123d first: netgen and ngsolve loaded before the CAD kernel crash it (copy this order)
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
FORMS = "write a region as AXIS=value, AXIS>value or AXIS<value joined by commas (Z=42,Y>71), a --to like X=-1.4"


def _axis(name):
    if name.lower() not in ("x", "y", "z"):
        raise ValueError(f"axis {name!r}: x, y or z; {FORMS}")
    return "xyz".index(name.lower())


def _margins(point, region, corners=None):
    """One number per condition of the region, not negative where it holds; point: the three
    coordinates as arrays; corners (n, 3, 3): of the triangles, an "=" must hold at all three."""
    out = []
    for text in region.split(","):
        found = CONDITION.match(text)
        if not found:
            raise ValueError(f"condition {text!r} of the region {region!r}: {FORMS}")
        axis, op, value = found.groups()
        p, v = point[_axis(axis)], float(value)
        if op == "=" and corners is not None:  # a plane through a thin wall is not a band of its triangles
            out.append((TOL ** 2 - (corners[:, :, _axis(axis)] - v) ** 2).min(1))
        else:
            out.append(TOL ** 2 - (p - v) ** 2 if op == "=" else p - v + TOL if op == ">" else v + TOL - p)
    return out


def _move(text):
    """{axis: mm} of a --to such as X=-1.4 or X=-1,Y=2."""
    pairs = [part.partition("=") for part in text.split(",")]
    if not all(sign for _, sign, _ in pairs):
        raise ValueError(f"--to {text!r}: {FORMS}")
    return {_axis(axis): float(value) for axis, _, value in pairs}


def _pinned(got):
    """[(region, {axis: mm}, force)]: the fixed, the moved (the given components) and the loaded."""
    force = [tuple(float(v) for v in f.split(",")) for f in got.force]
    if len(got.to) != len(got.move) or len(force) != len(got.load):
        raise ValueError("give a --to for each --move and a --force for each --load")
    return ([(r, dict.fromkeys(range(3), 0.0), None) for r in got.fix]
            + [(r, _move(m), None) for r, m in zip(got.move, got.to)] + [(r, {}, f) for r, f in zip(got.load, force)])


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


def _surface(mesh, pins, size):
    """(the vertices, the boundary triangles as vertex numbers, their areas, the mask of the triangles
    of each region): a triangle is in a region when its centre is, so area, load and the filter of
    the places near the regions agree. A region with less than half a triangle is refused."""
    points = np.array([v.point for v in mesh.vertices])
    triangles = np.array([[v.nr for v in e.vertices] for e in mesh.Elements(ng.BND)])
    corners = points[triangles]
    areas = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2
    masks = [np.min(_margins(corners.mean(1).T, region, corners), 0) >= 0 for region, *_ in pins]
    for (region, _, force), mask in zip(pins, masks):
        if areas[mask].sum() < size ** 2 / 4:
            raise ValueError(f"the region {region!r} holds {areas[mask].sum():.2g} mm2 of the surface "
                             f"(a line or a point, or none): give a region with an area")
    for (_, _, force), mask in zip(pins, masks):
        if force and any((mask & other).any() for (_, moves, f), other in zip(pins, masks) if moves):
            raise ValueError("a load lies inside a fixed or moved region")
    return points, triangles, areas, masks


def _solve(mesh, pins, masks, areas, E, nu):
    """The displacement of the mesh: quadratic tetrahedra, a stiff penalty on the pinned regions."""
    mu, lam = E / (2 * (1 + nu)), E * nu / ((1 + nu) * (1 - 2 * nu))
    space = ng.VectorH1(mesh, order=2)
    u, v = space.TnT()
    strain = lambda w: ng.Sym(ng.Grad(w))
    a, f = ng.BilinearForm(space), ng.LinearForm(space)
    a += (2 * mu * ng.InnerProduct(strain(u), strain(v)) + lam * ng.Trace(strain(u)) * ng.Trace(strain(v))) * ng.dx
    for (region, moves, force), mask in zip(pins, masks):
        on = ng.GridFunction(ng.SurfaceL2(mesh, order=0))  # 1 on the triangles of the region
        on.vec.FV().NumPy()[:] = mask
        if force:
            f += ng.CF(tuple(c / areas[mask].sum() for c in force)) * v * on * ng.ds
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
    points, triangles, areas, masks = _surface(mesh, pins, size)
    w, sigma = _solve(mesh, pins, masks, areas, E, nu)
    nodal = ng.GridFunction(ng.H1(mesh, order=1, dim=12))
    nodal.Set(ng.CF((*(sigma[i, j] for i in range(3) for j in range(3)), *w)))
    held = np.any(masks, 0)
    if held.all():
        raise ValueError("the regions cover the whole body: nothing is left to read")
    near = np.zeros(len(points), bool)  # vertices of a triangle that is not in a region
    near[triangles[~held]] = True
    rim = held & near[triangles].any(1)  # only the rim of the regions is singular: its triangles are enough
    tets = np.array([[v.nr for v in e.vertices] for e in mesh.Elements(ng.VOL)])
    sharp = singular_points(points, tets, points[triangles[rim]], away)
    on = np.unique(triangles)
    field = nodal.vec.FV().NumPy().reshape(-1, 12)[on]
    far = cKDTree(sharp).query(points[on])[0] >= away if len(sharp) else np.ones(len(on), bool)
    far &= ~np.isin(on, triangles[held])  # inside a region is not away from it
    if np.linalg.norm(field[:, 9:], axis=1).max() > np.linalg.norm(np.ptp(points, axis=0)):
        raise ValueError("the body is not held: it moves farther than its own size; give a --fix")
    return points[on], field[:, :9].reshape(-1, 3, 3), field[:, 9:], far


def _top(values, points, mask):
    """(the largest value where the mask holds, its place) or None."""
    if not mask.any():
        return None
    n = np.flatnonzero(mask)[values[mask].argmax()]
    return float(values[n]), points[n].round(2).tolist()


def _quantities(sigma, u, E, nu, across):
    """name -> (unit, values over the vertices): the first principal stress and strain, the largest
    compression, the stress along `across`, the displacement."""
    eps = ((1 + nu) * sigma - nu * np.trace(sigma, axis1=1, axis2=2)[:, None, None] * np.eye(3)) / E
    principal = np.linalg.eigvalsh(sigma)
    out = {"first principal stress": ("MPa", principal[:, -1]),
           "largest compression": ("MPa", -principal[:, 0]),
           "first principal strain": ("%", 100 * np.linalg.eigvalsh(eps)[:, -1]),
           "largest displacement": ("mm", np.linalg.norm(u, axis=1))}
    if across:
        axis = _axis(across)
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
    if not any(moves for _, moves, _ in pins):
        raise ValueError("the body is not held: give a --fix (or a --move)")
    if got.across:
        _axis(got.across)
    shape = probe.solid(model.bodies[name])
    low, high = np.reshape(model.bodies[name].bounds, (3, 2)).T
    got.mm = got.mm or max(3.0, np.linalg.norm(high - low) / 50)
    fields = [_fields(shape, got.mm / k, 4 * k, pins, got.E, got.nu, got.away) for k in (1, FINER)]
    if not fields[1][3].any():
        raise ValueError(f"no part of the surface is farther than --away {got.away:g} mm from the "
                         f"regions and the sharp edges: the regions cover the body, or give a smaller --away")
    runs = [{label: (unit, _top(v, points, np.ones(len(v), bool)),
                     _top(v, points, far if "displacement" not in label else np.ones_like(far)))
             for label, (unit, v) in _quantities(sigma, u, got.E, got.nu, got.across).items()}
            for points, sigma, u, far in fields]
    limits = {"first principal stress": got.allowed, "largest compression": got.allowed,
              "first principal strain": got.strain}
    problems = []
    for label, (unit, peak, away) in runs[1].items():
        _, c_peak, c_away = runs[0][label]  # the value read is the one away from the regions, never the peak
        text = f"peak {peak[0]:.3g} at {peak[1]} (coarse {c_peak[0]:.3g})"
        if "displacement" not in label:
            text += f"; {got.away:g} mm away {away[0]:.3g} at {away[1]} (coarse " + \
                    (f"{c_away[0]:.3g})" if c_away else "none)")
        change = abs(away[0] - c_away[0]) / max(abs(away[0]), 1e-9) if c_away else 1
        print(f"{label}, {unit}: {text}; change {100 * change:.0f} %"
              + ("; not settled: give --mm smaller" if change > SETTLED else ""))
        if limits.get(label) is not None and away[0] > limits[label]:
            problems.append(f"{name}: {label} {away[0]:.3g} {unit} at {away[1]} is over {limits[label]:g}")
    return problems
