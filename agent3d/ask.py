"""Short questions about a model, for an agent's own scripts and for the commands of the
same names (`agent3d overlaps`, `sweep`, `near`, `section`, `holes`, `screws`, `thin`,
`fit`, see their --help).

    model = agent3d.load()
    for row in agent3d.overlaps(model): print(row)
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import os
import tempfile
import time
from dataclasses import dataclass, fields, replace
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import build123d
import manifold3d
import numpy as np
import pyvista as pv
import vtk
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .cachedir import cache_of
from . import boxes, cad, common, fastening, project as project_
from .answer import BAD_REQUEST, NOT_FOUND, Refusal
from .boxes import along, box_gap, shifted, swept_box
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
GROWTH = 0.05
"""a share at the start that is this much larger a step on is no rub but a contact"""
ONWARD_MM = 1.0
"""a contact is weighed by what the bodies share this much further on: a graze stays small,
a wall in the way grows"""
BLOCK = 16
"""poses tried together: the parts of the bodies that can meet in them are cut out once"""
STALE_DAYS = 3
"""a mesh file not used for this long is deleted"""
THREAD_WALL_MM = 0.8
"""a wall thinner than this beside a self-tapping thread is split by the screw"""
WALL_CAP_MM = 2.0
"""`screws` measures the wall round a thread up to this"""
WALL_ANGLE = 15
"""degrees between the rays across a screw"""
SPACING_MM = 0.5
"""how far apart the points are that `thin` feels the wall at"""
MIN_PATCH_MM2 = 1.0
"""a wall thinner than asked over less than this is a nick, not a wall"""
ACROSS = 0.3
"""an axis a wall is thin along has at least this share of the way through it"""
NOISE_MM = 0.02
MISSED_MM = 0.3
"""a hole this far off the axis of a screw is not the hole of that screw"""
PARALLEL = 0.9
"""cos of the most the far face may lean: a wedge, taper or chamfer edge is not a wall"""
AT_LIMIT_MM = 0.01
"""a wall drawn at the limit is not thinner than it, within this"""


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
    """shared by the worktrees of a repository (cachedir)"""
    folder: Path = None
    """the project's own, where its plugins are"""


def load(project=".", model=None, params=None, variant=None, state=None):
    """The model of a project as `agent3d list` shows it (--model, --params, --variant): its
    bodies by name in a state, with solids, triangles and bounds. state: left out, the only
    state of the project; a project with several is refused, naming them."""
    module = project_.open_project(project)
    scene, states, _ = common.build(module, SimpleNamespace(
        params=params, model=model, variant=variant))
    return in_one_state(module, scene, states, state)


def in_one_state(module, scene, states, state):
    """The model of a state of a project that is built already."""
    state = _state(scene, states, state)
    scene = in_state(scene, state)
    folder = Path(module.__file__).parent
    cache = cache_of(folder)
    bodies = {one.id: _meshed(one, cache / "meshes") for one in scene.instances
              if one.id in state.installed}
    return Model(scene, state, bodies, cache, folder)


