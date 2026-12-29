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

from . import cad, project as project_, screws as screws_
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
    open through), head (sits or floats) and faults (what screws.faults says else)."""
    rows = []
    for screw in model.scene.screws:
        part = screws_._part(cad, screw)
        bad = [(body, why) for body, why in screws_.faults(model.scene, screw, part)]
        engaged, tip = _engaged(model.bodies[screw.into], screw)
        rows.append(dict(screw=screw.id, into=screw.into, engaged_mm=engaged, tip_mm=tip,
                         head="floats" if any(why.startswith("the head") for _, why in bad)
                         else "sits",
                         faults=[f"{body}: {why}" for body, why in bad
                                 if not why.startswith("the head")]))
    return rows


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


def thin(model, body=None, under=0.8, step=0.5):
    """The places thinner than under mm, also the walls around holes: rows with body, mm (the
    thickness there) and at, the thinnest first. Walls are looked for in cuts of step mm along
    every axis; one that lasts under 1 mm along the cut is left out."""
    jobs = [(name, axis) for name in select(model.bodies, [body] if body else [], "body")
            for axis in range(4)]  # three cuts across the axes, and the holes
    done = forked(lambda job: _thin(model, *job, under, step) if job[1] < 3
                  else _round_holes(model, job[0], under), jobs, what="slicing")
    rows = sorted((row for found in done.values() for row in found), key=lambda row: row["mm"])
    return [row for number, row in enumerate(rows)
            if not any(other["body"] == row["body"] and np.linalg.norm(
                np.array(other["at"]) - row["at"]) < 1.5 for other in rows[:number])]


def _thin(model, name, axis, under, step):
    """The thin walls of a body found in its cuts across one axis."""
    part = model.bodies[name]
    order, flat = _turned(part, axis)
    low, high = flat.bounding_box()[2], flat.bounding_box()[5]
    heights = np.arange(step / 2, high - low, step)
    flat = flat.translate((0, 0, -low))
    rows = []
    for one in layers.narrow((heights, step, [flat.slice(float(z)) for z in heights]),
                             under, "thin_wall"):
        at = np.zeros(3)
        at[order] = (*one["at"][:2], one["at"][2] + low)
        rows.append(dict(body=part.id, mm=one["value_mm"], at=[round(float(v), 2) for v in at]))
    return rows


def _round_holes(model, name, under):
    """The walls round the holes of a body that are thinner than under: a short wall (the
    neck between a hole and a slot) escapes the cuts above. Each straight hole is cut across
    its axis at four depths; the wall is how far the hole must grow to touch other air."""
    part, rows = model.bodies[name], []
    for hole in holes(model, name):
        axis = int(np.argmax(np.abs(hole["axis"])))
        if abs(hole["axis"][axis]) < 0.999:
            continue
        order, flat = _turned(part, axis)
        for share in (0.12, 0.37, 0.62, 0.87):
            level = hole["at"][axis] + share * hole["depth_mm"] * np.sign(hole["axis"][axis])
            centre = [hole["at"][one] for one in order[:2]]
            wall = _wall(flat.slice(float(level)), centre, under)
            if wall is not None:
                at = [hole["at"][one] for one in range(3)]
                at[axis] = round(float(level), 2)
                rows.append(dict(body=name, mm=wall, at=at))
    return rows


def _wall(section, centre, under):
    """The thinnest wall between the hole round a point and other air, if under: found by
    growing the hole until it meets the air."""
    x0, y0, x1, y1 = section.bounds()
    air = manifold3d.CrossSection.square((x1 - x0 + 4, y1 - y0 + 4)).translate((x0 - 2, y0 - 2)) - section
    dot = manifold3d.CrossSection.square((0.02, 0.02), True).translate(centre)
    pieces = air.decompose()
    hole = [one for one in pieces if not (one ^ dot).is_empty()]
    others = [one for one in pieces if (one ^ dot).is_empty()]
    if not hole or not others:
        return None
    rest = others[0].area() and manifold3d.CrossSection.batch_boolean(others, manifold3d.OpType.Add)
    grown = lambda mm: hole[0].offset(mm, manifold3d.JoinType.Round, 2.0, 32)
    if (grown(under) ^ rest).is_empty():
        return None
    low, high = 0.0, under
    for _ in range(8):
        middle = (low + high) / 2
        low, high = (middle, high) if (grown(middle) ^ rest).is_empty() else (low, middle)
    return round(high, 2)


def fit(model, size, at, way, mm=60.0):
    """What a box of size (w, h, d) centred at a point meets going along a way (+X..-Z): the
    rows of sweep. w and h lie across the way, in the order x, y, z; d lies along it."""
    across = [axis for axis in range(3) if axis != "XYZ".index(way[1])]
    dims = dict(zip((*across, "XYZ".index(way[1])), size))
    bounds = tuple(at[axis] + sign * dims[axis] / 2 for axis in range(3) for sign in (-1, 1))
    box = Part(**_fields(Instance("fit:box", bounds)), mesh=triangles.box(bounds))
    rows = sweep(replace(model, bodies={**model.bodies, box.id: box}), [box.id], way, mm)
    return [{key: value for key, value in row.items() if key != "body"} for row in rows]
