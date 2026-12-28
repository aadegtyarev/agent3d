"""Wires: a project gives a few points and a thickness (cad.wire), and the body
is checked like any other; here is what a flexible body needs on top: the path
and its corners, the contact at its ends, what follows a moving end, and the
request `wire:ID` about bend and length. No sagging, no physics; a way for a
wire is proposed by routing.py.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace

WIRE = "wire:"
"""the requests the tool adds itself, one per wire"""
BEND = {"wire": (2, "one careful bend of a hook-up wire that stays put"),
        "cable": (5, "multicore cable such as USB, fixed"),
        "ffc": (10, "flat flexible cable, fixed")}
"""kind -> (the smallest inside bend radius in diameters, or thicknesses of a
ribbon; of what): the sources are in guide/wires.md"""
RESERVE_MM = 30
"""added to the length to cut, for the two ends"""
REACH_MM = 0.5
"""how far an end point may be from the body it goes into"""
EVIDENCE = {"blocked": "witnesses", "unknown": "unresolved", "at_risk": "risks"}


def route(points, radius):
    """The path through the points with its corners rounded to the radius of the
    centreline: (points without the straight ones, radius of every corner,
    length). A corner whose legs are too short for it gets one that fits."""
    kept = _corners_only(points)
    legs = [math.dist(a, b) for a, b in zip(kept, kept[1:])]
    turns = [_turn(*three) for three in zip(kept, kept[1:], kept[2:])]
    needs = [0.0, *(radius * math.tan(turn / 2) for turn in turns), 0.0]
    # A hair under the fit: two arcs that meet would leave a leg of no length.
    scales = [min(1.0, 0.9999 * leg / (a + b)) if a + b else 1.0
              for leg, a, b in zip(legs, needs, needs[1:])]
    radii = [radius * min(pair) for pair in zip(scales, scales[1:])]
    cut = sum(r * (2 * math.tan(turn / 2) - turn) for r, turn in zip(radii, turns))
    return kept, radii, sum(legs) - cut


def _turn(a, b, c):
    """By how many radians the path turns at b."""
    cosine = sum((q - p) * (s - q) for p, q, s in zip(a, b, c)) / math.dist(a, b) / math.dist(b, c)
    return math.acos(max(-1.0, min(1.0, cosine)))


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


def installed(scene, state):
    """The wires of a state."""
    return [part for part in scene.instances if part.wire and part.id in state.installed]


def expand(scene, states, requests):
    """(states, requests) where every wire of the scene has its place: a state
    that does not mention it installs it when both its end bodies are."""
    wires = tuple(part for part in scene.instances if part.wire)
    if not wires:
        return states, requests
    ids = {part.id for part in scene.instances}
    for part in wires:
        if set(part.wire.ends) - ids - {None} or part.id in part.wire.ends:
            raise ValueError(f"wire {part.id!r}: ends are two other bodies of the scene or "
                             f"None, not {list(part.wire.ends)}")
    states = {name: _placed(state, wires) for name, state in states.items()}
    return states, {name: _with(request, wires) for name, request in requests.items()}


def _placed(state, wires):
    there, absent = list(state.installed), dict(state.absent)
    for part in wires:
        if part.id not in there and part.id not in absent:
            missing = [end for end in part.wire.ends if end and end not in there]
            if missing:
                absent[part.id] = f"a wire: not without {', '.join(missing)}"
            else:
                there.append(part.id)
    return replace(state, installed=tuple(there), absent=absent)


def _with(request, wires):
    """A request's own scene gets the wires too: its state names them."""
    own = request.get("scene")
    if own is None:
        return request
    there = {part.id for part in own.instances}
    added = tuple(part for part in wires if part.id not in there)
    return dict(request, scene=replace(own, instances=own.instances + added))


def requests(scene, states, others, judged):
    """{wire:ID: request}: bend, length, every declared request that moves
    exactly one of the end bodies, and whether a state of `judged` (those whose
    bodies are checked where they stand) holds the wire with its ends."""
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
        held = [key for key in judged if _holds(states[key], part)]
        # A state that gives an end body another shape may move it off the end.
        also = tuple(key for key in held[1:] if set(states[key].shapes) & set(part.wire.ends))
        found[name] = dict(state=(held or list(states))[0], wire=part.id, moves=moves,
                           held=bool(held), also=also)
    return found


def _holds(state, part):
    """The wire is in place there together with both its ends."""
    return part.id not in state.excluded and {part.id, *part.wire.ends} - {None} <= \
        set(state.installed)


def follow(scene, state, group):
    """(state, group, wires not seen) of a move: a wire with both ends on the
    group moves with it; one with a single end there follows that end, so it is
    no obstacle."""
    carried, loose = [], []
    for part in installed(scene, state):
        ends = set(part.wire.ends) - {None}
        if part.id not in group and part.id not in state.excluded and ends & set(group):
            (carried if ends <= set(group) else loose).append(part.id)
    if loose:
        why = dict.fromkeys(loose, "a wire: it follows the end that moves")
        state = replace(state, excluded={**state.excluded, **why})
    return state, [*group, *carried], loose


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