def _state(scene, states, name):
    """The state asked for; left out, the only one: a project with several is not judged with
    every body at once."""
    own = fastening.declared(states)
    if name is None and len(own) == 1:
        name, = own
    if name is None:
        raise Refusal(BAD_REQUEST, "the project has several states: name one with --state",
                      states=sorted(own))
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
            with contextlib.suppress(OSError):  # a parallel run renamed or removed a file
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
    kind and why (what the model declares of the pair: glued, slides, snaps or mated, and why;
    else None), declared (both as one string) and unknown (what could not be told); the
    undeclared first, the largest first."""
    wanted = set(select(model.bodies, names, "body"))
    with _kept(model):
        found = engine.assembled(model.scene, model.state, limit=LEAST_MM3)
        rows = [_overlap(model, evidence) for evidence in
                (*found[engine.WITNESS], *found["mated"], *found[engine.UNRESOLVED])
                if not evidence["bodies"] or (set(evidence["bodies"]) <= model.bodies.keys()
                                              and (not names or set(evidence["bodies"]) & wanted))]
    return sorted(rows, key=lambda row: (row["declared"] is not None, -(row["mm3"] or 0)))


def _overlap(model, found):
    """The row of a pair: its evidence, and what fixes it. A pair that could not be told (the
    solids and the triangles disagree, a CAD error), or a problem of the state that names no
    pair (a is None), is a row with mm3 None and unknown: what is not known."""
    a, b = found["bodies"] or (None, None)
    if "overlap_mm3" not in found:
        return dict(a=a, b=b, mm3=None, kind=None, why=None, declared=None,
                    unknown=found.get("reason", "?"))
    one, other = model.bodies[a], model.bodies[b]
    fix = probe.clears(one, other, LEAST_MM3)
    move = fix and f"move {fix['body']} {fix['axis']} {fix['mm']} mm"
    if fix:  # the far face is met further on: it sits off-centre in an opening, not in a fit
        small, big = (one, other) if one.id == fix["body"] else (other, one)
        middle = probe.centred(small, big, fix["axis"], fix["mm"], LEAST_MM3)
        move += "" if middle is None else f" ({middle} centres)"
    kind = (found.get("declared") or "mated") if "why" in found else None
    return dict(a=one.id, b=other.id, mm3=round(found["overlap_mm3"], 2),
                depth_mm=probe.rest_depth(one, other), at=found["at"],
                clears=move, kind=kind, why=found.get("why"),
                declared=kind and f"{kind}: {found['why']}")


def _meets(one, other, way, mm, from_mm):
    """[mm of the first new contact (0: they overlap from the start, and meet nothing else),
    mm3 shared ONWARD_MM further on, mm3 at the end, the place], or None. The poses are
    PRECISION_MM apart, so that an obstacle 0.3 mm thick is met. What the bodies share at the start is the rub:
    the pieces of the obstacle that the strip it sweeps along the way cuts, and that touch
    it, are taken off, and the first pose that meets the rest is the contact. A rub that
    grows in the first step is a contact at once."""
    travels = np.append(np.arange(0, mm, PRECISION_MM), mm)
    vectors = (travels - from_mm)[:, None] * np.array(along(way, 1.0))
    rub = _confirmed(next(_shares(one, other, way, vectors[:1])), one, other, vectors[0])
    left = other
    if not rub.is_empty():
        grown, = _shares(one, other, way, vectors[1:2])
        if grown.volume() - rub.volume() > max(LEAST_MM3, GROWTH * rub.volume()):  # a contact at once
            return _row(one, other, other, way, vectors, vectors[1], _confirmed(grown - rub, one, other, vectors[1]))
        strip = triangles.swept(rub, vectors[-1] - vectors[0]) ^ other.mesh
        rubbed = triangles.joined([piece for piece in strip.decompose() if piece.min_gap(rub, 1e-3) < 1e-3])
        left = replace(other, mesh=other.mesh - rubbed)
    for number, shared in enumerate(_shares(one, left, way, vectors[1:]), 1):
        new = _confirmed(shared, one, other, vectors[number])
        if not new.is_empty():
            return _earliest(one, other, left, way, vectors, number, new)
    return None if rub.is_empty() else _row(one, other, other, way, vectors, vectors[0], rub)


def _confirmed(shared, one, other, vector):
    """The pieces of what is shared that the solids confirm; the noise of the triangles is not."""
    return triangles.joined([piece for piece in shared.decompose() if piece.volume() > LEAST_MM3
                             and _sure(piece, one, other, vector)])


def _earliest(one, other, left, way, vectors, number, new):
    """The contact found at a pose, narrowed down between it and the pose before."""
    low, high = vectors[number - 1:number + 1]
    for _ in range(NARROWING):
        vector = (low + high) / 2
        there, = _shares(one, left, way, vector[None])
        found = _confirmed(there, one, other, vector)
        low, high, new = (low, vector, found) if not found.is_empty() else (vector, high, new)
    return _row(one, other, left, way, vectors, high, new)


def _row(one, other, obstacle, way, vectors, vector, new):
    """The answer of _meets: found at a pose, with the piece that is new; what the moving body
    shares with the obstacle (the rub taken off) ONWARD_MM further on, the end at most, and
    with the whole other body at the end."""
    gone, length = np.linalg.norm(vector - vectors[0]), np.linalg.norm(vectors[-1] - vectors[0])
    onward = vectors[0] + (vectors[-1] - vectors[0]) * min(1.0, (gone + ONWARD_MM) / length)
    on, = _shares(one, obstacle, way, onward[None])
    end, = _shares(one, other, way, vectors[-1:])
    return [round(float(gone), 2), round(on.volume(), 2), round(end.volume(), 2), probe.point_in(new)]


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
    here = lambda part: probe.solid(part).moved(build123d.Location(
        where if part is one else (0, 0, 0)))
    return cad.volume(here(one) & here(other) & cad.box(*np.column_stack((low, high)).ravel())) > LEAST_MM3


def sweep(model, names, way, mm, from_mm=0.0):
    """What the bodies, moved together along a way (+X..-Z or a vector) from where they stand,
    meet first: rows with body, mm (of the first contact; 0: they overlap from the start),
    meets, mm3_1mm_on (shared ONWARD_MM further on), mm3_at_end and at (the place), the nearest first. from_mm: start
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
    return [dict(body=body, mm=first, meets=other, mm3_1mm_on=shared, mm3_at_end=end, at=place)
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


def cut_plane(text):
    """(the axis number, the height) of a plane written like "Y=75"."""
    name, _, value = text.lower().partition("=")
    try:
        return "xyz".index(name.strip()), float(value)
    except ValueError:
        raise Refusal(BAD_REQUEST, f'a plane is written like "Y=75", not {text!r}') from None


def rings(part, axis, height):
    """(the axes of the columns, the closed rings of the cut of a body at the height on the
    axis): the first two axes are the columns of a ring; a hole runs the other way."""
    order, flat = _turned(part, axis)
    return order, flat.slice(height).to_polygons()


def section(model, plane, bodies=()):
    """The closed loops of the cut by a plane such as "Y=75": rows with body, loop (outer or
    hole), w_mm, h_mm, range (the two axes), d_mm (if round) and area_mm2; the widest first."""
    axis, height = cut_plane(plane)
    rows = []
    for part in (model.bodies[one] for one in select(model.bodies, bodies, "body")):
        if not part.bounds[2 * axis] <= height <= part.bounds[2 * axis + 1]:
            continue
        order, found = rings(part, axis, height)
        rows += [_loop(part.id, order, ring) for ring in found]
    return sorted(rows, key=lambda row: -max(row["w_mm"], row["h_mm"]))


def _loop(body, order, ring):
    """One loop of a cut as a row; the axes in the order x, y, z."""
    area = layers.signed(ring)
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
    shape = probe.solid(model.bodies[select(model.bodies, [body], "body")[0]])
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
    rows = [_hole(shape, group, near) for group in _coaxial(shape, found)]
    rows = [row for row in rows if row and (not under_mm or row["d_mm"] < under_mm)]
    return sorted(rows, key=lambda row: row.get("dist_mm", 0))


def _coaxial(shape, faces):
    """The cylinders on one axis, together where nothing solid lies between them."""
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
    return [run for group in groups for run in _runs(shape, group)]


def _runs(shape, group):
    """The cylinders of one axis in runs; a solid on the axis between two parts them."""
    point, here = group[0][:2]
    runs, reach = [], None
    for one in sorted(group, key=lambda one: one[4]):
        middle = None if reach is None else (reach + one[4]) / 2
        if reach is None or (one[4] > reach + 1e-3 and shape.is_inside(tuple(point + here * middle))):
            runs.append([])
        runs[-1].append(one)
        reach = one[5] if reach is None else max(reach, one[5])
    return runs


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
    """Every Screw that stands in the state with the bodies it goes through and into: rows
    with screw, into, engaged_mm (thread in the hole),
    tip_mm (free depth left under the tip, negative: how far it is in solid material, None:
    open through), wall_mm (the thinnest wall of the body round the thread, none: 2 mm or
    more, or not measured) and faults (what is wrong, with what was measured: a hole that is too deep or
    too narrow, a hole off the axis, a head that does not rest); the screws with faults first."""
    rows, surfaces = [], {}
    for screw in model.scene.screws:
        if screw.id in model.state.absent or not {screw.into, *screw.through} <= model.bodies.keys():
            continue
        bad = fastening.faults(model.scene, screw, fastening.screw_part(cad, screw))
        engaged, tip, met = _engaged(model, screw)
        faults = [_measured(model, screw, body, why) for body, why in bad]
        if tip is not None and tip < 0 and not faults:  # e.g. under a heat-set insert
            faults = [f"the tip goes {-tip:g} mm into {met}, past the hole of {screw.into}"]
        into = model.bodies[screw.into]
        measured = not (into.body and (into.body.made in ("bought", "machined", "virtual") or into.body.thread))
        if measured and screw.into not in surfaces:
            surfaces[screw.into] = _surface(into)
        wall, at = _wall(surfaces[screw.into], screw, engaged) if measured else (None, None)
        if wall is not None and wall < THREAD_WALL_MM:
            faults.append(f"wall {wall:.2f} mm beside the thread at "
                          f"{', '.join(f'{v:.2f}' for v in at)}: the screw splits it")
        rows.append(dict(screw=screw.id, into=screw.into, engaged_mm=engaged, tip_mm=tip,
                         wall_mm=wall and round(wall, 2), faults=faults))
    return sorted(rows, key=lambda row: not row["faults"])


def _surface(part):
    """(corners of the triangles, their cross products, a locator of the first hit)."""
    mesh = part.mesh.to_mesh64()
    corners = mesh.vert_properties[:, :3][mesh.tri_verts]
    locator = vtk.vtkStaticCellLocator()
    locator.SetDataSet(pv.PolyData.from_regular_faces(mesh.vert_properties[:, :3], mesh.tri_verts))
    locator.BuildLocator()
    return corners, np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), locator


