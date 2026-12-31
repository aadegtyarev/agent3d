"""Landings of the whole assembly on a flat floor, simulated in time (R-DROP-006).

The assembly is one rigid body: mass, centre of mass and inertia tensor from
its bodies, as `rest` weighs them. The floor is a plane without friction. It
reaches the thing in three ways:

- a hard body: its hull corners, each with a penalty force K_HARD · (how far
  it is under the floor). K_HARD says "hard", not a number: the peak force of a
  hard hit goes with its square root, so only the order of that g is meant; a
  hard touch is judged `short` whatever the number.
- a squashed soft body: its `force` curve on how far the floor has gone into
  it, applied at the middle of its deepest corners (the work of the force is then the
  energy the curve holds).
- a sprung (axis) or radial group: the same, but the depth is d = s · cos a and
  the force on the floor F(s) / cos a (a: the angle of the floor's push to the
  axis, of a radial one to the plane across it); beyond 45° it stays where it is and is
  hard. A group has no
  mass of its own: its travel s follows the floor at once.

Beyond its travel a soft thing is hard (the penalty again). A wall (`wall_mm`)
sets a hard body back as the static analysis has it, but once, for the
direction it has (re-read when it has turned 2°). The run goes by symplectic Euler steps, each
so short that the stiffest contact that is on has 30 steps in a period, and that no point
sinks into the floor by more than 0.05 mm before a force acts on it. It goes on for 60 ms from
the first touch, whether or not the thing has left the floor in between: a corner, then a face.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import numpy as np
from scipy.spatial.transform import Rotation

from . import rest

K_HARD = 2e4
"""N/mm of a hard corner under the floor"""
GRAVITY = 9.81
_MM = 1000.0  # mm per m, and mN per N: a [mm/s2] = 1000 · F [N] / m [kg]
_DT_MAX, _WINDOW = 2e-4, 0.06
"""s: the longest step; the run from the first touch"""
_PER_PERIOD, _SINK_MM = 30, 0.05
_WALL_DEG = 2
_AZIMUTHS, _TILTS = 8, 3


class Thing(NamedTuple):
    mass: float
    """kg"""
    centre: np.ndarray
    """mm, in the axes of the model"""
    inertia: np.ndarray
    """kg·mm² about the centre"""


def weigh(parts):
    """The Thing of the bodies, which all have a known mass."""
    masses = np.array([rest.mass_of(p) for p in parts]) / 1000
    centres = np.array([rest.centroid_of(p) for p in parts])
    centre = masses @ centres / masses.sum()
    inertia = np.zeros((3, 3))
    for part, mass, at in zip(parts, masses, centres):
        if part.shape is None:
            x, y, z = np.diff(np.reshape(part.bounds, (3, 2)))[:, 0] ** 2
            own = mass / 12 * np.diag([y + z, x + z, x + y])
        else:
            own = np.array(part.shape.matrix_of_inertia) * mass / rest._volume(part)
        arm = at - centre
        inertia += own + mass * (arm @ arm * np.eye(3) - np.outer(arm, arm))
    return Thing(float(masses.sum()), centre, inertia)


class Piece(NamedTuple):
    name: str
    where: slice
    """its corners among the points"""
    spring: object
    """a drop.Spring with a curve and a travel"""
    slope: float
    """N/mm, the steepest of its curve"""


class Contacts(NamedTuple):
    points: np.ndarray
    """the corners of all, from the centre of mass: the hard ones first"""
    hard: list
    """the body of each hard corner"""
    soft: list


def contacts(thing, clouds, stops):
    """What the floor may meet."""
    softs = {key for spring in stops.springs for key in spring.ids}
    hard = [key for key in sorted(clouds) if key not in softs]
    points = [clouds[key] - thing.centre for key in hard]
    named = [key for key, cloud in zip(hard, points) for _ in cloud]
    pieces, start = [], sum(map(len, points))
    for spring in stops.springs:
        groups = [spring.ids] if spring.axis is not None else [(key,) for key in spring.ids]
        for ids in groups:
            cloud = np.vstack([clouds[key] - thing.centre for key in ids])
            slope = float(np.max(np.diff(spring.curve[:, 1]) / np.diff(spring.curve[:, 0])))
            pieces.append(Piece(ids[0], slice(start, start + len(cloud)), spring, max(slope, 1.0)))
            points.append(cloud)
            start += len(cloud)
    return Contacts(np.vstack(points), named, pieces)


def walls_at(stops, floor):
    """The function: the way down in the body -> how much sooner each hard corner is reached,
    or None when no body has a wall."""
    if not any(s.wall for s in stops.springs):
        return None

    def wall(down):
        found = {key: sum(o.wall * b[0] for o, b in stops.between(key, None, down[None]))
                 for key in set(floor.hard)}
        return np.array([found[key] for key in floor.hard])
    return wall


def _push(piece, depth, cos, cos_min, given):
    """(N on the floor, the travel used, N/mm, how far it is hard into the floor) of a soft
    thing the floor is `depth` deep in; `given` is the travel it has used. Beyond 45° the
    group stays where it is and is hard from there."""
    spring = piece.spring
    if cos < cos_min:
        pen = max(depth - min(given, spring.travel) * cos, 0.0)
        return K_HARD * pen, given, K_HARD, pen
    used = depth / cos
    if used <= spring.travel:
        return float(np.interp(used, *spring.curve.T)) / cos, used, piece.slope / cos ** 2, 0.0
    return (float(np.interp(spring.travel, *spring.curve.T)) / cos
            + K_HARD * (depth - spring.travel * cos), used, K_HARD, 0.0)


def _turn(w):
    """The matrix of a turn by the vector w, rad."""
    return Rotation.from_rotvec(w).as_matrix() if w @ w > 1e-24 else np.eye(3)


class Run(NamedTuple):
    log: list
    """(force N, angular acceleration, angular velocity, R) of each step with a force"""
    deepest: np.ndarray
    """of each hard corner: the most it was pressed, mm"""
    used: np.ndarray
    """of each soft piece: the travel it used, mm"""
    hit: np.ndarray
    """of each soft piece: how far it was hard into the floor, mm"""
    energy: tuple
    """J: at the start and at the end"""
    cut: bool
    """the window ended while the floor still pushed"""


def _energy(thing, z, v, w, R):
    turning = R @ thing.inertia @ R.T
    return (0.5 * thing.mass * (v / _MM) ** 2 + 0.5 * w @ turning @ w / _MM ** 2
            + thing.mass * GRAVITY * z / _MM)


def run(thing, floor, cos_min, spin, speed, wall_at=None, window=_WINDOW):
    """A landing from its arrival: spin = (R, angular velocity of the body, rad/s), R
    from the body to the world; speed in mm/s down."""
    (R, w_body), inverse = spin, np.linalg.inv(thing.inertia)
    points, hard = floor.points, len(floor.hard)
    arm = (points ** 2).sum(axis=1).max()
    reach = 1 / thing.mass + arm / np.linalg.eigvalsh(thing.inertia)[0]
    z0 = -(points @ R[2]).min()
    v, w, t, touched = -speed, R @ w_body, 0.0, None
    log, deepest = [], np.zeros(hard)
    used, hit = np.zeros(len(floor.soft)), np.zeros(len(floor.soft))
    last, wall = None, np.zeros(hard)
    start, force = _energy(thing, z0, v, w, R), 0.0
    while t < (touched or 0.0) + window:
        z = z0 + points @ R[2]
        if wall_at and (last is None or -R[2] @ last < math.cos(math.radians(_WALL_DEG))):
            last, wall = -R[2], wall_at(-R[2])
        depth = np.maximum(wall - z[:hard], 0.0)
        pressed = depth > 0
        force, torque, stiff = 0.0, np.zeros(2), K_HARD * pressed.sum()
        if pressed.any():
            f = K_HARD * depth[pressed]
            at = (R @ points[:hard][pressed].T)[:2]
            force, torque = f.sum(), np.array([at[1] @ f, -(at[0] @ f)])
            deepest = np.maximum(deepest, depth)
        for i, piece in enumerate(floor.soft):
            d = -z[piece.where].min()
            if d <= 0:
                continue
            cos = R[2] @ piece.spring.axis if piece.spring.axis is not None else 1.0
            if piece.spring.radial:
                cos = math.sqrt(max(1 - cos * cos, 0.0))
            n, s, k, pen = _push(piece, d, cos, cos_min, used[i])
            used[i] = max(used[i], s)
            deepest_at = z[piece.where] <= z[piece.where].min() + rest.FLAT_MM
            at = R @ points[piece.where][deepest_at].mean(axis=0)
            force, torque, stiff = force + n, torque + n * np.array([at[1], -at[0]]), stiff + k
            hit[i] = max(hit[i], pen)
        if force and touched is None:
            touched = t
        turning = R @ thing.inertia @ R.T
        alpha = R @ inverse @ R.T @ (np.array([*torque, 0.0]) * _MM - np.cross(w, turning @ w))
        if force:
            log.append((force, alpha, w, R))
        # a step: 30 to the period of the stiffest contact, and no point sinks 0.05 mm unpushed
        moving = abs(v) + np.linalg.norm(w) * math.sqrt(arm)
        near = min(z[hard:].min() if len(z) > hard else math.inf,
                   (z[:hard] - wall).min() if hard else math.inf)
        dt = min(_DT_MAX, max(near, _SINK_MM) / moving) if moving else _DT_MAX
        if stiff:
            dt = min(dt, 2 * math.pi / (_PER_PERIOD * math.sqrt(_MM * stiff * reach)))
        v += (_MM * force / thing.mass - GRAVITY * _MM) * dt
        z0 += v * dt
        w = w + alpha * dt
        R = _turn(w * dt) @ R
        t += dt
    return Run(log, deepest, used, hit, (start, _energy(thing, z0, v, w, R)), bool(force))


def record(thing, floor, ran, far):
    """The numbers of a landing from its run."""
    log = ran.log
    force = np.array([row[0] for row in log])
    alpha, omega, R = (np.array([row[i] for row in log]) for i in (1, 2, 3))
    peak = int(force.argmax())
    reach = np.einsum("tij,j->ti", R, far)
    felt = (force[:, None] / thing.mass * np.array([0, 0, 1.0])
            + (np.cross(alpha, reach) + np.cross(omega, np.cross(omega, reach))) / _MM)
    weight = thing.mass * GRAVITY
    return dict(
        g=float(force[peak] / weight), g_far=float(np.linalg.norm(felt, axis=1).max() / GRAVITY),
        load=dict(accel_g=(-force[peak] / weight * R[peak][2]).tolist(),
                  angular_rad_s2=(-R[peak].T @ alpha[peak]).tolist(),
                  about=thing.centre.tolist()),
        hard=sorted({floor.hard[j] for j in np.flatnonzero(ran.deepest > rest.TOUCH_MM)}
                    | {p.name for p, d in zip(floor.soft, ran.hit) if d > rest.TOUCH_MM}),
        bottoms_out=[p.name for p, u in zip(floor.soft, ran.used) if u > p.spring.travel],
        soft_mm={p.name: float(min(u, p.spring.travel)) for p, u in zip(floor.soft, ran.used) if u},
        **({"cut_off": True} if ran.cut else {}))


def _basis(down):
    """Two axes across `down`: the first the model axis least along it."""
    one = np.cross(down, np.eye(3)[np.abs(down).argmin()])
    one /= np.linalg.norm(one)
    return one, np.cross(down, one)


def arrivals(down, tilt_deg):
    """[(the way down at arrival, the way it is tilted to, the axis a spin turns about, tilt)]
    from a rest: a positive spin turns the thing further the way it is tilted."""
    one, two = _basis(down)
    found = [(down, one, np.cross(one, down), 0.0)]
    for tilt in np.linspace(0, tilt_deg, _TILTS + 1)[1:]:
        for turn in np.arange(_AZIMUTHS) * 2 * math.pi / _AZIMUTHS:
            toward = math.cos(turn) * one + math.sin(turn) * two
            at = math.radians(tilt)
            found.append((math.cos(at) * down + math.sin(at) * toward, toward,
                          np.cross(toward, down), float(tilt)))
    return found if tilt_deg else found[:1]


def land(parts, clouds, stops, positions, drop, cos_min):
    """{"rows": …} of the landings, or {"landings_not_known": why}."""
    if absent := [s.ids[0] for s in stops.springs if s.curve is None]:
        return dict(landings_not_known=f"no force curve of {', '.join(absent)}")
    thing = weigh(parts)
    far = np.vstack(list(clouds.values())) - thing.centre
    far = far[(far ** 2).sum(axis=1).argmax()]
    speed = math.sqrt(2 * GRAVITY * _MM * drop.height_mm)
    floor = contacts(thing, clouds, stops)
    wall_at = walls_at(stops, floor)
    rows = []
    for number, position in enumerate(positions):
        for down, toward, axis, tilt in arrivals(np.array(position["down"]), drop.tilt_deg):
            down = down / np.linalg.norm(down)
            R = Rotation.align_vectors([[0, 0, -1.0]], [down])[0].as_matrix()
            ran = run(thing, floor, cos_min, (R, drop.spin_rad_s * axis / np.linalg.norm(axis)),
                      speed, wall_at)
            if ran.log:  # else it did not reach the floor within the run
                rows.append(dict(rest=number, tilt_deg=round(tilt, 1), toward=toward, down=down,
                                 **record(thing, floor, ran, far)))
    return dict(rows=rows)
