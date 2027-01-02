"""What comes off in what order, and what holds the rest, read from the ways.

A way is what one candidate meets in one direction: {stroke, blocked: {(moving,
obstacle): why}, risked, seen}. A direction is free when all its blockers are
gone, and removing bodies never adds a blocker, so taking away whatever is
free, one after another, finds every body that these moves can free: no other
order would free more.

A path of several moves that paths.py judges is one more direction of its group.
Where nothing is free, two bodies that hold only each other in a direction are
tried together, then a short shift for each of those left. What is still held is named by knots: the fewest pairs which,
once solved, let the rest go on. Taking a pair as solved is for the naming
only: it never enters the steps.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d.boxes import AXES, opposite, said

CLEAR, AT_RISK = "clear", "at_risk"


class _World:
    """The ways of the candidates, those of pairs computed when first asked."""

    def __init__(self, order, candidates, computed, by_hand, unit, paths=None, wanted=(), marked=()):
        self.marked = [set(group) for group in marked]
        """the candidates that are groups of GROUPS: asked only while complete, and a move that
        splits one is taken after one that does not (`_peel`)"""
        self.order, self.candidates, self.computed = order, candidates, computed
        self.by_hand = {frozenset(pair): why for pair, why in by_hand.items()}
        self.paths, self.ways, self.more = paths, {}, {}
        self.unit, self.asked, self.wanted = unit, set(candidates), set(wanted)
        self.slants = paths.slants() if paths else ()
        self.tilted = {}
        """{group: the directions of the frames it stands tilted in}"""
        self.add(candidates)
        if paths:
            self.follow(paths.requested())

    def follow(self, ways):
        """Take the ways of paths, each a direction of its group."""
        for (group, name), way in ways.items():
            self._keep((group, name), way)
            if name not in self.more.setdefault(group, []):
                self.more[group].append(name)
            if group not in self.candidates:
                self.add([group])
                self.candidates.append(group)

    def units(self, bodies):
        """The units that these bodies are of, in order."""
        return list(dict.fromkeys(self.unit[key] for key in sorted(bodies, key=self.order.index)))

    def done(self, left):
        """Nothing to take apart is left: one unit, or none. What is no candidate (of a run
        that asks for some bodies only, see `reach`) stands as one; so is it when they are all out."""
        if self.wanted and not self.wanted & left:
            return True
        return len({self.unit[key] if self.unit[key] in self.asked else None for key in left}) < 2

    def live(self, group, left):
        """Is this candidate asked: a group of GROUPS only while all its bodies are left."""
        return not (set(group) in self.marked and not set(group) <= left)

    def splits(self, moving, left, size):
        """Does this move take some but not all of a group of GROUPS that is complete in `left`
        and smaller than what is taken apart?"""
        return any(group <= left and len(group) < size and group & set(moving) and not group <= set(moving)
                   for group in self.marked)

    def directions(self, group):
        """The paths first: of equal moves the declared one is taken; then the
        axes and those of the tilted frames, of a group that stands tilted its
        own first, then the slants: of equal moves the first is taken."""
        frames = self.tilted.get(group, ())
        straight = not frames or all(map(self.paths.tilted.straight, group))
        ways = (*AXES, *frames) if straight else (*frames, *AXES)
        return (*self.more.get(group, ()), *ways, *self._slanted(group))

    def straight(self, group):
        """The directions of one straight move, a knot is named along one: of a
        tilted group its own axes first."""
        return (*self.tilted.get(group, ()), *AXES, *self._slanted(group))

    def _slanted(self, group):
        """The slants that were judged of this group (paths.slanted)."""
        return [way for way in self.slants if (group, way) in self.ways]

    def biggest(self, left):
        """The bodies of the one unit bigger than every other left, the one the
        others are taken out of; none of equals, or without paths to size them."""
        if not self.paths:
            return set()
        first, second = sorted(self.units(left), key=self.paths.size, reverse=True)[:2]
        return set(first) if self.paths.size(first) > self.paths.size(second) else set()

    def shift(self, left, solved):
        """Try two moves for what is left: does one get free? Not for the
        biggest unit: taking it off is taking the others out."""
        if not (self.paths and self.paths.search):
            return False
        tried = self.units(left)
        tried.remove(max(tried, key=self.paths.size))
        new = self.paths.shifted([one for one in tried if one in self.asked], left)
        self.follow(new)
        return any(not self.holds(group, name, left, solved, True) for group, name in new)

    def add(self, groups):
        new = list(dict.fromkeys(group for group in groups if (group, AXES[0]) not in self.ways))
        if new:
            for job, way in self.computed(new).items():
                self._keep(job, way)
            if self.paths:
                for (group, axis), way in self.paths.slanted(new).items():
                    self._keep((group, axis), way)
                    if axis not in self.slants:
                        self.tilted.setdefault(group, []).append(axis)
        return groups

    def _keep(self, job, way):
        way["by"] = {}
        for one, other in sorted(way["blocked"]):
            way["by"].setdefault(one, []).append(other)
        self.ways[job] = way

    def holds(self, group, axis, left, solved, by_hand):
        """Is anything in the way? Stops at the first pair."""
        way = self.ways[group, axis]
        return any(other in left and other not in group and (one, other, axis) not in solved
                   and not (by_hand and frozenset((one, other)) in self.by_hand)
                   for one in group if one in left for other in way["by"].get(one, ()))

    def against(self, group, axis, left, solved=frozenset(), by_hand=False):
        """{(moving, obstacle): why} of what is left of a group, along an axis."""
        way = self.ways[group, axis]
        return {(one, other): way["blocked"][one, other]
                for one in group if one in left for other in way["by"].get(one, ())
                if other in left and other not in group and (one, other, axis) not in solved
                and not (by_hand and frozenset((one, other)) in self.by_hand)}

    def pairs(self, left, solved):
        """Two units that are left and hold nothing but each other in a
        direction, or that the project says give way."""
        only = {}
        for one in self.units(left):
            if one not in self.asked:
                continue
            for axis in self.straight(one):
                holding = self.units(other for _, other in self.against(one, axis, left, solved))
                if len(holding) == 1:
                    only[one, axis] = holding[0]
        found = {(one, other) for (one, axis), other in only.items()
                 if only.get((other, axis)) == one}
        found |= {(self.unit[a], self.unit[b]) for a, b in map(tuple, self.by_hand)
                  if {a, b} <= left and self.unit[a] != self.unit[b]}
        joined = {tuple(sorted(one + other, key=self.order.index)) for one, other in found}
        return self.add(sorted(joined, key=lambda group: list(map(self.order.index, group))))


def units(order, pairs, closed=()):
    """{body: the bodies that move as one with it}: itself and all that is glued
    to it, directly or through another; a group of `closed` (judged in another model) is one."""
    together = {key: {key} for key in order}
    for group in closed:
        joined = set().union(*(together[key] for key in group if key in together))
        together.update(dict.fromkeys(joined, joined))
    for pair in pairs:
        if pair.kind == "glued" and {pair.part, pair.to} <= together.keys():
            joined = together[pair.part] | together[pair.to]
            together.update(dict.fromkeys(joined, joined))
    return {key: tuple(other for other in order if other in group)
            for key, group in together.items()}


def reach(order, candidates, computed, unit, paths, wanted):
    """The candidates that the named bodies may wait for: their own, and those of what is in the
    way along any direction of theirs, and so on. A direction that the biggest unit blocks is not
    followed: the biggest stays while another is free, and it is not asked (unless named)."""
    world = _World(order, [], computed, {}, unit, paths)
    big = world.biggest(set(order))
    big = set() if big & set(wanted) else big
    bodies, frontier = set(), set(wanted)
    while frontier:
        bodies |= frontier
        asked = [group for group in candidates if frontier & set(group)]
        world.add(asked)
        frontier = {key for group in asked for key in group}
        for group in asked:
            for way in world.directions(group):
                blockers = {other for _, other in world.ways[group, way]["blocked"]}
                if not blockers & big:
                    frontier.update(key for other in blockers for key in unit[other])
        frontier -= bodies
    return [group for group in candidates if set(group) <= bodies]


def solve(order, candidates, computed, by_hand, unit, paths=None, wanted=(), marked=()):
    """(steps, stuck, knots). computed gives {(group, axis): way} of the groups.

    What leaves as one step though it is more than one unit is asked the same
    once it is out, of its own bodies: those steps say `within` which."""
    world = _World(order, list(candidates), computed, by_hand, unit, paths, wanted, marked)
    steps, stuck, knots, wholes = [], {}, [], [set(order)]
    for whole in wholes:  # grows while read
        within = [key for key in order if key in whole]
        inside = len(whole) < len(order)
        out, left = _peel(world, whole)
        moves = list(out)
        if not world.done(left):
            found, later = _knots(world, left)
            knots += [dict(knot, together=True) if inside else knot for knot in found]
            moves += later
        stuck.update(_stuck(world, left))
        # What is out of the product is in the way of its own bodies only.
        steps += [dict(step, within=within,
                       after=[key for key in step["after"] if key in whole]) if inside else step
                  for step in out]
        wholes += [set(move["bodies"]) for move in moves if len(world.units(move["bodies"])) > 1]
    return steps, stuck, knots


def _peel(world, left, solved=frozenset()):
    """(the moves that are free one after another, what remains)."""
    left, steps, size = set(left), [], len(left)
    while not world.done(left):
        big, moves = world.biggest(left), []
        # The biggest stays while another is free: it is what the rest is built into.
        for found in _tiers(world, left, solved):
            found = list(found)
            moves = [m for m in found if not big & set(m["bodies"])] or moves or found
            if any(not big & set(m["bodies"]) for m in moves):
                break
        if not moves:
            if world.shift(left, solved):
                continue
            break
        best = min(moves, key=lambda m: (bool(big & set(m["bodies"])), world.splits(m["bodies"], left, size),
                                         m["result"] != CLEAR,
                                         len(m["after"]), len(m["bodies"])))
        steps.append(best)
        left -= set(best["bodies"])
    return steps, left


def _tiers(world, left, solved):
    """The free moves, the plainest first: of the candidates, of two that hold
    each other, over what the project says gives way."""
    yield _free(world, world.candidates, left, solved)
    pairs = world.pairs(left, solved)
    yield _free(world, pairs, left, solved)
    yield _free(world, world.candidates + pairs, left, solved, by_hand=True)


def _rest(world, left, solved):
    """What remains, without choosing an order: the set _peel would leave."""
    left = set(left)
    while not world.done(left):
        before = len(left)
        _sweep(world, world.candidates, left, solved)
        if len(left) < before:
            continue
        pairs = world.pairs(left, solved)
        _sweep(world, pairs, left, solved)
        _sweep(world, world.candidates + pairs, left, solved, by_hand=True)
        if len(left) == before:
            break
    return left


def _sweep(world, candidates, left, solved, by_hand=False):
    """Take away from left every candidate that has a free direction."""
    for group in candidates:
        moving = [key for key in group if key in left]
        if world.live(group, left) and moving and len(moving) < len(left) and any(
                not world.holds(group, axis, left, solved, by_hand)
                for axis in world.directions(group)):
            left.difference_update(moving)


def _free(world, candidates, left, solved, by_hand=False):
    """Every move that is free now. What is left of a group still moves
    together, asked as a group of its own: the ways of the whole one do not say
    what its members that have left would be in the way of."""
    asked = [(group, moving) for group in candidates if world.live(group, left)
             if 0 < len(moving := tuple(key for key in group if key in left)) < len(left)]
    world.add([moving for _, moving in asked])  # at once: their ways are judged side by side
    for group, moving in asked:
        for axis in world.directions(moving):
            if world.against(moving, axis, left, solved, by_hand):
                continue
            yield _move(world, moving, axis, left, len(moving) == len(group)
                        and group not in world.candidates)


def _move(world, moving, axis, left, together):
    way = world.ways[moving, axis]
    # What had to leave first: a body still there that is in the way gives (snaps).
    after = sorted({other for one, other in way["blocked"] if other not in left})
    risk = {other: why for (one, other), why in sorted(way["risked"].items())
            if one in moving and other in left and other not in moving}
    snapped = [dict(bodies=[one, other], why=why,
                    depth_mm=way["seen"].get((one, other), {}).get("depth_mm"))
               for one in moving for other in sorted(left)
               if other not in moving and (why := world.by_hand.get(frozenset((one, other))))
               and (one, other) in way["blocked"]]
    risk.update((row["bodies"][1], f"parted by hand: {row['why']}") for row in snapped)
    several = way.get("moves")
    path = dict(moves=[list(move) for move in several],
                **({"request": way["request"]} if "request" in way else {})) if several else {}
    return dict(bodies=list(moving), axis=several[-1][0] if several else axis, stroke_mm=way["stroke"],
                **path,
                result=AT_RISK if risk else CLEAR, after=after, at_risk=risk,
                **({"snapped": snapped} if snapped else {}),
                **({"together": True} if together and len(world.units(moving)) == 2 else {}))


def _knots(world, left):
    """(the knots that hold what is left, the moves that follow once solved)."""
    found, moves, solved, rest = [], [], set(), set(left)
    while not world.done(rest):
        knot = _weakest(world, rest, solved)
        found.append(knot)
        solved |= _solved(knot)
        steps, rest = _peel(world, rest, solved)
        moves += steps
    return _needed(world, left, found), moves


def _weakest(world, left, solved):
    """The way with the fewest obstacles; among those, the one that lets the
    most go on."""
    ways = [(group, axis, world.against(group, axis, left, solved, True))
            for group in world.candidates + world.pairs(left, solved) for axis in world.straight(group)
            if world.live(group, left) and 0 < len([key for key in group if key in left]) < len(left)]
    fewest = min(len(pairs) for _, _, pairs in ways if pairs)
    knots = [_knot(world, group, axis, pairs, left)
             for group, axis, pairs in ways if len(pairs) == fewest]
    return min(knots, key=lambda knot: (len(_rest(world, left, solved | _solved(knot))),
                                        len(knot["bodies"])))


def _knot(world, group, axis, pairs, left):
    way = world.ways[group, axis]
    # a declared path of the group is held by what still stands in its way
    held = {name: sorted({other for _, other in world.against(group, name, left)})
            for name in world.more.get(group, ())}
    held = {name: others for name, others in held.items() if others}
    return dict(bodies=[key for key in group if key in left], axis=axis,
                stroke_mm=way["stroke"], **({"paths": held} if held else {}),
                pairs=[{**way["seen"].get((one, other), {}), "moving": one, "obstacle": other, "why": why}
                       for (one, other), why in pairs.items()])


def _solved(knot):
    """The pairs of a knot as they are solved: seen from either body."""
    return {key for row in knot["pairs"]
            for key in ((row["moving"], row["obstacle"], knot["axis"]),
                        (row["obstacle"], row["moving"], opposite(knot["axis"])))}


def _needed(world, left, knots):
    """Without the knots that the others already undo."""
    kept = list(knots)
    for knot in knots:
        others = [one for one in kept if one is not knot]
        solved = set().union(*map(_solved, others)) if others else set()
        if world.done(_rest(world, left, solved)):
            kept = others
    return kept


def _stuck(world, left):
    if world.done(left):
        return {}
    return {key: {said(axis): {other: why for (_, other), why in
                               world.against(world.unit[key], axis, left).items()}
                  for axis in world.straight(world.unit[key])}
            for key in world.order if key in left and world.unit[key] in world.asked}
