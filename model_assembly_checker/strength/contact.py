"""One-sided stops: where a stop faces, read off the meshes, and which stops
bear, read off the small dense system of the joints."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
from scipy.linalg import cholesky, solve_triangular
from scipy.optimize import lsq_linear

SAME_WAY = np.cos(np.radians(20))
"""the cosine within which two normals are one direction"""

AHEAD_MM = -0.1
"""how far behind a face of a the face of b may lie and still be ahead of it"""


class Unsettled(Exception):
    """The joints give no single answer; the reason says why."""


def facing(mesh_a, spot_a, mesh_b, spot_b):
    """The direction from a to b and the faces of both spots that look at each
    other along it."""
    _, at_a, normal_a, area = _planes(mesh_a, spot_a)
    _, at_b, normal_b, _ = _planes(mesh_b, spot_b)
    ahead = np.einsum("ijk,ik->ij", at_b[None] - at_a[:, None], normal_a)
    pairs = (normal_a @ normal_b.T < -SAME_WAY) & (ahead >= AHEAD_MM)
    looks = pairs.any(axis=1)
    if not looks.any():
        raise Unsettled("no face of one body looks at a face of the other within "
                        "its spot")
    direction = _unit(area[looks] @ normal_a[looks])
    if (normal_a[looks] @ direction < SAME_WAY).any():
        raise Unsettled("faces within its spot look at each other in several "
                        "directions: make the spot smaller or move it")
    return direction, spot_a[looks], spot_b[pairs[looks].any(axis=0)]


def touched(mesh, spot, point):
    """The outward direction of the faces at the point, and the faces of the
    spot that look that way."""
    triangles, _, normal, _ = _planes(mesh, spot)
    distance = _distance(triangles, np.asarray(point, dtype=float))
    near = normal[distance <= distance.min() + 0.01]
    if (near @ near[0] < SAME_WAY).any():
        raise Unsettled("its point is on an edge: move the point onto the face "
                        "that touches")
    direction = _unit(near.sum(axis=0))
    return direction, spot[normal @ direction >= SAME_WAY]


def _planes(mesh, faces):
    """The triangles of boundary faces, their middles, outward normals and areas."""
    points = mesh.p.T
    triangles = points[mesh.facets[:, faces].T]
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    inside = points[mesh.t[:, mesh.f2t[0, faces]].T].mean(axis=1)
    normal *= np.sign(((triangles[:, 0] - inside) * normal).sum(axis=1))[:, None]
    size = np.linalg.norm(normal, axis=1)
    return triangles, triangles.mean(axis=1), normal / size[:, None], size / 2


def _distance(triangles, point):
    """The distance from the point to every triangle."""
    sides = np.roll(triangles, -1, axis=1) - triangles
    to = point - triangles
    along = np.clip((to * sides).sum(axis=2) / (sides * sides).sum(axis=2), 0, 1)
    rim = np.linalg.norm(along[..., None] * sides - to, axis=2).min(axis=1)
    normal = np.cross(sides[:, 0], sides[:, 1])
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    over = (np.einsum("nik,nk->ni", np.cross(sides, to), normal) >= 0).all(axis=1)
    return np.where(over, np.abs((to[:, 0] * normal).sum(axis=1)), rim)


def _unit(vector):
    return vector / np.linalg.norm(vector)


def settle(compliance, opening, rigid, unbalanced, stop, bodies):
    """The resultants in the joints, the motion of the unclamped bodies, which
    unknowns bear and which bodies are free to slide.

    opening = compliance @ values + rigid @ motion + the given opening is zero
    where a joint bears and not negative at an open stop, the value of a stop
    is not negative, and rigid.T @ values + unbalanced = 0: a convex quadratic
    programme. Bounded least squares finds the bearing set, the equations are
    then solved exactly on it, and the result is checked. bodies names the
    unclamped ones, six columns of rigid each.
    """
    compliance = (compliance + compliance.T) / 2
    size = np.diag(compliance)
    largest = size.max() or 1.0
    # a resultant that deforms nothing is scaled like the most compliant one
    scale = 1 / np.sqrt(np.where(size > 1e-9 * largest, size, largest))
    matrix = compliance * np.outer(scale, scale)
    start = opening * scale
    motions = rigid * scale[:, None]
    width = np.linalg.norm(motions, axis=0)
    # a motion no joint resists is zero, not the noise of its column
    resisted = width > 1e-8 * width.max(initial=0)
    motions[:, ~resisted], width[~resisted] = 0, 1
    motions, load = motions / width, unbalanced / width

    values = _bounded(matrix, start, motions, load, stop)
    bears = ~stop | (values > 1e-7 * np.abs(values).max(initial=0))
    on = np.flatnonzero(bears)
    system = np.block([[matrix[np.ix_(on, on)], motions[on]],
                       [motions[on].T, np.zeros((motions.shape[1],) * 2)]])
    target = -np.concatenate([start[on], load])
    found = np.linalg.lstsq(system, target, rcond=1e-12)[0]
    if _above(system @ found - target, target):
        raise Unsettled(_unmet(motions.T @ values + load, load, bodies))
    exact = np.zeros(len(opening))
    exact[on], motion = found[:len(on)], found[len(on):]
    # a stop without a force does not bear, however it came into the set
    force = 1e-7 * np.abs(exact).max(initial=0) + 1e-9 * np.abs(start).max()
    bears = ~stop | (exact > force)
    loose = _null_space(motions[bears])
    left = matrix @ exact + motions @ motion + start
    motion = motion + _out_of_the_way(motions[~bears], left[~bears], loose)
    left = matrix @ exact + motions @ motion + start
    noise = 1e-6 * max(np.abs(start).max(), np.abs(matrix @ exact).max()) + 1e-12
    if exact[stop].min(initial=0) < -force or left[~bears].min(initial=0) < -noise:
        raise Unsettled("the stops do not settle: it is not found which of them bear")
    sliding = [np.linalg.norm(loose[6 * index:6 * index + 6])
               for index in range(len(bodies))]
    return (exact * scale, motion / width, bears,
            [body for body, size in zip(bodies, sliding) if size > 1e-6])


def _bounded(matrix, start, motions, load, stop):
    """The values of the programme, equilibrium as a heavy penalty."""
    upper = cholesky(matrix + 1e-10 * np.eye(len(matrix)))
    weight = 1e4
    found = lsq_linear(
        np.vstack([upper, weight * motions.T]),
        -np.concatenate([solve_triangular(upper, start, trans="T"), weight * load]),
        bounds=(np.where(stop, 0.0, -np.inf), np.inf), method="bvls", tol=1e-14,
        max_iter=10 * len(start) + 100)
    return found.x


def _above(residual, target):
    return np.abs(residual).max(initial=0) > 1e-6 * np.abs(target).max(initial=0) + 1e-12


def _unmet(lack, load, bodies):
    """Why equilibrium cannot be met."""
    if len(bodies):
        lack = np.linalg.norm(lack.reshape(len(bodies), 6), axis=1)
        short = [body for body, size in zip(bodies, lack)
                 if size > 1e-6 * np.abs(load).max(initial=0)]
        if short:
            return (f"the load on the body {', '.join(map(repr, short))} is not held: "
                    "the joints and the stops, which bear in compression only, "
                    "cannot balance it")
    return "the joints contradict each other"


def _null_space(rows):
    """The motions that the rows do not restrain, one per column."""
    if not len(rows):
        return np.eye(rows.shape[1])
    _, sizes, turned = np.linalg.svd(rows)
    return turned[int((sizes > 1e-8 * sizes.max(initial=1.0)).sum()):].T


def _out_of_the_way(motions, left, loose):
    """A free motion that takes the unclamped bodies out of the open stops they
    would pass through, or none."""
    if not loose.size or left.min(initial=0) >= 0:
        return 0.0
    free, open_stops = loose.shape[1], len(left)
    found = lsq_linear(np.hstack([motions @ loose, -np.eye(open_stops)]), -left,
                       bounds=([-np.inf] * free + [0.0] * open_stops, np.inf),
                       method="bvls", max_iter=10 * (free + open_stops))
    return loose @ found.x[:free]
