"""GROUPS of model3d.py: named sets of bodies, and the envelope boxes that keep them in place
(guide/sketch.md)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace

from . import fastening
from .answer import Refusal
from .boxes import validate_box
from .scene import Group, in_state

TOL_MM = 0.1
"""how far a body may stick out of an envelope"""


def declared(module, model, scene, states):
    """(the groups of GROUPS for this model, as {name: Group} with `bodies` filled, and the
    findings of their envelopes): GROUPS is {name: Group} or {model: {name: Group}}. Refused at
    load: a member that matches nothing, a cycle of groups, a body in two groups that do not
    contain each other, a group named as a body."""
    found = getattr(module, "GROUPS", {})
    if found and all(isinstance(one, dict) for one in found.values()):
        found = found.get(model, {})
    ids = [part.id for part in scene.instances]
    for name, group in found.items():
        if not (isinstance(group, Group) and isinstance(group.members, (tuple, list)) and group.members
                and all(isinstance(one, str) for one in group.members)):
            raise ValueError(f"GROUPS[{name!r}] is Group((member, ...), box=None): a member is a body ID, "
                             "a pattern or the name of another group")
        if name in ids:
            raise ValueError(f"GROUPS[{name!r}] is also a body: drop the sketch body {name!r} when you "
                             f"declare its group {name!r}")
        if group.box is not None:
            validate_box(tuple(group.box))
    found = _resolved(found, ids)
    for one, other in [(a, b) for a in found for b in found if a < b]:
        if other not in found[one].nested and one not in found[other].nested and (
                twice := set(found[one].bodies) & set(found[other].bodies)):
            raise ValueError(f"GROUPS: {sorted(twice)[0]!r} is in {one!r} and in {other!r}, which do not "
                             "contain each other: put it in one, or one group into the other")
    return found, _problems(found, scene, states)


def _resolved(groups, ids):
    """The groups with `bodies` (IDs at any depth) and `nested` (groups inside, at any depth)."""
    from .common import select
    done = {}

    def walk(name, path):
        if name in path:
            raise ValueError(f"GROUPS: a cycle of groups: {' > '.join([*path[path.index(name):], name])}")
        if name not in done:
            bodies, nested = [], set()
            for item in groups[name].members:
                if item in groups:
                    inner = walk(item, [*path, name])
                    bodies, nested = bodies + list(inner.bodies), nested | {item} | inner.nested
                    continue
                try:
                    bodies += select(ids, [item], "body")
                except Refusal:
                    raise ValueError(f"GROUPS[{name!r}]: {item!r} is neither a group nor matches a body") from None
            group = groups[name]
            done[name] = replace(group, members=tuple(group.members), box=group.box and tuple(group.box),
                                 bodies=tuple(dict.fromkeys(bodies)), nested=frozenset(nested))
        return done[name]

    return {name: walk(name, []) for name in groups}


def _problems(groups, scene, states):
    """[(text, kind, names)]: a body of a group that sticks out of its box. By the bounds of the
    bodies installed in the first declared state, as that state holds them: no solids."""
    if not any(group.box for group in groups.values()):
        return ()
    state = next(iter(fastening.declared(states).values()))
    bounds = {part.id: part.bounds for part in in_state(scene, state).instances if part.id in state.installed}
    rows = []
    for name, group in ((name, group) for name, group in groups.items() if group.box):
        for body in filter(bounds.get, group.bodies):
            out = [(mm, side) for side, mm in _sides(bounds[body], group.box) if mm > TOL_MM]
            if out:
                rows.append((f"{body} sticks out of {name}'s envelope by "
                             + " and ".join(f"{mm:.1f} mm at {side}" for mm, side in out)
                             + ": shrink or move it, or grow the box if the owner agrees", "envelope", (body, name)))
    return tuple(rows)


def _sides(bounds, box):
    """[(side, how far the bounds stick out of the box there, mm)] of the six sides."""
    for axis in range(3):
        yield f"+{'XYZ'[axis]}", bounds[2 * axis + 1] - box[2 * axis + 1]
        yield f"-{'XYZ'[axis]}", box[2 * axis] - bounds[2 * axis]
