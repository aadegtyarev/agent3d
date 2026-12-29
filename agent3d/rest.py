"""How the installed bodies of a state, moving as one rigid thing, lie on a
flat floor.

For a direction "down" d the centre of mass c is h(d) = max p·d - c·d above the
floor. The minima of h over all directions are faces of the convex hull.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from collections import Counter

import manifold3d
import numpy as np
from build123d import CenterOf
from scipy.optimize import nnls
from scipy.spatial import ConvexHull, QhullError, cKDTree

from . import cad, fastening, materials
from .printing import fill as printed
from .checks import triangles
from .boxes import AXES, along, nearest_axis, unit

MERGE_MM = 1e-4
"""rests apart by a lower barrier are one, when the triangles are exact"""
TOUCH_MM = 0.05
"""a body this near to the floor touches it"""
FREE_DEG = 20
"""a rest wider than this is reported as one the body rolls in"""
G_M_S2 = 9.81
FLAT_MM = 0.01
"""what is this near to the lowest point bears a push: a ball has no area there"""
STEEL_G_CM3 = 7.85
"""what a bought screw without a Body of its own is taken to be"""


def rest(instances, push=None, friction=None):
    """The answer for the bodies; "unknown" while any mass is not known. push is
    ((x, y, z), direction) of a force on the thing as drawn, standing on -Z."""
    parts = [p for p in instances if not (p.body and p.body.made == "virtual")]
    if not parts:
        raise ValueError("no body to put on the floor")
    masses = {p.id: mass_of(p) for p in parts}
    unknown = {key: why for key, why in masses.items() if isinstance(why, str)}
    if unknown:
        return dict(result="unknown", without_mass=unknown, bodies=_listed(parts, masses),
                    **printed.note(parts))
    total = sum(masses.values())
    if not total:
        raise ValueError("the bodies weigh nothing")
    clouds, errors = _clouds(parts)  # refuses a shape without a volume
    centre = sum(masses[p.id] * centroid_of(p) for p in parts) / total
    accuracy = _accuracy(clouds, errors)
    return dict(result="found", mass_g=round(total, 2), by_material_g=_by_material(parts, masses),
                com_mm=_round(centre),
                assumed_steel=[p.id for p in parts if p.body is fastening.BOUGHT],
                accuracy_mm=round(accuracy, 4), bodies=_listed(parts, masses, total),
                **printed.note(parts), **_rests(clouds, centre, accuracy),
                **({"push": _push(clouds, centre, total / 1000 * G_M_S2,
                                  *push, friction)} if push else {}))


def _listed(parts, masses, total=None):
    """The bodies of known mass, heaviest first; a share only of a whole total."""
    known = sorted((p for p in parts if not isinstance(masses[p.id], str)),
                   key=lambda p: (-masses[p.id], p.id))
    return [dict(body=p.id, mass_g=round(masses[p.id], 2),
                 **({} if total is None else {"share_pct": round(100 * masses[p.id] / total, 1)}),
                 com_mm=_round(centroid_of(p)),
                 mass_from=_source(p.body))
            for p in known]


def _by_material(parts, masses):
    """{material: grams} of all the bodies."""
    found = Counter()
    for part in parts:
        name = "steel" if part.body is fastening.BOUGHT else part.body.material or "undeclared"
        found[name] += masses[part.id]
    return {name: round(float(grams), 2) for name, grams in found.most_common()}


def _source(body):
    if body is fastening.BOUGHT:
        return "assumed steel"
    if body.mass_g is not None:
        return "mass_g"
    return "volume × fill" if body.print_settings is None else "print_settings"


def mass_of(part):
    """Grams, or why they are not known."""
    body = part.body
    if body is None:
        return "no Body"
    if body is fastening.BOUGHT:
        return _volume(part) / 1000 * STEEL_G_CM3
    if body.mass_g is not None:
        return materials.nonnegative(body.mass_g, f"mass_g of {part.id!r}")
    fill = 1.0 if body.fill is None and body.made == "machined" else body.fill
    if fill is None and body.print_settings is None:
        if part.wire:
            return "a wire: give g_per_m"
        return "needs mass_g" + (", fill or print_settings" if body.made in (None, "printed") else "")
    if fill is None and body.print_down is None:
        return "needs print_down (agent3d printing suggests a side)"
    if fill is not None and not 0 < materials.nonnegative(fill, f"fill of {part.id!r}") <= 1:
        raise ValueError(f"fill of {part.id!r} is a share from 0 to 1: {fill!r}")
    density = ((materials.entry(body) or {}).get("force") or {}).get("density_g_cm3")
    if density is None:
        return f"no density of material {body.material!r}"
    mm3 = _volume(part) * fill if body.print_settings is None else printed.of(part)
    return mm3 / 1000 * materials.nonnegative(density, "density_g_cm3")


def _volume(part):
    if part.shape is None:
        return float(np.prod(np.diff(np.reshape(part.bounds, (3, 2)))))
    return cad.volume(part.shape)


def centroid_of(part):
    if part.shape is None:
        return np.reshape(part.bounds, (3, 2)).mean(axis=1)
    return np.array(tuple(part.shape.center(CenterOf.MASS)))


def _clouds(parts):
    """({ID: the corners of its triangles}, {ID: how far they may lie from it})."""
    clouds, errors = {}, {}
    for part in parts:
        if part.shape is None:
            mesh, errors[part.id] = triangles.box(part.bounds), 0.0
        else:
            mesh, errors[part.id] = triangles.mesh(part.shape)
        clouds[part.id] = np.asarray(mesh.to_mesh64().vert_properties)[:, :3]
    return clouds, errors


def _accuracy(clouds, errors):
    """The error of the bodies that reach the hull: one inside changes nothing."""
    corners = cKDTree(_hull(np.vstack(list(clouds.values())))[0])
    return max([MERGE_MM, *(errors[key] for key, cloud in clouds.items()
                            if corners.query(cloud)[0].min() < 1e-6)])


def _hull(points):
    """(corners, triangles, outward unit normals) of the convex hull."""
    mesh = manifold3d.Manifold.hull_points(points).to_mesh64()
    corners = np.asarray(mesh.vert_properties)[:, :3]
    faces = np.asarray(mesh.tri_verts).astype(int)
    a, b, c = (corners[faces[:, i]] for i in range(3))
    normals = np.cross(b - a, c - a)
    return corners, faces, normals / np.linalg.norm(normals, axis=1, keepdims=True)


def _passes(corners, faces, normals, heights, centre):
    """(how high c goes, face, face, "down" at that top) for tipping over every
    edge, lowest first."""
    side, out = {}, []
    for f, face in enumerate(faces):
        for a, b in zip(face, np.roll(face, -1)):
            g = side.pop((b, a), None)
            if g is None:
                side[a, b] = f
                continue
            edge = corners[b] - corners[a]
            edge /= np.linalg.norm(edge)
            arm = corners[a] - centre
            # The top is between the two faces when both climb towards it.
            if arm @ np.cross(edge, normals[f]) >= 0 and arm @ np.cross(-edge, normals[g]) >= 0:
                across = arm - (arm @ edge) * edge
                top = np.linalg.norm(across)
                down = across / top
            else:
                top, down = max((heights[f], f), (heights[g], g))
                down = normals[down]
            out.append((float(top), f, g, down))
    return sorted(out)


def _basins(heights, passes, merge):
    """(the lowest face of the rest each face belongs to, {that face: (the
    lowest way out: its height, "down" there, the face before, the face after)})."""
    parent, out = list(range(len(heights))), {}

    def find(f):
        while parent[f] != f:
            parent[f] = parent[parent[f]]
            f = parent[f]
        return f

    for top, f, g, down in passes:
        low, high = sorted((find(f), find(g)), key=lambda i: (heights[i], i))
        if low == high:
            continue
        if top - heights[high] <= merge:  # no barrier: also every unstable face
            parent[high] = low
        else:  # both are rests for good: a later pass is only higher
            out.setdefault(find(f), (top, down, f, g))
            out.setdefault(find(g), (top, down, g, f))
    return [find(f) for f in range(len(heights))], out


def _roll(down, corners, centre):
    """Where "down" gets to when the body is let go: from one new corner on the
    floor to the next, until the centre of mass can go no lower."""
    arms = corners - centre
    while True:
        heights = arms @ down
        on_floor = heights > heights.max() - 1e-6
        pull = _nearest(arms[on_floor] - np.outer(heights[on_floor], down))
        if np.linalg.norm(pull) < 1e-6:
            return down
        way = -pull / np.linalg.norm(pull)
        pivot = arms[on_floor][np.argmax(arms[on_floor] @ way)]
        rise, gap = (arms - pivot) @ way, (arms - pivot) @ down
        coming = ~on_floor & (rise > 0)
        turn = np.arctan(-gap[coming] / rise[coming]).min()
        down = np.cos(turn) * down + np.sin(turn) * way
        down /= np.linalg.norm(down)


def _nearest(points):
    """The point of the convex hull of the points that is nearest to zero."""
    points = points / (np.abs(points).max() or 1)
    share = nnls(np.vstack([points.T, np.ones(len(points))]), np.array([0, 0, 0, 1.0]))[0]
    return points.T @ share / share.sum()


def _rests(clouds, centre, merge):
    corners, faces, normals = _hull(np.vstack(list(clouds.values())))
    heights = ((corners[faces[:, 0]] - centre) * normals).sum(axis=1)
    rests, ways = _basins(heights, _passes(corners, faces, normals, heights, centre), merge)
    order = sorted(set(rests), key=lambda f: (round(float(heights[f]), 2), tuple(-normals[f])))

    def reached(down):
        """The number of the rest a body let go at "down" comes to."""
        return order.index(rests[np.argmax(normals @ _roll(down, corners, centre))])

    positions = []
    for number, f in enumerate(order):
        down, height = normals[f], float(heights[f])
        floor = (corners @ down).max()
        flat = normals[(np.array(rests) == f) & (heights <= height + merge)]
        free = np.degrees(np.arccos(np.clip(flat @ down, -1, 1))).max()
        barrier = tilt = other = None
        if f in ways:
            top, peak, near, far = ways[f]
            barrier = round(top - height, 2)
            # A body that rolls turns to the pass from wherever it has rolled to.
            turns = flat if free > FREE_DEG else down[None]
            tilt = round(float(np.degrees(np.arccos(np.clip(turns @ peak, -1, 1))).min()), 1)
            past = normals[far] - normals[near]
            past = peak + 1e-4 * past / np.linalg.norm(past)
            other = reached(past / np.linalg.norm(past))
            if other == number:
                other = order.index(rests[far])
        positions.append(dict(
            position=number, down=_round(down), com_height_mm=round(height, 2),
            touches=sorted(key for key, cloud in clouds.items()
                           if (cloud @ down).max() >= floor - max(merge, TOUCH_MM)),
            barrier_mm=barrier, tilt_deg=tilt, next=other,
            **({"free_deg": round(float(free))} if free > FREE_DEG else {})))
    return dict(positions=positions,
                **{"from": {side: reached(np.array(along(side, 1.0))) for side in AXES}})


def _push(clouds, centre, weight, at, way, friction):
    """The force at which a push tips the thing over an edge of what it stands
    on, and at which it slides: statics, newtons."""
    said = dict(at_mm=_round(at), direction=_round(unit(way)))
    edges = _support(np.vstack(list(clouds.values())))
    if edges is None:
        return dict(said, stands=False, why="what touches the floor has no area")
    d = np.array(unit(way))
    tips = []
    for start, end, out in edges:
        inside = float((start - centre)[:2] @ out[:2])  # the centre of mass, from the edge
        arm = float(d @ np.cross(np.cross((0, 0, 1), out), np.array(at) - start))
        if inside <= 0:
            return dict(said, stands=False, why="the centre of mass is not over what it "
                        "stands on: it does not stand as drawn")
        if arm > 1e-9:
            tips.append((weight * inside / arm, start, end, out))
    force, start, end, out = min(tips, key=lambda tip: tip[0], default=(None,) * 4)
    flat, up = float(np.hypot(*d[:2])), float(d[2])
    lifts = weight / up if up > 1e-9 else None
    if force is not None and lifts is not None and force > lifts * (1 - 1e-6):
        force = None  # it leaves the floor whole
    if flat < 1e-9:
        flat = 0.0
    if lifts is not None and force is None:
        said["lifts_at_n"] = round(lifts, 2)
    said.update(stands=True, tips_at_n=None if force is None else round(float(force), 2))
    if force is not None:
        said["over"] = dict(side=nearest_axis(tuple(out)), edge_xy_mm=[_round(start[:2]),
                                                                      _round(end[:2])])
    if friction is None:  # no number of ours: which friction lets it tip first
        if force is not None and flat:
            said["tips_before_sliding_above_friction"] = round(
                float(force * flat / max(weight - force * up, 1e-9)), 2)
        return said
    share = flat + friction * up
    slides = friction * weight / share if flat and share > 1e-9 else None
    happens = ((force, "tips"), (slides, "slides"), (None if force else lifts, "lifts"),
               (np.inf, "neither"))
    first = min((value, name) for value, name in happens if value is not None)[1]
    return dict(said, friction=friction, first=first,
                slides_at_n=None if slides is None else round(float(slides), 2))


def _support(points):
    """[(corner, next corner, outward normal)] of the hull of what touches the
    floor, or None when it has no area."""
    floor = points[:, 2].min()
    touching = points[points[:, 2] <= floor + FLAT_MM][:, :2]
    try:
        corners = touching[ConvexHull(touching).vertices]  # counterclockwise
    except (QhullError, ValueError):
        return None
    found = []
    for a, b in zip(corners, np.roll(corners, -1, axis=0)):
        dx, dy = (b - a) / np.linalg.norm(b - a)
        found.append((np.array((*a, floor)), np.array((*b, floor)), np.array((dy, -dx, 0.0))))
    return found


def _round(vector):
    return [round(float(v), 3) + 0.0 for v in vector]
