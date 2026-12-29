"""Short questions about a model, for an agent's own scripts and for the commands of the
same names (`agent3d overlaps`, `sweep`, `near`, `section`, `holes`, `screws`, `thin`,
`fit`, see their --help).

    model = agent3d.load()
    for row in agent3d.overlaps(model): print(row)
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
from dataclasses import dataclass, fields, replace
from itertools import combinations
from pathlib import Path

import build123d
import manifold3d
import numpy as np
import pyvista as pv
import vtk
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from . import cad, fastening, project as project_
from .answer import BAD_REQUEST, Refusal
from .boxes import along, box_gap, shifted, swept_box
from .checks import engine, memo, probe, triangles
from .common import select
from .forking import forked
from .part_key import tool_hash
from .printing import layers
from .scene import Instance

LEAST_MM3 = 0.01
"""an overlap smaller than this is the noise of the triangles"""
PRECISION_MM = 0.25
"""how near the first contact of a sweep is named"""
SPACING_MM = 0.5
"""how far apart the points are that `thin` feels the wall at"""
MIN_PATCH_MM2 = 1.0
"""a wall thinner than asked over less than this is a nick, not a wall"""
NOISE_MM = 0.02
MISSED_MM = 0.3
"""a hole this far off the axis of a screw is not the hole of that screw"""
PARALLEL = 0.9
"""cos of the most the far face may lean: a wedge, taper or chamfer edge is not a wall"""
SIDES = ("glued", "slides", "snaps")


@dataclass(frozen=True)
class Part(Instance):
    """A body of the model: its exact solid (shape), its bounds and its triangles."""
    mesh: object = None
    """a manifold3d.Manifold, kept in .cache/ between runs"""


@dataclass(frozen=True)
class Model:
    scene: object
    bodies: dict
    """name -> Part"""
    declared: dict
    """frozenset of two names -> why the model says they overlap or touch"""
    cache: Path


def load(project=".", model=None):
    """The model of a project: its bodies by name, with solids, triangles and bounds."""
    module = project_.open_project(project)
    scene, states = project_.built(module, model)
    cache = Path(module.__file__).parent / ".cache"
    bodies = {one.id: _meshed(one, cache / "meshes") for one in scene.instances}
    declared = {frozenset(pair): f"mated: {why}" for state in states.values()
                for pair, why in state.mated.items()}
    declared |= {frozenset((one.part, one.to)): f"{one.kind}: {one.why}"
                 for one in scene.pairs if one.kind in SIDES}
    return Model(scene, bodies, declared, cache)


def _meshed(one, folder):
    """The body with its triangles, from the cache when its solid is the same."""
    if one.shape is None:
        return Part(**_fields(one), mesh=triangles.box(one.bounds))
    file = one.geometry and folder / f"{one.geometry}-{tool_hash()[:8]}.npz"
    try:
        with np.load(file) as kept:
            mesh = manifold3d.Manifold(manifold3d.Mesh64(kept["corners"], kept["triangles"])), \
                float(kept["deflection"])
    except (OSError, KeyError, ValueError, TypeError):
        mesh = triangles.mesh(one.shape)
        if file:
            made = mesh[0].to_mesh64()
            folder.mkdir(parents=True, exist_ok=True)
            np.savez(f"{file}.tmp.npz", corners=made.vert_properties, triangles=made.tri_verts,
                     deflection=mesh[1])
            os.replace(f"{file}.tmp.npz", file)
    probe.remember(one.shape, mesh)
    return Part(**_fields(one), mesh=mesh[0])


def _fields(one):
    return {field.name: getattr(one, field.name) for field in fields(Instance)}


def _kept(model):
    """What the bodies meet is kept between runs, beside the model."""
    return memo.store(model.cache / "meets.sqlite")


def _pairs(model, names, reach=0.0):
    """The pairs of bodies whose boxes are within reach, those of a named body if any."""
    wanted = set(select(model.bodies, names, "body"))
    return [(one, other) for one, other in combinations(model.bodies.values(), 2)
            if (not names or {one.id, other.id} & wanted) and box_gap(one.bounds, other.bounds) <= reach]


def _shared(one, other, way=(0.0, 0.0, 0.0)):
    """What one, moved by a vector, shares with the other: a solid."""
    return _solid(one).moved(build123d.Location(way)) & _solid(other)


def _solid(part):
    return part.shape if part.shape is not None else cad.box(*part.bounds)


def overlaps(model, *names):
    """The pairs that overlap where they stand: rows with a, b, mm3, depth_mm, at, clears and
    declared (why the model says so, else None); the undeclared first, the largest first."""
    rows = []
    with _kept(model):
        for one, other in _pairs(model, names):
            found = engine.overlap_at_rest(one, other, LEAST_MM3)
            if found and "overlap_mm3" in found:
                fix = probe.clears(one, other, LEAST_MM3)
                rows.append(dict(
                    a=one.id, b=other.id, mm3=round(found["overlap_mm3"], 2),
                    depth_mm=probe.rest_depth(one, other), at=found["at"],
                    clears=fix and f"move {fix['body']} {fix['axis']} {fix['mm']} mm",
                    declared=model.declared.get(frozenset((one.id, other.id)))))
    return sorted(rows, key=lambda row: (row["declared"] is not None, -row["mm3"]))


@memo.kept
def _meets(one, other, way, mm, from_mm):
    """[mm of the first contact, mm3 shared there, mm3 at the end, the place], or None; the
    first contact is found to PRECISION_MM."""
    pose = lambda travel: along(way, travel - from_mm)
    base = cad.volume(_shared(one, other, pose(0))) + LEAST_MM3
    placed, offset = (one, pose(0)) if one.shape is not None else (
        replace(one, bounds=shifted(one.bounds, pose(0))), (0.0, 0.0, 0.0))  # a box stands there
    found = probe.probe(placed, other, way, mm, base, offset)
    if not (found and "offset_mm" in found):
        return None
    low, high = 0.0, found["offset_mm"]
    while high - low > PRECISION_MM:  # the volume shared first passes base between
        middle = (low + high) / 2
        low, high = (low, middle) if cad.volume(_shared(one, other, pose(middle))) > base \
            else (middle, high)
    there = _shared(one, other, pose(high))
    return [round(high, 2), round(cad.volume(there), 2),
            round(cad.volume(_shared(one, other, pose(mm))), 2), probe.point_in(there)]


def sweep(model, names, way, mm, from_mm=0.0):
    """What the bodies, moved together along a way (+X..-Z or a vector) from where they stand,
    meet first: rows with body, mm (of the first contact), meets, mm3 (shared there),
    mm3_at_end and at (the place), the nearest first. from_mm: start that far back against
    the way."""
    moving = select(model.bodies, names, "body")
    rows = {}
    with _kept(model):
        for one in (model.bodies[name] for name in moving):
            reach = swept_box(shifted(one.bounds, along(way, -from_mm)), way, mm)
            for other in (part for part in model.bodies.values() if part.id not in moving
                          and box_gap(reach, part.bounds) == 0):
                found = _meets(one, other, way, mm, from_mm)
                if found and found[0] < rows.get(other.id, (mm + 1,))[0]:
                    rows[other.id] = *found, one.id
    return [dict(body=body, mm=first, meets=other, mm3=shared, mm3_at_end=end, at=place)
            for other, (first, shared, end, place, body) in
            sorted(rows.items(), key=lambda row: row[1][0])]


def near(model, first=None, second=None, under=5.0):
    """The pairs closer than under mm (a named pair whatever the gap): rows with a, b, gap_mm
    and the nearest point of each; the closest first."""
    named = [name for name in (first, second) if name]
    pairs = [(model.bodies[first], model.bodies[second])] if second else _pairs(model, named, under)
    with _kept(model):
        found = [(*probe.nearest(one, other), one, other) for one, other in pairs]
    return sorted((dict(a=one.id, b=other.id, gap_mm=round(gap, 2), a_at=here, b_at=there)
                   for gap, here, there, one, other in found
                   if second or probe.TOUCH_MM < gap < under),
                  key=lambda row: row["gap_mm"])


def without(model, names):
    """The model without the bodies (names or patterns): a cover taken off first."""
    gone = set(select(model.bodies, names, "body")) if names else set()
    return replace(model, bodies={name: one for name, one in model.bodies.items()
                                  if name not in gone})


def _turned(part, axis):
    """(the axes that become x, y, z, the triangles so turned): the axis becomes z."""
    order = [(axis + 1 + number) % 3 for number in range(3)]
    matrix = np.zeros((3, 4))
    matrix[range(3), order] = 1
    return order, part.mesh.transform(matrix)


def section(model, plane, bodies=()):
    """The closed loops of the cut by a plane such as "Y=75": rows with body, loop (outer or
    hole), w_mm, h_mm, range (the two axes), d_mm (if round) and area_mm2; the widest first."""
    name, _, value = plane.lower().partition("=")
    try:
        axis, height = "xyz".index(name.strip()), float(value)
    except ValueError:
        raise Refusal(BAD_REQUEST, f'a plane is written like "Y=75", not {plane!r}') from None
    rows = []
    for part in (model.bodies[one] for one in select(model.bodies, bodies, "body")):
        if not part.bounds[2 * axis] <= height <= part.bounds[2 * axis + 1]:
            continue
        order, flat = _turned(part, axis)
        rows += [_loop(part.id, order, ring) for ring in flat.slice(height).to_polygons()]
    return sorted(rows, key=lambda row: -max(row["w_mm"], row["h_mm"]))


def _loop(body, order, ring):
    """One loop of a cut as a row; the axes in the order x, y, z."""
    area = layers._signed(ring)
    ring = ring[:, np.argsort(order[:2])]
    low, high = ring.min(0), ring.max(0)
    width, height = high - low
    letters = sorted("xyz"[axis] for axis in order[:2])
    round_ = abs(width - height) <= 0.03 * max(width, height) \
        and abs(abs(area) / (np.pi / 4 * width * height) - 1) < 0.04
    return dict(body=body, loop="hole" if area < 0 else "outer", w_mm=round(float(width), 2),
                h_mm=round(float(height), 2),
                range=", ".join(f"{one} {a:.2f}..{b:.2f}" for one, a, b in zip(letters, low, high)),
                d_mm=round(float(width + height) / 2, 2) if round_ else None,
                area_mm2=round(abs(float(area)), 2))


def holes(model, body, near=None, under_mm=None):
    """The round holes of a body, from its exact faces (coaxial ones are one): rows with at (the
    point of the axis at the open end), axis (into the hole), d_mm (the narrowest, wider_mm
    if stepped), depth_mm, kind (through, blind or closed) and dist_mm to near, the nearest first;
    under_mm: only holes narrower than that."""
    shape = _solid(model.bodies[select(model.bodies, [body], "body")[0]])
    found = []
    for face in shape.faces().filter_by(build123d.GeomType.CYLINDER):
        axis = face.axis_of_rotation
        point, here = np.array(tuple(axis.position)), np.array(tuple(axis.direction))
        here = here if here[np.argmax(abs(here))] > 0 else -here
        side = np.array(tuple(face.position_at(0.5, 0.5))) - point
        inward = -(side - here * side.dot(here))
        if np.array(tuple(face.normal_at(face.position_at(0.5, 0.5)))).dot(inward) > 0:
            span = [here.dot(np.array(tuple(vertex))) for vertex in face.vertices()]
            if face.area > 0.25 * 2 * np.pi * face.radius * (max(span) - min(span)):  # not a nick
                found.append((point - here * here.dot(point), here, face.radius, face.area,
                              min(span), max(span)))
    rows = [_hole(shape, group, near) for group in _coaxial(found)]
    rows = [row for row in rows if row and (not under_mm or row["d_mm"] < under_mm)]
    return sorted(rows, key=lambda row: row.get("dist_mm", 0))


def _coaxial(faces):
    """The cylinders on one axis, together."""
    groups = []
    for one in faces:
        for group in groups:
            point, here = group[0][:2]
            gap = one[0] - point
            if abs(abs(one[1].dot(here)) - 1) < 1e-6 \
                    and np.linalg.norm(gap - here * gap.dot(here)) < 0.05:
                group.append(one)
                break
        else:
            groups.append([one])
    return groups


def _hole(shape, group, near):
    """The row of a group of concave cylinders, None if they do not make a hole."""
    point, here = group[0][:2]
    low, high = min(one[4] for one in group), max(one[5] for one in group)
    radii = sorted({round(one[2], 3) for one in group})
    full = [sum(one[3] for one in group if round(one[2], 3) == radius) / (
        2 * np.pi * radius * max(one[5] - one[4] for one in group if round(one[2], 3) == radius))
        for radius in radii]
    ends = [shape.is_inside(tuple(point + here * (t + step)))
            for t, step in ((low, -0.05), (high, 0.05))]
    if max(full) < 0.6:  # the end of a slot, not a hole
        return None
    kind = "closed" if all(ends) else "blind" if any(ends) else "through"
    if ends[0] and not ends[1]:
        here, low, high = -here, -high, -low  # into the hole from its open end
    row = dict(at=[round(float(v), 2) for v in point + here * low], axis=[round(float(v), 3)
               for v in here], d_mm=round(2 * radii[0], 2),
               wider_mm=round(2 * radii[-1], 2) if len(radii) > 1 else None,
               depth_mm=round(float(high - low), 2), kind=kind)
    if near:
        start, end = point + here * low, point + here * high
        way = end - start
        s = np.clip((np.array(near) - start).dot(way) / way.dot(way), 0, 1)
        row["dist_mm"] = round(float(np.linalg.norm(np.array(near) - (start + s * way))), 2)
    return row


def screws(model):
    """Every Screw the model declares: rows with screw, into, engaged_mm (thread in the hole),
    tip_mm (free depth left under the tip, negative: how far it is in solid material, None:
    open through) and faults (what is wrong, with what was measured: a hole that is too deep or
    too narrow, a hole off the axis, a head that does not rest); the screws with faults first."""
    rows = []
    for screw in model.scene.screws:
        bad = fastening.faults(model.scene, screw, fastening._part(cad, screw))
        engaged, tip = _engaged(model.bodies[screw.into], screw)
        rows.append(dict(screw=screw.id, into=screw.into, engaged_mm=engaged, tip_mm=tip,
                         faults=[_measured(model, screw, body, why) for body, why in bad]))
    return sorted(rows, key=lambda row: not row["faults"])


def _measured(model, screw, body, why):
    """The fault of a body with what the nearest hole of it, along the screw, says."""
    way = np.array(along(screw.axis, 1.0))
    depth = dict(zip((*screw.through, screw.into),
                     np.cumsum([0.0, *screw.through.values()])))[body]
    seat = np.array(screw.at)
    found = [one for one in holes(model, body, tuple(seat + way * (depth + 0.1)))
             if abs(np.dot(one["axis"], way)) > 0.98]
    who = "" if body == screw.into else f"{body}: "
    if why.startswith("the head"):
        return f"head floats: no seat within {fastening.SLAB_MM} mm"
    if why not in (fastening.NO_HOLE, fastening.NO_THREAD):
        return f"{body}: {why}"
    if not found:
        return f"{who}no hole along the axis"
    hole = found[0]
    gap = np.array(hole["at"]) - seat
    off = np.linalg.norm(gap - way * np.dot(gap, way))
    bottom = np.dot(gap, way) + hole["depth_mm"]
    place = ", ".join(f"{value:g}" for value in hole["at"])
    if off > MISSED_MM:
        return f"{who}nearest hole {off:.1f} mm off, at {place}"
    if hole["d_mm"] < fastening.CORE * screw.thread_mm:
        return f"{who}hole {hole['d_mm']} mm, narrow for M{screw.thread_mm:g}"
    if hole["kind"] != "through" and bottom < screw.length_mm - 0.05:
        return (f"{who}hole {hole['depth_mm']:g} mm deep; "
                f"the tip goes {round(screw.length_mm - bottom, 1):g} mm past it")
    if why == fastening.NO_THREAD:
        return f"{who}hole {hole['d_mm']} mm for M{screw.thread_mm:g}: clearance or insert"
    return f"{who}{why}"


def _engaged(body, screw):
    """(the length of thread in the hole of the body, the free depth under the tip): from where
    the axis of the screw leaves the body to where it meets material again."""
    start = sum(screw.through.values())
    reach = screw.length_mm + 6
    rod = cad.placed(cad.cylinder(0.1, -reach, -start), screw.at, screw.axis)
    way, at = along(screw.axis, 1.0), np.array(screw.at)
    spans = sorted((min(t), max(t)) for t in ([way @ (np.array(tuple(vertex)) - at)
                                               for vertex in one.vertices()]
                                              for one in (rod & body.shape).solids()))
    solid = any(low < start - 0.05 and high > start + 0.05 for low, high in spans)
    bottom = start if solid else next((low for low, _ in spans if low >= start - 0.05), None)
    if bottom is None:
        return round(screw.length_mm - start, 2), None
    return round(max(0.0, min(screw.length_mm, bottom) - start), 2), round(bottom - screw.length_mm, 2)


def thin(model, body=None, under=0.8):
    """The walls thinner than under mm: rows with body, mm (the thinnest there), area_mm2 (of
    surface that thin, on both faces), size_mm (extents of the region) and at (the middle
    of the wall at its thinnest), the thinnest first. A ray goes into the material from
    points spread over the surface; where the opposite face is near, parallel to this one
    (not a knife edge) and the spot is at least MIN_PATCH_MM2 big, there is a wall."""
    rows = []
    for name in select(model.bodies, [body] if body else [], "body"):
        rows += _walls(model.bodies[name], under)
    return sorted(rows, key=lambda row: row["mm"])


def _walls(part, under):
    """The regions of a body where the wall is thinner than under."""
    mesh = part.mesh.to_mesh64()
    corners = mesh.vert_properties[:, :3][mesh.tri_verts]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(cross, axis=1) / 2
    normals = cross / np.maximum(2 * area, 1e-12)[:, None]
    chosen = np.repeat(np.arange(len(area)), np.random.default_rng(0).poisson(area / SPACING_MM**2))
    weights = np.random.default_rng(1).dirichlet((1, 1, 1), len(chosen))
    points = np.einsum("ij,ijk->ik", weights, corners[chosen])
    inward = -normals[chosen]
    seen = vtk.vtkStaticCellLocator()
    seen.SetDataSet(pv.PolyData.from_regular_faces(mesh.vert_properties[:, :3], mesh.tri_verts))
    seen.BuildLocator()
    found, ends, widths = [], [], []
    hit, at, ignore, cell = vtk.mutable(0.0), [0.0] * 3, [0.0] * 3, vtk.mutable(0)
    for number, (point, way) in enumerate(zip(points, inward)):
        start = point + way * 1e-3
        if seen.IntersectWithLine(start, start + way * under, 1e-6, hit, at, ignore,
                                  vtk.mutable(0), cell) and hit.get() * under > NOISE_MM \
                and normals[cell.get()] @ way > PARALLEL:
            found.append(number)
            ends.append(at[:])
            widths.append(np.linalg.norm(np.array(at) - point))
    return _regions(part.id, points[found], np.array(ends), np.array(widths))


def _regions(body, points, ends, widths):
    """The patches of thin points that touch, as rows; the small ones are left out."""
    if not len(points):
        return []
    pairs = cKDTree(points).query_pairs(1.6 * SPACING_MM, output_type="ndarray")
    graph = coo_matrix((np.ones(len(pairs)), pairs.T), (len(points),) * 2)
    count, label = connected_components(graph, directed=False)
    rows = []
    for one in range(count):
        here = label == one
        if here.sum() * SPACING_MM**2 < MIN_PATCH_MM2:
            continue
        thinnest = np.argmin(np.where(here, widths, np.inf))
        size = points[here].max(0) - points[here].min(0)
        rows.append(dict(body=body, mm=round(float(widths[thinnest]), 2),
                         area_mm2=round(float(here.sum() * SPACING_MM**2), 1),
                         size_mm="x".join(f"{value:.1f}" for value in size),
                         at=[round(float(v), 2) for v in (points[thinnest] + ends[thinnest]) / 2]))
    return rows


def fit(model, size, at, way, mm=60.0):
    """What a box of size (w, h, d) centred at a point meets going along a way (+X..-Z): the
    rows of sweep. w and h lie across the way, in the order x, y, z; d lies along it."""
    across = [axis for axis in range(3) if axis != "XYZ".index(way[1])]
    dims = dict(zip((*across, "XYZ".index(way[1])), size))
    bounds = tuple(at[axis] + sign * dims[axis] / 2 for axis in range(3) for sign in (-1, 1))
    box = Part(**_fields(Instance("fit:box", bounds)), mesh=triangles.box(bounds))
    rows = sweep(replace(model, bodies={**model.bodies, box.id: box}), [box.id], way, mm)
    return [{key: value for key, value in row.items() if key != "body"} for row in rows]
