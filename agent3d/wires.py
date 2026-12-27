"""Wires: a project gives a few points and a thickness (cad.wire), and the body
is checked like any other; here is what a flexible body needs on top: the path
and its corners, the contact at its ends, what follows a moving end, and the
request `wire:ID` about bend and length. No routing, no sagging, no physics.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace

WIRE = "wire:"
"""the requests the tool adds itself, one per wire"""
BEND = {"wire": (4, "PVC or silicone hook-up wire, fixed"),
        "cable": (5, "multicore cable such as USB, fixed"),
        "ffc": (10, "flat flexible cable, fixed")}
"""kind -> (the smallest inside bend radius in diameters, or thicknesses of a
ribbon; of what): the sources are in guide/wires.md"""
REACH_MM = 0.5
"""how far an end point may be from the body it goes into"""


def route(points, radius):
    """The path through the points with its corners rounded to the radius of the
    centreline: (points without the straight ones, radius of every corner, straight
    mm before and after every corner, length). A corner whose legs are too short
    for the radius gets the largest one that fits."""
    kept = _corners_only(points)
    legs = [math.dist(a, b) for a, b in zip(kept, kept[1:])]
    turns = [_turn(*three) for three in zip(kept, kept[1:], kept[2:])]
    needs = [0.0, *(radius * math.tan(turn / 2) for turn in turns), 0.0]
    # A hair under the fit: two arcs that meet would leave a leg of no length.
    scales = [min(1.0, 0.9999 * leg / (a + b)) if a + b else 1.0
              for leg, a, b in zip(legs, needs, needs[1:])]
    radii = [radius * min(pair) for pair in zip(scales, scales[1:])]
    cuts = [0.0, *(r * math.tan(turn / 2) for r, turn in zip(radii, turns)), 0.0]
    straight = [leg - a - b for leg, a, b in zip(legs, cuts, cuts[1:])]
    length = sum(straight) + sum(r * turn for r, turn in zip(radii, turns))
    return kept, radii, straight, length


def _turn(a, b, c):
    """By how many radians the path turns at b."""
    one, other = _unit(a, b), _unit(b, c)
    return math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(one, other)))))


def _unit(a, b):
    length = math.dist(a, b)
    return tuple((y - x) / length for x, y in zip(a, b))


def _corners_only(points):
    """The points without repeats and without those on a straight line."""
    kept = [points[0]]
    for point in points[1:]:
        if math.dist(kept[-1], point) < 1e-6:
            continue
        if len(kept) > 1:
            turn = _turn(kept[-2], kept[-1], point)
            if turn > math.pi - 1e-3:
                raise ValueError(f"the path folds back on itself at {kept[-1]}: give two "
                                 "points for a U-turn")
            if turn < 1e-4:
                kept.pop()
        kept.append(point)
    if len(kept) < 2:
        raise ValueError("a wire needs two different points")
    return kept


def expand(scene, states, requests):
    """(states, requests) where every wire of the scene has its place: a state
    that does not mention it installs it when both its end bodies are."""
    wires = tuple(part for part in scene.instances if part.wire)
    if not wires:
        return states, requests
    ids = {part.id for part in scene.instances}
    for part in wires:
        unknown = set(part.wire.ends) - ids - {None}
        if unknown or part.id in part.wire.ends:
            raise ValueError(f"wire {part.id!r}: ends are two other bodies of the scene or "
                             f"None, not {list(part.wire.ends)}")
    states = {name: _placed(state, wires) for name, state in states.items()}
    return states, {name: _with(request, wires) for name, request in requests.items()}


def _placed(state, wires):
    installed, absent = list(state.installed), dict(state.absent)
    for part in wires:
        if part.id not in installed and part.id not in absent:
            missing = [end for end in part.wire.ends if end and end not in installed]
            if missing:
                absent[part.id] = f"a wire: not without {', '.join(missing)}"
            else:
                installed.append(part.id)
    return replace(state, installed=tuple(installed), absent=absent)


def _with(request, wires):
    """A request's own scene gets the wires too: its state names them."""
    own = request.get("scene")
    if own is None:
        return request
    there = {part.id for part in own.instances}
    added = tuple(part for part in wires if part.id not in there)
    return dict(request, scene=replace(own, instances=own.instances + added))


def requests(scene, states, others):
    """{wire:ID: request}: bend, length, and every declared request that moves
    exactly one of the end bodies."""
    found = {}
    for part in scene.instances:
        if not part.wire:
            continue
        name = WIRE + part.id
        if name in others or not states:
            raise ValueError(f"wire {part.id!r}: the request {name!r} is the tool's own, "
                             "and there must be a state")
        moves = tuple(
            (other, tuple(one["group"]), tuple(one["paths"]))
            for other, one in sorted(others.items())
            if not {"scene", "screw"} & set(one) and part.id in states[one["state"]].installed
            and None not in part.wire.ends
            and len(set(part.wire.ends) & set(one["group"])) == 1)
        state = next((key for key, one in states.items() if part.id in one.installed),
                     next(iter(states)))
        found[name] = dict(state=state, wire=part.id, moves=moves)
    return found


def follow(scene, state, group):
    """(state, group) of a move: a wire with both ends on the group moves with
    it; one with a single end there follows that end, so it is no obstacle."""
    carried, loose = [], {}
    for part in scene.instances:
        if not part.wire or part.id in group or part.id not in state.installed \
                or part.id in state.excluded:
            continue
        ends = set(part.wire.ends) - {None}
        if ends and ends <= set(group):
            carried.append(part.id)
        elif ends & set(group):
            loose[part.id] = "a wire: it follows the end that moves"
    if loose:
        state = replace(state, excluded={**state.excluded, **loose})
    return state, [*group, *carried]


