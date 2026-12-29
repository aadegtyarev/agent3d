"""Short questions about a model, for an agent's own scripts and for the commands of the
same names (`agent3d overlaps`, `sweep`, `near`, `section`, `holes`, `screws`, `thin`,
`fit`, see their --help).

    model = agent3d.load()
    for row in agent3d.overlaps(model): print(row)
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
import tempfile
import time
from dataclasses import dataclass, fields, replace
from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace

import build123d
import manifold3d
import numpy as np

from . import boxes, cad, common, project as project_, screws as screws_
from .answer import BAD_REQUEST, NOT_FOUND, Refusal
from .boxes import along, box_gap, shifted, swept_box, unit
from .checks import engine, memo, probe, triangles
from .common import select
from .forking import forked
from .part_key import tool_hash
from .printing import layers
from .scene import Instance, State, in_state

LEAST_MM3 = 0.01
"""an overlap smaller than this is the noise of the triangles"""
PRECISION_MM = 0.25
"""how near the first contact of a sweep is named"""
NARROWING = 5
"""halvings of the step to a contact: the mm of the answer is within PRECISION_MM / 2 ** 5"""
BLOCK = 16
"""poses tried together: the parts of the bodies that can meet in them are cut out once"""
STALE_DAYS = 3
"""a mesh file not used for this long is deleted"""


@dataclass(frozen=True)
class Part(Instance):
    """A body of the model: its exact solid (shape), its bounds and its triangles."""
    mesh: object = None
    """a manifold3d.Manifold, kept in .cache/ between runs"""
    slack: float = 0.0
    """how far the triangles may lie from the solid"""


@dataclass(frozen=True)
class Model:
    scene: object
    """as the state draws it"""
    state: State
    bodies: dict
    """name -> Part, those installed in the state"""
    cache: Path


def load(project=".", model=None, params=None, variant=None, state=None):
    """The model of a project as `agent3d list` shows it (--model, --params, --variant): its
    bodies by name in a state, with solids, triangles and bounds. state: left out, the only
    state of the project, else every body, the mated pairs of all states."""
    module = project_.open_project(project)
    scene, states, _ = common.build(module, SimpleNamespace(
        params=params, model=model, variant=variant))
    state = _state(scene, states, state)
    scene = in_state(scene, state)
    cache = Path(module.__file__).parent / ".cache"
    bodies = {one.id: _meshed(one, cache / "meshes") for one in scene.instances
              if one.id in state.installed}
    return Model(scene, state, bodies, cache)


def _state(scene, states, name):
    """The state asked for; left out, the only one, else all bodies in one."""
    own = screws_.declared(states)
    if name is None and len(own) == 1:
        name, = own
    if name is None:
        return State("all", tuple(one.id for one in scene.instances),
                     mated={pair: why for one in states.values() for pair, why in one.mated.items()})
    if name not in states:
        raise Refusal(NOT_FOUND, "no such state of this project", state=name, states=sorted(states))
    return states[name]


def _meshed(one, folder):
    """The body with its triangles, from the cache when its solid is the same."""
    if one.shape is None:
        return Part(**_fields(one), mesh=triangles.box(one.bounds))
    file = one.geometry and folder / f"{one.geometry}-{tool_hash()[:8]}.npz"
    try:
        with np.load(file) as kept:
            mesh = manifold3d.Manifold(manifold3d.Mesh64(kept["corners"], kept["triangles"])), \
                float(kept["deflection"])
        os.utime(file)  # in use
    except Exception:  # none, or a file that is not one: made again
        mesh = triangles.mesh(one.shape)
        if file:
            _keep(file, mesh)
    probe.remember(one.shape, mesh)
    return Part(**_fields(one), mesh=mesh[0], slack=mesh[1])


def _keep(file, mesh):
    """The triangles in a file, written under a name of its own: runs may be parallel."""
    made = mesh[0].to_mesh64()
    file.parent.mkdir(parents=True, exist_ok=True)
    for old in file.parent.glob("*.npz"):  # not used for days: the body has changed since
        if time.time() - old.stat().st_mtime > STALE_DAYS * 86400:
            old.unlink(missing_ok=True)
    handle, name = tempfile.mkstemp(dir=file.parent, suffix=".npz")
    with os.fdopen(handle, "wb") as out:
        np.savez(out, corners=made.vert_properties, triangles=made.tri_verts, deflection=mesh[1])
    os.replace(name, file)


def _fields(one):
    return {field.name: getattr(one, field.name) for field in fields(Instance)}


def _kept(model):
    """What the bodies meet is kept between runs, beside the model."""
    return memo.store(model.cache / "meets.sqlite")


def _pairs(model, names, reach=0.0):
    """The pairs of bodies whose boxes are within reach, those of a named body if any; a body
    that the state excludes is no obstacle."""
    wanted = set(select(model.bodies, names, "body"))
    return [(one, other) for one, other in combinations(model.bodies.values(), 2)
            if (not names or {one.id, other.id} & wanted) and box_gap(one.bounds, other.bounds) <= reach
            and not {one.id, other.id} & model.state.excluded.keys()]


def overlaps(model, *names):
    """The pairs that overlap where they stand: rows with a, b, mm3, depth_mm, at, clears,
    declared (why the model says so, else None) and unknown (what could not be told); the
    undeclared first, the largest first."""
    wanted = set(select(model.bodies, names, "body"))
    with _kept(model):
        found = engine.assembled(model.scene, model.state, limit=LEAST_MM3)
        rows = [_overlap(model.bodies[a], model.bodies[b], evidence)
                for evidence in (*found[engine.WITNESS], *found["mated"], *found[engine.UNRESOLVED])
                for a, b in [evidence["bodies"]]
                if a in model.bodies and b in model.bodies and (not names or {a, b} & wanted)]
    return sorted(rows, key=lambda row: (row["declared"] is not None, -(row["mm3"] or 0)))


def _overlap(one, other, found):
    """The row of a pair: its evidence, and what fixes it."""
    if "overlap_mm3" not in found:  # not told: the solids and the triangles disagree, or an error
        return dict(a=one.id, b=other.id, mm3=None, unknown=found.get("reason", "?"))
    fix = probe.clears(one, other, LEAST_MM3)
    meant = (found.get("declared") or "mated") if "why" in found else None
    return dict(a=one.id, b=other.id, mm3=round(found["overlap_mm3"], 2),
                depth_mm=probe.rest_depth(one, other), at=found["at"],
                clears=fix and f"move {fix['body']} {fix['axis']} {fix['mm']} mm",
                declared=meant and f"{meant}: {found['why']}")


def _meets(one, other, way, mm, from_mm):
    """[mm of the first new contact (0: they overlap from the start, and meet nothing else),
    mm3 shared there, mm3 at the end, the place], or None. The poses are PRECISION_MM apart,
    so that an obstacle 0.3 mm thick is met, but only where the space the body passes meets
    something new. A contact is a piece of the shared volume that does not touch what was
    shared a pose before: that is a rub."""
    travels = np.append(np.arange(0, mm, PRECISION_MM), mm)
    vectors = (travels - from_mm)[:, None] * np.array(along(way, 1.0))
    rest, before, last = None, None, None
    tried = _tried(one, other, way, travels, vectors)
    for number, shared in zip(tried, _shares(one, other, way, vectors[tried])):
        if shared.volume() <= LEAST_MM3:  # nothing, or the noise of the triangles
            before = None
            continue
        was = before if last == number - 1 else None
        new = number and _fresh(one, other, shared, was, vectors[number])
        if new:
            return _earliest(one, other, way, vectors, number, was, shared, new)
        if not number and _sure(shared, one, other, vectors[0]):
            rest = shared
        before, last = shared, number
    return rest and _row(one, other, way, vectors, vectors[0], rest, rest)


def _tried(one, other, way, travels, vectors):
    """The numbers of the poses worth trying: the first, and those at which the body can meet
    a piece of what the space it passes shares with the other that does not touch what they
    share at the start."""
    wanted = np.zeros(len(travels), bool)
    wanted[0] = True
    here, there = _cut(one.mesh, other.mesh, way, vectors[[0, -1]], one.slack + other.slack + 1e-3)
    if not (here.is_empty() or there.is_empty()):
        rest = here.translate(vectors[0]) ^ there
        passed = triangles.swept(here, vectors[-1] - vectors[0]).translate(vectors[0]) ^ there
        for piece in (passed - rest).decompose():
            if piece.volume() > LEAST_MM3:
                mine, its = _cut(here, piece, way, vectors[[0, -1]], 1e-3)
                (a, b), (c, d) = _extent(its, way), _extent(mine, way)
                at = vectors[0] @ unit(way)
                wanted |= (travels >= a - d - at - PRECISION_MM) & (travels <= b - c - at + PRECISION_MM)
    return np.flatnonzero(wanted)


def _extent(mesh, way):
    """The first and the last of a mesh along a way, by its box."""
    low, high = np.array(mesh.bounding_box()).reshape(2, 3)
    along_it = np.array(list(product(*zip(low, high)))) @ unit(way)
    return along_it.min(), along_it.max()


def _fresh(one, other, shared, before, vector):
    """A piece of what is shared that is new: it does not touch what was shared at the pose
    before, and the solids share it."""
    new = shared - before if before else shared
    return new.volume() > LEAST_MM3 and next(
        (piece for piece in new.decompose() if (not before or piece.min_gap(before, 1e-3) > 1e-3)
         and _sure(piece, one, other, vector)), None)


def _earliest(one, other, way, vectors, number, before, shared, new):
    """The contact found at a pose, narrowed down between it and the pose before."""
    low, high = vectors[number - 1:number + 1]
    for _ in range(NARROWING):
        vector = (low + high) / 2
        there, = _shares(one, other, way, vector[None])
        found = _fresh(one, other, there, before, vector)
        low, high, shared, new = (low, vector, there, found) if found else (vector, high, shared, new)
    return _row(one, other, way, vectors, high, shared, new)


def _row(one, other, way, vectors, vector, shared, new):
    """The answer of _meets: found at a pose, with the piece that is new."""
    end, = _shares(one, other, way, vectors[-1:])
    return [round(float(np.linalg.norm(vector - vectors[0])), 2), round(shared.volume(), 2),
            round(end.volume(), 2), probe.point_in(new)]


def _shares(one, other, way, vectors):
    """What the triangles of the two share with one moved by each vector. First the parts of
    both that the whole way can bring together are cut out, then those of each block of poses."""
    pad = one.slack + other.slack + 1e-3
    here, there = _cut(one.mesh, other.mesh, way, vectors, pad)
    for low in range(0, len(vectors), BLOCK):
        block = vectors[low:low + BLOCK]
        near, far = _cut(here, there, way, block, pad)
        for vector in block:
            yield near.translate(vector) ^ far


def _cut(here, there, way, vectors, pad):
    """The parts of two meshes that can meet when the first is moved by these vectors."""
    if here.is_empty() or there.is_empty():
        return here, there
    length = float(np.linalg.norm(vectors[-1] - vectors[0]))
    there = there ^ triangles.box(_padded(swept_box(shifted(_bounds(here), vectors[0]), way, length), pad))
    if there.is_empty():
        return here, there
    return here ^ triangles.box(_padded(swept_box(shifted(_bounds(there), -vectors[0]),
                                                  boxes.opposite(way), length), pad)), there


def _bounds(mesh):
    """The box of triangles as x0, x1, y0, y1, z0, z1."""
    return tuple(np.array(mesh.bounding_box()).reshape(2, 3).T.ravel())


def _padded(bounds, mm):
    return tuple(value + (mm if number % 2 else -mm) for number, value in enumerate(bounds))


def _sure(piece, one, other, where):
    """Do the solids share this piece, found in triangles? Those that are far more than
    their inexactness say so; else the solids are asked, there."""
    slack = one.slack + other.slack
    if piece.volume() - 2 * slack * piece.surface_area() > LEAST_MM3:
        return True
    if piece.volume() <= LEAST_MM3:
        return False
    low, high = np.array(piece.bounding_box()).reshape(2, 3) + np.array([[-1], [1]]) * (2 * slack + 0.01)
    here = lambda part: probe._solid(part).moved(build123d.Location(
        where if part is one else (0, 0, 0)))
    return cad.volume(here(one) & here(other) & cad.box(*np.column_stack((low, high)).ravel())) > LEAST_MM3


def sweep(model, names, way, mm, from_mm=0.0):
    """What the bodies, moved together along a way (+X..-Z or a vector) from where they stand,
    meet first: rows with body, mm (of the first contact; 0: they overlap from the start),
    meets, mm3 (shared there), mm3_at_end and at (the place), the nearest first. from_mm: start
    that far back against the way."""
    moving = select(model.bodies, names, "body")
    reach = {one: swept_box(shifted(model.bodies[one].bounds, along(way, -from_mm)), way, mm)
             for one in moving}
    jobs = [(one, other.id) for one in moving for other in model.bodies.values()
            if other.id not in moving and other.id not in model.state.excluded
            and box_gap(reach[one], other.bounds) == 0]
    done = forked(lambda job: _meets(model.bodies[job[0]], model.bodies[job[1]], way, mm, from_mm),
                  jobs, what="sweeping")
    met = {}
    for (one, other), found in done.items():
        if found:
            met.setdefault(other, []).append((*found, one))
    rows = {other: min(found, key=lambda row: (row[0] == 0, row[0]))  # a contact, else the overlap
            for other, found in met.items()}  # at the start, of the nearest body that moves
    return [dict(body=body, mm=first, meets=other, mm3=shared, mm3_at_end=end, at=place)
            for other, (first, shared, end, place, body) in
            sorted(rows.items(), key=lambda row: row[1][0])]


def near(model, first=None, second=None, under=5.0):
    """The pairs closer than under mm (a named pair whatever the gap): rows with a, b, gap_mm
    and the nearest point of each; the closest first."""
    named = [name for name in (first, second) if name]
    pairs = [(model.bodies[select(model.bodies, [first], "body")[0]],
              model.bodies[select(model.bodies, [second], "body")[0]])] if second else [
        pair for pair in _pairs(model, named, under) if _closer(*pair, under)]
    with _kept(model):
        found = [(*probe.nearest(one, other), one, other) for one, other in pairs]
    return sorted((dict(a=one.id, b=other.id, gap_mm=round(gap, 2), a_at=here, b_at=there)
                   for gap, here, there, one, other in found
                   if second or probe.TOUCH_MM < gap < under),
                  key=lambda row: row["gap_mm"])


def _closer(one, other, under):
    """Can the solids be closer than under? The triangles tell, the solids then measure."""
    slack = one.slack + other.slack
    return one.mesh.min_gap(other.mesh, under + slack) <= under + slack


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
    shape = probe._solid(model.bodies[select(model.bodies, [body], "body")[0]])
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