def _first(locator, start, end):
    """(point, cell) of the first face a segment meets, or None."""
    at, cell = [0.0] * 3, vtk.mutable(0)
    if locator.IntersectWithLine(start, end, 1e-6, vtk.mutable(0.0), at, [0.0] * 3, vtk.mutable(0), cell):
        return np.array(at), cell.get()


def _wall(surface, screw, engaged):
    """(mm, middle) of the thinnest wall the thread cuts: rays across the axis along the engaged
    length; a ray counts when its first hit enters the material within the radius of the
    thread, and the wall is the way to the second hit; None when 2 mm or more or no such ray."""
    _, cross, locator = surface
    axis, at = np.array(along(screw.axis, 1.0)), np.array(screw.at)
    across = np.cross(axis, [1, 0, 0] if abs(axis[0]) < 0.9 else [0, 1, 0])
    across /= np.linalg.norm(across)
    best, middle = WALL_CAP_MM, None
    start = sum(screw.through.values())
    for height in np.arange(start + 0.25, start + engaged, 0.5):
        for angle in np.radians(np.arange(0, 360, WALL_ANGLE)):
            way = np.cos(angle) * across + np.sin(angle) * np.cross(axis, across)
            origin = at + axis * height
            near = _first(locator, origin, origin + way * screw.thread_mm / 2)
            if near is None or cross[near[1]] @ way > 0:
                continue
            far = _first(locator, near[0] + way * 1e-3, origin + way * (screw.thread_mm / 2 + WALL_CAP_MM))
            if far is not None and (width := np.linalg.norm(far[0] - near[0])) < best:
                best, middle = width, (near[0] + far[0]) / 2
    return (None, None) if middle is None else (best, middle.tolist())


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
        return (f"{who}hole {hole['d_mm']} mm for M{screw.thread_mm:g}: clearance or insert; an insert is drawn "
                'as the body the screw goes into (Body(made="bought", thread=True))')
    return f"{who}{why}"