def clear_of_ends(one, other):
    """The two bodies of an overlap at rest, a wire without what lies within
    end_mm of an end that goes into the other: that contact is intended. None
    when nothing of the wire is left."""
    return _trimmed(one, other.id), _trimmed(other, one.id)


def _trimmed(part, into):
    wire = part.wire if part is not None else None
    if wire is None or into not in wire.ends:
        return part
    from . import cad
    shape = part.shape
    for end, point in zip(wire.ends, (wire.points[0], wire.points[-1])):
        if end == into:
            shape = shape - cad.ball(point, math.hypot(wire.end_mm, max(wire.size_mm) / 2))
    return replace(part, shape=shape) if shape.solids() else None


def answer(scene, request):
    """The answer of `wire:ID`: does it reach, is it long enough, does it bend
    no tighter than allowed."""
    parts = {part.id: part for part in scene.instances}
    part = parts[request["wire"]]
    wire = part.wire
    apart = [_apart(wire, *move) for move in request["moves"]]
    hard = [*_unplugged(wire, parts), *_short(wire), *_pulled(wire, apart)]
    soft = [*_tight(wire), *_runs(wire), *_no_slack(wire)]
    result = "blocked" if hard else "at_risk" if soft else "clear"
    rows = [dict(bodies=[part.id], reason="; ".join(hard + soft))] if hard + soft else []
    return dict(model=scene.model, state=request["state"], result=result,
                witnesses=rows if hard else [], risks=[] if hard else rows, unresolved=[],
                wire=_numbers(part, result, apart),
                of=dict(slack_mm=wire.slack_mm, allowed_by=wire.bend_source,
                        **({"bought_mm": wire.bought_mm} if wire.bought_mm is not None
                           else {"reserve_mm": wire.reserve_mm})),
                moved=[dict(request=name, path=path, apart_mm=round(mm, 1))
                       for name, path, mm in apart])


def buy_mm(wire):
    """The length to buy: the ready cable, else what to cut, path, slack and
    reserve in whole mm."""
    if wire.bought_mm is not None:
        return wire.bought_mm
    return math.ceil(wire.length_mm + wire.slack_mm + wire.reserve_mm)


def _numbers(part, result, apart):
    """A row of the table `wires`, narrow enough to stay a table in a terminal;
    apart_mm is the farthest of the moves."""
    wire = part.wire
    return dict(wire=part.id, result=result, length_mm=round(wire.length_mm, 1),
                buy_mm=buy_mm(wire),
                bend_mm=round(min(wire.radii_mm), 2) if wire.radii_mm else None,
                allowed_mm=round(wire.bend_mm, 2),
                apart_mm=round(max(mm for *_, mm in apart), 1) if apart else None)


def _apart(wire, request, group, paths):
    """(request, path, mm between the ends at its end) of the path that pulls
    the ends apart the least: one free path is enough."""
    import numpy as np

    from .checks.turning import motions
    ends = [np.array((*wire.points[i], 1.0)) for i in (0, -1)]
    moving = wire.ends[0] not in group  # the index of the end that moves
    found = []
    for path in paths:
        *_, (_, _, motion, _) = motions(path)
        there = motion.at(1.0) @ ends[moving]
        found.append((float(np.linalg.norm((there - ends[not moving])[:3])), path.name))
    mm, path = min(found)
    return request, path, mm


def _unplugged(wire, parts):
    """An end that is not at its body: a mistyped point, or the body has moved."""
    from . import cad
    for end, point in zip(wire.ends, (wire.points[0], wire.points[-1])):
        if end is None:
            continue
        solid = parts[end].shape if parts[end].shape is not None else cad.box(*parts[end].bounds)
        inside = any(one.is_inside(point) for one in solid.solids())
        gap = 0.0 if inside else solid.distance_to(cad.vertex(point))
        if gap > REACH_MM:
            yield f"the end at {_at(point)} is {gap:.1f} mm from {end}"


def _has(wire):
    """The length of the wire in place: the bought one, else path and slack."""
    return wire.bought_mm if wire.bought_mm is not None else wire.length_mm + wire.slack_mm


def _short(wire):
    if _has(wire) < wire.length_mm - 1e-6:
        yield f"too short: the path is {wire.length_mm:.1f} mm, bought {wire.bought_mm:g} mm"


def _no_slack(wire):
    spare = _has(wire) - wire.length_mm
    if 0 <= spare < wire.slack_mm - 1e-6:
        yield f"slack {spare:.1f} mm, asked {wire.slack_mm:g} mm"


def _pulled(wire, apart):
    for request, path, mm in apart:
        if mm > _has(wire) + 1e-6:
            yield (f"after {path!r} of {request} its ends are {mm:.1f} mm apart in a straight "
                   f"line, the wire has {_has(wire):.1f} mm (a lower bound: a routed wire "
                   "needs more)")


def _tight(wire):
    bad = [f"{radius:.2f} mm at {_at(point)}" for point, radius
           in zip(wire.points[1:-1], wire.radii_mm) if radius < wire.bend_mm - 1e-3]
    if bad:
        yield (f"the legs are too short for the bend: inside radius {', '.join(bad)}; allowed "
               f"{wire.bend_mm:g} mm ({wire.bend_source})")


def _runs(wire):
    for end, mm, point in zip(wire.ends, (wire.straight[0], wire.straight[-1]),
                              (wire.points[0], wire.points[-1])):
        if mm < wire.straight_mm - 1e-6:
            yield (f"straight run at {end or _at(point)} {mm:.1f} mm, "
                   f"asked {wire.straight_mm:g} mm")


def _at(point):
    return "(" + ", ".join(f"{value:g}" for value in point) + ")"
