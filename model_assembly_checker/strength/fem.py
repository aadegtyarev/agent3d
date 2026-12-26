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
import numpy as np

from .nominal import NOMINAL_MM, NOMINAL_REGION, WINDOW_REGION, nominal, singular_points

MESH_MM = 2.0
"""the default size of a tetrahedron, mm"""

THREADS = 16
"""the threads of the assembly"""

SOLVER_DOF_LIMIT = 100_000
"""the free dofs below which the linear system is solved directly"""


def mesh(shape=None, box=None, size_mm=MESH_MM):
    """The tetrahedra of a body: from its solid, or from its box.

    A solid is exported to STEP and read back by gmsh; a box is meshed
    directly. The result is the points and the tetrahedra.
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads1D", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads2D", THREADS)
        gmsh.option.setNumber("Mesh.MaxNumThreads3D", THREADS)
        if shape is not None:
            from build123d import export_step
            import tempfile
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


def field(points, tets, *, youngs, poisson, load, fixed, margin_mm=NOMINAL_MM,
          moment_n_mm=None, window=None):
    """The largest principal tensile stress at every point of the body, MPa.

    The load is (the point of the spot, its radius, the vector of the force);
    the optional moment_n_mm is the vector of the moment about the point of the
    spot, N·mm; the optional window names the faces that carry the load
    instead of the faces of the spot (the dict of the scene's Load.window).
    The support is one region (the point, its radius) or a sequence of them.
    The faces whose midpoint lies within a radius are held, and the force is
    spread over the faces of its spot, or of its window, the way a rigid body
    would spread it: the tractions add up to the force, and their moments
    about the point of the spot add up to the declared moment.

    The singular points of the linear solution are returned too, as points:
    the held boundary, the spot of the load and a re-entrant edge or corner
    of the body, where the stress has no finite limit. The result also names
    the solver of the linear system: "direct", or "cg+amg", the conjugate
    gradients with an algebraic multigrid preconditioner.
    """
    from skfem import Basis, ElementTetP2, ElementVector, MeshTet, asm, condense
    from skfem.helpers import sym_grad
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    mesh = MeshTet(points.T, tets.T)
    basis = Basis(mesh, ElementVector(ElementTetP2()))
    lame, shear = lame_parameters(youngs, poisson)
    form = linear_elasticity(lame, shear)
    form.nthreads = THREADS
    stiffness = asm(form, basis)

    supports = []
    for centre, radius in _regions(fixed):
        supports.append(_faces(mesh, centre, radius))
        if not len(supports[-1]):
            raise ValueError(f"the support at {list(centre)} within {radius} mm "
                             "holds no face of the mesh")
    held = np.unique(np.concatenate(supports))
    dofs = basis.get_dofs(facets=held).all()
    force = _traction(mesh, basis, load, moment_n_mm=moment_n_mm, window=window)
    solution, solver = _solve(condense(stiffness, force, x=basis.zeros(),
                                       D=dofs), basis)

    strain = np.array(sym_grad(basis.interpolate(solution)))
    trace = np.trace(strain, axis1=0, axis2=1)
    tensor = lame * trace[None, ...] * np.eye(3)[:, :, None, None] + 2 * shear * strain
    principal = np.linalg.eigvalsh(np.moveaxis(tensor, (0, 1), (-2, -1)))[..., -1]
    at = np.reshape(np.transpose(np.array(basis.global_coordinates()), (1, 2, 0)), (-1, 3))
    loaded = (_faces(mesh, load[0], load[1]) if window is None
              else _window_faces(mesh, window))
    return {"stress": principal.reshape(-1), "at": at,
            "singular": singular_points(mesh, (held, loaded), margin_mm),
            "solver": solver}


def stress(points, tets, *, youngs, poisson, load, fixed, margin_mm=NOMINAL_MM,
           moment_n_mm=None, window=None):
    """The largest principal tensile stress in the body, MPa, and where it is.

    The peak of the field: it grows with the mesh, so the step of the mesh
    belongs with the answer. Next to it the nominal: the same field read only
    over the region at least the margin away from every singular point; the
    answer names the margin and the region, and the note of the answer tells
    where the nominal can be compared with another calculation.
    """
    result = field(points, tets, youngs=youngs, poisson=poisson, load=load,
                   fixed=fixed, margin_mm=margin_mm, moment_n_mm=moment_n_mm,
                   window=window)
    index = int(np.argmax(result["stress"]))
    return {"max_principal_mpa": float(result["stress"][index]),
            "at": [round(float(value), 2) for value in result["at"][index]],
            "nominal_mpa": nominal(result, margin_mm),
            "nominal_margin_mm": float(margin_mm),
            "nominal_region": WINDOW_REGION if window is not None
                              else NOMINAL_REGION,
            "solver": result["solver"]}


def _solve(condensed, basis):
    """The condensed system solved, with the name of the solver that did it.

    The condensed system is already reduced to the free dofs. The direct
    solve below the limit of the free dofs; above it conjugate gradients
    with an algebraic multigrid preconditioner, unless pyamg is missing or
    the iteration does not converge: then the direct solve is the fallback.
    """
    stiffness, force, x, free = condensed
    from skfem import solve
    if len(free) >= SOLVER_DOF_LIMIT:
        try:
            import pyamg
            from scipy.sparse.linalg import cg
            preconditioner = pyamg.smoothed_aggregation_solver(
                stiffness, B=_rigid_modes(basis)[free]).aspreconditioner()
            solution, info = cg(stiffness, force, M=preconditioner,
                                rtol=1e-6, atol=0.0, maxiter=3000)
            if info == 0:
                x = x.copy()
                x[free] = solution
                return x, "cg+amg"
        except ImportError:
            pass
    return solve(stiffness, force, x, free), "direct"


def _rigid_modes(basis):
    """The six rigid-body modes of the body, one per column: the near-
    nullspace of the elasticity operator for the multigrid preconditioner.

    The dofs of the P2 vector element are interleaved, a dof is 3*node +
    component over the nodal and the edge dofs alike, so the modes are
    written through the maps of the dofs and no contiguous blocks of the
    components are assumed.
    """
    points = basis.doflocs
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


def _regions(fixed):
    """The held regions: one (point, radius) or a sequence of them."""
    if len(fixed[0]) == 3:
        return (fixed,)
    return tuple(fixed)


def _faces(mesh, centre, radius):
    """The boundary faces whose midpoint lies within the radius of the point."""
    point = np.asarray(centre, dtype=float)
    return mesh.facets_satisfying(
        lambda x: np.linalg.norm(x - point[:, None], axis=0) <= radius,
        boundaries_only=True)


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


def _traction(mesh, basis, load, moment_n_mm=None, window=None):
    """The force of a load, spread over the faces of its spot, or over the
    faces of its window when one is named.

    The spread is the one of a rigid body: the tractions add up to the force,
    and their moments about the point of the spot add up to the declared
    moment, zero without one, so the load carries exactly the force and the
    moment the scene declared and nothing else.
    """
    from skfem import FacetBasis, LinearForm, asm

    centre, radius, vector = load
    point = np.asarray(centre, dtype=float)
    force = np.asarray(vector, dtype=float)
    torque = (np.zeros(3) if moment_n_mm is None
              else np.asarray(moment_n_mm, dtype=float))
    facets = (_faces(mesh, centre, radius) if window is None
              else _window_faces(mesh, window))
    if not len(facets):
        raise ValueError("the spot of the load holds no face of the mesh"
                         if window is None else
                         "the window of the load holds no face of the mesh")
    fb = FacetBasis(mesh, basis.elem, facets=facets)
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
