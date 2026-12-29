"""A path with a step that turns the group.

No pose is trusted for its neighbours without a bound: over a part of a step no
point of the moving body gets farther from where it is in the middle pose than
`reach`. A pair that is farther apart there is free over the whole part, by at
least the difference; else the part is halved. Below FINE_MM of movement the
pose in the middle decides: an overlap deeper than that shows in it.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace
from heapq import heapify, heappop, heappush
from itertools import product

import manifold3d
import numpy as np

from agent3d import cad
from agent3d.boxes import box_gap, shifted, unit
from . import engine, probe
from .memo import kept

FINE_MM = 0.01
"""a part of a step that moves the near points less than this is decided by one pose"""
FINE_DEG = 0.1
"""the angle where an overlap begins is found this exactly"""
GAP_TOL_MM = 0.04
"""the gap said is at most this much below the gap in the nearest pose seen"""
LISTED_MM = 5.0
"""pairs that come this near are listed in gaps"""
SEARCH_MM = 1.0
"""how far a gap is measured while looking for overlaps: enough, and fast"""
POSES_MAX = 4000
"""poses of one pair in one turning step"""
EXACT_MAX = 300
"""of them measured on the solids, which is slower; then the bound stays coarser"""
COARSE_MM = 0.05
"""a bound this far under the nearest pose seen is said to be coarse"""


class TooMany(Exception):
    pass


class Disagreement(Exception):
    """At t the triangles overlap and the solids do not: the kernel failed, or
    the triangles are wrong. Never free."""

    def __init__(self, t):
        super().__init__("the triangles overlap and the solids do not")
        self.t = t


SLIDES = (f"more than {POSES_MAX} poses: the contact travels along the way. excluded of the "
          "state drops a whole body from every check, any stop or wall on it too: draw what "
          "slides by design as a body of its own and exclude only that, or ask twice, each "
          "request without one of the two")


class Motion:
    """One step from the pose it begins in (a 4 × 4 matrix); t goes 0 to 1."""

    def __init__(self, step, start):
        self.step, self.start = step, start
        self.shift = step.stroke * np.array(unit(step.axis)) if step.stroke else np.zeros(3)
        self.angle = math.radians(step.angle_deg)
        self.axis = np.array(unit(step.turn_axis)) if self.angle else np.array((0.0, 0.0, 1.0))
        self.about = np.array(step.about if self.angle else (0, 0, 0), float)
        self.ranges = {}  # body ID -> _ranges of it, asked by every pair

    def __repr__(self):
        """All that decides an answer, as a key of the memo: the step and where it begins."""
        return f"Motion({self.step!r}, {self.start.tolist()!r})"

    def at(self, t):
        """The pose at t: turned about the axis, then shifted."""
        x, y, z = self.axis
        cross = np.array(((0, -z, y), (z, 0, -x), (-y, x, 0)))
        turn = (np.eye(3) + math.sin(t * self.angle) * cross
                + (1 - math.cos(t * self.angle)) * cross @ cross)
        pose = np.eye(4)
        pose[:3, :3] = turn
        pose[:3, 3] = self.about - turn @ self.about + t * self.shift
        return pose @ self.start

    def reach(self, half, radius):
        """How far a point at this radius from the axis gets within t ± half."""
        return (half * np.linalg.norm(self.shift)
                + 2 * radius * math.sin(min(half * abs(self.angle), math.pi) / 2))

    def radius(self, body, t=0.0):
        """The largest distance of the points of a mesh from the axis at t."""
        points = np.asarray(body.to_mesh64().vert_properties)[:, :3]
        if not len(points):
            return 0.0
        points = points - self.about - t * self.shift
        return float(np.linalg.norm(np.cross(points, self.axis), axis=1).max())


def motions(operation):
    """(number, step, its motion, mm shifted before it) of every step."""
    wrong = operation.problem()
    if wrong:
        raise ValueError(wrong[1])
    pose, distance = np.eye(4), 0.0
    for index, step in enumerate(operation.steps, start=1):
        motion = Motion(step, pose)
        yield index, step, motion, distance
        pose = motion.at(1.0)
        distance += step.stroke


class Pair:
    """A moving body and a fixed one along one turning step."""

    def __init__(self, part, fixed, motion, limit):
        self.part, self.fixed, self.motion = part, fixed, motion
        self.limit = max(limit, probe.NOISE_MM3)
        self.body, slack = probe._mesh(part)
        self.obstacle, more = probe._mesh(fixed)
        self.slack = slack + more
        self.radius = motion.radius(self.posed(0.0)) + slack
        # Points of the moving body farther out than the obstacle never touch it.
        self.outer = motion.radius(self.obstacle) + np.linalg.norm(motion.shift) + more
        self.poses, self.exact, self.far = 0, False, SEARCH_MM
        self.tiny = 0.0  # the largest overlap seen that is within the limit
        self.floor, self.never_overlaps = _never_nearer(part, fixed, motion)

    def posed(self, t):
        return self.body.transform(self.motion.at(t)[:3])

    def gap(self, t):
        """A lower bound of the gap in the pose at t, of bodies known not to
        overlap there when exact."""
        self.poses += 1
        if self.exact:
            solid = cad.posed(probe._solid(self.part), self.motion.at(t))
            return solid.distance_to(probe._solid(self.fixed))
        return self.posed(t).min_gap(self.obstacle, self.far + self.slack) - self.slack

    def look(self, a, b):
        """(a lower bound of the gap over t in a..b, the gap in the middle, how
        far the points move that could close it). What lies far from the axis
        and clear of the obstacle is left out: it moves the most."""
        t, half = (a + b) / 2, (b - a) / 2
        gap = self.gap(t)
        radius = min(self.radius, self.outer + max(gap, 0.0))
        move = self.motion.reach(half, radius + self.slack)
        low = gap - move
        body, rest = (None if low > 0 or self.exact else self.posed(t)), math.inf
        while low <= 0 and body is not None and move > FINE_MM and radius > FINE_MM:
            inside, outside = body.split(self.tube(radius / 2, t))
            if abs(inside.volume() + outside.volume() - body.volume()) > 1e-6 * body.volume() + 1e-9:
                break  # a piece lost by the cut would read as free space
            out = outside.min_gap(self.obstacle, move + self.slack + 1.0) - self.slack - move
            if out <= 0:
                break
            body, rest, radius = inside, min(rest, out), radius / 2
            move = self.motion.reach(half, radius + self.slack)
            low = min(gap - move, rest)
        return max(low, self.floor), gap, move

    def tube(self, radius, t):
        """A prism along the axis at t, of about this radius."""
        z = self.motion.axis
        x = np.cross(z, np.eye(3)[np.argmin(abs(z))])
        x /= np.linalg.norm(x)
        frame = np.stack([x, np.cross(z, x), z, self.motion.about + t * self.motion.shift], axis=1)
        return manifold3d.Manifold.cylinder(2e4, radius, radius, 32, True).transform(frame)

    def overlap(self, t):
        """The volume the two solids share in the pose at t, or 0."""
        posed = self.posed(t)
        if not self.slack:  # flat triangles are the solid itself
            common = posed ^ self.obstacle
            volume = 0.0 if probe._only_touch(common, 0.0) else common.volume()
        elif posed.min_gap(self.obstacle, self.slack + 1e-3) > self.slack:
            volume = 0.0
        else:
            volume = self._solids(t, posed)
        if volume > self.limit:
            return volume
        self.tiny = max(self.tiny, volume if volume > 1e-9 else 0.0)  # less is noise
        return 0.0

    def _solids(self, t, posed):
        solid = cad.posed(probe._solid(self.part), self.motion.at(t))
        volume = cad.volume(solid & probe._solid(self.fixed))
        if volume <= self.limit:
            common = posed ^ self.obstacle
            if common.volume() > self.limit and not probe._only_touch(common, self.slack):
                raise Disagreement(t)
        return volume


def _never_nearer(part, fixed, motion):
    """(a gap the two keep at every angle, True when they cannot overlap at any):
    turning changes neither how far along the axis a point is nor how far from
    it, so bodies apart in one of the two stay apart. A shift along the step
    widens the moving body's ranges."""
    for one, pose in ((part, motion.start), (fixed, np.eye(4))):
        if one.id not in motion.ranges:
            motion.ranges[one.id] = _ranges(one, motion, pose)
    (low, high, near, far), (start, end, inner, outer) = (motion.ranges[part.id],
                                                          motion.ranges[fixed.id])
    way = float(motion.shift @ motion.axis)
    across = float(np.linalg.norm(motion.shift - way * motion.axis))
    along_axis = max(start - high - max(way, 0.0), low + min(way, 0.0) - end)
    radial = max(inner - far - across, near - across - outer)
    return (math.hypot(max(along_axis, 0.0), max(radial, 0.0)),
            max(along_axis, radial) > -1e-5)


