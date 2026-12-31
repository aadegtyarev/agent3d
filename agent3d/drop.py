"""The soft travel of a fall onto a flat floor without rotation (R-DROP).

For a direction "down" d, h(X, d) = max p·d over the points of X. The floor
first meets the outermost point of the assembly and may go on to the first
point that does not give way: travel(d) = h(all) - level(d), level(d) the
largest h over the hard things, each set back by what it gives.

The least travel over all directions is exact for the triangles: for a hard
point q inside the hull of the assembly h(all, d) - q·d has no minimum inside
a region of directions where one corner of the hull is the lowest, so it is at
a normal of a face of the hull, or on the edge of the cone of a sprung group.

A wall of X that does not squeeze away (wall_mm) sets a hard Y back where
flattening may bring it between the floor and Y: X moves along -d only, so where
the ray t·d, t > 0, meets X - Y, taken as the difference of their boxes. The
travel jumps on the edges of that cone, which are sampled.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import numpy as np

from . import landing, rest
from .printing import fill
from .sight import vector

YIELD_DEG = 45
"""the widest angle between the floor's push and the axis of a sprung group at which it gives way"""
GRAVITY = 9.81
GRID = 20000  # directions for the share that is short, and for the force curves
_CIRCLE = 18000  # directions on the edge of the cone of a sprung group
_STEP_DEG = 0.05  # between directions on the edge of the cone of a wall
_APART_DEG, _ROWS = 30, 10
_LANDINGS = 5


class Spring(NamedTuple):
    ids: tuple
    """the soft bodies that give way as one"""
    travel: float
    """how far they give; None: squashed to nothing"""
    axis: np.ndarray
    """of a sprung group, else None"""
    radial: bool
    """the group gives across the axis, in any direction, not along it"""
    curve: np.ndarray
    """rows (mm, N) from 0 mm, or None"""
    wall: float
    """its thickness that never squeezes away"""


def springs(drop):
    """One Spring per sprung group and per squashed body."""
    found = []
    for soft in drop.soft:
        curve = travel = None
        if soft.force is not None:
            curve = np.array(soft.force, float)
            if curve[0, 0] > 0:
                curve = np.vstack([[0, 0], curve])
            travel = curve[-1, 0]
        if soft.travel_mm is not None:
            travel = soft.travel_mm
        if (way := soft.axis if soft.radial is None else soft.radial) is not None:
            found.append(Spring(tuple(soft.bodies), travel, vector(way), soft.radial is not None,
                                curve, 0))
        else:
            found += [Spring((one,), travel, None, False, curve, soft.wall_mm)
                      for one in soft.bodies]
    return found


def _reach(spring):
    """(low, high): the box of the offsets of a sprung group over its travel."""
    if spring.radial:
        wide = spring.travel * np.sqrt(1 - spring.axis ** 2)
        return -wide, wide
    way = spring.travel * spring.axis
    return np.minimum(way, 0), np.maximum(way, 0)


