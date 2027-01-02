"""Ways that are not one straight move along an axis, for knots.py.

A path that a request of the project declares, and, for a body that is held,
a short shift and then straight out. Either is judged here against what
stands at that moment, whatever the answer of its request was.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from hashlib import sha256
from itertools import product
from math import ceil

from agent3d.boxes import AXES, along, box_gap, nearest_axis, opposite, parse_axis, said, shifted, swept_box, unit
from agent3d.forking import WORKERS, forked
from agent3d.operation import Operation, Step
from .disassemble import _mated, _snap_depth, _passed_from, giving, met
from .engine import FREE, _judge, _mates, _needs, evaluate, unscrews
from .prints import print_of
from .tilted import Tilted

LONGEST_MM = 20.0
"""the longest first move of two; one that long is a path to declare"""
ON_PATH = ("step", "offset_mm", "overlap_mm3", "at", "reason", "gap_mm", "required_mm", "after_mm")
"""what of a short pair on a path the answer says (apart.py)"""
TRIED = 3
"""of the lengths of one pair of axes, the shortest ones"""
PASSES = 3
"""obstacles one after another that the first move may have to pass"""


class _NotKept(Exception):
    """An answer is not kept: it takes a child to compute it."""


class Paths:
    """requested is (name, group, operation) of the project; kept are the
    answers of pairs.py and prints the versions of the bodies. outer is the
    Paths that this one judges a turned copy for (tilted.py)."""

    def __init__(self, scene, state, order, requested, unit, *, prints, kept,
                 workers=WORKERS, timeout=None, outer=None, search=True):
        self.search = search
        """is a way of two moves looked for, for what is held (knots.py)"""
        self.scene, self.state, self.order = scene, state, order
        self.declared, self.unit, self.prints, self.kept = requested, unit, prints, kept
        self.running = dict(workers=workers, timeout=timeout)
        self.parts = {part.id: part for part in scene.instances}
        self.short = {}
        """{moves: {(moving, obstacle): evidence}} of the pairs at risk on the way"""
        self.ways, self.judged, self.forking = None, {}, True
        self.outer = outer
        self.tilted = None if outer else Tilted(scene, order, self._copy, kept)

    def _copy(self, scene):
        prints = {part.id: print_of(part) for part in scene.instances}
        return Paths(scene, self.state, self.order, (), self.unit, prints=prints, kept=self.kept,
                     outer=self, **self.running)

    def requested(self):
        """{(group, name): way} of the paths of the project with several straight
        moves or one along a vector; a turn and an unchecked shift are not taken."""
        if self.ways is None:
            asked = []
            for name, group, operation in self.declared:
                held = {key for one in group if one in self.unit for key in self.unit[one]}
                group = tuple(key for key in self.order if key in held)
                if group:
                    asked.append((name, group, self._out(group, operation)))
            self._judge_ahead([(group, operation) for _, group, operation in asked])
            self.ways = {(group, f"{name}: {operation.name}"):
                         dict(self._judged(group, operation), request=name)
                         for name, group, operation in asked}
        return self.ways

    def slants(self, group=None):
        """The directions of the screws that go in along none of the axes, both
        ways: a part of a tilted face leaves along them too. Of a group: of the
        screws it is or that hold a body of it."""
        ways = [tuple(round(value, 6) + 0.0 for value in unit(screw.axis))
                for screw in self.scene.screws if screw.axis not in AXES
                and (group is None or set(group) & {screw.id, *screw.through})]
        return tuple(dict.fromkeys(way for one in ways for way in (opposite(one), one)))

    def slanted(self, groups):
        """{(group, direction): way} of the groups along the axes of the frames
        they stand tilted in, then along the slants."""
        found = self.tilted.ways(groups)
        # Without a search (`ready`) only the groups that a tilted screw holds are
        # tried along it: the others take minutes and `disassemble` tries them all.
        asked = [(group, way) for group in groups
                 for way in self.slants(None if self.search else group) if (group, way) not in found]
        return {**found, **self.straight(asked)}

    def straight(self, asked):
        """{(group, direction): way} of one move out, for (group, direction)."""
        asked = [(group, way, Operation(said(way), (Step(way, self._out_of(group, way)),)))
                 for group, way in asked]
        self._judge_ahead([(group, operation) for group, _, operation in asked])
        return {(group, way): self._judged(group, operation) for group, way, operation in asked}

    def size(self, group):
        """mm3 of the boxes of its bodies, however they stand."""
        bounds = self.tilted.bounds if self.tilted else lambda key: self.parts[key].bounds
        return sum((b[1] - b[0]) * (b[3] - b[2]) * (b[5] - b[4]) for b in map(bounds, group))

    def shifted(self, units, standing):
        """{(group, name): way} of the units that a short shift lets straight out:
        along the axes of the tilted frames, and, of what stands straight and
        found none there, along those of the scene."""
        found = self.tilted.shifted(units, standing) if self.tilted else {}
        if self.tilted and self.tilted.frames:
            units = [group for group in units if all(map(self.tilted.straight, group))
                     and not any(group == one for one, _ in found)]
        standing = [key for key in self.order if key in standing]
        named = [(group, legs, "shift " + " then ".join(f"{axis} {mm:g}" for axis, mm in legs))
                 for group, legs in self._searched(units, standing).items()]
        asked = {(group, legs): Operation(name, tuple(Step(*leg) for leg in legs))
                 for group, legs, name in named if (group, legs) not in self.judged}
        self._judge_ahead([(group, operation) for (group, _), operation in asked.items()])
        for (group, legs), operation in asked.items():
            self.judged[group, legs] = self._judged(group, operation)
        return {**found, **{(group, name): self.judged[group, legs] for group, legs, name in named}}

    def _searched(self, units, standing):
        """{group: the two moves that leave everything standing untouched}, of
        the units that have them: the shortest of the first pass that has any.
        Every last axis of every unit is a job of its own."""
        tried = {(group, then): [(first, 0.0) for first in AXES if first[1] != then[1]]
                 for group in units for then in AXES}
        best = {}
        for _ in range(PASSES):
            jobs = [job for job in tried if job[0] not in best and tried[job]]
            if not jobs:
                break
            done, missing = {}, []
            for job in jobs:  # what is all kept needs no children
                try:
                    self.forking = False
                    done[job] = self._pass(*job, tried[job], standing)
                except _NotKept:
                    missing.append(job)
                finally:
                    self.forking = True
            if missing:
                try:
                    done.update(forked(lambda job: self._pass(*job, tried[job], standing), missing,
                                       what="shifts tried", **self.running))
                except BaseException as error:  # what ended is kept
                    for _, _, answers in getattr(error, "done", {}).values():
                        self.kept.asked.update(answers)
                    raise
            for group, then in jobs:
                way, further, answers = done[group, then]
                self.kept.asked.update(answers)
                tried[group, then] = further
                if way and (group not in best or way < best[group]):
                    best[group] = way
        return {group: ((first, length), (then, self._out_of(group, then)))
                for group in units if group in best
                for _, _, length, first, then in [best[group]]}

    def _out(self, group, operation):
        """The path with its last move long enough to leave the product."""
        *first, last = operation.steps
        start = [sum(values) for values in zip((0, 0, 0), *(along(s.axis, s.stroke) for s in first))]
        out = self._out_of(group, last.axis, start)
        return replace(operation, steps=(*first, replace(last, stroke=max(last.stroke, out))))

    def _judged(self, group, operation):
        """The way of a path past every body, judged as `ready` judges a
        request: what is gone by then does not count against it (knots.py)."""
        moves = _moves(operation)
        key = self._path(group, moves)
        if key and key in self.kept:
            found = self.kept.take(key)
        else:
            found, = self._in_children(lambda _: self._rows(group, operation), [key]).values()
        blocked, seen, risked, short = ({(one, other): value for one, other, value in rows}
                                        for rows in found)
        self.short.setdefault(moves, {}).update(short)
        return dict(stroke=moves[-1][1], moves=moves, blocked=blocked, risked=risked, seen=seen)

    def _judge_ahead(self, asked):
        """Judge at once the (group, operation) that have no kept answer."""
        missing = {key: (group, operation) for group, operation in asked
                   if (key := self._path(group, _moves(operation))) and key not in self.kept}
        if missing:
            try:
                self.kept.asked.update(self._in_children(lambda key: self._rows(*missing[key]), list(missing)))
            except BaseException as error:  # what ended is kept
                self.kept.asked.update(getattr(error, "done", {}))
                raise

    def _in_children(self, function, jobs):
        # In children: a kernel that has worked here may hang those forked later.
        return forked(function, jobs, what="paths judged", **self.running)

    def _rows(self, group, operation):
        """`_met` as a file holds it."""
        return [[[*pair, value] for pair, value in rows.items()]
                for rows in self._met(group, operation)]

    def _path(self, group, moves):
        """The key of a judged path: all `_met` reads. A body that no move comes
        near is free and left out, so that moving it keeps the answer."""
        if any(self.prints.get(key) is None for key in self.order):
            return None
        legs = self._legs(moves)
        near = []
        for one, other in product(group, self.order):
            if other not in group:
                needs = _needs(self.parts[one], self.parts[other])
                reach = needs["need"] or 0.0
                if any(box_gap(swept_box(shifted(self.parts[one].bounds, start), axis, mm),
                               self.parts[other].bounds) <= reach for axis, mm, start in legs):
                    near.append((one, other, self.prints[other], reach and round(reach, 6),
                                 needs["missing"], needs["threaded"]))
        read = ([(key, self.prints[key]) for key in group], moves, near, self.scene.pairs,
                sorted(map(sorted, _mates(self.scene, self.state, group))),
                sorted(self.state.mated), [replace(one, shape=None) for one in self.scene.screws])
        return f"path {sha256(repr(read).encode()).hexdigest()}"

    def _legs(self, moves):
        """(axis, mm, where it begins off the place) of each move."""
        legs, start = [], (0.0, 0.0, 0.0)
        for axis, mm in moves:
            legs.append((axis, mm, start))
            start = tuple(a + b for a, b in zip(start, along(axis, mm)))
        return legs

    def _met(self, group, operation):
        """`met` of the answer of `evaluate`, the mated pairs that may open
        judged by the proof of a straight move alone, leg by leg."""
        answer = evaluate(self.scene, replace(self.state, mated={}), group, operation, limit=0.0)
        found = blocked, seen, risked, short = met(answer)
        for pair, row in short.items():
            short[pair] = {key: row[key] for key in ON_PATH if key in row}
        opened, snaps = _mates(self.scene, self.state, group), giving(self.scene)
        snaps = {frozenset(pair) for pair in snaps}
        legs = self._legs((step.axis, step.stroke) for step in operation.steps)
        for one, other in product(group, self.order):
            pair = frozenset((one, other))
            if other in group or pair not in opened and pair not in snaps:
                continue
            moving, fixed = self.parts[one], self.parts[other]
            if pair in opened:
                for rows in found:
                    rows.pop((one, other), None)
                held = None  # a block of any leg, else the risk of the first
                for leg in legs:
                    found_leg = _mated(moving, fixed, *leg, unscrews(self.scene, one, other, leg[0]))
                    held = held or found_leg
                    if found_leg and not found_leg.get("risk"):
                        held = found_leg
                        break
                if held and held.get("risk"):
                    risked[one, other] = held["why"]
                elif held:
                    blocked[one, other] = held["why"]
                    seen[one, other] = {key: held[key] for key in ("at",) if key in held}
            elif (one, other) in blocked:
                seen.setdefault((one, other), {})["depth_mm"] = max(
                    _snap_depth(moving, fixed, *leg) for leg in legs)
        return found

    def _pass(self, group, then, tried, standing):
        """One pass over the first moves of one last axis: (the shortest way
        found as (contact, short, length, first, then) or None, the (first, mm)
        to look on from, the answers asked)."""
        snaps = [set(pair) for pair in giving(self.scene)]
        self.opened = _mates(self.scene, self.state, group)
        meets = [(one, other) for one in group for other in standing
                 if other not in group and {one, other} not in snaps]
        answers, pieces, found = {}, {}, []
        out = self._out_of(group, then)
        for first, done in tried:
            start = along(first, done)
            if start not in pieces:
                pieces[start] = self._in_the_way(meets, then, out, start, answers)
            found += [(contact, short, length, first, then) for contact, short, length
                      in self._clearing(group, pieces[start], first, done)]
        for way in sorted(found):
            *_, length, first, _ = way
            if self._open(meets, ((first, length), (then, out)), answers):
                return way, [], answers
        # The obstacle may reach beyond what the body covers of it: from where a
        # first move ends, look again.
        further = sorted({(first, length) for _, short, length, first, _ in found
                          if not short and self._open(meets, [(first, length)], answers)})
        return None, further, answers

    def _out_of(self, group, axis, start=(0.0, 0.0, 0.0)):
        """mm that takes a group, `start` off its place, out of the bounds."""
        way = along(axis, 1.0)

        def extent(bounds, end):  # the farthest (end=max) or nearest point along the way
            return end(sum(value * bounds[2 * k + i] for k, (value, i) in enumerate(zip(way, pick)))
                       for pick in product((0, 1), repeat=3))

        reach = (max(extent(self.parts[key].bounds, max) for key in self.order)
                 - min(extent(shifted(self.parts[key].bounds, start), min) for key in group))
        return float(ceil(reach + 1))

    def _in_the_way(self, meets, axis, mm, start, answers):
        """(the bounds of each piece that a straight move out would cut through,
        the clearance the pair needs)."""
        found = []
        for one, other in meets:
            box = swept_box(shifted(self.parts[one].bounds, start), axis, mm)
            if box_gap(box, self.parts[other].bounds) <= 0:
                need = _needs(self.parts[one], self.parts[other])["need"] or 0.0
                found += [(piece, need)
                          for piece in self._cut(one, other, axis, mm, start, answers)]
        return found

    def _cut(self, one, other, axis, mm, start, answers):
        """The bounds of what one body passes of another on a move."""
        def pieces():
            from .probe import NOISE_MM3, _mesh
            common = _passed_from(self.parts[one], axis, mm, start) ^ _mesh(self.parts[other])[0]
            return [list(piece.bounding_box()) for piece in common.decompose()
                    if piece.volume() > NOISE_MM3]
        known = self.prints.get(one) and self.prints.get(other)
        key = f"cut {self.prints[one]} {self.prints[other]} {start} {axis} {mm}" if known else None
        return self._recall(key, answers, pieces)

    def _recall(self, key, answers, compute):
        """An answer of this search or a kept one, else computed; it goes back
        to the parent with the answers."""
        if key in answers:
            return answers[key]
        if key and key in self.kept:
            found = self.kept.take(key)
        elif self.forking:
            found = compute()
        else:  # a kernel must not work in the parent before it forks
            raise _NotKept
        if key:
            answers[key] = found
        return found

    def _clearing(self, group, pieces, axis, done):
        """(mm to contact, whether short, mm) of the shortest moves along axis,
        `done` mm of it made, that pass one of the pieces by: with the clearance
        to it, and to tell when that way is not free, at contact."""
        low, sign = parse_axis(axis)
        at = low // 2
        bounds = [shifted(self.parts[key].bounds, along(axis, done)) for key in group]
        mine = min(b[low] for b in bounds), max(b[low + 1] for b in bounds)
        contacts = {}
        for piece, need in pieces:
            contact = round(piece[at + 3] - mine[0] if sign > 0 else mine[1] - piece[at], 2)
            if 0 < contact <= LONGEST_MM - done:
                contacts[contact] = max(need, contacts.get(contact, 0.0))
        return [(done + contact, short, done + length)
                for contact, need in sorted(contacts.items())[:TRIED]
                for short, length in ((False, ceil((contact + need) * 100 + 1) / 100),
                                      (True, contact))]

    def _open(self, meets, legs, answers):
        start = (0.0, 0.0, 0.0)
        for axis, mm in legs:
            if any(self._blocks(one, other, start, axis, mm, answers) for one, other in meets):
                return False
            start = tuple(a + b for a, b in zip(start, along(axis, mm)))
        return True

    def _blocks(self, one, other, start, axis, mm, answers):
        """Does a move of one, begun `start` off its place, meet the other?"""
        known = self.prints.get(one) and self.prints.get(other)
        mated = frozenset((one, other)) in self.opened  # it blocks as a straight drag does
        key = (f"{'mated ' if mated else ''}leg {self.prints[one]} {self.prints[other]} "
               f"{start} {axis} {mm}") if known else None

        def meets():
            part = replace(self.parts[one], body=None,
                           bounds=shifted(self.parts[one].bounds, start))
            fixed = replace(self.parts[other], body=None)
            return box_gap(swept_box(part.bounds, axis, mm), fixed.bounds) <= 0 and (
                _mated(self.parts[one], self.parts[other], axis, mm, start) is not None if mated
                else _judge(part, fixed, Step(axis, mm), 0.0, _probe(), start)[0] is not FREE)
        return self._recall(key, answers, meets)


def _moves(operation):
    return tuple((step.axis, step.stroke) for step in operation.steps)


def _probe():
    from .probe import probe
    return lambda *pair: probe(*pair, upto=0.0)