def _ranges(part, motion, pose):
    """(from, to) along the axis and (from, to) out of it that hold the body,
    measured on the solid."""
    solid = cad.posed(probe._solid(part), pose)
    body, slack = probe._mesh(part)
    frame = cad.cad.Plane(origin=tuple(motion.about), z_dir=tuple(motion.axis))
    box = frame.to_local_coords(solid).bounding_box()
    line = cad.cad.Edge.make_line(*(tuple(motion.about + far * motion.axis) for far in (-1e4, 1e4)))
    return box.min.Z, box.max.Z, solid.distance_to(line), _farthest(solid, body, motion, pose, slack)


def _farthest(solid, body, motion, pose, slack):
    """The largest distance of a solid from the axis. The corners of the
    triangles give it when a tube of that radius holds the whole solid, as for
    a wheel on its own axle; else it may be larger by what they are inexact."""
    seen = motion.radius(body.transform(pose[:3]))
    if slack:
        tube = cad.cad.Solid.make_cylinder(seen + 1e-6, 2e4, cad.cad.Plane(
            origin=tuple(motion.about - 1e4 * motion.axis), z_dir=tuple(motion.axis)))
        if (solid & tube).volume < solid.volume - 1e-6:
            return seen + slack
    return seen + 1e-6


def search(pair):
    """Take the parts of a step in the order of the path until the first overlap:
    (the free and the touching parts as (bound, gap, a, b), None) or
    (the parts, (t, volume) where the overlap begins)."""
    todo, parts, clear = [(0.0, 1.0)], [], 0.0
    while todo:
        a, b = todo.pop()
        middle = (a + b) / 2
        low, gap, move = pair.look(a, b)
        if low <= 0 and pair.never_overlaps and gap <= FINE_MM:
            return [(0.0, gap, a, b)], None  # they slide along each other: touching it is
        if low <= 0:
            if move > FINE_MM:
                if pair.poses > POSES_MAX:
                    raise TooMany
                todo += [(middle, b), (a, middle)]
                continue
            volume = pair.overlap(middle)
            if volume:
                return parts, _onset(pair, clear, middle, volume)
            low = 0.0
        parts.append((low, gap, a, b))
        clear = middle
    return parts, None