def _supports(cloud, directions):
    return np.concatenate([(chunk @ cloud.T).max(axis=1)
                           for chunk in np.array_split(directions, len(directions) // 2000 + 1)])


def _angle_cos(spring, directions):
    """cos of the angle between the floor's push and the axis (of a radial group:
    the plane across it); 0 where it does not give way."""
    if spring.axis is None:
        return np.ones(len(directions))
    cos = -directions @ spring.axis
    if spring.radial:
        cos = np.sqrt(np.clip(1 - cos * cos, 0, 1))
    return np.where(cos >= math.cos(math.radians(YIELD_DEG)), cos, 0.0)


class Stops:
    """What ends a fall: every hard body, sprung group and soft one with a limit."""

    def __init__(self, clouds, errors, drop):
        self.clouds, self.errors = clouds, errors
        self.springs = [s._replace(ids=ids) for s in springs(drop)
                        if (ids := tuple(k for k in s.ids if k in clouds))]
        soft = {key for spring in self.springs for key in spring.ids}
        self.all = [((key,), None) for key in sorted(clouds.keys() - soft)] + [
            (spring.ids, spring) for spring in self.springs if spring.travel is not None]

    def walls(self, key, spring):
        """(low, high of X - Y, the spring of X, what is mere touching) for every
        walled X and the body Y = key. A sprung Y is swept over its travel, and X
        over that of every sprung group: what carries X is not known."""
        own = _reach(spring) if spring and spring.axis is not None else (0, 0)
        rides = [_reach(s) for s in self.springs if s.axis is not None and s.travel is not None]
        down, up = (sum((r[i] for r in rides), 0) for i in (0, 1))
        for other in self.springs:
            if other.wall and (x := other.ids[0]) != key:
                slack = self.errors[x] + self.errors[key]
                yield (self.clouds[x].min(axis=0) - (self.clouds[key].max(axis=0) + own[1])
                       - slack + down,
                       self.clouds[x].max(axis=0) - (self.clouds[key].min(axis=0) + own[0])
                       + slack + up,
                       other, slack + rest.TOUCH_MM)

    def between(self, key, spring, directions):
        """(the spring of X, in which directions its wall may come before Y = key)."""
        for low, high, other, slack in self.walls(key, spring):
            with np.errstate(divide="ignore"):
                a, b = (low - 1e-9) / directions, (high + 1e-9) / directions
            near = np.fmax.reduce(np.minimum(a, b), axis=1)
            far = np.fmin.reduce(np.maximum(a, b), axis=1)
            yield other, np.maximum(near, slack) <= far

    def heights(self, ids, spring, directions):
        """Of every body of a stop: its support and the walls before it."""
        found = []
        for key in ids:
            height = _supports(self.clouds[key], directions) + self.errors[key]
            for other, before in self.between(key, spring, directions):
                height = height + other.wall * before
            found.append(height)
        return np.array(found)

    def level(self, ids, spring, directions):
        """Where the floor meets a stop."""
        level = self.heights(ids, spring, directions).max(axis=0)
        return level - spring.travel * _angle_cos(spring, directions) if spring else level

    def jumps(self, corners):
        """The worst direction of every stop on the edges of the cones of the walls."""
        for ids, spring in self.all:
            rays = [_rays(low, high) for key in ids
                    for low, high, _, slack in self.walls(key, spring)
                    if (low > -slack).any() or (high < slack).any()]  # else: all round
            if rays:
                directions = np.vstack(rays)
                travel = _supports(corners, directions) - self.level(ids, spring, directions)
                yield directions[travel.argmin()]


class Fall:
    """The bodies of a state in the directions asked about."""

    def __init__(self, stops, directions):
        self.stops, self.clouds, self.directions = stops, stops.clouds, directions
        h = {key: _supports(cloud, directions) for key, cloud in self.clouds.items()}
        self.all = np.max(list(h.values()), axis=0)
        self.soft = [(spring, _angle_cos(spring, directions),  # spring, cos, h
                      np.max([h[key] for key in spring.ids], axis=0)) for spring in stops.springs]
        self.curved = max(stops.errors.values())
        levels = [stops.level(ids, spring, directions) for ids, spring in stops.all]
        if not levels:
            raise ValueError("drop: every body is soft without travel_mm: nothing ends the fall")
        self.levels = np.array(levels)
        self.level = self.levels.max(axis=0)
        self.travel = np.clip(self.all - self.level, 0, None)

    def end(self, i):
        """(the body that ends the travel, its point, the walls counted before it)."""
        ids, spring = self.stops.all[int(self.levels[:, i].argmax())]
        down = self.directions[i]
        key = ids[self.stops.heights(ids, spring, down[None])[:, 0].argmax()]
        walls = {other.ids[0]: other.wall
                 for other, before in self.stops.between(key, spring, down[None]) if before[0]}
        return key, self.clouds[key][(self.clouds[key] @ down).argmax()], walls

    def touched(self, i):
        """The springs the floor reaches before it stops, first first: (spring, cos, gap)."""
        found = [(spring, float(cos[i]), float(self.all[i] - own[i]))
                 for spring, cos, own in self.soft if own[i] > self.level[i] + 1e-6]
        return sorted(found, key=lambda one: one[2])


def peak_force(mass_g, height, travel, pushing):
    """The largest force on the floor, N, until the energy of the fall is used
    up; None when it is not within the travel. pushing: (gap, cos, curve)."""
    weight = mass_g / 1000 * GRAVITY

    def force(at):
        return sum(np.interp((at - gap) / cos, *curve.T) / cos
                   for gap, cos, curve in pushing if at > gap)

    edges = {0.0, float(travel)}
    for gap, cos, curve in pushing:
        edges |= {float(e) for e in (gap, *(gap + cos * curve[:, 0])) if 0 < e < travel}
    edges = sorted(edges)
    energy, peak = -weight * height, 0.0  # what the springs took less what fell, N·mm
    for a, b in zip(edges, edges[1:]):
        u = b - a  # the force is a straight line from a to b
        low, high = force(a + u / 4), force(a + 3 * u / 4)
        slope = (high - low) / (u / 2)
        start = low - slope * u / 4
        roots = [r.real for r in np.roots([slope / 2, start - weight, energy])
                 if abs(r.imag) < 1e-9 and 0 <= r.real <= u + 1e-9]
        if roots:
            return max(peak, start, start + slope * min(roots))
        peak = max(peak, start, start + slope * u)
        energy += (start - weight) * u + slope * u * u / 2
    return None


def estimate(fall, i, drop, mass_g):
    """What is known of the g of the fall in one direction."""
    travel = float(fall.travel[i])
    if travel < rest.TOUCH_MM:
        return dict(g_from="bare hard contact")
    pushing = fall.touched(i)
    if mass_g and pushing and all(s.curve is not None for s, _, _ in pushing):
        force = peak_force(mass_g, drop.height_mm, travel,
                           [(gap, cos, s.curve) for s, cos, gap in pushing])
        if force is None:
            return dict(bottoms_out=True, g_from="force curves")
        return dict(g=float(force / (mass_g / 1000 * GRAVITY)), g_from="force curves")
    fallen = drop.height_mm + travel  # the floor goes on by the travel while it stops
    least = dict(g_at_least=fallen / travel, g_from="travel alone")
    if drop.efficiency:
        return dict(least, g=fallen / (drop.efficiency * travel),
                    g_from=f"assumed efficiency {drop.efficiency:g}")
    return least


def judge(travel, known, drop):
    """(result, how bad: above 1 is short)."""
    bad = drop.travel_mm / travel if travel > 0 else math.inf
    g = known.get("g", known.get("g_at_least"))
    if drop.limit_g and g:
        bad = max(bad, g / drop.limit_g)
    if known.get("bottoms_out"):
        bad = max(bad, 1 + 1e-3)
    if bad > 1 + 1e-6:
        return "short", bad
    return ("unknown" if drop.limit_g and "g" not in known else "enough"), bad


def side(down):
    """The axes a direction is near, the nearest first: "-Z", "-X+Z"."""
    near = sorted((i for i in range(3) if abs(down[i]) > 0.38), key=lambda i: -abs(down[i]))
    return "".join(("+" if down[i] > 0 else "-") + "XYZ"[i] for i in near)


def _round(values, digits=3):
    return [round(float(v), digits) + 0.0 for v in values]


def row(fall, i, drop, known):
    down = fall.directions[i]
    travel = float(fall.travel[i])
    body, point, walls = fall.end(i)
    pushing = fall.touched(i) if travel >= rest.TOUCH_MM else []
    return dict(side=side(down), down=_round(down), travel_mm=round(travel, 2),
                result=judge(travel, known, drop)[0],
                first_soft=pushing[0][0].ids[0] if pushing else None,
                ends_on=body, at_mm=_round(point, 1),
                **({"walls_mm": walls} if walls else {}),
                **({"note": "short by no more than curved_mm"}
                   if 0 < drop.travel_mm - travel <= fall.curved + 1e-6 else {}),
                **{k: round(v, 1) if isinstance(v, float) else v for k, v in known.items()})


def _grid(n):
    i = np.arange(n) + 0.5
    z, turn = 1 - 2 * i / n, math.pi * (1 + 5 ** 0.5) * i
    r = np.sqrt(1 - z * z)
    return np.c_[r * np.cos(turn), r * np.sin(turn), z]


def _rim(axis):
    """Directions on both sides of the edge of the cone of a sprung group."""
    u = np.cross(axis, np.eye(3)[np.abs(axis).argmin()])
    u /= np.linalg.norm(u)
    turn = np.linspace(0, 2 * math.pi, _CIRCLE, endpoint=False)[:, None]
    across = np.cos(turn) * u + np.sin(turn) * np.cross(axis, u)
    return np.vstack([-(math.cos(a) * axis + math.sin(a) * across)
                      for a in np.radians([YIELD_DEG - 1e-4, YIELD_DEG + 1e-4])])


def _rays(low, high):
    """Directions along the 12 edges of a box seen from the origin."""
    ends = np.array([[(low, high)[n >> i & 1][i] for i in range(3)] for n in range(8)])
    ends /= np.maximum(np.linalg.norm(ends, axis=1, keepdims=True), 1e-12)
    found = [ends]
    for n, i in ((n, i) for n in range(8) for i in range(3) if not n >> i & 1):
        a, b = ends[n], ends[n | 1 << i]
        angle = math.acos(np.clip(a @ b, -1, 1))
        t = np.linspace(0, 1, math.ceil(math.degrees(angle) / _STEP_DEG) + 2)[:, None]
        found.append(np.sin((1 - t) * angle) * a + np.sin(t * angle) * b)
    found = np.vstack(found)
    length = np.linalg.norm(found, axis=1)
    return found[length > 1e-9] / length[length > 1e-9, None]


def _critical(stops):
    """The directions among which the least travel is, and the six axes."""
    corners, _, normals = rest._hull(np.vstack(list(stops.clouds.values())))
    normals = np.unique(normals[np.isfinite(normals).all(axis=1)].round(9), axis=0)
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    rims = [_rim(sign * s.axis) for s in stops.springs if s.axis is not None
            for sign in ((1, -1) if s.radial else (1,))]
    return np.vstack([np.eye(3), -np.eye(3), normals, *rims, *stops.jumps(corners)])


def _worst(fall, order, rests):
    """Numbers of directions in order: the worst, not neighbours of one place,
    and the first `rests` of them, the stable positions."""
    picked, apart = [], math.cos(math.radians(_APART_DEG))
    for i in order:
        if len(picked) < _ROWS and not (fall.directions[picked] @ fall.directions[i] > apart).any():
            picked.append(i)
    shown = {*picked, *range(rests)}
    return [i for i in order if i in shown]


def _shallow(fall, need):
    """{a hard body: the least travel before it}, of those under what is asked for."""
    least = {}
    for (names, _), level in zip(fall.stops.all, fall.levels):
        travel = float(np.clip(fall.all - level, 0, None).min())
        if travel < need - 1e-6:
            least[", ".join(names)] = round(travel, 2)
    return dict(sorted(least.items(), key=lambda one: (one[1], one[0])))


def _weigh(parts):
    """(grams of all the bodies, None) or (None, why they are not known)."""
    masses = {p.id: rest.mass_of(p) for p in parts}
    unknown = [key for key, mass in masses.items() if isinstance(mass, str)]
    if unknown:
        return None, f"no mass of {', '.join(unknown)}: see agent3d rest"
    total = sum(masses.values())
    return (total, None) if total else (None, "the bodies weigh nothing")


def _landings(parts, clouds, stops, positions, drop):
    """The worst landings with a tilt and a turn (the rows of `landing.land`, judged),
    or why there are none: {"landings": …} / {"landings_not_known": why}."""
    found = landing.land(parts, clouds, stops, positions, drop, math.cos(math.radians(YIELD_DEG)))
    if "rows" not in found:
        return found
    rows = []
    for one in found["rows"]:
        bad = max(one["g"] / drop.limit_g if drop.limit_g else 0,
                  1 + 1e-3 if one["hard"] or one["bottoms_out"] else 0)
        rows.append(dict(one, result="short" if bad > 1 + 1e-6 else "enough",
                         toward=_round(one["toward"]), down=_round(one["down"]),
                         g=round(one["g"], 1), g_far=round(one["g_far"], 1),
                         load=dict(accel_g=_round(one["load"]["accel_g"], 1),
                                   angular_rad_s2=_round(one["load"]["angular_rad_s2"], 0),
                                   about=_round(one["load"]["about"], 2)),
                         soft_mm={k: round(v, 2) for k, v in one["soft_mm"].items()}, _bad=bad))
    rows.sort(key=lambda one: (-one["_bad"], -one["g"]))
    cut = sum(bool(r.get("cut_off")) for r in rows)
    return dict(landings_run=len(rows), landings_short=sum(r["result"] == "short" for r in rows),
                **({"landings_cut_off": cut} if cut else {}),
                landings=[{k: v for k, v in one.items() if k != "_bad"} for one in rows[:_LANDINGS]])


def answer(parts, drop):
    """The answer about the bodies [Instance] in place."""
    mass, why = _weigh(parts)
    positions = rest.rest(parts)["positions"] if mass else []
    meshes, errors = rest._clouds(parts)
    clouds = {key: rest._hull(cloud)[0] for key, cloud in meshes.items()}
    stops = Stops(clouds, errors, drop)
    critical = _critical(stops)
    downs = np.array([p["down"] for p in positions]).reshape(-1, 3)
    downs /= np.linalg.norm(downs, axis=1, keepdims=True)
    directions = np.vstack([downs, critical, _grid(GRID)])
    fall = Fall(stops, directions)
    known = [estimate(fall, i, drop, mass) for i in range(len(directions))]
    judged = [judge(float(t), one, drop) for t, one in zip(fall.travel, known)]
    results = np.array([result for result, _ in judged])
    order = sorted(range(len(directions)),
                   key=lambda i: (("short", "unknown", "enough").index(results[i]), -judged[i][1]))
    record = dict(
        result=str(results[order[0]]), height_mm=drop.height_mm, need_mm=drop.travel_mm,
        limit_g=drop.limit_g, least_travel_mm=round(float(fall.travel.min()), 2),
        short_pct=round(float((results[-GRID:] == "short").mean() * 100), 1),
        worst=[{**({"position": i} if i < len(downs) else {}), **row(fall, i, drop, known[i])}
               for i in _worst(fall, order, len(downs))],
        shallow=_shallow(fall, drop.travel_mm))
    if mass:
        record["mass_g"] = round(mass, 2)
    if why:
        record["not_known"] = why
    record.update(fill.note(parts))
    if absent := [key for soft in drop.soft for key in soft.bodies if key not in clouds]:
        record["soft_absent"] = absent
    if record["result"] == "unknown":
        record["why"] = ("the travel is enough, but g is not known: give force to every soft "
                         "body and the masses, or efficiency")
    if drop.tilt_deg is not None:
        record.update(_landings(parts, clouds, stops, positions, drop) if mass
                      else dict(landings_not_known=why))
        if record.get("landings_short") and record["result"] != "short":
            record["result"] = "short"
        elif "landings_not_known" in record and record["result"] == "enough":
            record["result"] = "unknown"
            record["why"] = f"the landings could not be run: {record['landings_not_known']}"
    if fall.curved:
        record["curved_mm"] = round(fall.curved, 3)
    return record