def _engaged(model, screw):
    """(the length of thread before material meets the axis, the free depth under the tip, the
    body met): the axis of the screw from where its through bodies end, against every body of
    the model but the screws."""
    start = sum(screw.through.values())
    rod = cad.placed(cad.cylinder(0.1, -(screw.length_mm + 6), -start), screw.at, screw.axis)
    box = rod.bounding_box()
    reach = (box.min.X, box.max.X, box.min.Y, box.max.Y, box.min.Z, box.max.Z)
    way, at = along(screw.axis, 1.0), np.array(screw.at)
    skip = {one.id for one in model.scene.screws} | model.state.excluded.keys()
    met = [(max(low, start), name) for name, part in model.bodies.items()
           if name not in skip and box_gap(reach, part.bounds) == 0
           for low, high in _spans(rod & probe.solid(part), way, at) if high > start + 0.05]
    if not met:
        return round(screw.length_mm - start, 2), None, None
    bottom, name = min(met)
    return round(max(0.0, min(screw.length_mm, bottom) - start), 2), round(bottom - screw.length_mm, 2), name


def _spans(shape, way, at):
    """(first, last) along a way from a point, of each solid of a shape."""
    ends = ([way @ (np.array(tuple(vertex)) - at) for vertex in one.vertices()]
            for one in shape.solids())
    return [(min(t), max(t)) for t in ends]


def thin(model, body=None, under=0.8):
    """The walls thinner than under mm: rows with body, mm (the thinnest there), across (the
    axes the wall is thin along at its thinnest point), area_mm2 (of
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
    corners, cross, seen = _surface(part)
    area = np.linalg.norm(cross, axis=1) / 2
    normals = cross / np.maximum(2 * area, 1e-12)[:, None]
    chosen = np.repeat(np.arange(len(area)), np.random.default_rng(0).poisson(area / SPACING_MM**2))
    weights = np.random.default_rng(1).dirichlet((1, 1, 1), len(chosen))
    points = np.einsum("ij,ijk->ik", weights, corners[chosen])
    inward = -normals[chosen]
    found, ends, widths = [], [], []
    hit, at, ignore, cell = vtk.mutable(0.0), [0.0] * 3, [0.0] * 3, vtk.mutable(0)
    for number, (point, way) in enumerate(zip(points, inward)):
        start = point + way * 1e-3
        if seen.IntersectWithLine(start, point + way * (under - AT_LIMIT_MM), 1e-6, hit, at, ignore,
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
        way = (ends[thinnest] - points[thinnest]) / widths[thinnest]
        rows.append(dict(body=body, mm=round(float(widths[thinnest]), 2),
                         across="".join(axis for axis, part in zip("XYZ", way) if abs(part) > ACROSS),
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
