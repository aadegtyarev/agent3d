"""Bodies computed together under one case of loading; one body is a group of one.

Every body is meshed and factorised alone. A rigid or support joint to another
body moves the nodes of its spot as one rigid patch: six motions replace their
dofs, and the joint resultant acts on them about its own point. Spots of a body
that share nodes make one patch: that is exact for three shared nodes off a
line, and is taken so for fewer. A joint to the ground clamps the faces of its
spot, and with them every patch that touches them. A stop spreads its normal force
over the faces that touch. The unknowns are the resultants in the joints
between bodies and in the stops: a resultant acts on the body a of its joint
and with the opposite sign on b. A body that nothing clamps to the ground is
pinned at six dofs and its rigid motion joins the small dense system, so the
one-sided stops are found without another finite element solve.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import dataclass

import numpy as np
from scipy.linalg import qr
from scipy.sparse import coo_matrix

from model_assembly_checker.scene import Load
from . import contact, fem
from .nominal import NOMINAL_MM, singular_points


@dataclass
class _Part:
    """One body, solved alone for every unknown of its joints and for its load."""
    mesh: object
    basis: object
    stiffness: object
    youngs: float
    poisson: float
    spots: dict     # joint index -> faces of its spot
    clamps: dict    # joint index -> dofs it holds to the ground
    tied: dict      # index of a joint whose patch is clamped -> that clamp
    patches: dict   # joint index -> the six reduced dofs of its patch
    loaded: object  # faces of the load
    expand: object  # reduced dofs -> dofs of the mesh
    rows: list      # the unknowns that act on this body
    outer: object   # forces on the mesh: one column per unknown, then the load
    columns: object  # the same on the reduced dofs, with the patch resultants
    moved: object   # the reduced displacement of each column
    modes: object   # rigid modes of a body nothing clamps, else None
    solver: str


def solve(meshes, joints, loads):
    """(body -> the peak and nominal of its stress, the solver, and per joint
    index (force, moment about the joint point, whether it bears, the outward
    normal of a stop's faces); the bodies free to slide). A force and a moment
    that are not determined are None.

    meshes: body -> (points, tets, youngs, poisson); joints: between these
    bodies and to the ground; loads: body -> Load or None.
    """
    shapes = {body: fem._discretised(*mesh[:2]) for body, mesh in meshes.items()}
    spots = {body: _spots(shapes[body][0], body, joints) for body in meshes}
    normals = _face_stops(shapes, joints, spots)
    unknowns = _unknowns(joints, normals)
    parts = {body: _part(body, *shapes[body], *meshes[body][2:], joints, spots[body],
                         unknowns, loads[body])
             for body in meshes}
    values, motions, bears, free, split = _joint_forces(parts, joints, unknowns)
    bearing = {index for (index, _, _), on in zip(unknowns, bears) if on}
    return {body: _result(part, body, joints, unknowns, normals, values,
                          motions.get(body), bearing, split)
            for body, part in parts.items()}, free


def _spots(mesh, body, joints):
    """joint index -> the faces of its spot on this body."""
    return {index: fem._held(mesh, joint.at, _named(joint, body))
            for index, joint in enumerate(joints) if body in (joint.a, joint.b)}


def _named(joint, body):
    what = "support" if joint.kind == "support" else f"{joint.kind} joint"
    return f"{what} of the body {body!r}"


def _face_stops(shapes, joints, spots):
    """index of a stop -> the outward normal of its body a; its spots are
    narrowed to the faces that touch."""
    normals = {}
    for index, joint in enumerate(joints):
        if joint.kind != "stop":
            continue
        a, b = joint.a, joint.b
        try:
            if b is None:
                normals[index], spots[a][index] = contact.touched(
                    shapes[a][0], spots[a][index], joint.at[0])
            else:
                normals[index], spots[a][index], spots[b][index] = contact.facing(
                    shapes[a][0], spots[a][index], shapes[b][0], spots[b][index])
        except contact.Unsettled as why:
            raise contact.Unsettled(f"the stop of the body {a!r} at "
                                    f"{list(joint.at[0])}: {why}")
    return normals


def _unknowns(joints, normals):
    """(joint index, unit force on a, unit moment on a) for every resultant.

    A clamp to the ground is not among them.
    """
    unknowns = []
    none = np.zeros(3)
    for index, joint in enumerate(joints):
        if joint.kind == "stop":  # it only pushes a back
            unknowns.append((index, -normals[index], none))
        elif joint.b is not None:
            unknowns += [(index, axis, none) for axis in np.eye(3)]
            unknowns += [(index, none, axis) for axis in np.eye(3)]
    return unknowns


def _part(body, mesh, basis, youngs, poisson, joints, spots, unknowns, load):
    """The body factorised once and solved for all its columns."""
    clamps, patches, tied = _united(basis, joints, spots)
    expand, plain, six = _expansion(basis, joints, patches)
    stiffness = fem._stiffness(basis, youngs, poisson)
    loaded = (np.array([], int) if load is None
              else fem._loaded_faces(mesh, load, f" of the body {body!r}"))
    rows = [row for row, (index, _, _) in enumerate(unknowns) if index in spots]
    outer, columns = _forces(mesh, basis, body, joints, spots, unknowns, rows, load,
                             expand, six, tied)

    def reduced(modes):
        """Rigid modes of the body on the reduced dofs."""
        return np.vstack([modes[plain]] + [
            np.linalg.lstsq(fem._rigid_modes(basis, joints[indices[0]].at[0])[dofs],
                            modes[dofs], rcond=None)[0]
            for indices, dofs in patches])

    modes = None
    if clamps:
        held = np.concatenate(list(clamps.values()))
        held = np.searchsorted(plain, np.intersect1d(held, plain))
    else:
        rigid = fem._rigid_modes(basis, mesh.p.mean(axis=1))
        modes = reduced(rigid)
        held = next(iter(six.values())) if six else _pins(basis, rigid)
    free = np.setdiff1d(np.arange(expand.shape[1]), held)
    matrix = (expand.T @ stiffness @ expand).tocsr()
    moved = np.zeros(columns.shape)
    moved[free], solver = fem._solve(matrix[free][:, free], columns[free],
                                     reduced(fem._rigid_modes(basis))[free])
    return _Part(mesh, basis, stiffness, youngs, poisson, spots, clamps, tied, six,
                 loaded, expand, rows, outer, columns, moved, modes, solver)


def _united(basis, joints, spots):
    """(clamps, patches, tied) of a body: joint index -> dofs clamped to the
    ground; the rigid patches as (joint indices, dofs); and for a joint whose
    patch is clamped, the index of the clamp. Spots that share nodes are one."""
    groups = []
    for index, faces in spots.items():
        if joints[index].kind == "stop":
            continue
        indices, dofs = [index], basis.get_dofs(facets=faces).all()
        for group in [group for group in groups if np.intersect1d(group[1], dofs).size]:
            groups.remove(group)
            indices, dofs = group[0] + indices, np.union1d(group[1], dofs)
        groups.append((indices, dofs))
    clamps, patches, tied = {}, [], {}
    for indices, dofs in groups:
        ground = [index for index in indices if joints[index].b is None]
        if not ground:
            patches.append((indices, dofs))
            continue
        for index in ground:
            clamps[index] = basis.get_dofs(facets=spots[index]).all()
        rest = np.setdiff1d(dofs, np.concatenate([clamps[index] for index in ground]))
        clamps[ground[0]] = np.concatenate([clamps[ground[0]], rest])
        tied.update({index: ground[0] for index in indices if index not in ground})
    return clamps, patches, tied


def _expansion(basis, joints, patches):
    """The matrix from the reduced dofs to those of the mesh: every dof outside
    the patches, then six motions of each patch about the point of its first
    joint."""
    inside = np.concatenate([np.array([], int), *(dofs for _, dofs in patches)])
    plain = np.setdiff1d(np.arange(basis.N), inside)
    rows, columns = [plain], [np.arange(len(plain))]
    values, six, count = [np.ones(len(plain))], {}, len(plain)
    for indices, dofs in patches:
        own = np.arange(count, count + 6)
        count += 6
        six.update(dict.fromkeys(indices, own))
        rows.append(np.repeat(dofs, 6))
        columns.append(np.tile(own, len(dofs)))
        values.append(fem._rigid_modes(basis, joints[indices[0]].at[0])[dofs].ravel())
    where = np.concatenate(rows), np.concatenate(columns)
    matrix = coo_matrix((np.concatenate(values), where), shape=(basis.N, count))
    return matrix.tocsr(), plain, six


def _forces(mesh, basis, body, joints, spots, unknowns, rows, load, expand, six, tied):
    """The unit resultants and the load, on the mesh and on the reduced dofs.

    A resultant on a clamped patch goes to the ground: its column stays zero.
    """
    first = {}  # a patch moves about the point of its first joint
    for index, own in six.items():
        first.setdefault(own[0], joints[index].at[0])
    outer = np.zeros((basis.N, len(rows) + 1))
    patch = np.zeros((expand.shape[1], len(rows) + 1))
    for column, row in enumerate(rows):
        index, force, moment = unknowns[row]
        sign = 1.0 if joints[index].a == body else -1.0
        if index in six:  # work-conjugate to the motions of the patch
            patch[six[index], column] = sign * _about(joints[index], first[six[index][0]],
                                                      force, moment)
        elif index not in tied:
            push = Load("", body, joints[index].at, tuple(sign * force))
            outer[:, column] = fem._traction(mesh, basis, push, spots[index])
    if load is not None:
        outer[:, -1] = fem._traction(mesh, basis, load)
    return outer, expand.T @ outer + patch


def _about(joint, centre, force, moment):
    """(force, moment) of a joint moved from its point to the centre."""
    arm = np.asarray(joint.at[0], dtype=float) - np.asarray(centre, dtype=float)
    return np.concatenate([force, moment + np.cross(arm, force)])


def _pins(basis, modes):
    """Six dofs that stop the rigid motion of a body and nothing else."""
    nodal = basis.nodal_dofs.ravel()
    _, order = qr(modes[nodal].T, mode="r", pivoting=True)
    return nodal[order[:6]]


def _joint_forces(parts, joints, unknowns):
    """The resultants, the rigid motion of every unclamped body, which unknowns
    bear, which bodies are free to slide and the joints whose share of the load
    is not determined."""
    count = len(unknowns)
    free = [body for body, part in parts.items() if part.modes is not None]
    compliance, opening = np.zeros((count, count)), np.zeros(count)
    rigid, unbalanced = np.zeros((count, 6 * len(free))), np.zeros(6 * len(free))
    for body, part in parts.items():
        # the work of a unit resultant: its own column without the load
        own = part.columns[:, :-1].T
        compliance[np.ix_(part.rows, part.rows)] += own @ part.moved[:, :-1]
        opening[part.rows] += own @ part.moved[:, -1]
        if part.modes is not None:
            six = slice(6 * free.index(body), 6 * free.index(body) + 6)
            rigid[part.rows, six] = own @ part.modes
            unbalanced[six] = part.modes.T @ part.columns[:, -1]
    stop = np.array([joints[index].kind == "stop" for index, _, _ in unknowns], bool)
    if not count:  # one body on clamps alone: nothing to find
        return np.zeros(0), {}, stop, [], set()
    loops = _self_balanced(parts, stop)
    # they move nothing: any share of them does, so take none
    compliance += (compliance.diagonal().max() or 1.0) * loops @ loops.T
    gaps = np.array([joints[index].gap_mm if joints[index].kind == "stop" else 0.0
                     for index, _, _ in unknowns], dtype=float)
    values, motion, bears, sliding = contact.settle(compliance, opening + gaps, rigid,
                                                    unbalanced, stop, free)
    split = {unknowns[row][0] for row in np.flatnonzero(np.abs(loops).max(
        axis=1, initial=0) > 1e-6)}
    return values, dict(zip(free, motion.reshape(-1, 6))), bears, sliding, split


def _self_balanced(parts, stop):
    """The resultants that cancel on every patch, one combination per column:
    joints that move the same patches can trade load without any change."""
    joint = np.flatnonzero(~stop)
    balance = []
    for part in parts.values():
        for six in {id(six): six for six in part.patches.values()}.values():
            rows = np.zeros((6, len(stop)))
            rows[:, part.rows] = part.columns[six, :-1]
            balance.append(rows[:, joint])
    found = contact._null_space(np.vstack(balance) if balance
                                else np.zeros((0, len(joint))))
    loops = np.zeros((len(stop), found.shape[1]))
    loops[joint] = found
    return loops


def _result(part, body, joints, unknowns, normals, values, motion, bearing, split):
    """The stress of a body and what its joints do to it."""
    weights = np.append(values[part.rows], 1.0)
    moved = part.moved @ weights
    if motion is not None:
        moved += part.modes @ motion
    solution = part.expand @ moved
    reaction = part.stiffness @ solution - part.outer @ weights
    found, counted = {}, np.array([], int)
    for index in part.spots:
        joint = joints[index]
        known = index not in split
        if index in part.clamps:  # what the ground gives through these dofs
            dofs = np.setdiff1d(part.clamps[index], counted)
            counted = np.union1d(counted, dofs)
            wrench = fem._rigid_modes(part.basis, joint.at[0])[dofs].T @ reaction[dofs]
            for other, clamp in part.tied.items():
                if clamp == index:  # that joint pushes these dofs too
                    given = _wrench(other, body, joints, unknowns, values)
                    wrench -= _about(joints[other], joint.at[0], given[:3], given[3:])
                    known = known and other not in split
        else:
            wrench = _wrench(index, body, joints, unknowns, values)
        sign = 1.0 if joint.a == body else -1.0
        normal = sign * normals[index] if index in normals else None
        bears = joint.kind != "stop" or index in bearing
        found[index] = (wrench[:3] if known else None, wrench[3:] if known else None,
                        bears, normal)
    spots = [faces for index, faces in part.spots.items() if found[index][2]]
    field = fem._principal(part.basis, solution, part.youngs, part.poisson)
    field["singular"] = singular_points(part.mesh, [*spots, part.loaded], NOMINAL_MM)
    return dict(fem.peak(field, NOMINAL_MM), solver=part.solver, joints=found)


def _wrench(index, body, joints, unknowns, values):
    """(force, moment about the joint point) a joint of unknowns gives the body."""
    sign = 1.0 if joints[index].a == body else -1.0
    return sign * sum((values[row] * np.concatenate([force, moment])
                       for row, (of, force, moment) in enumerate(unknowns)
                       if of == index), np.zeros(6))
