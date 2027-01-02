"""GROUPS of model3d.py: named sets of bodies, and the envelope boxes that keep them in place
(guide/sketch.md)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from fnmatch import fnmatch
from itertools import combinations

from .boxes import validate_box
from .scene import Group

TOL_MM = 0.1
"""how far a body may stick out of an envelope, and how deep two envelopes may overlap"""


def declared(module, model, scene):
    """GROUPS of the project for this model ({name: Group}, or {model: {name: Group}}), refused
    at load if a member matches nothing, the groups make a cycle or a body is in two groups
    that do not contain each other."""
    found = getattr(module, "GROUPS", {})
    if found and all(isinstance(one, dict) for one in found.values()):
        found = found.get(model, {})
    ids = {part.id for part in scene.instances}
    for name, group in found.items():
        if not (isinstance(group, Group) and isinstance(group.members, (tuple, list)) and group.members
                and all(isinstance(one, str) for one in group.members)):
            raise ValueError(f"GROUPS[{name!r}] is Group((member, ...), box=None): a member is a body ID, "
                             "a pattern or the name of another group")
        if name in ids:
            raise ValueError(f"GROUPS[{name!r}] is also a body: the parts replace the sketch body, "
                             "drop it when its group is declared")
        if group.box is not None:
            validate_box(tuple(group.box))
    found = {name: Group(tuple(group.members), group.box and tuple(group.box)) for name, group in found.items()}
    below = _resolve(found, ids)
    for one, other in combinations(found, 2):
        if other not in below[one][1] and one not in below[other][1] and (
                twice := set(below[one][0]) & set(below[other][0])):
            raise ValueError(f"GROUPS: {sorted(twice)[0]!r} is in {one!r} and in {other!r}, which do not "
                             "contain each other: put it in one, or one group into the other")
    return found


def _resolve(groups, ids):
    """{group: (its body IDs at any depth, the groups nested in it at any depth)}."""
    done = {}

    def walk(name, path):
        if name in path:
            raise ValueError(f"GROUPS: a cycle of groups: {' > '.join([*path[path.index(name):], name])}")
        if name not in done:
            bodies, nested = [], set()
            for item in groups[name].members:
                if item in groups:
                    inner = walk(item, [*path, name])
                    bodies, nested = bodies + inner[0], nested | {item} | inner[1]
                elif found := [one for one in ids if one == item or fnmatch(one, item)]:
                    bodies += found
                else:
                    raise ValueError(f"GROUPS[{name!r}]: {item!r} is neither a group nor matches a body")
            done[name] = (list(dict.fromkeys(sorted(bodies))), nested)
        return done[name]

    for name in groups:
        walk(name, [])
    return done


def bodies_of(scene, name):
    """The IDs of the bodies of a group, at any depth."""
    return _resolve(scene.groups, [part.id for part in scene.instances])[name][0]


def problems(scene):
    """[(text, kind, names)] of the envelopes: a body of a group that sticks out of its box,
    two boxes of groups that do not contain each other that overlap. By the bounds of the
    bodies as the scene holds them: no solids."""
    bounds = {part.id: part.bounds for part in scene.instances}
    below = _resolve(scene.groups, list(bounds))
    boxed = {name: group.box for name, group in scene.groups.items() if group.box}
    rows = []
    for name, box in boxed.items():
        for body in below[name][0]:
            out = [(mm, f"{'+' if high else '-'}{'XYZ'[axis]}") for axis in range(3) for high in (1, 0)
                   if (mm := bounds[body][2 * axis + 1] - box[2 * axis + 1] if high
                       else box[2 * axis] - bounds[body][2 * axis]) > TOL_MM]
            if out:
                rows.append((f"{body} sticks out of {name}'s envelope by "
                             + " and ".join(f"{mm:.1f} mm at {side}" for mm, side in out)
                             + ": shrink it, or grow the box in the layout module if the owner agrees",
                             "envelope", (body, name)))
    for one, other in combinations(boxed, 2):
        if other in below[one][1] or one in below[other][1]:
            continue
        depth, axis = min((min(boxed[one][2 * a + 1], boxed[other][2 * a + 1])
                           - max(boxed[one][2 * a], boxed[other][2 * a]), "XYZ"[a]) for a in range(3))
        if depth > TOL_MM:
            rows.append((f"{one} and {other} envelopes overlap by {round(depth, 1):g} mm along {axis}",
                         "envelopes overlap", (one, other)))
    return rows
