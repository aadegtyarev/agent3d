"""Short questions about a model, for an agent's own scripts and for the commands of the
same names (`agent3d overlaps`, `sweep`, `near`, see their --help).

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

from . import cad, project as project_
from .boxes import along, box_gap, shifted, swept_box
from .checks import engine, memo, probe, triangles
from .common import select
from .part_key import tool_hash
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