def answer(scene, request, also=()):
    """The answer of `wire:ID`: does it reach, is it long enough, does it bend
    no tighter than allowed, is it looked at where it stands."""
    parts = {part.id: part for part in scene.instances}
    part = parts[request["wire"]]
    wire = part.wire
    apart = [_apart(wire, *move) for move in request["moves"]]
    bad = [*_unplugged(wire, parts), *_short(wire, apart)]
    for name, other in also:  # (state, the scene as it is there)
        there = {one.id: one for one in other.instances}
        bad += [(f"in state {name}: {text}", at) for text, at in _unplugged(wire, there)]
    unheld = [] if request["held"] else [
        ("in no state together with both its ends that is checked as assembled: its room "
         "is not checked", _ends(wire))]
    soft = list(_tight(wire))
    result = "blocked" if bad else "unknown" if unheld else "at_risk" if soft else "clear"
    found = bad + unheld + soft
    rows = [dict(bodies=[part.id], reason="; ".join(text for text, _ in found),
                 at=[list(point) for _, points in found for point in points])] if found else []
    of = dict(slack_mm=wire.slack_mm, allowed_by=wire.bend_source,
              **({"bought_mm": wire.bought_mm} if wire.bought_mm is not None
                 else {"reserve_mm": RESERVE_MM}))
    return dict(model=scene.model, state=request["state"], result=result,
                **{key: rows if EVIDENCE.get(result) == key else [] for key in EVIDENCE.values()},
                wire=_numbers(part, result, apart), of=of,
                moved=[dict(request=name, path=path, apart_mm=round(mm, 1))
                       for name, path, mm in apart])


def _has(wire):
    """The length of the wire in place: the bought one, else path and slack."""
    return wire.bought_mm if wire.bought_mm is not None else wire.length_mm + wire.slack_mm


def buy_mm(wire):
    """The length to buy: the ready cable, else what to cut, in whole mm."""
    return wire.bought_mm if wire.bought_mm is not None else math.ceil(_has(wire) + RESERVE_MM)


def _numbers(part, result, apart):
    """A row of the table `wires`, narrow enough to stay a table in a terminal."""
    wire = part.wire
    return dict(wire=part.id, result=result, path_mm=round(wire.length_mm, 1),
                buy_mm=buy_mm(wire), spare_mm=round(_has(wire) - wire.length_mm, 1),
                bend_mm=round(min(wire.radii_mm), 2) if wire.radii_mm else None,
                min_mm=round(wire.bend_mm, 2),
                apart_mm=round(max(mm for *_, mm in apart), 1) if apart else None)


def _apart(wire, request, group, paths):
    """(request, path, mm) of the farthest the two ends get on the way of any of
    the paths: at the ends of the steps, and every degree of a turn."""
    import numpy as np

    from .checks.turning import motions
    ends = [np.array((*point, 1.0)) for point in _ends(wire)]
    moving = wire.ends[0] not in group  # the index of the end that moves
    mm, path = max(
        (float(np.linalg.norm((motion.at(t) @ ends[moving] - ends[not moving])[:3])), path.name)
        for path in paths for _, step, motion, _ in motions(path)
        for t in np.linspace(0, 1, 1 + max(1, math.ceil(abs(step.angle_deg)))))
    return request, path, mm


def _ends(wire):
    return wire.points[0], wire.points[-1]


def _unplugged(wire, parts):
    """An end that is not at its body: a mistyped point, or the body has moved."""
    for end, point in zip(wire.ends, _ends(wire)):
        if end is None:
            continue
        gap = gap_mm(parts[end], point)
        if gap > REACH_MM:
            yield f"the end at {_at(point)} is {gap:.1f} mm from {end}", [point]


def gap_mm(part, point):
    """How far a point is from a body; 0 inside it."""
    from . import cad
    solid = part.shape if part.shape is not None else cad.box(*part.bounds)
    if any(one.is_inside(point) for one in solid.solids()):
        return 0.0
    return solid.distance_to(cad.vertex(point))


def _short(wire, apart):
    """Shorter than its own path, or than a move pulls its ends apart."""
    if _has(wire) < wire.length_mm - 1e-6:
        yield (f"too short: the path is {wire.length_mm:.1f} mm, bought {wire.bought_mm:g} mm",
               _ends(wire))
    for request, path, mm in apart:
        if mm > _has(wire) + 1e-6:
            yield (f"on the way of {path!r} of {request} its ends get {mm:.1f} mm apart in a "
                   f"straight line, the wire has {_has(wire):.1f} mm (a lower bound: a routed "
                   "wire needs more)", _ends(wire))


def _tight(wire):
    bad = [(radius, point) for point, radius in zip(wire.points[1:-1], wire.radii_mm)
           if radius < wire.bend_mm - 1e-3]
    if bad:
        where = ", ".join(f"{radius:.2f} mm at {_at(point)}" for radius, point in bad)
        yield (f"the legs are too short for the bend: inside radius {where}; allowed "
               f"{wire.bend_mm:g} mm ({wire.bend_source})", [point for _, point in bad])


def _at(point):
    return "(" + ", ".join(f"{value:g}" for value in point) + ")"