def _onset(pair, clear, t, volume):
    """Halve between a pose without the overlap and one with it."""
    shift = np.linalg.norm(pair.motion.shift)
    while (t - clear) * max(abs(pair.motion.step.angle_deg) / FINE_DEG, shift / 0.05) > 1:
        middle = (clear + t) / 2
        found = pair.overlap(middle)
        if found:
            t, volume = middle, found
        else:
            clear = middle
    return t, volume


def closest(pair, parts, need):
    """(a lower bound of the gap over the step, t of the nearest pose seen, how
    far the bound may be under it when the limit of poses left it coarse, or 0).

    The triangles come first: fast, and lower by what they are inexact. Where
    that leaves a near pair loose, the solids themselves are measured."""
    heap = [(low, a, b) for low, _, a, b in parts]
    heapify(heap)
    # a gap at the end of the search was not measured: its pose is none to name
    seen = [(gap, (a + b) / 2) for _, gap, a, b in parts if gap < SEARCH_MM - 1e-6]
    pair.far = LISTED_MM + 1
    best, at = _refine(pair, heap, need, seen)
    if pair.slack and heap[0][0] < LISTED_MM:
        pair.exact, pair.poses = True, POSES_MAX - EXACT_MAX
        best, at = _refine(pair, heap, need, [(pair.gap(at), at)])
    low, a, b = heap[0]
    if not (_loose(pair, low, a, b, best, need) and best - low > COARSE_MM):
        return max(low, 0.0), at, 0.0
    return max(low, 0.0), (a + b) / 2, best - max(low, 0.0)


