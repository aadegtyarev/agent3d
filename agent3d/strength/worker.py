"""The calculation of one group of bodies, in a process of its own.

`python -m agent3d.strength.worker JOB OUT`: netgen meshes the solids, NGSolve
solves them with quadratic tetrahedra, a rigid spot for every joint between
bodies and a penalty contact for every stop. The process is separate because a
mesher may hang or take the interpreter down, and because netgen must not be
loaded before the CAD kernel of the parent.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing
import pickle
import sys
from collections import namedtuple

import manifold3d as mf
import netgen.occ as occ
import ngsolve as ng
import numpy as np
from ngsolve import CF, IfPos, InnerProduct, Sym, Grad, Trace, Variation, ds, dx, x, y, z
from scipy.linalg import eigh
from scipy.spatial import cKDTree

from .nominal import nominal, singular_points

STIFFNESS = 1e5
"""the penalty of a contact and of a rigid spot, N/mm3"""
SPRING = 1e-8
"""a volume spring that keeps the matrix regular and shows what is not held"""
HELD_SHARE = 1e-2
"""the share of the load on the spring above which a body is not held"""
OPPOSED = 0.5
"""faces touch whose normals are opposed within 60 degrees"""
OVERLAP_MM = 0.05
"""the overlap of two bodies, as drawn or as deformed, that is refused"""
SLIVER_MM = 0.1
"""a strip of a spot narrower than this is left out"""
LATERAL_MM = 0.5
"""how far beside its partner a point may lie and still touch it"""
REACH_MM = 5.0
"""how far ahead a partner is looked for; a wider gap never closes"""
SAME_WAY = np.cos(np.radians(20))
"""the cosine within which two normals are one direction"""
BEARS = 1e-3
"""the share of the load below which a stop does not bear"""
ITERATIONS = 60
MESH_SECONDS = 90
CROWDED, ENOUGH = 50, 60_000
"""a mesh with more than CROWDED times the tetrahedra that its volume and surface
ask for at the size, and more than ENOUGH, is refined on a detail beyond what
memory holds"""
MESH_SETTINGS = ({}, {"curvaturesafety": 0.2}, {"curvaturesafety": 0.2, "minh": 0.3})
"""tried in turn: small fillets explode by default, coarse settings fail on a
thread; minh is a share of the size"""
P = CF((x, y, z))


class Unsettled(Exception):
    """The calculation gives no answer; the reason says why."""


Spot = namedtuple("Spot", "body faces reach")
"""the faces of one body that a joint or a load acts on; reach: face -> its
distance from the point"""


def say(text):
    print(f"strength: {text}", file=sys.stderr, flush=True)


# --- geometry and mesh -------------------------------------------------------

def _solid(source):
    """The solids of a body from its BREP file, or from the bounds of its box."""
    if isinstance(source, str):
        return occ.OCCGeometry(source).shape.solids
    x0, x1, y0, y1, z0, z1 = source
    return occ.Box(occ.Pnt(x0, y0, z0), occ.Pnt(x1, y1, z1)).solids


def _region(at, window):
    """The solid that cuts a spot out of the faces: a ball, or the band of a window."""
    if window is None:
        return occ.Sphere(occ.Pnt(*map(float, at[0])), float(at[1]))
    axis = np.asarray(window["axis"], float)
    axis /= np.linalg.norm(axis)
    r0, r1 = window["r_mm"]
    s0, s1 = window["along_mm"]
    foot = occ.Pnt(*(np.asarray(window["centre"], float) + s0 * axis))
    band = occ.Cylinder(foot, occ.Dir(*axis), r=r1, h=s1 - s0)
    return band - occ.Cylinder(foot, occ.Dir(*axis), r=r0, h=s1 - s0) if r0 else band


def _imprinted(solids, regions):
    """(the body with the outlines of the regions on its faces,
    key of a region -> the indices of the faces inside it)."""
    body = occ.Compound(list(solids))
    pieces = [piece for region in regions.values()
              for face in body.faces for piece in (face * region).faces
              if not _sliver(piece)]
    if pieces:
        body = occ.Compound(list(occ.Glue([body, *pieces]).solids))
    inside = {key: [n for n, face in enumerate(body.faces)
                    if sum(part.mass for part in (face * region).faces) > 0.5 * face.mass]
              for key, region in regions.items()}
    return body, inside


def _sliver(face):
    """A strip too narrow to mesh, where a region barely reaches round an edge."""
    return 2 * face.mass < SLIVER_MM * sum(edge.mass for edge in face.edges)


def geometry(job):
    """(the netgen geometry, key -> Spot); face "f<body>_<n>", material "m<body>"."""
    solids, spots = [], {}
    for b, (name, part) in enumerate(job["bodies"].items()):
        regions = {key: _region(at, window)
                   for key, (body, at, window, _) in job["spots"].items() if body == name}
        solid, inside = _imprinted(_solid(part["source"]), regions)
        for n, face in enumerate(solid.faces):
            face.name = f"f{b}_{n}"
        for one in solid.solids:
            one.mat(f"m{b}")
        for key, faces in inside.items():
            if not faces:
                raise ValueError(f"the {job['spots'][key][3]} holds no face")
            point = occ.Vertex(occ.Pnt(*map(float, job["spots"][key][1][0])))
            reach = {n: solid.faces[n].Distance(point) for n in faces}
            spots[key] = Spot(name, {f"f{b}_{n}" for n in faces},
                              {f"f{b}_{n}": reach[n] for n in faces})
        solids += solid.solids
    return occ.OCCGeometry(occ.Compound(solids)), spots


def _mesh_to(path, geo, size, settings):
    """In a child: mesh, curve, check the volume and the count, pickle."""
    settings = dict(settings)
    if "minh" in settings:
        settings["minh"] *= size
    mesh = ng.Mesh(geo.GenerateMesh(maxh=size, **settings))
    mesh.Curve(2)
    volume = sum(solid.mass for solid in geo.shape.solids)
    if abs(ng.Integrate(CF(1), mesh) - volume) > 0.02 * volume:
        sys.exit("strength: the mesh lost the volume of the body")
    area = sum(face.mass for face in geo.shape.faces)
    if mesh.ne > max(ENOUGH, CROWDED * (volume / size ** 3 + area / size ** 2)):
        sys.exit(f"strength: {mesh.ne} tetrahedra are too many")
    with open(path, "wb") as file:
        pickle.dump(mesh, file)


def meshed(geo, job, path):
    """(the mesh, the number of the setting that gave it)."""
    for n, settings in enumerate(MESH_SETTINGS):
        say(f"meshing {', '.join(job['bodies'])} at {job['size']} mm, setting {n + 1}")
        child = multiprocessing.get_context("fork").Process(
            target=_mesh_to, args=(path, geo, job["size"], settings))
        child.start()
        child.join(MESH_SECONDS)
        if child.is_alive():
            child.kill()
            child.join()
        elif child.exitcode == 0:
            with open(path, "rb") as file:
                return pickle.load(file), n
    raise Unsettled(f"no mesh of {', '.join(job['bodies'])} in {len(MESH_SETTINGS)} "
                    f"settings of {MESH_SECONDS} s: simplify the small details of the "
                    "solid or give another --mesh-mm")


# --- the surfaces ------------------------------------------------------------

def _surface(mesh, names, U=None):
    """The boundary faces of these names as six-node triangles: (points, their
    displacement or zeros)."""
    nodes = [(1, 0), (0, 1), (0, 0), (.5, .5), (0, .5), (.5, 0)]
    points = mesh.MapToAllElements(ng.IntegrationRule(nodes, [0] * 6),
                                   mesh.Boundaries("|".join(names)))
    at = np.array(P(points)).reshape(-1, 6, 3)
    return at, np.zeros_like(at) if U is None else np.array(U(points)).reshape(-1, 6, 3)


def _manifold(mesh, names, U=None):
    at, moved = _surface(mesh, names, U)
    key, first, inverse = np.unique(np.round(at.reshape(-1, 3), 6), axis=0,
                                    return_index=True, return_inverse=True)
    t = inverse.reshape(-1, 6)
    triangles = np.concatenate([t[:, [0, 3, 5]], t[:, [3, 1, 4]],
                                t[:, [5, 4, 2]], t[:, [3, 4, 5]]])
    points = (at + moved).reshape(-1, 3)[first]
    for order in (triangles, triangles[:, ::-1]):
        body = mf.Manifold(mf.Mesh64(vert_properties=points,
                                     tri_verts=order.astype(np.uint64)))
        if body.status() == mf.Error.NoError and body.volume() > 0:
            return body
    raise Unsettled("the overlap of the bodies cannot be checked: a surface is not closed")


def overlap_mm(mesh, one, other, U=None):
    """The depth of the deepest common part of two bodies: its volume over half
    of its surface."""
    common = _manifold(mesh, one, U) ^ _manifold(mesh, other, U)
    return max((2 * part.volume() / part.surface_area() for part in common.decompose()
                if part.surface_area() > 0), default=0.0)


def _facing_area(mesh, one, other, size):
    """The area of the faces of one body that have the other ahead of them."""
    def triangles(names):
        at = _surface(mesh, names)[0]
        normal = np.cross(at[:, 1] - at[:, 0], at[:, 2] - at[:, 0])
        length = np.linalg.norm(normal, axis=1)
        return at[:, :3].mean(axis=1), normal / length[:, None], length / 2

    (at, normal, area), (to, against, _) = triangles(one), triangles(other)
    pick = cKDTree(to).query(at, k=min(16, len(to)), distance_upper_bound=REACH_MM)[1]
    pick = pick.reshape(len(at), -1)
    found, pick = pick < len(to), np.minimum(pick, len(to) - 1)
    d = to[pick] - at[:, None]
    ahead = np.einsum("ijk,ik->ij", d, normal)
    beside = np.linalg.norm(d - ahead[..., None] * normal[:, None], axis=2)
    opposed = np.einsum("ijk,ik->ij", against[pick], normal) < -OPPOSED
    return area[(found & opposed & (ahead > -OVERLAP_MM) & (beside < size)).any(axis=1)].sum()


# --- the system --------------------------------------------------------------

class Model:
    """The mesh, the unknowns and the energy of one job."""

    def __init__(self, job, mesh, spots):
        self.job, self.mesh = job, mesh
        self.loads = [spot for key, spot in spots.items() if key[0] == "load"]
        self.spots = spots = {key: spot for key, spot in spots.items() if key[0] != "load"}
        self.names = list(job["bodies"])
        self.faces = {name: sorted({f for f in mesh.GetBoundaries()
                                    if f.startswith(f"f{b}_")})
                      for b, name in enumerate(self.names)}
        self.rigid = [n for n, joint in enumerate(job["joints"])
                      if joint.kind != "stop" and joint.b is not None]
        self.clamps = {key: spot.faces for key, spot in spots.items()
                       if key[0] == "clamp"}
        for name, part in job["bodies"].items():
            if part["fixed"]:
                self.clamps["clamp", name] = set(self.faces[name])
        self._share_faces()
        self.V = ng.VectorH1(mesh, order=2, dirichlet=_any(set().union(*self.clamps.values())))
        self.fes = self.V
        for n in self.rigid:
            where = mesh.Boundaries(_any(spots["a", n].faces | spots["b", n].faces))
            for _ in range(6):
                self.fes = self.fes * ng.NumberSpace(mesh, definedon=where)
        self.gf = ng.GridFunction(self.fes)
        self.U = self.gf.components[0] if self.rigid else self.gf
        self.a = ng.BilinearForm(self.fes, symmetric=True)
        self.terms, self.pairs, self.kept = {}, {}, []

    def _share_faces(self):
        """A face that two rigid joints reach, as on the two sides of a thin
        layer, goes to the nearer point. A joint without a face of its own, or
        one that reaches a support, is refused."""
        keys = [key for key in self.spots if key[0] != "stop"]
        for i, one in enumerate(keys):
            for other in keys[i + 1:]:
                first, second = self.spots[one], self.spots[other]
                shared = first.faces & second.faces
                if not shared or one[0] == other[0] == "clamp":
                    continue
                nearer = {f for f in shared if first.reach[f] < second.reach[f] - 0.01}
                farther = {f for f in shared if first.reach[f] > second.reach[f] + 0.01}
                first = first._replace(faces=first.faces - farther)
                second = second._replace(faces=second.faces - nearer)
                both = shared - nearer - farther
                if ("clamp" in (one[0], other[0]) or first.faces <= both
                        or second.faces <= both):
                    raise Unsettled(
                        f"the {self.job['spots'][one][3]} and the "
                        f"{self.job['spots'][other][3]} hold the same area of the body "
                        f"{first.body!r}: make them smaller or move them apart")
                self.spots[one], self.spots[other] = first, second

    def constants(self, name):
        """(mu, lambda) of the material of a body."""
        youngs, poisson = self.job["bodies"][name]["elasticity"]
        return (youngs / 2 / (1 + poisson),
                youngs * poisson / (1 + poisson) / (1 - 2 * poisson))

    def region(self, faces):
        return self.mesh.Boundaries(_any(faces))

    def build(self):
        """The energy of the elastic bodies, the loads, the joints and the stops."""
        trial = self.fes.TrialFunction()
        u = trial[0] if self.rigid else trial
        mu, lam = (self.mesh.MaterialCF({f"m{b}": self.constants(name)[i]
                                         for b, name in enumerate(self.names)})
                   for i in (0, 1))
        strain = Sym(Grad(u))
        self.a += Variation((mu * InnerProduct(strain, strain) + lam / 2 * Trace(strain) ** 2
                             + SPRING / 2 * u * u) * dx)
        for name, faces, _ in self.loads:
            self.a += Variation(-self.traction(name, faces) * u * ds(_any(faces)))
        for i, n in enumerate(self.rigid):
            q = trial[1 + 6 * i:7 + 6 * i]
            moved = CF((q[0], q[1], q[2])) + ng.Cross(CF((q[3], q[4], q[5])),
                                                      P - self.point(n))
            d = u - moved
            faces = self.spots["a", n].faces | self.spots["b", n].faces
            self.terms[n] = Variation((STIFFNESS / 2 * d * d).Compile() * ds(_any(faces)))
        for n, joint in enumerate(self.job["joints"]):
            if joint.kind != "stop":
                continue
            if joint.b is None:
                g = u * self.outward(n) - (joint.gap_mm or 0.0)
                self.terms[n] = Variation(IfPos(g, STIFFNESS / 2 * g * g, 0)
                                          * ds(_any(self.spots["stop", n].faces)))
            else:
                self.pairs[n] = self.ordered(joint)
        for n in [*self.terms, *self.pairs]:
            self.bind(n, self.a)

    def bind(self, n, form):
        """The energy of one joint into a form; the pairs of a contact are
        searched once, on the bodies as drawn."""
        if n in self.terms:
            form += self.terms[n]
            return
        found = ng.comp.ContactBoundary(*(self.region(self.faces[name])
                                          for name in self.pairs[n]))
        found.AddEnergy(self.penalty())
        found.Update(ng.GridFunction(self.V), form, intorder=4, maxdist=REACH_MM)
        self.kept.append(found)

    def point(self, n):
        return CF(tuple(map(float, self.job["joints"][n].at[0])))

    def traction(self, name, faces):
        """The force spread the way a rigid body would spread it: the tractions
        add up to the force, their moments about the point to the declared one."""
        load = self.job["loads"][name]

        def total(cf):
            return ng.Integrate(cf, self.mesh, definedon=self.region(faces), order=5)

        area = total(CF(1))
        middle = np.array(total(P)) / area
        d = P - CF(tuple(middle))
        inertia = np.array([total((d * d if i == j else 0) - d[i] * d[j])
                            for i in range(3) for j in range(3)]).reshape(3, 3)
        force = np.array(load.force_n, float)
        moment = np.array(load.moment_n_mm or (0, 0, 0), float)
        omega = np.linalg.solve(inertia, moment - np.cross(middle - load.at[0], force))
        return CF(tuple(force / area)) + ng.Cross(CF(tuple(omega)), d)

    def outward(self, n):
        """The one outward normal of the faces of a stop against the ground:
        that of the faces at its point; faces that look elsewhere are left out."""
        spot, normal = self.spots["stop", n], ng.specialcf.normal(3)

        def direction(face):
            total = np.array(ng.Integrate(normal, self.mesh, ng.BND,
                                          definedon=self.region({face})))
            return total / np.linalg.norm(total)

        closest = min(spot.reach.values()) + 0.01
        ahead = [direction(face) for face in sorted(spot.faces)
                 if spot.reach[face] < closest]
        mean = np.sum(ahead, axis=0) / np.linalg.norm(np.sum(ahead, axis=0))
        if any(one @ mean < SAME_WAY for one in ahead):
            raise Unsettled(f"the point {list(self.job['joints'][n].at[0])} of a stop "
                            "against the ground is on an edge: move it onto the face "
                            "that touches")
        kept = {face for face in spot.faces if direction(face) @ mean >= SAME_WAY}
        self.spots["stop", n] = spot._replace(faces=kept)
        return CF(tuple(mean))

    def ordered(self, joint):
        """The two bodies of a contact, the smaller facing surface first."""
        one, other = joint.a, joint.b
        drawn = overlap_mm(self.mesh, self.faces[one], self.faces[other])
        if drawn > OVERLAP_MM:
            raise Unsettled(f"the bodies {one!r} and {other!r} overlap by {drawn:.2f} mm "
                            "as drawn: a stop needs bodies that only touch or stand apart")
        first, second = (_facing_area(self.mesh, self.faces[i], self.faces[j],
                                      self.job["size"])
                         for i, j in ((one, other), (other, one)))
        return (other, one) if second < first else (one, other)

    def penalty(self):
        """The energy of a contact; it holds only where the faces really meet."""
        trial = self.fes.TrialFunction()
        u = trial[0] if self.rigid else trial
        n = ng.specialcf.normal(3)
        drawn = P - P.Other()
        g = (drawn + u - u.Other()) * n
        energy = IfPos(-(n * n.Other()) - OPPOSED, STIFFNESS / 2 * g * g, 0)
        energy = IfPos(OVERLAP_MM - drawn * n, energy, 0)
        beside = drawn * drawn - (drawn * n) * (drawn * n)
        energy = IfPos(LATERAL_MM ** 2 - beside, energy, 0)
        return IfPos(g + 1e-7, energy, 0)

    # --- solving --------------------------------------------------------------

    def solve(self):
        """Newton with a line search on the energy; a linear system takes one step."""
        linear = all(joint.kind != "stop" for joint in self.job["joints"])
        r, step, old = (self.gf.vec.CreateVector() for _ in range(3))
        say(f"solving {self.fes.ndof} unknowns, {self.mesh.ne} tetrahedra, "
            f"{len(self.pairs)} contact pairs")
        first = None
        for iteration in range(ITERATIONS):
            self.a.Apply(self.gf.vec, r)
            self.a.AssembleLinearization(self.gf.vec)
            inverse = self.a.mat.Inverse(self.fes.FreeDofs(), "sparsecholesky")
            step.data = inverse * r
            del inverse
            size = abs(InnerProduct(step, r)) ** 0.5
            first = size if first is None else first
            if not np.isfinite(size):
                break
            if size <= 1e-6 * first + 1e-12:
                return
            self.descend(step, old)
            if linear:
                return
        raise Unsettled(f"the calculation did not converge in {iteration + 1} iterations: "
                        "check that every body is held, or change --mesh-mm")

    def descend(self, step, old):
        energy, share = self.a.Energy(self.gf.vec), 1.0
        old.data = self.gf.vec
        while True:
            self.gf.vec.data = old - share * step
            lower = self.a.Energy(self.gf.vec) <= energy + 1e-10 * abs(energy) + 1e-12
            if lower or share < 1e-4:
                return
            share /= 2

    # --- checks ---------------------------------------------------------------

    def total_load(self):
        """The forces of the loads, and their moments as forces on a 10 mm arm."""
        return sum(np.linalg.norm(load.force_n)
                   + np.linalg.norm(load.moment_n_mm or 0) / 10
                   for load in self.job["loads"].values() if load)

    def check(self):
        """Every body is held, and no contact was missed."""
        total = self.total_load()
        loose = [name for b, name in enumerate(self.names)
                 if ng.Integrate(SPRING * ng.Norm(self.U), self.mesh,
                                 definedon=self.mesh.Materials(f"m{b}"))
                 > HELD_SHARE * total > 0]
        if loose:
            raise Unsettled(f"the load on the body {', '.join(map(repr, loose))} is not "
                            "held: the joints and the stops, which bear in compression "
                            "only, cannot balance it")
        for one, other in self.pairs.values():
            depth = overlap_mm(self.mesh, self.faces[one], self.faces[other], self.U)
            if depth > OVERLAP_MM:
                raise Unsettled(
                    f"the bodies {one!r} and {other!r} pass through each other by "
                    f"{depth:.2f} mm after the solve, so a contact was missed: faces that "
                    f"meet at more than 60 degrees, or slide over {LATERAL_MM} mm along "
                    "each other onto an edge, are not found")

    def free(self):
        """The bodies that something holds only by the spring: they may slide."""
        loose = [name for name in self.names
                 if not any(spot.body == name for key, spot in self.spots.items()
                            if key[0] == "clamp")
                 and not self.job["bodies"][name]["fixed"]]
        if not loose:
            return []
        modes = []
        for name in loose:
            for mode in _rigid(np.zeros(3)):
                vector = ng.GridFunction(self.fes)
                (vector.components[0] if self.rigid else vector).Set(
                    mode, definedon=self.mesh.Materials(f"m{self.names.index(name)}"))
                modes.append(vector.vec.FV().NumPy().copy())
        R = np.array(modes).T
        count = self.fes.ndof - self.V.ndof  # the motions of the rigid joints
        joints = np.zeros((self.fes.ndof, count))
        joints[self.V.ndof:] = np.eye(count)
        R = np.hstack([R, joints])
        self.a.AssembleLinearization(self.gf.vec)
        v, w = self.gf.vec.CreateVector(), self.gf.vec.CreateVector()
        held, spring = np.zeros((R.shape[1],) * 2), np.zeros((R.shape[1],) * 2)
        mass = ng.BilinearForm(self.fes)
        u, t = self.fes.TnT()
        mass += SPRING * (u[0] * t[0] if self.rigid else u * t) * dx
        mass.Assemble()
        for matrix, out in ((self.a.mat, held), (mass.mat, spring)):
            for j, column in enumerate(R.T):
                v.FV().NumPy()[:] = column
                w.data = matrix * v
                out[:, j] = R.T @ w.FV().NumPy()
        spring[6 * len(loose):, 6 * len(loose):] += np.eye(joints.shape[1])
        values, vectors = eigh((held + held.T) / 2, (spring + spring.T) / 2)
        slack = vectors[:, values < 10]
        return [name for i, name in enumerate(loose)
                if np.linalg.norm(slack[6 * i:6 * i + 6]) > 1e-6 * np.linalg.norm(slack)]

    # --- what the answer says ----------------------------------------------------

    def resultant(self, residual, name):
        """(force, moment about the origin) of a residual on one body."""
        found = []
        for mode in _rigid((0, 0, 0)):
            vector = ng.GridFunction(self.V)
            vector.Set(mode, definedon=self.material(name))
            found.append(InnerProduct(residual, vector.vec))
        return np.array(found[:3]), np.array(found[3:])

    def material(self, name):
        return self.mesh.Materials(f"m{self.names.index(name)}")

    def reactions(self):
        """joint index -> what it does to its body a, as a residual on the
        unknowns of the displacement: of a clamp the internal forces on the
        dofs it holds, of another joint the gradient of its energy, turned."""
        r = self.gf.vec.CreateVector()
        found, counted = {}, ng.BitArray(self.V.ndof)
        counted.Clear()
        for n in range(len(self.job["joints"])):
            part = r.Range(0, self.V.ndof).CreateVector()
            if ("clamp", n) in self.spots:
                self.a.Apply(self.gf.vec, r)
                mine = self.V.GetDofs(self.region(self.spots["clamp", n].faces)) & ~counted
                counted |= mine
                part.data = ng.Projector(mine, True) * r.Range(0, self.V.ndof)
            else:
                form = ng.BilinearForm(self.fes)
                self.bind(n, form)
                form.Apply(self.gf.vec, r)
                part.data = -r.Range(0, self.V.ndof)
            found[n] = part
        return found

    def pressure_centre(self, part, name, force):
        """The point of the line along which a contact pushes."""
        size = np.linalg.norm(force)
        centre = []
        for axis in (x, y, z):
            vector = ng.GridFunction(self.V)
            vector.Set(axis * CF(tuple(force / size)), definedon=self.material(name))
            centre.append(InnerProduct(part, vector.vec) / size)
        return np.array(centre)

    def joints(self):
        """body -> {joint index: (force, moment, bears, outward normal, point)},
        and the vertices that carry a contact."""
        found, carried = {name: {} for name in self.names}, []
        for n, part in self.reactions().items():
            joint = self.job["joints"][n]
            force, moment = self.resultant(part, joint.a)
            if n not in self.pairs:
                moment = moment - np.cross(joint.at[0], force)
            bears, normal, centre = True, None, None
            if joint.kind == "stop":
                bears = np.linalg.norm(force) > BEARS * self.total_load()
                if not bears:
                    force, moment = np.zeros(3), np.zeros(3)
            if n in self.pairs and bears:
                centre = self.pressure_centre(part, joint.a, force)
                moment = moment - np.cross(centre, force)
                nodes = np.abs(part.FV().NumPy()).reshape(3, -1).max(axis=0)
                carried.extend(np.flatnonzero(nodes[:self.mesh.nv] > BEARS * nodes.max()))
                normal = -force / np.linalg.norm(force)
            elif joint.kind == "stop" and joint.b is None:
                normal = np.array(self.outward(n)(self.mesh(*self.mesh.vertices[0].point)))
            for end, sign in ((joint.a, 1), (joint.b, -1)):
                if end in found:
                    found[end][n] = (sign * force, sign * moment, bears,
                                     None if normal is None else sign * normal, centre)
        return found, np.array(carried, int)

    def fields(self, name, carried):
        """The largest principal stress of a body: the peak, and the nominal
        read away from the singular places."""
        b = self.names.index(name)
        mu, lam = self.constants(name)
        points = np.array([v.point for v in self.mesh.vertices])
        elements = [el for el in self.mesh.Elements(ng.VOL) if el.mat == f"m{b}"]
        tets = np.array([[v.nr for v in el.vertices] for el in elements])
        rule = ng.IntegrationRule(ng.TET, 4)
        at = self.mesh.MapToAllElements(rule, self.mesh.Materials(f"m{b}"))
        strain = np.array(Sym(Grad(self.U))(at)).reshape(-1, 3, 3)
        where = np.array(P(at)).reshape(-1, 3)
        stress = np.linalg.eigvalsh(
            lam * np.trace(strain, axis1=1, axis2=2)[:, None, None] * np.eye(3)
            + 2 * mu * strain)[:, -1]
        held = set().union(*(spot.faces for spot in [*self.spots.values(), *self.loads]
                             if spot.body == name))
        triangles = []
        for el in self.mesh.Elements(ng.BND):
            vertices = [v.nr for v in el.vertices]
            if el.mat.startswith(f"f{b}_") and (el.mat in held
                                                or np.isin(vertices, carried).any()):
                triangles.append(points[vertices])
        singular = singular_points(points, tets, np.array(triangles).reshape(-1, 3, 3),
                                   self.job["margin"])
        moved = np.array(self.U(self.mesh.MapToAllElements(
            ng.IntegrationRule([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], [0] * 4),
            self.mesh.Materials(f"m{b}")))).reshape(-1, 3)
        worst = int(np.argmax(stress))
        return dict(max_principal_mpa=float(stress[worst]),
                    at=[round(float(value), 2) + 0.0 for value in where[worst]],
                    nominal_mpa=nominal(stress, where, singular, self.job["margin"]),
                    nominal_margin_mm=float(self.job["margin"]),
                    displacement_mm=float(np.linalg.norm(moved, axis=1).max()),
                    solver="direct")


def _any(faces):
    return "|".join(sorted(faces))


def _rigid(centre):
    """The six rigid motions about a point."""
    arm = P - CF(tuple(map(float, centre)))
    axes = [CF(tuple(row)) for row in np.eye(3).tolist()]
    return axes + [ng.Cross(axis, arm) for axis in axes]


def calculate(job, path):
    geo, spots = geometry(job)
    mesh, setting = meshed(geo, job, path)
    model = Model(job, mesh, spots)
    with ng.TaskManager():
        model.build()
        model.solve()
        model.check()
        joints, carried = model.joints()
        results = {name: dict(model.fields(name, carried), joints=joints[name])
                   for name, part in job["bodies"].items() if not part["fixed"]}
        return dict(results=results, free=model.free(), setting=setting)


def main(job_path, out_path):
    with open(job_path, "rb") as file:
        job = pickle.load(file)
    ng.ngsglobals.msg_level = 0
    ng.SetNumThreads(job["threads"])
    try:
        out = calculate(job, f"{out_path}.mesh")
    except Unsettled as why:
        out = dict(unknown=str(why))
    except ValueError as why:
        out = dict(refused=str(why))
    with open(out_path, "wb") as file:
        pickle.dump(out, file)


if __name__ == "__main__":
    main(*sys.argv[1:])
