"""The adapter to NGSolve: the one file of the package that knows it.

`python -m agent3d.strength.ngsolve_adapter JOB` takes bodies, materials,
supports, joints and loads and writes to its stdout the stresses, the forces and
the displacements: netgen meshes the solids, NGSolve solves them with quadratic
tetrahedra, a rigid spot for every joint between bodies and a penalty contact
for every stop. The process is separate because a mesher may hang or take the
interpreter down, and because netgen must not be loaded before the CAD kernel
of the parent. It dies with its parent.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import ctypes
import multiprocessing
import os
import pickle
import resource
import shutil
import signal
import sys
from collections import namedtuple
from itertools import combinations

import manifold3d as mf
import netgen.occ as occ
import ngsolve as ng
import numpy as np
from ngsolve import CF, IfPos, InnerProduct, Sym, Grad, Trace, Variation, ds, dx, x, y, z
from scipy.spatial import cKDTree

from .core import out_of_memory
from .nominal import read, singular_points

G = 9806.65
"""the standard acceleration of gravity, mm/s2"""
STIFFNESS = 1e5
"""the penalty of a contact and of a rigid spot, N/mm3"""
SPRING = 1e-8
"""a volume spring that keeps the matrix regular and shows what is not held"""
HELD_SHARE = 1e-2
"""the share of the load on the spring above which a body is not held"""
OPPOSED = 0.5
"""faces touch whose normals are opposed within 60 degrees"""
OVERLAP_MM = 0.05
"""the overlap of two bodies that is refused: as drawn, or gained by bodies
that have no stop"""
MISSED_MM = 0.01
"""the overlap gained at a stop that shows a contact was missed: found ones
give 0.005 mm at most, missed ones 0.017 mm and more"""
MECHANISM_MM = 1000.0
"""a body on one line of hinges that moved farther than this was not held: a
small moment about the line, under what the spring check sees, turned it on"""
LINE_MM = 0.5
"""how far from one line hinges may lie and still turn the body about it"""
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
MEMORY_SHARE = 0.8
"""the share of the free memory that the calculations take together; the rest is
for the system"""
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
    """The calculation gives no answer; the reason says why. by_chance: on an
    idle machine with more memory the same question might be answered."""

    def __init__(self, reason, by_chance=False, at=None):
        super().__init__(reason)
        self.by_chance, self.at = by_chance, at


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
                raise ValueError(
                    f"the {job['spots'][key][3]} holds no face: its point must lie on "
                    f"the surface, and a spot under {SLIVER_MM} mm in radius is too small")
            point = occ.Vertex(occ.Pnt(*map(float, job["spots"][key][1][0])))
            reach = {n: solid.faces[n].Distance(point) for n in faces}
            spots[key] = Spot(name, {f"f{b}_{n}" for n in faces},
                              {f"f{b}_{n}": reach[n] for n in faces})
        solids += solid.solids
    return occ.OCCGeometry(occ.Compound(solids)), spots


def _die_with_parent(sig):
    ctypes.CDLL(None).prctl(1, sig)  # PR_SET_PDEATHSIG


def _sizes(mesh, at):
    """The local size of every tetrahedron at the four mapped points of each,
    positive where it is not turned inside out."""
    jacobians = np.array(ng.specialcf.JacobianMatrix(3)(at)).reshape(mesh.ne, -1, 3, 3)
    size = np.linalg.det(jacobians)
    return size * np.sign(np.median(size))  # netgen orients them one way


def _mesh_to(path, geo, size, settings):
    """In a child: mesh and curve; pickle (the mesh, None, whether its edges are
    straight) or (None, why not, False)."""
    _die_with_parent(signal.SIGKILL)
    settings = dict(settings)
    if "minh" in settings:
        settings["minh"] *= size
    quiet = os.open(os.devnull, os.O_WRONLY)  # netgen reports failures at length
    kept = os.dup(1), os.dup(2)
    os.dup2(quiet, 1), os.dup2(quiet, 2)
    try:
        mesh, why, straight = ng.Mesh(geo.GenerateMesh(maxh=size, **settings)), None, False
        mesh.Curve(2)
        inside = mesh.MapToAllElements(ng.IntegrationRule(ng.TET, 4), ng.VOL)
        if _sizes(mesh, inside).min() <= 0:  # the curving turned one inside out
            mesh.Curve(1)
            straight = True
    except Exception as error:  # netgen has no narrower class
        mesh, why, straight = None, f"the mesher failed ({str(error).strip()[:80]})", False
    os.dup2(kept[0], 1), os.dup2(kept[1], 2)
    if mesh:
        volume = sum(solid.mass for solid in geo.shape.solids)
        area = sum(face.mass for face in geo.shape.faces)
        if abs(ng.Integrate(CF(1), mesh) - volume) > 0.02 * volume:
            mesh, why = None, "the mesh lost the volume of the body"
        elif mesh.ne > max(ENOUGH, CROWDED * (volume / size ** 3 + area / size ** 2)):
            mesh, why = None, f"{mesh.ne} tetrahedra are too many"
    with open(path, "wb") as file:
        pickle.dump((mesh, why, straight), file)


def meshed(geo, job, path):
    """(the mesh, the number of the setting that gave it, whether a setting ran
    out of time or memory, whether its edges are straight)."""
    failed, chance = [], False
    for n, settings in enumerate(MESH_SETTINGS):
        say(f"meshing {', '.join(job['bodies'])} at {job['size']} mm, setting {n + 1}")
        child = multiprocessing.get_context("fork").Process(
            target=_mesh_to, args=(path, geo, job["size"], settings))
        child.start()
        child.join(MESH_SECONDS)
        if child.is_alive():
            child.kill()
            child.join()
            chance, why = True, f"no mesh in {MESH_SECONDS} s"
        elif child.exitcode < 0:
            chance = chance or child.exitcode == -signal.SIGKILL  # the system's out-of-memory kill
            why = f"the mesher crashed, signal {-child.exitcode}"
        elif child.exitcode:
            raise RuntimeError(f"the meshing process ended with code {child.exitcode}")
        else:
            with open(path, "rb") as file:
                mesh, why, straight = pickle.load(file)
            if mesh:
                return mesh, n, chance, straight
            chance = chance or "bad_alloc" in why
        failed.append(f"setting {n + 1}: {why}")
    raise Unsettled(f"no mesh of {', '.join(job['bodies'])}: {'; '.join(failed)}; "
                    "simplify the small details of the solid or give another --mesh-mm",
                    chance)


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


def _deepest(mesh, one, other, U=None):
    """(depth, part) of the deepest common part of two bodies: its volume over
    half of its surface."""
    common = _manifold(mesh, one, U) ^ _manifold(mesh, other, U)
    return max(((2 * part.volume() / part.surface_area(), part)
                for part in common.decompose() if part.surface_area() > 0),
               key=lambda found: found[0], default=(0.0, None))


def overlap_mm(mesh, one, other, U=None):
    return _deepest(mesh, one, other, U)[0]


def _near(mesh, names, centre, U):
    """Where, as drawn, the surface node of a body is that is nearest this point
    once the body is deformed."""
    drawn, moved = (a.reshape(-1, 3) for a in _surface(mesh, names, U))
    return drawn[np.argmin(np.linalg.norm(drawn + moved - centre, axis=1))]


def missed_place(mesh, one, other, U):
    """Where two bodies pass through each other: the point between their faces
    there as drawn, how far apart they are drawn, and the extent of the deepest
    common part."""
    low, high = np.reshape(_deepest(mesh, one, other, U)[1].bounding_box(), (2, 3))
    first, second = (_near(mesh, names, (low + high) / 2, U) for names in (one, other))
    return (first + second) / 2, np.linalg.norm(first - second), high - low


# --- the system --------------------------------------------------------------

class Model:
    """The mesh, the unknowns and the energy of one job."""

    def __init__(self, job, mesh, spots):
        self.job, self.mesh = job, mesh
        self.loads = [(job["loads"][key[1]][key[2]], spot)
                      for key, spot in spots.items() if key[0] == "load"]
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
        trial = self.fes.TrialFunction()
        self.u, self.q = (trial[0], trial[1:]) if self.rigid else (trial, [])
        self.a = ng.BilinearForm(self.fes, symmetric=True)
        self.terms, self.pairs, self.normals, self.kept = {}, {}, {}, []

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
        u = self.u
        mu, lam = (self.mesh.MaterialCF({f"m{b}": self.constants(name)[i]
                                         for b, name in enumerate(self.names)})
                   for i in (0, 1))
        strain = Sym(Grad(u))
        self.a += Variation((mu * InnerProduct(strain, strain) + lam / 2 * Trace(strain) ** 2
                             + SPRING / 2 * u * u) * dx)
        for load, spot in self.loads:
            self.a += Variation(-self.traction(load, spot.faces) * u * ds(_any(spot.faces)))
        for i, n in enumerate(self.rigid):
            q = self.q[6 * i:6 * i + 6]
            moved = CF((q[0], q[1], q[2])) + ng.Cross(CF((q[3], q[4], q[5])),
                                                      P - self.point(n))
            d = u - moved
            faces = self.spots["a", n].faces | self.spots["b", n].faces
            self.terms[n] = Variation((STIFFNESS / 2 * d * d).Compile() * ds(_any(faces)))
        self.inertial, self.free = 0.0, None
        if self.job["inertia"]:
            self.add_inertia(self.job["inertia"])
        for n, joint in enumerate(self.job["joints"]):
            if joint.kind == "hinge":
                self.terms[n] = self.hinge(n)
            if joint.kind != "stop":
                continue
            if joint.b is None:
                self.normals[n] = self.outward(n)
                g = u * CF(tuple(self.normals[n])) - (joint.gap_mm or 0.0)
                self.terms[n] = Variation(IfPos(g, STIFFNESS / 2 * g * g, 0)
                                          * ds(_any(self.spots["stop", n].faces)))
            else:
                self.pairs[n] = self.ordered(joint)
        for n in [*self.terms, *self.pairs]:
            self.bind(n, self.a)

    def hinge(self, n):
        """The energy of a hinge: the displacement along the radius from the
        axis and along the axis is held on its faces, the turn about it is free."""
        joint = self.job["joints"][n]
        axis = np.array(joint.axis, float)
        along = CF(tuple(axis / np.linalg.norm(axis)))
        d = P - self.point(n)
        radial = d - (d * along) * along
        away = radial / (ng.Norm(radial) + 1e-9)  # nothing is held on the axis itself
        u = self.u
        return Variation(STIFFNESS / 2 * ((u * away) ** 2 + (u * along) ** 2)
                         * ds(_any(self.spots["hinge", n].faces)))

    def moving(self):
        """(region, density) of every body that carries mass; a mass is spread over
        the volume of its body."""
        parts = []
        for b, name in enumerate(self.names):
            if not self.job["bodies"][name]["fixed"]:
                where = self.mesh.Materials(f"m{b}")
                volume = ng.Integrate(CF(1), self.mesh, definedon=where)
                parts.append((where, self.job["bodies"][name]["mass_t"] / volume))
        return parts

    def add_inertia(self, load):
        """The body force of every body: its density times the acceleration of
        the field there, a0 + angular x (x - about). self.inertial is the largest
        force, N."""
        a0 = np.array(load.accel_g or (0, 0, 0), float) * G
        if load.free:
            alpha, about = self.free_motion(a0)
            self.free = dict(angular_rad_s2=_round(alpha), about=_round(about))
        else:
            alpha, about = (np.array(value or (0, 0, 0), float)
                            for value in (load.angular_rad_s2, load.about))
        field = CF(tuple(a0)) + ng.Cross(CF(tuple(alpha)), P - CF(tuple(about)))
        for where, rho in self.moving():
            self.a += Variation(-rho * field * self.u * dx(definedon=where))
            self.inertial += ng.Integrate(rho * ng.Norm(field), self.mesh, definedon=where)

    def free_motion(self, a0):
        """(alpha, the centre of mass): the angular acceleration about the centre
        of mass c at which the push of the supports carries no moment. It balances
        the force m a0 of the field and the forces F of the loads of the case, and acts
        through the centroid p of the faces of the supports:
        I alpha = (p - c) x (m a0 + sum F) - sum (x - c) x F - sum M, I the inertia
        tensor about c, a force F at the centre x of its spot, M its moment."""
        parts = self.moving()
        total = lambda cf, where=None, **how: ng.Integrate(
            cf, self.mesh, definedon=where, **how)
        mass = sum(rho * total(CF(1), where) for where, rho in parts)
        centre = sum(rho * np.array(total(P, where)) for where, rho in parts) / mass
        r = P - CF(tuple(centre))
        inertia = np.array([[sum(rho * total((r * r if i == j else 0) - r[i] * r[j], where)
                                 for where, rho in parts) for j in range(3)]
                            for i in range(3)])
        faces = set().union(*(spot.faces for key, spot in self.spots.items()
                              if key[0] == "clamp"))
        if not faces:
            raise Unsettled("a free body needs a support or a rigid joint to the ground: "
                            "the push of the floor that decides the moment")
        floor = self.region(faces)
        push = np.array(total(P, floor, order=3)) / total(CF(1), floor, order=3)
        loads = [load for own in self.job["loads"].values() for load in own]
        forces = [np.array(load.force_n, float) for load in loads]
        moment = sum((np.cross(np.array(load.at[0], float) - centre, force)
                      + np.array(load.moment_n_mm or (0, 0, 0), float)
                      for load, force in zip(loads, forces)), np.zeros(3))
        pushed = np.cross(push - centre, mass * a0 + sum(forces, np.zeros(3)))
        return np.linalg.solve(inertia, pushed - moment), centre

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

    def traction(self, load, faces):
        """The force spread the way a rigid body would spread it: the tractions
        add up to the force, their moments about the point to the declared one."""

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
        return mean

    def ordered(self, joint):
        """The two bodies of a contact, the smaller facing surface first."""
        one, other = joint.a, joint.b
        drawn = self.overlap(one, other)
        if drawn > OVERLAP_MM:
            raise Unsettled(f"the bodies {one!r} and {other!r} overlap by {drawn:.2f} mm "
                            "as drawn: a stop needs bodies that only touch or stand apart")
        first, second = (ng.Integrate(CF(1), self.mesh,
                                      definedon=self.region(self.faces[name]))
                         for name in (one, other))
        return (other, one) if second < first else (one, other)

    def overlap(self, one, other, U=None):
        return overlap_mm(self.mesh, self.faces[one], self.faces[other], U)

    def penalty(self):
        """The energy of a contact; it holds only where the faces really meet."""
        u, n = self.u, ng.specialcf.normal(3)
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



class Solved:
    """What a solved model says: whether it can be believed, the forces of the
    joints and the stresses and displacements of the bodies."""

    def __init__(self, model):
        self.model, self.job, self.mesh = model, model.job, model.mesh
        self.gf, self.U, self.V = model.gf, model.U, model.V
        self.carried = []  # the vertices that carry a contact

    def material(self, name):
        return self.mesh.Materials(f"m{self.model.names.index(name)}")

    def total_load(self):
        """The forces of the loads, and their moments as forces on a 10 mm arm."""
        return self.model.inertial + sum(
            np.linalg.norm(load.force_n) + np.linalg.norm(load.moment_n_mm or 0) / 10
            for own in self.job["loads"].values() for load in own)

    def check(self):
        """Every body is held, and no body passed through another."""
        total = self.total_load()
        loose = [name for name in self.model.names
                 if ng.Integrate(SPRING * ng.Norm(self.U), self.mesh,
                                 definedon=self.material(name))
                 > HELD_SHARE * total > 0]
        turns = self.turns()
        loose += [name for name in turns if name not in loose and self.moved(name) > MECHANISM_MM]
        turning = [name for name in loose if name in turns]
        if loose:
            raise Unsettled(f"the load on the body {', '.join(map(repr, loose))} is not "
                            "held: the joints and the stops, which bear in compression "
                            "only, cannot balance it"
                            + (f"; {', '.join(map(repr, turning))} is held only by hinges on "
                               "one line and turns about it: hold it with a support, a stop "
                               "or a hinge off the line" if turning else ""))
        stops = {frozenset(pair) for pair in self.model.pairs.values()}
        for one, other in combinations(self.model.names, 2):
            stop = frozenset((one, other)) in stops
            drawn = self.model.overlap(one, other)
            depth = self.model.overlap(one, other, self.U)
            if depth <= drawn + (MISSED_MM if stop else OVERLAP_MM):
                continue
            centre, apart, size = missed_place(
                self.mesh, self.model.faces[one], self.model.faces[other], self.U)
            at = [round(float(v), 2) + 0.0 for v in centre]
            raise Unsettled(
                f"the bodies {one!r} and {other!r} pass through each other by "
                f"{depth - drawn:.3f} mm after the solve, at {' '.join(map(str, at))} "
                f"as drawn (the faces there are {apart:.2f} mm apart as drawn; the common "
                f"part is {' x '.join(f'{v:.2f}' for v in size)} mm), "
                + (f"so a contact was missed: faces that meet at more than 60 degrees, "
                   f"or slide over {LATERAL_MM} mm along each other onto an edge, are "
                   "not found" if stop
                   else "and no stop between them is declared") + self.hinged(), at=at)

    def hinged(self):
        """What to add to a pass-through when bodies hang on hinges: they turn, and
        a contact is looked for on the drawn bodies, so only small motions are followed."""
        names = sorted({j.a for j in self.job["joints"] if j.kind == "hinge"})
        if not names:
            return ""
        moved = ", ".join(f"{name!r} {self.moved(name):.1f} mm" for name in names)
        return (f"; the bodies on hinges moved up to: {moved}. The contact search follows "
                "only small motions: after a large turn about a hinge a contact is missed, "
                "so give the bodies a stop that holds them or a hinge off that line")

    def free(self):
        """The bodies with no rigid path to the ground: they may slide."""
        held = {None, *(name for name, part in self.job["bodies"].items() if part["fixed"])}
        rigid = [{joint.a, joint.b} for joint in self.job["joints"] if joint.kind != "stop"]
        while found := set().union(*(ends for ends in rigid if ends & held)) - held:
            held |= found
        return [name for name in self.model.names if name not in held]

    def turns(self):
        """body -> the axis it can turn about: a group of rigidly joined bodies
        held to the ground by hinges on one line only. A group that also has a
        support, a rigid joint to the ground or a stop to a body outside is left
        to the solve."""
        joints, groups = self.job["joints"], {name: {name} for name in self.model.names}
        for joint in joints:
            if joint.kind == "rigid" and joint.b in groups:
                merged = groups[joint.a] | groups[joint.b]
                groups.update(dict.fromkeys(merged, merged))
        found = {}
        for group in map(set, {frozenset(g) for g in groups.values()}):
            held = [j for j in joints if {j.a, j.b} & group
                    and not ({j.a, j.b} <= group and j.kind != "hinge")]
            if held and all(j.kind == "hinge" for j in held) and _one_line(held):
                way = np.array(held[0].axis, float) / np.linalg.norm(held[0].axis)
                found.update({name: [round(float(v), 3) + 0.0 for v in way] for name in group})
        return found

    def resultant(self, residual, name):
        """(force, moment about the origin) of a residual on one body."""
        found = []
        for mode in _rigid():
            vector = ng.GridFunction(self.V)
            vector.Set(mode, definedon=self.material(name))
            found.append(InnerProduct(residual, vector.vec))
        return np.array(found[:3]), np.array(found[3:])

    def reactions(self):
        """joint index -> what it does to its body a, as a residual on the
        unknowns of the displacement: of a clamp the internal forces on the
        dofs it holds, of another joint the gradient of its energy, turned."""
        r = self.gf.vec.CreateVector()
        found, counted = {}, ng.BitArray(self.V.ndof)
        counted.Clear()
        for n in range(len(self.job["joints"])):
            part = r.Range(0, self.V.ndof).CreateVector()
            if ("clamp", n) in self.model.spots:
                self.model.a.Apply(self.gf.vec, r)
                faces = self.model.spots["clamp", n].faces
                mine = self.V.GetDofs(self.model.region(faces)) & ~counted
                counted |= mine
                part.data = ng.Projector(mine, True) * r.Range(0, self.V.ndof)
            else:
                form = ng.BilinearForm(self.model.fes)
                self.model.bind(n, form)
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
        """body -> {joint index: (force, moment, bears, outward normal, point)}."""
        found = {name: {} for name in self.model.names}
        for n, part in self.reactions().items():
            joint = self.job["joints"][n]
            force, moment = self.resultant(part, joint.a)
            if n not in self.model.pairs:
                moment = moment - np.cross(joint.at[0], force)
            bears, normal, centre = True, self.model.normals.get(n), None
            if joint.kind == "stop":
                bears = np.linalg.norm(force) > BEARS * self.total_load()
                if not bears:
                    force, moment = np.zeros(3), np.zeros(3)
                    self.within_reach(joint)
            if n in self.model.pairs and bears:
                centre = self.pressure_centre(part, joint.a, force)
                moment = moment - np.cross(centre, force)
                nodes = np.abs(part.FV().NumPy()).reshape(3, -1).max(axis=0)
                self.carried.extend(np.flatnonzero(nodes[:self.mesh.nv]
                                                   > BEARS * nodes.max()))
                normal = -force / np.linalg.norm(force)
            for end, sign in ((joint.a, 1), (joint.b, -1)):
                if end in found:
                    found[end][n] = (sign * force, sign * moment, bears,
                                     None if normal is None else sign * normal, centre)
        return found

    def within_reach(self, joint):
        """A stop between bodies that does not bear must have been seen."""
        if joint.b and max(self.moved(joint.a), self.moved(joint.b)) > REACH_MM:
            raise Unsettled(
                f"the stop of {joint.a!r} and {joint.b!r} does not bear, but a body "
                f"moves over {REACH_MM:g} mm, farther than a contact is looked for")

    def surface(self, name):
        """The vertices of the boundary triangles of a body."""
        rule = ng.IntegrationRule([(1, 0), (0, 1), (0, 0)], [0] * 3)
        return self.mesh.MapToAllElements(rule, self.mesh.Boundaries(_any(self.model.faces[name])))

    def moved(self, name):
        """The largest displacement of a body, mm."""
        moved = np.array(self.U(self.surface(name))).reshape(-1, 3)
        return float(np.linalg.norm(moved, axis=1).max())

    def stress(self, name):
        """The stress of a body: (of the tetrahedra, which jumps between them;
        the continuous field, its L2 projection on linear tetrahedra). No other
        body enters the average."""
        mu, lam = self.model.constants(name)
        strain = Sym(Grad(self.U))
        sigma = lam * Trace(strain) * ng.Id(3) + 2 * mu * strain
        mine = self.material(name)
        space = ng.MatrixValued(ng.H1(self.mesh, order=1, definedon=mine), symmetric=True)
        u, v = space.TnT()
        mass = ng.BilinearForm(InnerProduct(u, v) * dx(definedon=mine)).Assemble()
        right = ng.LinearForm(InnerProduct(sigma, v) * dx(definedon=mine, bonus_intorder=2))
        field = ng.GridFunction(space)
        inverse = mass.mat.Inverse(space.FreeDofs(), "sparsecholesky")
        field.vec.data = inverse * right.Assemble().vec
        return sigma, field

    def surface_field(self, name, field):
        """The surface of a body to draw its answer on: xyz of the vertices,
        outward triangles tri, the largest principal stress mpa and the
        displacement mm at the vertices."""
        at = self.surface(name)
        points = np.array(P(at)).reshape(-1, 3)
        _, first, tri = np.unique(np.round(points, 4), axis=0,
                                  return_index=True, return_inverse=True)
        xyz, tri = points[first], tri.reshape(-1, 3)
        a, b, c = (xyz[tri[:, i]] - xyz[0] for i in range(3))
        if np.einsum("ij,ij->", a, np.cross(b, c)) < 0:  # turned inside out
            tri = tri[:, ::-1]
        moved = np.linalg.norm(np.array(self.U(at)).reshape(-1, 3), axis=1)
        return dict(xyz=xyz.astype(np.float32), tri=tri.astype(np.int32),
                    mpa=_largest(field, at)[first].astype(np.float32),
                    mm=moved[first].astype(np.float32))

    def singular(self, name):
        """The singular places of a body: its held and loaded faces, where its
        contacts carry, and its re-entrant edges."""
        b = self.model.names.index(name)
        points = np.array([v.point for v in self.mesh.vertices])
        tets = np.array([[v.nr for v in el.vertices]
                         for el in self.mesh.Elements(ng.VOL) if el.mat == f"m{b}"])
        held = set().union(*(spot.faces
                             for spot in [*self.model.spots.values(), *(spot for _, spot in self.model.loads)]
                             if spot.body == name))
        triangles = []
        for el in self.mesh.Elements(ng.BND):
            vertices = [v.nr for v in el.vertices]
            if el.mat.startswith(f"f{b}_") and (el.mat in held
                                                or np.isin(vertices, self.carried).any()):
                triangles.append(points[vertices])
        return singular_points(points, tets, np.array(triangles).reshape(-1, 3, 3),
                               self.job["margin"])

    def fields(self, name):
        """The stress of a body, the largest principal one: the nominal, the
        largest away from the singular places; the largest beside them; the
        peak of both; the displacement.

        The field is read at the vertices of the surface. Away from the singular
        places the unaveraged stress inside the tetrahedra is read too, and the
        larger of the two is the nominal: a small body has few elements, and the
        average reads it low.
        """
        singular, margin = self.singular(name), self.job["margin"]
        sigma, field = self.stress(name)
        inside = self.mesh.MapToAllElements(ng.IntegrationRule(ng.TET, 4),
                                            self.material(name))
        at, within = self.surface(name), np.array(P(inside)).reshape(-1, 3)
        where = np.array(P(at)).reshape(-1, 3)
        stress, raw = _largest(field, at), _largest(sigma, inside)
        smooth, beside = read(stress, where, singular, margin)
        nominal = _max(smooth, read(raw, within, singular, margin)[0])
        peak = _max(nominal, beside)
        place = np.concatenate([where, within])[np.argmax(np.concatenate([stress, raw]) == peak)]
        away = (cKDTree(singular).query(within)[0] >= margin).mean() if len(singular) else 1.0
        return dict(max_principal_mpa=peak,
                    at=[round(float(value), 2) + 0.0 for value in place],
                    nominal_mpa=nominal, beside_mpa=beside, smooth_share=float(away),
                    nominal_margin_mm=float(margin), displacement_mm=self.moved(name),
                    **({"field": self.surface_field(name, field)} if self.job["keep"] else {}))


def _largest(stress, at):
    """The largest principal stress of a tensor function at mapped points."""
    return np.linalg.eigvalsh(np.array(stress(at)).reshape(-1, 3, 3))[:, -1]


def _max(*values):
    """The largest of the values that are there, or None."""
    return max((value for value in values if value is not None), default=None)


def available():
    """The memory that can be taken without swapping, bytes."""
    with open("/proc/meminfo") as file:
        return next(int(line.split()[1]) * 1024 for line in file
                    if line.startswith("MemAvailable"))


def _cap(workers):
    """Let this process take no more than its share of the free memory: beyond
    it an allocation fails, instead of the machine swapping or killing others."""
    with open("/proc/self/statm") as file:
        taken = int(file.read().split()[0]) * resource.getpagesize()
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = taken + int(MEMORY_SHARE * available() / workers)
    if soft != resource.RLIM_INFINITY:  # a limit set from outside stays
        cap = min(cap, soft)
    resource.setrlimit(resource.RLIMIT_AS, (cap, hard))


def _one_line(hinges):
    """Do the hinges turn about one line? Each one's axis, followed over the
    span of the hinges (100 mm at least), stays within LINE_MM of the first."""
    first = hinges[0]
    way = np.array(first.axis, float) / np.linalg.norm(first.axis)
    points = [np.array(j.at[0], float) for j in hinges]
    span = max(100.0, *(np.linalg.norm(p - points[0]) for p in points))

    def off(point):
        d = point - points[0]
        return np.linalg.norm(d - (d @ way) * way)

    return all(off(p) < LINE_MM and off(p + span * np.array(j.axis, float)
                                        / np.linalg.norm(j.axis)) < LINE_MM
               for p, j in zip(points, hinges))


def _round(vector):
    return [float(f"{value:.6g}") + 0.0 for value in vector]


def _any(faces):
    return "|".join(sorted(faces))


def _rigid():
    """The six rigid motions."""
    axes = [CF(tuple(row)) for row in np.eye(3).tolist()]
    return axes + [ng.Cross(axis, P) for axis in axes]


def calculate(job, folder, out):
    """The stresses, forces and displacements; the folder of the job is
    removed once the mesh is read. The size of the mesh goes to out before the
    solve, so the parent can say it if the process dies."""
    geo, spots = geometry(job)
    mesh, setting, chance, straight = meshed(geo, job, os.path.join(folder, "mesh"))
    shutil.rmtree(folder)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)  # nothing is left to remove
    size = f"{mesh.ne} tetrahedra at {job['size']:g} mm"
    pickle.dump(size, out)
    out.flush()
    model = Model(job, mesh, spots)
    try:
        with ng.TaskManager():  # the threads are there before the cap is measured
            _cap(job["workers"])
            model.build()
            model.solve()
            solved = Solved(model)
            solved.check()
            joints = solved.joints()
            results = {name: dict(solved.fields(name), joints=joints[name])
                       for name, part in job["bodies"].items()
                       if not part["fixed"] and not part.get("block")}  # a block is not judged
            return dict(results=results, free=solved.free(), turns=solved.turns(), setting=setting,
                        straight=straight, by_chance=chance, free_motion=model.free)
    except Exception as error:  # NGSolve says it in more than one class
        if not lacks_memory(error):
            raise
        raise Unsettled(out_of_memory(size), True) from None


def lacks_memory(error):
    """Is this how the libraries say that memory ran out?"""
    return isinstance(error, MemoryError) or any(word in str(error)
                                                 for word in ("allocate", "bad_alloc"))


def main(job_path):
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # what the libraries print is not the answer
    folder = os.path.dirname(job_path)

    def orphaned(*_):
        shutil.rmtree(folder, ignore_errors=True)
        os._exit(1)

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, orphaned)
    _die_with_parent(signal.SIGTERM)
    with open(job_path, "rb") as file:
        job = pickle.load(file)
    if os.getppid() != job["parent"]:
        orphaned()
    ng.ngsglobals.msg_level = 0
    ng.SetNumThreads(job["threads"])
    try:
        answer = calculate(job, folder, out)
    except Unsettled as why:
        answer = dict(unknown=str(why), by_chance=why.by_chance, at=why.at)
    except ValueError as why:
        answer = dict(refused=str(why))
    except Exception as error:  # the bodies were not even imprinted or meshed
        if not lacks_memory(error):
            raise
        answer = dict(unknown=out_of_memory("the bodies"), by_chance=True, at=None)
    pickle.dump(answer, out)


if __name__ == "__main__":
    main(*sys.argv[1:])