def _loose(pair, low, a, b, best, need):
    """Is the part worth halving: listed, and its bound below what was seen?"""
    return (low < LISTED_MM and (low < best - GAP_TOL_MM or need is not None and low < need <= best)
            and pair.motion.reach((b - a) / 2, pair.radius) > FINE_MM)


def _refine(pair, heap, need, seen):
    """Halve the loosest part until the least bound is near the nearest pose;
    return the gap and t of that pose."""
    best, at = min(seen + [(pair.gap(t), t) for t in (0.0, 1.0)])
    while pair.poses <= POSES_MAX and _loose(pair, *heap[0], best, need):
        low, a, b = heappop(heap)
        middle = (a + b) / 2
        for first, last in ((a, middle), (middle, b)):
            bound, gap, _ = pair.look(first, last)
            heappush(heap, (max(low, bound), first, last))
            if gap < best:
                best, at = gap, (first + last) / 2
    return best, at


def _box(part, motion):
    """A box that holds the body over the whole step."""
    body, slack = probe._mesh(part)
    if motion.angle:
        middle = body.transform(motion.at(0.5)[:3]).bounding_box()
        grow = motion.reach(0.5, motion.radius(body.transform(motion.start[:3]))) + slack
    else:
        start = body.transform(motion.start[:3]).bounding_box()
        end = body.transform(motion.at(1.0)[:3]).bounding_box()
        middle = (*np.minimum(start[:3], end[:3]), *np.maximum(start[3:], end[3:]))
        grow = slack
    return tuple(v for low, high in zip(middle[:3], middle[3:]) for v in (low - grow, high + grow))


def _turned(part, fixed, motion, limit, pair):
    """One pair during one turning step: (where its evidence goes, the row)."""
    gap = box_gap(_box(part, motion), fixed.bounds)
    row = engine._row(part, fixed, pair, gap)
    if gap > 0 and (pair["missing"] or pair["threaded"]):
        return engine._margin(pair, row)
    if gap >= max(pair["need"] or 0.0, LISTED_MM):
        return engine.FREE, row
    try:
        return _decided(part, fixed, motion, limit, pair, row)
    except Exception as error:  # not kept: it may be gone at the next run
        return engine.UNRESOLVED, dict(row, gap_mm=0.0, reason="CAD error", detail=str(error))


@kept
def _decided(part, fixed, motion, limit, pair, row):
    """What the search of one pair says; kept between runs, with the motion, the
    limit and the pair's needs and flags in its key."""
    try:
        walked = Pair(part, fixed, motion, limit)
        parts, overlap = search(walked)
        if overlap:
            t, volume = overlap
            shared = cad.posed(probe._solid(part), motion.at(t)) & probe._solid(fixed)
            return engine.WITNESS, dict(row, gap_mm=0.0, method="pose", overlap_mm3=volume,
                                        at=probe.point_in(shared), **_place(motion, t))
        return engine._margin(pair, dict(row, **_nearest(walked, parts, pair["need"])))
    except TooMany:
        found = dict(reason=SLIDES)
    except Disagreement as error:
        found = dict(reason=str(error), **_place(motion, error.t))
    return engine.UNRESOLVED, dict(row, gap_mm=0.0, **found)


