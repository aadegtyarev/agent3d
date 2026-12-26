"""A linear-elastic stress of one body under one load.

The calculation is the standard one: tetrahedra from gmsh, quadratic
elements, the elasticity operator, a force spread over the faces of its spot
and the body held at the faces of its support. What comes out is the largest
principal tensile stress, because that is how a brittle printed part fails;
next to the peak the field is read again away from the singular points: the
nominal, with the margin it keeps.

Nothing here knows a project: the body, the material and the load arrive from
the scene.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import tempfile

import gmsh
import numpy as np
import pyamg
from scipy.sparse.linalg import cg, splu
from skfem import (Basis, ElementTetP2, ElementVector, FacetBasis, LinearForm, MeshTet,
                   asm)
from skfem.helpers import sym_grad
from skfem.models.elasticity import lame_parameters, linear_elasticity

from .nominal import nominal

MESH_MM = 2.0
"""the default size of a tetrahedron, mm"""

THREADS = 16
"""the threads of the assembly"""

SOLVER_DOF_LIMIT = 100_000
"""the free dofs below which the linear system is solved directly"""

MANY_COLUMNS = 12
FACTOR_DOF_LIMIT = 150_000
"""above this many columns one factorisation beats an iteration per column, up
to the free dofs whose factorisation fits in about 8 GB of memory"""


def mesh(shape=None, box=None, size_mm=MESH_MM):
    """The tetrahedra of a body: from its solid, or from its box.

    A solid is exported to STEP and read back by gmsh; a box is meshed
    directly. The result is the points and the tetrahedra.
    """
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads1D", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads2D", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads3D", THREADS)
        if shape is not None:
            from build123d import export_step  # the strength of a box needs no [cad]
            with tempfile.TemporaryDirectory() as folder:
                step = f"{folder}/body.step"
                export_step(shape, step)
                gmsh.model.occ.importShapes(step)
        else:
            gmsh.model.occ.addBox(*box)
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", size_mm)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size_mm * 0.3)
        gmsh.model.mesh.generate(3)
        tags, points, _ = gmsh.model.mesh.getNodes()
        _, connectivity = gmsh.model.mesh.get_elements_by_type(4)
    finally:
        gmsh.finalize()
    order = {int(tag): index for index, tag in enumerate(tags)}
    tets = np.array([[order[tag] for tag in tet] for tet in
                     np.array(connectivity).reshape(-1, 4)], dtype=np.int64)
    return np.array(points).reshape(-1, 3), tets


def peak(result, margin_mm):
    """The largest principal tensile stress of a field, MPa, and where it is.

    The peak grows with the mesh. Next to it the nominal: the same field read
    at least the margin away from every singular point.
    """
    index = int(np.argmax(result["stress"]))
    return {"max_principal_mpa": float(result["stress"][index]),
            "at": [round(float(value), 2) for value in result["at"][index]],
            "nominal_mpa": nominal(result, margin_mm),
            "nominal_margin_mm": float(margin_mm)}


def _discretised(points, tets):
    """The mesh and its quadratic elements."""
    mesh = MeshTet(points.T, tets.T)
    return mesh, Basis(mesh, ElementVector(ElementTetP2()))


def _stiffness(basis, youngs, poisson):
    form = linear_elasticity(*lame_parameters(youngs, poisson))
    form.nthreads = THREADS
    return asm(form, basis)


def _principal(basis, solution, youngs, poisson):
    """The largest principal stress of a displacement, and where it is read."""
    lame, shear = lame_parameters(youngs, poisson)
    strain = np.array(sym_grad(basis.interpolate(solution)))
    trace = np.trace(strain, axis1=0, axis2=1)
    tensor = lame * trace[None, ...] * np.eye(3)[:, :, None, None] + 2 * shear * strain
    principal = np.linalg.eigvalsh(np.moveaxis(tensor, (0, 1), (-2, -1)))[..., -1]
    at = np.reshape(np.transpose(np.array(basis.global_coordinates()), (1, 2, 0)), (-1, 3))
    return {"stress": principal.reshape(-1), "at": at}


def _solve(stiffness, forces, modes):
    """The held system solved for every column of forces, with the name of the
    solver that did it.

    One factorisation or one preconditioner serves all columns. Directly below
    the limit of the free dofs, and for many columns up to a larger one; else
    by conjugate gradients with a multigrid preconditioner, and directly after
    all if an iteration does not converge.
    """
    size, columns = stiffness.shape[0], forces.shape[1]
    if size >= SOLVER_DOF_LIMIT and (columns <= MANY_COLUMNS or size >= FACTOR_DOF_LIMIT):
        preconditioner = pyamg.smoothed_aggregation_solver(
            stiffness, B=modes).aspreconditioner()
        solutions = []
        for force in forces.T:
            solution, info = cg(stiffness, force, M=preconditioner,
                                rtol=1e-6, atol=0.0, maxiter=3000)
            if info:
                break
            solutions.append(solution)
        else:
            return np.column_stack(solutions), "cg+amg"
    factor = splu(stiffness.tocsc(), permc_spec="MMD_AT_PLUS_A",  # it is symmetric
                  options={"SymmetricMode": True})
    return factor.solve(forces), "direct"


def _rigid_modes(basis, centre=(0.0, 0.0, 0.0)):
    """The six rigid-body modes of the body, one per column, the rotations
    about the centre: the near-nullspace of the elasticity operator for the
    multigrid preconditioner, and the motion of a body nothing clamps.

    The dofs of the P2 vector element are interleaved, a dof is 3*node +
    component over the nodal and the edge dofs alike, so the modes are
    written through the maps of the dofs and no contiguous blocks of the
    components are assumed.
    """
    points = basis.doflocs - np.asarray(centre, dtype=float)[:, None]
    modes = np.zeros((points.shape[1], 6))
    for dofs in (basis.nodal_dofs, basis.edge_dofs):
        x, y, z = points[:, dofs[0]]
        modes[dofs[0], 0] = 1.0
        modes[dofs[1], 1] = 1.0
        modes[dofs[2], 2] = 1.0
        modes[dofs[1], 3] = -z
        modes[dofs[2], 3] = y
        modes[dofs[0], 4] = z
        modes[dofs[2], 4] = -x
        modes[dofs[0], 5] = -y
        modes[dofs[1], 5] = x
    return modes


def _faces(mesh, centre, radius):
    """The boundary faces whose midpoint lies within the radius of the point."""
    point = np.asarray(centre, dtype=float)
    return mesh.facets_satisfying(
        lambda x: np.linalg.norm(x - point[:, None], axis=0) <= radius,
        boundaries_only=True)


def _held(mesh, at, what):
    """The faces of the spot of a support or a joint."""
    centre, radius = at
    faces = _faces(mesh, centre, radius)
    if not len(faces):
        raise ValueError(f"the {what} at {list(centre)} within {radius} mm "
                         "holds no face of the mesh")
    return faces


def _window_faces(mesh, window):
    """The boundary faces whose midpoint lies inside the cylindrical band of
    the window: between the two radii about its axis, and along the axis
    between the two distances from its centre."""
    axis = np.asarray(window["axis"], dtype=float)
    axis /= np.linalg.norm(axis)
    centre = np.asarray(window["centre"], dtype=float)
    r0, r1 = (float(value) for value in window["r_mm"])
    s0, s1 = (float(value) for value in window["along_mm"])

    def band(x):
        d = x - centre[:, None]
        s = axis @ d
        rho = np.linalg.norm(d - s[None, :] * axis[:, None], axis=0)
        return (rho >= r0) & (rho <= r1) & (s >= s0) & (s <= s1)

    return mesh.facets_satisfying(band, boundaries_only=True)


def _loaded_faces(mesh, load, whose=""):
    """The faces that carry a load: of its window, else of its spot."""
    facets = (_faces(mesh, *load.at) if load.window is None
              else _window_faces(mesh, load.window))
    if not len(facets):
        where = "spot" if load.window is None else "window"
        raise ValueError(f"the {where} of the load holds no face of the mesh{whose}")
    return facets


def _traction(mesh, basis, load, facets=None):
    """The force of a load spread over its faces the way a rigid body would
    spread it: the tractions add up to the force, and their moments about the
    point of the spot to the declared moment, zero without one. facets
    replaces the faces of the load: a stop knows which faces touch.
    """
    point = np.asarray(load.at[0], dtype=float)
    force = np.asarray(load.force_n, dtype=float)
    torque = (np.zeros(3) if load.moment_n_mm is None
              else np.asarray(load.moment_n_mm, dtype=float))
    fb = FacetBasis(mesh, basis.elem,
                    facets=_loaded_faces(mesh, load) if facets is None else facets)
    points = np.array(fb.global_coordinates())
    areas = fb.dx
    total = areas.sum()
    middle = (points * areas).sum(axis=(1, 2)) / total
    offset = points - middle[:, None, None]
    inertia = (np.einsum("knq,nq->", offset * offset, areas) * np.eye(3)
               - np.einsum("inq,jnq,nq->ij", offset, offset, areas))
    omega = np.linalg.solve(inertia, torque - np.cross(middle - point, force))
    traction = force[:, None, None] / total + np.cross(omega, offset, axis=0)

    @LinearForm
    def form(v, w):
        return sum(traction[k] * v[k] for k in range(3))

    return asm(form, fb)