def _nearest(pair, parts, need):
    """The gap, the place and the note of a pair without an overlap."""
    touching = [(a + b) / 2 for low, _, a, b in parts if low <= 0]
    if touching:
        seen = (f"overlap of up to {pair.tiny:.2g} mm3, within the limit" if pair.tiny
                else "no overlap seen")
        return dict(gap_mm=0.0, **_place(pair.motion, touching[0]),
                    note=f"touches within {max(FINE_MM, pair.slack):.3g} mm, {seen}")
    low, t, coarse = closest(pair, parts, need)
    note = (f"gap_mm may be up to {coarse:.2g} mm too low: the search stopped at its limit "
            "of poses")
    return dict(gap_mm=float(low), **_place(pair.motion, t), **({"note": note} if coarse else {}))


def _place(motion, t):
    """Where on its step a pose is."""
    return dict(angle_deg=round(t * motion.step.angle_deg, 3),
                offset_mm=round(t * motion.step.stroke, 3))


def _straight(part, fixed, motion, limit, kernel, pair):
    """A straight step of a turning path: the ordinary check of the body as the
    earlier steps have left it."""
    start, step = motion.start, motion.step
    offset = tuple(map(float, start[:3, 3]))
    if not np.allclose(start[:3, :3], np.eye(3), atol=1e-9):
        solid = cad.posed(probe._solid(part), start)
        part, offset = replace(part, shape=solid, bounds=cad.bounds(solid)), (0.0, 0.0, 0.0)
    elif any(offset):
        part = replace(part, bounds=shifted(part.bounds, offset))
    own = engine._pair(part, fixed, step)
    return engine._judge(part, fixed, step, limit, kernel, offset, dict(pair, gap=own["gap"]))


def _judged(moving, obstacles, operation, limit, kernel):
    """(where the evidence goes, the row, the pair) of every pair of every step."""
    for index, step, motion, distance in motions(operation):
        if step.mode == "shift":
            continue
        for part, fixed in product(moving, obstacles):
            pair = engine._needs(part, fixed)
            kind, row = (_turned(part, fixed, motion, limit, pair) if step.angle_deg else
                         _straight(part, fixed, motion, limit, kernel, pair))
            row.update(step=index, axis=step.turn_axis if step.angle_deg else step.axis)
            if "offset_mm" in row:
                row["path_mm"] = distance + row["offset_mm"]
            yield kind, row, pair


def walk(moving, obstacles, operation, limit, kernel):
    """(evidence, pairs not judged, the gaps of the near pairs) along a path."""
    found = {kind: [] for kind in engine.EVIDENCE}
    not_judged, gaps = 0, []
    for kind, row, pair in _judged(moving, obstacles, operation, limit, kernel or probe.probe):
        if kind is engine.FREE:
            not_judged += pair["need"] is None
        else:
            found[kind].append(row)
        if kind is not engine.WITNESS and row["gap_mm"] < LISTED_MM:
            gaps.append({key: value for key, value in row.items() if key != "clearance"})
    return found, not_judged, sorted(gaps, key=lambda row: row["gap_mm"])


def within_reach(moving, near, operation):
    """True when one of these obstacles is near enough to a step to matter."""
    for _, step, motion, _ in motions(operation):
        if step.mode == "shift":
            continue
        for part in moving:
            box = _box(part, motion)
            for fixed in near:
                pair = engine._needs(part, fixed)
                if (pair["missing"] or pair["threaded"]
                        or box_gap(box, fixed.bounds) < max(pair["need"] or 0.0, LISTED_MM)):
                    return True
    return False
